from __future__ import annotations

from typing import Any

from translate_app.translate.base import Translator
from translate_app.translate.cloud_openai import OpenAICompatibleTranslator
from translate_app.translate.local_nllb import LocalNLLBTranslator


def create_translator(
    config: dict[str, Any],
    glossary: dict[str, str] | None = None,
) -> Translator:
    provider = str(config.get("provider", "local_nllb"))
    if provider == "local_nllb":
        return LocalNLLBTranslator(config["local"], glossary=glossary)
    if provider == "cloud_openai":
        return OpenAICompatibleTranslator(config["cloud"], glossary=glossary)
    raise ValueError(f"未知翻译 provider: {provider}")
