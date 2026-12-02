from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable, Sequence
from typing import Any

import numpy as np

from translate_app.asr.factory import create_asr
from translate_app.audio.capture import AudioCapture, find_device
from translate_app.audio.segmenter import SpeechSegmenter
from translate_app.translate.factory import create_translator
from translate_app.types import Caption

logger = logging.getLogger(__name__)

CaptionCallback = Callable[[Caption], None]
StatusCallback = Callable[[str], None]
ErrorCallback = Callable[[str], None]


class CaptionPipeline:
    def __init__(
        self,
        config: dict[str, Any],
        on_caption: CaptionCallback,
        on_status: StatusCallback,
        on_error: ErrorCallback,
    ) -> None:
        self._config = config
        self._on_caption = on_caption
        self._on_status = on_status
        self._on_error = on_error

        self._stop = threading.Event()
        self._running = False
        self._thread: threading.Thread | None = None
        self._audio_thread: threading.Thread | None = None
        self._worker_thread: threading.Thread | None = None
        self._segments: queue.Queue[tuple[np.ndarray, float, float, float] | None] = (
            queue.Queue(maxsize=8)
        )
        self._asr = None
        self._translator = None
        self._session_started = 0.0
        self._recent: list[Caption] = []

    @property
    def is_running(self) -> bool:
        return self._running

    def start(self, source: str = "", device_name: str = "") -> None:
        if self._running:
            return
        self._running = True
        self._stop.clear()
        self._session_started = time.monotonic()
        self._recent.clear()
        self._thread = threading.Thread(
            target=self._bootstrap,
            args=(source, device_name),
            name="caption-bootstrap",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._on_status("正在停止…")

    def _bootstrap(self, source: str, device_name: str) -> None:
        asr = None
        translator = None
        try:
            self._on_status("加载本地 Whisper 模型…")
            asr = create_asr(self._config["asr"])
            self._asr = asr
            if self._stop.is_set():
                return

            self._on_status("加载本地 NLLB 翻译模型…")
            translator = create_translator(
                self._config["translation"],
                glossary=self._config.get("glossary") or {},
            )
            self._translator = translator
            if self._stop.is_set():
                return

            self._on_status("准备监听…")
            self._audio_thread = threading.Thread(
                target=self._capture_loop,
                args=(source, device_name, asr, translator),
                name="caption-audio",
                daemon=True,
            )
            self._worker_thread = threading.Thread(
                target=self._worker_loop,
                args=(asr, translator),
                name="caption-worker",
                daemon=True,
            )
            self._audio_thread.start()
            self._worker_thread.start()
            self._on_status("正在监听")

            self._audio_thread.join()
            self._put_sentinel()
            self._worker_thread.join()
        except Exception as exc:
            logger.exception("pipeline failed")
            self._on_error(str(exc))
            self._stop.set()
        finally:
            if asr is not None:
                try:
                    asr.close()
                except Exception:
                    logger.exception("failed to close ASR")
            if translator is not None:
                try:
                    translator.close()
                except Exception:
                    logger.exception("failed to close translator")
            self._asr = None
            self._translator = None
            self._running = False
            self._on_status("已停止")

    def _capture_loop(
        self,
        source: str,
        device_name: str,
        _asr: Any,
        _translator: Any,
    ) -> None:
        audio_cfg = self._config["audio"]
        vad_cfg = audio_cfg.get("vad", {})
        sample_rate = int(audio_cfg.get("samplerate", 16000))
        segmenter = SpeechSegmenter(
            sample_rate,
            min_threshold=float(vad_cfg.get("min_threshold", 0.008)),
            noise_multiplier=float(vad_cfg.get("noise_multiplier", 3.0)),
            start_frames=int(vad_cfg.get("start_frames", 2)),
            end_ms=int(vad_cfg.get("end_ms", 300)),
            pre_roll_ms=int(vad_cfg.get("pre_roll_ms", 300)),
            min_segment_s=float(vad_cfg.get("min_segment_s", 0.4)),
            max_segment_s=float(vad_cfg.get("max_segment_s", 8.0)),
        )
        try:
            device = find_device(
                source or str(audio_cfg.get("source", "loopback")),
                device_name or str(audio_cfg.get("device", "")),
            )
            capture = AudioCapture(
                device,
                samplerate=sample_rate,
                blocksize_ms=int(audio_cfg.get("blocksize_ms", 30)),
            )
            for block in capture.blocks(self._stop):
                for segment in segmenter.push(block):
                    self._enqueue_segment(segment, sample_rate)

            for segment in segmenter.flush():
                self._enqueue_segment(segment, sample_rate)
        except Exception as exc:
            logger.exception("audio capture failed")
            self._on_error(f"音频采集失败: {exc}")
            self._stop.set()

    def _worker_loop(self, asr: Any, translator: Any) -> None:
        while not self._stop.is_set():
            try:
                item = self._segments.get(timeout=0.2)
            except queue.Empty:
                continue
            if item is None:
                break
            if self._stop.is_set():
                break

            segment, t0, t1, queued_at = item
            try:
                english = asr.transcribe(segment, int(self._config["audio"]["samplerate"]))
                if not english:
                    continue
                with_recent = list(self._recent[-3:])
                try:
                    chinese = translator.translate(english, context=with_recent)
                except Exception as exc:
                    logger.exception("translation failed")
                    self._on_error(f"翻译失败: {exc}")
                    chinese = f"[翻译失败] {english}"

                caption = Caption(
                    t0=t0,
                    t1=t1,
                    english=english,
                    chinese=chinese.strip(),
                    latency_ms=int((time.monotonic() - queued_at) * 1000),
                )
                self._recent.append(caption)
                self._recent = self._recent[-8:]
                self._on_caption(caption)
            except Exception as exc:
                logger.exception("ASR failed")
                self._on_error(f"识别失败: {exc}")
                if self._stop.is_set():
                    break

    def _enqueue_segment(self, segment: np.ndarray, sample_rate: int) -> None:
        if self._stop.is_set():
            return
        now = time.monotonic() - self._session_started
        duration = segment.size / float(sample_rate)
        item = (segment, max(0.0, now - duration), now, time.monotonic())
        try:
            self._segments.put_nowait(item)
        except queue.Full:
            try:
                self._segments.get_nowait()
            except queue.Empty:
                pass
            try:
                self._segments.put_nowait(item)
            except queue.Full:
                pass
            self._on_status("处理积压，已丢弃一段音频")

    def _put_sentinel(self) -> None:
        try:
            self._segments.put_nowait(None)
        except queue.Full:
            try:
                self._segments.get_nowait()
            except queue.Empty:
                pass
            try:
                self._segments.put_nowait(None)
            except queue.Full:
                pass


def recent_context(captions: Sequence[Caption]) -> list[Caption]:
    return list(captions)[-3:]
