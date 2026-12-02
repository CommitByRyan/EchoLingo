from __future__ import annotations

import logging
from typing import Any

import numpy as np

from translate_app.config import resolve_project_path

logger = logging.getLogger(__name__)


class LocalWhisperASR:
    def __init__(self, config: dict[str, Any]) -> None:
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise RuntimeError(
                "faster-whisper 未安装，请先执行 uv pip install -e ."
            ) from exc

        model_dir = resolve_project_path(config["model_dir"])
        if not model_dir.exists():
            raise FileNotFoundError(
                f"Whisper 模型不存在: {model_dir}\n"
                "请先运行 python scripts/download_models.py"
            )

        self._language = str(config.get("language", "en"))
        self._initial_prompt = str(config.get("initial_prompt", "")).strip() or None
        logger.info("loading whisper model from %s", model_dir)
        self._model = WhisperModel(
            str(model_dir),
            device="cpu",
            compute_type=str(config.get("compute_type", "int8")),
            cpu_threads=int(config.get("cpu_threads", 8)),
            num_workers=1,
        )

    def transcribe(self, audio: np.ndarray, sample_rate: int) -> str:
        if sample_rate != 16000:
            raise ValueError(f"Whisper expects 16000 Hz, got {sample_rate}")
        samples = np.asarray(audio, dtype=np.float32).reshape(-1)
        if samples.size < int(sample_rate * 0.15):
            return ""

        segments, _ = self._model.transcribe(
            samples,
            language=self._language,
            beam_size=1,
            best_of=1,
            temperature=0.0,
            condition_on_previous_text=False,
            vad_filter=False,
            without_timestamps=True,
            initial_prompt=self._initial_prompt,
        )
        text = " ".join(segment.text.strip() for segment in segments).strip()
        return self._clean_text(text)

    def close(self) -> None:
        self._model = None

    @staticmethod
    def _clean_text(text: str) -> str:
        text = " ".join(text.split())
        for marker in ("[Music]", "[music]", "(music)", "[Applause]", "[applause]"):
            text = text.replace(marker, "")
        return text.strip()
