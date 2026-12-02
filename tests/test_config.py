from __future__ import annotations

import json

from translate_app.config import load_config


def test_load_config_merges_defaults(tmp_path) -> None:
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"audio": {"samplerate": 8000}}),
        encoding="utf-8",
    )
    config = load_config(path)
    assert config["audio"]["samplerate"] == 8000
    assert config["asr"]["provider"] == "local_whisper"
    assert "vad" in config["audio"]
