from __future__ import annotations

import logging
import os
import re
import warnings
from typing import Any, Sequence

from translate_app.config import resolve_project_path
from translate_app.types import Caption

logger = logging.getLogger(__name__)
logging.getLogger("transformers").setLevel(logging.ERROR)
os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")

_CJK_SPACE = re.compile(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])")
_CJK_PUNCT = {
    ",": "，",
    "?": "？",
    "!": "！",
    ":": "：",
    ";": "；",
}


class LocalNLLBTranslator:
    def __init__(
        self,
        config: dict[str, Any],
        glossary: dict[str, str] | None = None,
    ) -> None:
        try:
            import ctranslate2
            from transformers import AutoTokenizer
        except ImportError as exc:
            raise RuntimeError(
                "ctranslate2/transformers 未安装，请先执行 uv pip install -e ."
            ) from exc

        model_dir = resolve_project_path(config["model_dir"])
        if not model_dir.exists():
            raise FileNotFoundError(
                f"NLLB 模型不存在: {model_dir}\n"
                "请先运行 python scripts/download_models.py"
            )

        logger.info("loading NLLB model from %s", model_dir)
        with warnings.catch_warnings():
            warnings.filterwarnings(
                "ignore",
                message="The tokenizer you are loading.*",
            )
            self._tokenizer = AutoTokenizer.from_pretrained(
                str(model_dir),
                src_lang="eng_Latn",
                tgt_lang="zho_Hans",
            )
        self._target_token = self._tokenizer.convert_ids_to_tokens(
            self._tokenizer.convert_tokens_to_ids("zho_Hans")
        )
        self._translator = ctranslate2.Translator(
            str(model_dir),
            device="cpu",
            compute_type=str(config.get("compute_type", "int8")),
            inter_threads=1,
            intra_threads=int(config.get("intra_threads", 6)),
        )
        self._beam_size = int(config.get("beam_size", 1))
        self._max_decoding_length = int(config.get("max_decoding_length", 128))
        self._glossary = {
            str(source).strip(): str(target).strip()
            for source, target in (glossary or {}).items()
            if str(source).strip() and str(target).strip()
        }

    def translate(
        self,
        text: str,
        context: Sequence[Caption] = (),
    ) -> str:
        text = " ".join(text.split()).strip()
        if not text:
            return ""

        protected_text, terms = self._protect_terms(text)
        source_ids = self._tokenizer.encode(protected_text)
        source_tokens = self._tokenizer.convert_ids_to_tokens(source_ids)
        if source_tokens and source_tokens[0] == "eng_Latn":
            # The pre-converted NLLB model can emit an early EOS when the
            # source-language token is kept; the target prefix still forces
            # Simplified Chinese.
            source_tokens = source_tokens[1:]
        results = self._translator.translate_batch(
            [source_tokens],
            target_prefix=[[self._target_token]],
            beam_size=self._beam_size,
            max_input_length=256,
            max_decoding_length=self._max_decoding_length,
            repetition_penalty=1.0,
        )
        output_tokens = results[0].hypotheses[0]
        output_ids = self._tokenizer.convert_tokens_to_ids(output_tokens)
        translated = self._tokenizer.decode(output_ids, skip_special_tokens=True)
        return self._clean(self._restore_terms(translated, terms))

    def close(self) -> None:
        self._translator = None

    @staticmethod
    def _clean(text: str) -> str:
        text = " ".join(text.split())
        text = _CJK_SPACE.sub("", text)
        text = text.strip(" \t\r\n\"'“”")
        for source, target in _CJK_PUNCT.items():
            text = text.replace(source, target)
        text = re.sub(r"(?<=[\u3400-\u9fff])\.(?=\s|$)", "。", text)
        return text

    def _protect_terms(self, text: str) -> tuple[str, dict[str, str]]:
        if not self._glossary:
            return text, {}
        terms: dict[str, str] = {}
        protected = text
        ordered = sorted(
            self._glossary.items(),
            key=lambda item: len(item[0]),
            reverse=True,
        )
        for index, (source, target) in enumerate(ordered[:20]):
            pattern = re.compile(rf"\b{re.escape(source)}\b", re.IGNORECASE)
            if not pattern.search(protected):
                continue
            sentinel = f"__TERM{index}__"
            protected = pattern.sub(sentinel, protected)
            terms[sentinel] = target
        return protected, terms

    @staticmethod
    def _restore_terms(text: str, terms: dict[str, str]) -> str:
        for sentinel, target in terms.items():
            text = text.replace(f" {sentinel} ", f" {target} ")
            text = text.replace(sentinel, target)
        text = re.sub(r"\s+([，。！？；：、])", r"\1", text)
        text = re.sub(r"([（【])\s+", r"\1", text)
        text = re.sub(r"\s+([）】])", r"\1", text)
        return text
