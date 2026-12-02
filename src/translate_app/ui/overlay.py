from __future__ import annotations

import ctypes
import sys
import tkinter as tk
from tkinter import font as tkfont
from typing import Any


_BG_OUTER = "#06090e"
_BG_CARD = "#0b1118"
_BG_BAR = "#131d29"
_BORDER_IDLE = "#1c2a3a"
_BORDER_LIVE = "#22d3ee"
_TEXT_EN = "#94a3b8"
_TEXT_ZH = "#f8fafc"
_TEXT_MUTED = "#64748b"
_ACCENT_GREEN = "#b7ff3c"
_ACCENT_CYAN = "#22d3ee"
_ACCENT_AMBER = "#fbbf24"


class SubtitleOverlay:
    def __init__(self, root: tk.Tk, config: dict[str, Any]) -> None:
        self._root = root
        self._config = config
        self._visible = False
        self._styles_applied = False

        self._window = tk.Toplevel(root)
        self._window.withdraw()
        self._window.overrideredirect(True)
        self._window.attributes("-topmost", True)
        self._window.configure(bg=_BG_OUTER)

        ui = config.get("ui", {})
        self._width_ratio = float(ui.get("overlay_width_ratio", 0.76))
        self._bottom_margin = int(ui.get("overlay_bottom_margin", 220))
        self._height = int(ui.get("overlay_height", 190))
        self._alpha = float(ui.get("overlay_alpha", 0.88))
        self._font_en_family = str(ui.get("font_family_en", "Segoe UI"))
        self._font_zh_family = str(ui.get("font_family_zh", "Microsoft YaHei UI"))
        self._size_en = max(10, int(ui.get("english_font_size", 13)))
        self._size_zh = max(14, int(ui.get("chinese_font_size", 20)))
        self._window.attributes("-alpha", self._alpha)

        self._tk_font_en = tkfont.Font(
            root=self._window,
            family=self._font_en_family,
            size=self._size_en,
        )
        self._tk_font_zh = tkfont.Font(
            root=self._window,
            family=self._font_zh_family,
            size=self._size_zh,
            weight="bold",
        )
        self._tk_font_meta = tkfont.Font(
            root=self._window,
            family="Consolas",
            size=9,
            weight="bold",
        )
        self._tk_font_meta_sm = tkfont.Font(
            root=self._window,
            family="Consolas",
            size=8,
        )

        self._last_en = ""
        self._last_zh = "等待音频…"
        self._last_status = "STANDBY"
        self._last_latency = "—"

        self._frame = tk.Frame(
            self._window,
            bg=_BG_CARD,
            highlightthickness=1,
            highlightbackground=_BORDER_IDLE,
        )
        self._frame.pack(fill="both", expand=True, padx=1, pady=1)

        self._accent_line = tk.Frame(self._frame, bg=_BORDER_IDLE, height=2)
        self._accent_line.pack(fill="x", side="top")

        body = tk.Frame(self._frame, bg=_BG_CARD)
        body.pack(fill="both", expand=True, padx=20, pady=14)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        # Left status & activity column
        left_col = tk.Frame(body, bg=_BG_CARD, width=96)
        left_col.grid(row=0, column=0, sticky="nsw", padx=(0, 18))
        left_col.grid_propagate(False)

        badge_row = tk.Frame(left_col, bg=_BG_CARD)
        badge_row.pack(anchor="w", pady=(4, 8))
        self._dot_label = tk.Label(
            badge_row,
            text="●",
            bg=_BG_CARD,
            fg=_TEXT_MUTED,
            font=self._tk_font_meta,
        )
        self._dot_label.pack(side="left", padx=(0, 5))
        self._mode_label = tk.Label(
            badge_row,
            text="STANDBY",
            bg=_BG_CARD,
            fg=_TEXT_MUTED,
            font=self._tk_font_meta,
        )
        self._mode_label.pack(side="left")

        self._mini_canvas = tk.Canvas(
            left_col,
            width=76,
            height=22,
            bg=_BG_CARD,
            highlightthickness=0,
            bd=0,
        )
        self._mini_canvas.pack(anchor="w")
        self._mini_bars: list[int] = []
        for idx in range(9):
            x0 = idx * 8 + 1
            x1 = x0 + 4
            bar_id = self._mini_canvas.create_rectangle(
                x0,
                16,
                x1,
                20,
                fill=_BG_BAR,
                outline="",
            )
            self._mini_bars.append(bar_id)

        # Center bilingual subtitle column
        center_col = tk.Frame(body, bg=_BG_CARD)
        center_col.grid(row=0, column=1, sticky="nsew")

        self._english = tk.Label(
            center_col,
            text=self._last_en,
            bg=_BG_CARD,
            fg=_TEXT_EN,
            anchor="w",
            justify="left",
            font=self._tk_font_en,
            wraplength=760,
        )
        self._english.pack(fill="x", pady=(0, 6))

        self._chinese = tk.Label(
            center_col,
            text=self._last_zh,
            bg=_BG_CARD,
            fg=_TEXT_ZH,
            anchor="w",
            justify="left",
            font=self._tk_font_zh,
            wraplength=760,
        )
        self._chinese.pack(fill="x")

        # Right metadata column
        right_col = tk.Frame(body, bg=_BG_CARD, width=88)
        right_col.grid(row=0, column=2, sticky="nse", padx=(16, 0))
        right_col.grid_propagate(False)

        self._lang_label = tk.Label(
            right_col,
            text="EN → 中文",
            bg=_BG_CARD,
            fg=_ACCENT_CYAN,
            anchor="e",
            font=self._tk_font_meta_sm,
        )
        self._lang_label.pack(fill="x", pady=(4, 4))

        self._latency_label = tk.Label(
            right_col,
            text=self._last_latency,
            bg=_BG_CARD,
            fg=_TEXT_MUTED,
            anchor="e",
            font=self._tk_font_meta_sm,
        )
        self._latency_label.pack(fill="x")

        self._place()

    def show(self) -> None:
        self._place()
        self._window.deiconify()
        self._window.lift()
        self._window.attributes("-topmost", True)
        self._visible = True
        if not self._styles_applied:
            self._window.update_idletasks()
            self._apply_window_styles()
            self._styles_applied = True
        else:
            self._apply_window_styles()

    def hide(self) -> None:
        self._window.withdraw()
        self._visible = False

    def toggle(self) -> bool:
        if self._visible:
            self.hide()
        else:
            self.show()
        return self._visible

    @property
    def visible(self) -> bool:
        return self._visible

    def set_caption(
        self,
        english: str,
        chinese: str,
        latency_ms: int | None = None,
    ) -> None:
        en_text = english or ""
        zh_text = chinese or "…"
        if en_text != self._last_en:
            self._last_en = en_text
            self._english.configure(text=en_text)
        if zh_text != self._last_zh:
            self._last_zh = zh_text
            self._chinese.configure(text=zh_text)

        lat_text = f"{latency_ms / 1000:.1f}s" if latency_ms is not None and latency_ms > 0 else "—"
        if lat_text != self._last_latency:
            self._last_latency = lat_text
            self._latency_label.configure(text=lat_text)

        self._set_mode("LIVE", _ACCENT_GREEN, _BORDER_LIVE)
        self._pulse_mini_bars(en_text, zh_text)

    def set_status(self, text: str) -> None:
        status_text = text or ""
        if status_text != self._last_en:
            self._last_en = status_text
            self._english.configure(text=status_text)
        if "…" != self._last_zh:
            self._last_zh = "…"
            self._chinese.configure(text="…")

        if "停止" in status_text:
            self._set_mode("STANDBY", _TEXT_MUTED, _BORDER_IDLE)
            self._reset_mini_bars()
        elif "监听" in status_text:
            self._set_mode("LIVE", _ACCENT_GREEN, _BORDER_LIVE)
        else:
            self._set_mode("LOAD", _ACCENT_AMBER, _BORDER_IDLE)
        self.show()

    def set_font_sizes(self, english_size: int, chinese_size: int) -> None:
        new_en = max(10, int(english_size))
        new_zh = max(14, int(chinese_size))
        if new_en != self._size_en:
            self._size_en = new_en
            self._tk_font_en.configure(size=self._size_en)
        if new_zh != self._size_zh:
            self._size_zh = new_zh
            self._tk_font_zh.configure(size=self._size_zh)

    def _set_mode(self, mode: str, dot_color: str, border_color: str) -> None:
        if mode == self._last_status:
            return
        self._last_status = mode
        self._mode_label.configure(text=mode, fg=dot_color)
        self._dot_label.configure(fg=dot_color)
        self._accent_line.configure(bg=border_color)
        self._frame.configure(highlightbackground=border_color)

    def _pulse_mini_bars(self, en_text: str, zh_text: str) -> None:
        seed = max(1, len(en_text) + len(zh_text))
        weights = (0.45, 0.72, 0.95, 0.65, 1.0, 0.78, 0.55, 0.85, 0.42)
        for idx, bar_id in enumerate(self._mini_bars):
            x0 = idx * 8 + 1
            x1 = x0 + 4
            mod = ((seed + idx * 7) % 5) / 10.0
            height = max(4, min(18, int((weights[idx] * 0.7 + mod) * 18)))
            y0 = 20 - height
            color = _ACCENT_GREEN if idx % 3 == 0 else _ACCENT_CYAN
            self._mini_canvas.coords(bar_id, x0, y0, x1, 20)
            self._mini_canvas.itemconfigure(bar_id, fill=color)

    def _reset_mini_bars(self) -> None:
        for idx, bar_id in enumerate(self._mini_bars):
            x0 = idx * 8 + 1
            x1 = x0 + 4
            self._mini_canvas.coords(bar_id, x0, 16, x1, 20)
            self._mini_canvas.itemconfigure(bar_id, fill=_BG_BAR)

    def _place(self) -> None:
        screen_width = self._window.winfo_screenwidth()
        screen_height = self._window.winfo_screenheight()
        width = max(600, int(screen_width * self._width_ratio))
        x = max(0, (screen_width - width) // 2)
        y = max(0, screen_height - self._height - self._bottom_margin)
        self._window.geometry(f"{width}x{self._height}+{x}+{y}")
        wrap = max(360, width - 250)
        self._english.configure(wraplength=wrap)
        self._chinese.configure(wraplength=wrap)

    def _apply_window_styles(self) -> None:
        if sys.platform != "win32":
            return
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(self._window.winfo_id()) or self._window.winfo_id()
        gwl_exstyle = -20
        ws_ex_layered = 0x00080000
        ws_ex_transparent = 0x00000020
        ws_ex_noactivate = 0x08000000
        style = user32.GetWindowLongW(hwnd, gwl_exstyle)
        style |= ws_ex_layered | ws_ex_transparent | ws_ex_noactivate
        user32.SetWindowLongW(hwnd, gwl_exstyle, style)

        hwnd_topmost = -1
        swp_nosize = 0x0001
        swp_nomove = 0x0002
        swp_noactivate = 0x0010
        user32.SetWindowPos(
            hwnd,
            hwnd_topmost,
            0,
            0,
            0,
            0,
            swp_nosize | swp_nomove | swp_noactivate,
        )
