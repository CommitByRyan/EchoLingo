from __future__ import annotations

from pathlib import Path
import sys

from huggingface_hub import snapshot_download

PROJECT_ROOT = Path(__file__).resolve().parents[1]

MODELS = [
    (
        "Systran/faster-whisper-small.en",
        PROJECT_ROOT / "models" / "faster-whisper-small.en",
    ),
    (
        "JustFrederik/nllb-200-distilled-600M-ct2-int8",
        PROJECT_ROOT / "models" / "nllb-200-distilled-600M-ct2-int8",
    ),
]


def download(repo_id: str, target: Path) -> None:
    model_file = target / "model.bin"
    if model_file.exists() and model_file.stat().st_size > 50_000_000:
        print(f"已存在，跳过: {target}")
        return

    target.mkdir(parents=True, exist_ok=True)
    print(f"下载 {repo_id} -> {target}")
    try:
        snapshot_download(
            repo_id=repo_id,
            local_dir=str(target),
            local_dir_use_symlinks=False,
        )
    except TypeError:
        snapshot_download(repo_id=repo_id, local_dir=str(target))
    size = sum(
        item.stat().st_size
        for item in target.rglob("*")
        if item.is_file()
    )
    print(f"完成: {target} ({size / 1024 / 1024:.1f} MiB)")


def main() -> int:
    print(f"模型目录: {PROJECT_ROOT / 'models'}")
    for repo_id, target in MODELS:
        try:
            download(repo_id, target)
        except Exception as exc:
            print(f"下载失败 {repo_id}: {exc}", file=sys.stderr)
            print(
                "如果 Hugging Face 访问慢，可设置 HF_ENDPOINT=https://hf-mirror.com 后重试。",
                file=sys.stderr,
            )
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
