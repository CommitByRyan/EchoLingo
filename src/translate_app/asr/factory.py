from __future__ import annotations

from typing import Any

from translate_app.asr.base import ASREngine
from translate_app.asr.cloud_openai import OpenAICompatibleASR
from translate_app.asr.local_whisper import LocalWhisperASR


def create_asr(config: dict[str, Any]) -> ASREngine:
    provider = str(config.get("provider", "local_whisper"))
    if provider == "local_whisper":
        return LocalWhisperASR(config["local"])
    if provider == "cloud_openai":
        return OpenAICompatibleASR(config["cloud"])
    raise ValueError(f"未知 ASR provider: {provider}")
