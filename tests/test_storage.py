from __future__ import annotations

from translate_app.storage import export_markdown, export_srt
from translate_app.types import Caption


def test_export_srt_and_markdown(tmp_path) -> None:
    captions = [
        Caption(0.0, 1.25, "Hello world.", "你好，世界。"),
        Caption(1.25, 2.5, "Next sentence.", "下一句。"),
    ]
    srt = export_srt(captions, tmp_path / "out.srt")
    md = export_markdown(captions, tmp_path / "out.md")
    assert "00:00:00,000 --> 00:00:01,250" in srt.read_text(encoding="utf-8")
    assert "Hello world." in srt.read_text(encoding="utf-8")
    assert "下一句。" in md.read_text(encoding="utf-8")
