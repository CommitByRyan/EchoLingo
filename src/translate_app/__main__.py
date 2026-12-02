from __future__ import annotations

import argparse
import ctypes
import logging
from pathlib import Path
import sys
import time

from translate_app.config import ensure_config, load_config, outputs_dir, work_dir


def _dpi_aware() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def _setup_logging(config: dict) -> None:
    log_path = work_dir(config) / "app.log"
    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(formatter)
    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    logging.basicConfig(level=logging.INFO, handlers=[file_handler, stream_handler])


def _print_devices() -> int:
    from translate_app.audio.capture import list_audio_devices

    try:
        devices = list_audio_devices()
    except Exception as exc:
        print(f"无法枚举音频设备: {exc}")
        return 1
    if not devices:
        print("没有找到音频设备")
        return 1
    for index, device in enumerate(devices, start=1):
        print(f"{index}. {device.display_name}")
    return 0


def _run_file(config: dict, path: Path, output: Path | None) -> int:
    from translate_app.asr.factory import create_asr
    from translate_app.audio.io import load_wav
    from translate_app.storage import export_markdown, export_srt
    from translate_app.translate.factory import create_translator
    from translate_app.types import Caption

    if not path.exists():
        print(f"文件不存在: {path}")
        return 1

    audio = load_wav(path)
    duration = audio.size / 16000.0
    print(f"音频: {path} ({duration:.1f}s)")

    asr = create_asr(config["asr"])
    translator = None
    try:
        print("识别中…")
        english = asr.transcribe(audio, 16000)
    finally:
        asr.close()
    if not english:
        print("没有识别到文字")
        return 1
    print(f"EN: {english}")

    translator = create_translator(
        config["translation"],
        glossary=config.get("glossary") or {},
    )
    try:
        print("翻译中…")
        chinese = translator.translate(english)
    finally:
        translator.close()
    print(f"ZH: {chinese}")

    if output is not None:
        caption = Caption(0.0, duration, english, chinese)
        output.parent.mkdir(parents=True, exist_ok=True)
        export_srt([caption], output.with_suffix(".srt"))
        export_markdown([caption], output.with_suffix(".md"))
        print(f"已导出: {output.with_suffix('.srt')}")
        print(f"已导出: {output.with_suffix('.md')}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="离线英中课堂字幕")
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--file", type=Path, help="离线测试一个 WAV 文件")
    parser.add_argument("--output", type=Path, help="文件模式导出路径")
    parser.add_argument("--list-devices", action="store_true")
    parser.add_argument("--selftest", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    config_path = ensure_config(args.config)
    config = load_config(config_path)
    if sys.stdout is None:
        sys.stdout = open(
            work_dir(config) / "stdout.log",
            "w",
            encoding="utf-8",
        )
    if sys.stderr is None:
        sys.stderr = sys.stdout
    _setup_logging(config)
    _dpi_aware()

    if args.list_devices:
        return _print_devices()
    if args.file is not None:
        return _run_file(config, args.file, args.output)
    if args.selftest is not None:
        return _run_file(config, args.selftest, args.output)

    import tkinter as tk

    from translate_app.ui.control import TranslateApp

    root = tk.Tk()
    TranslateApp(root, config_path)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
