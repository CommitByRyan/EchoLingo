from __future__ import annotations

import os
from typing import Any, Sequence

import httpx

from translate_app.types import Caption

_SYSTEM_PROMPT = """你是大学课堂的英中同传字幕译者。把英文讲解翻译成简洁、自然、可读的简体中文字幕。
规则：
1. 只输出译文，不解释、不总结、不扩写、不加前后缀。
2. 保留公式、变量名、代码标识符、缩写和专有名词；术语表优先。
3. 遇到不确定的专有名词时保留英文原词，不要编造。
4. 口播中的停顿、重说和口头禅可以合并，但不能改变意思。
5. 译文适合一行到两行字幕，避免书面长句。"""


class OpenAICompatibleTranslator:
    def __init__(
        self,
        config: dict[str, Any],
        glossary: dict[str, str] | None = None,
    ) -> None:
        self.base_url = str(config["base_url"]).rstrip("/")
        self.model = str(config["model"])
        self.api_key_env = str(config.get("api_key_env", "TRANSLATE_API_KEY"))
        self.temperature = float(config.get("temperature", 0.2))
        self.max_tokens = int(config.get("max_tokens", 128))
        self.timeout = float(config.get("timeout_s", 20))
        self.extra_body = dict(config.get("extra_body") or {})
        self.glossary = glossary or {}
        self._client = httpx.Client(timeout=self.timeout)

    def translate(
        self,
        text: str,
        context: Sequence[Caption] = (),
    ) -> str:
        api_key = os.environ.get(self.api_key_env, "").strip()
        if not api_key:
            raise RuntimeError(f"云端翻译缺少环境变量 {self.api_key_env}")

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": self._messages(text, context),
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "stream": False,
        }
        payload.update(self.extra_body)
        response = self._client.post(
            f"{self.base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
        response.raise_for_status()
        data = response.json()
        content = data["choices"][0]["message"].get("content", "")
        if isinstance(content, list):
            content = "".join(
                part.get("text", "")
                for part in content
                if isinstance(part, dict)
            )
        return self._clean(str(content))

    def close(self) -> None:
        self._client.close()

    def _messages(
        self,
        text: str,
        context: Sequence[Caption],
    ) -> list[dict[str, str]]:
        parts: list[str] = []
        relevant = self._relevant_glossary(text, context)
        if relevant:
            parts.append("术语表：")
            parts.extend(f"- {source} => {target}" for source, target in relevant)
        if context:
            parts.append("最近的课堂上下文（仅供理解，不要重复翻译）：")
            for caption in list(context)[-3:]:
                parts.append(f"EN: {caption.english}")
                parts.append(f"ZH: {caption.chinese}")
        parts.append("请翻译下面这段英文：")
        parts.append(text)
        return [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": "\n".join(parts)},
        ]

    def _relevant_glossary(
        self,
        text: str,
        context: Sequence[Caption],
    ) -> list[tuple[str, str]]:
        if not self.glossary:
            return []
        haystack = " ".join(
            [text, *(caption.english for caption in context)]
        ).lower()
        matches: list[tuple[str, str]] = []
        for source, target in self.glossary.items():
            if source.lower() in haystack:
                matches.append((source, target))
            if len(matches) >= 30:
                break
        return matches

    @staticmethod
    def _clean(text: str) -> str:
        text = text.strip()
        for prefix in ("中文：", "译文：", "Translation:", "Chinese:"):
            if text.startswith(prefix):
                text = text[len(prefix) :].strip()
        return text
