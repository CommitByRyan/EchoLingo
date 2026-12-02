from __future__ import annotations

from typing import Protocol, Sequence

from translate_app.types import Caption


class Translator(Protocol):
    def translate(
        self,
        text: str,
        context: Sequence[Caption] = (),
    ) -> str:
        ...

    def close(self) -> None:
        ...
