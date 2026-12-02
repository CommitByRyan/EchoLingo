from __future__ import annotations

from datetime import datetime
from pathlib import Path
import sqlite3

from translate_app.types import Caption


class CaptionStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(str(self.path))
        self._connection.execute(
            """
            CREATE TABLE IF NOT EXISTS captions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                t0 REAL NOT NULL,
                t1 REAL NOT NULL,
                english TEXT NOT NULL,
                chinese TEXT NOT NULL,
                latency_ms INTEGER NOT NULL
            )
            """
        )
        self._connection.commit()
        self.session_id = datetime.now().strftime("%Y%m%d-%H%M%S")

    def add(self, caption: Caption) -> None:
        self._connection.execute(
            """
            INSERT INTO captions
                (session_id, created_at, t0, t1, english, chinese, latency_ms)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                self.session_id,
                datetime.now().isoformat(timespec="seconds"),
                caption.t0,
                caption.t1,
                caption.english,
                caption.chinese,
                caption.latency_ms,
            ),
        )
        self._connection.commit()

    def close(self) -> None:
        self._connection.close()


def export_srt(captions: list[Caption], path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    blocks = []
    for index, caption in enumerate(captions, start=1):
        blocks.append(
            "\n".join(
                [
                    str(index),
                    f"{_srt_time(caption.t0)} --> {_srt_time(caption.t1)}",
                    caption.english,
                    caption.chinese,
                ]
            )
        )
    target.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")
    return target


def export_markdown(captions: list[Caption], path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# 课堂双语转写",
        "",
        f"导出时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
    ]
    for caption in captions:
        lines.append(f"**[{_clock(caption.t0)}]**")
        lines.append("")
        lines.append(f"- EN: {caption.english}")
        lines.append(f"- ZH: {caption.chinese}")
        lines.append("")
    target.write_text("\n".join(lines), encoding="utf-8")
    return target


def _clock(seconds: float) -> str:
    total = max(0, int(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def _srt_time(seconds: float) -> str:
    milliseconds = max(0, int(round(seconds * 1000)))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"
