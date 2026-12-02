from __future__ import annotations

import io
import os
import wave
from typing import Any

import httpx
import numpy as np


class OpenAICompatibleASR:
    """Works with OpenAI-compatible /audio/transcriptions endpoints."""

    def __init__(self, config: dict[str, Any]) -> None:
        self.base_url = str(config["base_url"]).rstrip("/")
        self.model = str(config["model"])
        self.language = str(config.get("language", "en"))
        self.api_key_env = str(config.get("api_key_env", "ASR_API_KEY"))
        self.timeout = float(config.get("timeout_s", 30))
        self._client = httpx.Client(timeout=self.timeout)

    def transcribe(self, audio: np.ndarray, sample_rate: int) -> str:
        api_key = os.environ.get(self.api_key_env, "").strip()
        if not api_key:
            raise RuntimeError(f"云端 ASR 缺少环境变量 {self.api_key_env}")

        samples = np.asarray(audio, dtype=np.float32).reshape(-1)
        pcm = np.clip(samples, -1.0, 1.0)
        pcm16 = (pcm * 32767.0).astype("<i2")
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(sample_rate)
            wav.writeframes(pcm16.tobytes())

        response = self._client.post(
            f"{self.base_url}/audio/transcriptions",
            headers={"Authorization": f"Bearer {api_key}"},
            files={"file": ("chunk.wav", buffer.getvalue(), "audio/wav")},
            data={
                "model": self.model,
                "language": self.language,
                "response_format": "json",
            },
        )
        response.raise_for_status()
        payload = response.json()
        return str(payload.get("text", "")).strip()

    def close(self) -> None:
        self._client.close()
