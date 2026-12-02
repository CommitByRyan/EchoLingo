from __future__ import annotations

from collections import deque

import numpy as np


class SpeechSegmenter:
    """Small energy-based segmenter tuned for lecture audio.

    Cloud ASR can use its own endpointing. This segmenter exists so the local
    Whisper path receives complete, bounded utterances instead of arbitrary
    fixed-size windows.
    """

    def __init__(
        self,
        samplerate: int,
        *,
        min_threshold: float = 0.008,
        noise_multiplier: float = 3.0,
        start_frames: int = 2,
        end_ms: int = 300,
        pre_roll_ms: int = 300,
        min_segment_s: float = 0.4,
        max_segment_s: float = 8.0,
    ) -> None:
        self.samplerate = samplerate
        self.min_threshold = float(min_threshold)
        self.noise_multiplier = float(noise_multiplier)
        self.start_frames = max(1, int(start_frames))
        self.end_silence_s = max(0.1, end_ms / 1000.0)
        self.pre_roll_s = max(0.0, pre_roll_ms / 1000.0)
        self.min_segment_s = max(0.1, min_segment_s)
        self.max_segment_s = max(self.min_segment_s, max_segment_s)

        self._noise_floor = max(self.min_threshold / 2.0, 0.003)
        self._threshold = max(self.min_threshold, self._noise_floor * self.noise_multiplier)
        self._pre_roll: deque[tuple[np.ndarray, float]] = deque()
        self._pre_roll_duration = 0.0
        self._pending: list[np.ndarray] = []
        self._pending_duration = 0.0
        self._speaking = False
        self._voiced_count = 0
        self._silence_duration = 0.0

    @property
    def speaking(self) -> bool:
        return self._speaking

    @property
    def threshold(self) -> float:
        return self._threshold

    def push(self, block: np.ndarray) -> list[np.ndarray]:
        block = np.asarray(block, dtype=np.float32).reshape(-1)
        if block.size == 0:
            return []

        duration = block.size / float(self.samplerate)
        rms = float(np.sqrt(np.mean(np.square(block, dtype=np.float64))))
        finished: list[np.ndarray] = []

        if not self._speaking:
            if rms < self._threshold * 1.5:
                self._noise_floor = 0.98 * self._noise_floor + 0.02 * rms
                self._threshold = max(
                    self.min_threshold,
                    self._noise_floor * self.noise_multiplier,
                )

            self._append_pre_roll(block, duration)
            if rms >= self._threshold:
                self._voiced_count += 1
            else:
                self._voiced_count = 0

            if self._voiced_count >= self.start_frames:
                self._speaking = True
                self._pending = [item for item, _ in self._pre_roll]
                self._pending_duration = self._pre_roll_duration
                self._pre_roll.clear()
                self._pre_roll_duration = 0.0
                self._voiced_count = 0
                self._silence_duration = 0.0
            return finished

        self._pending.append(block)
        self._pending_duration += duration
        if rms < self._threshold * 0.7:
            self._silence_duration += duration
        else:
            self._silence_duration = 0.0

        reached_end = self._silence_duration >= self.end_silence_s
        reached_limit = self._pending_duration >= self.max_segment_s
        if reached_end or reached_limit:
            segment = self._take_pending()
            if segment is not None and self._pending_duration >= self.min_segment_s:
                finished.append(segment)
            self._reset_after_segment()

        return finished

    def flush(self) -> list[np.ndarray]:
        if not self._speaking:
            return []
        segment = self._take_pending()
        duration = self._pending_duration
        self._reset_after_segment()
        if segment is not None and duration >= self.min_segment_s:
            return [segment]
        return []

    def reset(self) -> None:
        self._pre_roll.clear()
        self._pre_roll_duration = 0.0
        self._pending.clear()
        self._pending_duration = 0.0
        self._speaking = False
        self._voiced_count = 0
        self._silence_duration = 0.0

    def _append_pre_roll(self, block: np.ndarray, duration: float) -> None:
        if self.pre_roll_s <= 0:
            return
        self._pre_roll.append((block.copy(), duration))
        self._pre_roll_duration += duration
        while self._pre_roll_duration > self.pre_roll_s and self._pre_roll:
            _, removed = self._pre_roll.popleft()
            self._pre_roll_duration -= removed

    def _take_pending(self) -> np.ndarray | None:
        if not self._pending:
            return None
        audio = np.concatenate(self._pending).astype(np.float32, copy=False)
        return audio if audio.size else None

    def _reset_after_segment(self) -> None:
        self._pending.clear()
        self._pending_duration = 0.0
        self._speaking = False
        self._voiced_count = 0
        self._silence_duration = 0.0
