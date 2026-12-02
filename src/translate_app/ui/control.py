from __future__ import annotations

import logging
import math
import os
from pathlib import Path
import queue
import time
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk
from typing import Any

from translate_app.audio.capture import AudioDevice, list_audio_devices
from translate_app.config import (
    DEFAULT_CONFIG_PATH,
    ensure_config,
    load_config,
    outputs_dir,
    work_dir,
)
from translate_app.pipeline import CaptionPipeline
from translate_app.storage import CaptionStore, export_markdown, export_srt
from translate_app.types import Caption
from translate_app.ui.hotkeys import (
    MOD_ALT,
    MOD_CONTROL,
    HotkeyManager,
)
from translate_app.ui.overlay import SubtitleOverlay

logger = logging.getLogger(__name__)

_MAX_EVENTS_PER_TICK = 32
_ANIM_INTERVAL_LIVE_MS = 33
_ANIM_INTERVAL_IDLE_MS = 100
_TELEMETRY_INTERVAL_MS = 100
_RESIZE_DEBOUNCE_MS = 70
_WAVE_BAR_COUNT = 28
_TELEMETRY_BAR_COUNT = 16

_PALETTE = {
    "bg_root": "#06090e",
    "bg_panel": "#0a0f16",
    "bg_stage": "#080d14",
    "bg_card": "#0d141d",
    "bg_card_alt": "#111a26",
    "bg_hover": "#162231",
    "border": "#1a2636",
    "border_bright": "#2a3c54",
    "grid": "#0e1722",
    "ring_static": "#121d2b",
    "text_primary": "#f1f5f9",
    "text_secondary": "#94a3b8",
    "text_muted": "#64748b",
    "text_ghost": "#475569",
    "green": "#b7ff3c",
    "green_dim": "#1b2e10",
    "cyan": "#22d3ee",
    "cyan_dim": "#0d2936",
    "violet": "#a78bfa",
    "amber": "#fbbf24",
    "red": "#f87171",
}


class TranslateApp:
    def __init__(
        self,
        root: tk.Tk,
        config_path: str | Path | None = None,
    ) -> None:
        self.root = root
        self.config_path = ensure_config(config_path or DEFAULT_CONFIG_PATH)
        self.config = load_config(self.config_path)
        self.root.title("ECHO · Local Interpreter")
        self.root.geometry("1080x680")
        self.root.minsize(620, 460)
        self.root.configure(bg=_PALETTE["bg_root"])

        self._events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._captions: list[Caption] = []
        self._devices: list[AudioDevice] = []
        self._pipeline: CaptionPipeline | None = None
        self._closing = False

        # UI state
        self._active_tab = "stage"
        self._focus_mode = False
        self._show_right = True
        self._show_left = True
        self._word_count = 0
        self._prev_english = ""
        self._curr_english = "Waiting for audio..."
        self._curr_chinese = "等待音频输入"
        self._session_start_mono: float | None = None

        # Animation & scheduling state
        self._poll_after_id: str | None = None
        self._anim_after_id: str | None = None
        self._resize_after_id: str | None = None
        self._last_anim_time = time.monotonic()
        self._last_telemetry_time = 0.0
        self._last_telemetry_render = 0.0
        self._telemetry_idle_drawn = False
        self._wave_idle_drawn = False
        self._phase = 0.0
        self._activity_energy = 0.0
        self._canvas_size = (0, 0)

        self.overlay = SubtitleOverlay(root, self.config)
        self.store = CaptionStore(work_dir(self.config) / "captions.db")

        self._init_fonts()
        self._style()
        self._build()
        self._refresh_devices()

        bindings = {
            "toggle_pipeline": (MOD_CONTROL | MOD_ALT, ord("S")),
            "toggle_overlay": (MOD_CONTROL | MOD_ALT, ord("H")),
            "quit": (MOD_CONTROL | MOD_ALT, ord("Q")),
        }
        self._hotkeys = HotkeyManager(bindings, self._on_hotkey)

        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self.root.bind("<Configure>", self._on_root_configure)
        self.root.bind("<Map>", self._on_root_map)
        self.root.bind("<Unmap>", self._on_root_unmap)
        self.root.bind("<Escape>", self._on_escape)

        self._apply_breakpoints()
        self._poll_after_id = self.root.after(50, self._poll_events)
        self._schedule_anim(16)

    def _init_fonts(self) -> None:
        ui = self.config.get("ui", {})
        en_family = str(ui.get("font_family_en", "Segoe UI"))
        zh_family = str(ui.get("font_family_zh", "Microsoft YaHei UI"))
        ui_en = int(ui.get("english_font_size", 13))
        ui_zh = int(ui.get("chinese_font_size", 20))

        self._stage_en_size = max(12, min(18, ui_en))
        self._stage_zh_size = max(24, min(44, ui_zh + 14))

        self._f_brand = tkfont.Font(root=self.root, family="Segoe UI", size=11, weight="bold")
        self._f_mono_xs = tkfont.Font(root=self.root, family="Consolas", size=8)
        self._f_mono_sm = tkfont.Font(root=self.root, family="Consolas", size=9, weight="bold")
        self._f_mono_lg = tkfont.Font(root=self.root, family="Consolas", size=14, weight="bold")
        self._f_ui = tkfont.Font(root=self.root, family=zh_family, size=9)
        self._f_ui_bold = tkfont.Font(root=self.root, family=zh_family, size=9, weight="bold")
        self._f_cta = tkfont.Font(root=self.root, family=zh_family, size=10, weight="bold")
        self._f_stage_en = tkfont.Font(root=self.root, family=en_family, size=self._stage_en_size)
        self._f_stage_ghost = tkfont.Font(
            root=self.root,
            family=en_family,
            size=max(11, self._stage_en_size - 1),
        )
        self._f_stage_zh = tkfont.Font(
            root=self.root,
            family=zh_family,
            size=self._stage_zh_size,
            weight="bold",
        )
        self._f_history = tkfont.Font(root=self.root, family=zh_family, size=10)

    def _style(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "Echo.TCombobox",
            fieldbackground=_PALETTE["bg_card"],
            background=_PALETTE["bg_card_alt"],
            foreground=_PALETTE["text_primary"],
            arrowcolor=_PALETTE["cyan"],
            bordercolor=_PALETTE["border_bright"],
            lightcolor=_PALETTE["border"],
            darkcolor=_PALETTE["bg_root"],
            padding=4,
        )
        style.map(
            "Echo.TCombobox",
            fieldbackground=[("readonly", _PALETTE["bg_card"]), ("disabled", _PALETTE["bg_panel"])],
            foreground=[("readonly", _PALETTE["text_primary"]), ("disabled", _PALETTE["text_muted"])],
            selectbackground=[("readonly", _PALETTE["bg_card"])],
            selectforeground=[("readonly", _PALETTE["text_primary"])],
        )
        style.configure(
            "Echo.Vertical.TScrollbar",
            background=_PALETTE["bg_card_alt"],
            troughcolor=_PALETTE["bg_stage"],
            bordercolor=_PALETTE["border"],
            arrowcolor=_PALETTE["text_muted"],
        )

    def _make_btn(
        self,
        parent: tk.Widget,
        text: str,
        command: Any,
        *,
        bg: str | None = None,
        fg: str | None = None,
        active_bg: str | None = None,
        active_fg: str | None = None,
        font: tkfont.Font | None = None,
        padx: int = 10,
        pady: int = 5,
        width: int | None = None,
        border_color: str | None = None,
    ) -> tk.Button:
        btn_bg = bg or _PALETTE["bg_card_alt"]
        btn_fg = fg or _PALETTE["text_primary"]
        btn = tk.Button(
            parent,
            text=text,
            command=command,
            bg=btn_bg,
            fg=btn_fg,
            activebackground=active_bg or _PALETTE["bg_hover"],
            activeforeground=active_fg or _PALETTE["text_primary"],
            disabledforeground=_PALETTE["text_muted"],
            font=font or self._f_ui,
            relief="flat",
            bd=0,
            padx=padx,
            pady=pady,
            cursor="hand2",
            takefocus=True,
            highlightthickness=1,
            highlightbackground=border_color or _PALETTE["border_bright"],
            highlightcolor=_PALETTE["cyan"],
        )
        if width is not None:
            btn.configure(width=width)
        return btn

    def _build(self) -> None:
        self._build_topbar()
        self._build_body()
        self._build_statusbar()
        self._build_dock()
        # Pack fixed chrome first so the expandable body cannot starve it.
        self._body.pack(fill="both", expand=True, side="top")

    def _build_topbar(self) -> None:
        self._topbar = tk.Frame(self.root, bg=_PALETTE["bg_panel"], height=46)
        self._topbar.pack(fill="x", side="top")
        self._topbar.pack_propagate(False)

        tk.Frame(self.root, bg=_PALETTE["border"], height=1).pack(fill="x", side="top")

        left = tk.Frame(self._topbar, bg=_PALETTE["bg_panel"])
        left.pack(side="left", padx=14)

        badge = tk.Label(
            left,
            text="~",
            bg=_PALETTE["green_dim"],
            fg=_PALETTE["green"],
            font=self._f_mono_sm,
            width=3,
            pady=2,
            highlightthickness=1,
            highlightbackground=_PALETTE["green"],
        )
        badge.pack(side="left", padx=(0, 10))

        tk.Label(
            left,
            text="ECHO",
            bg=_PALETTE["bg_panel"],
            fg=_PALETTE["text_primary"],
            font=self._f_brand,
        ).pack(side="left")

        tk.Label(
            left,
            text="LOCAL INTERPRETER",
            bg=_PALETTE["bg_panel"],
            fg=_PALETTE["text_muted"],
            font=self._f_mono_xs,
        ).pack(side="left", padx=(8, 10))

        tk.Label(
            left,
            text="|",
            bg=_PALETTE["bg_panel"],
            fg=_PALETTE["border_bright"],
            font=self._f_mono_sm,
        ).pack(side="left", padx=(0, 10))

        self._top_session_label = tk.Label(
            left,
            text="STANDBY",
            bg=_PALETTE["bg_panel"],
            fg=_PALETTE["text_secondary"],
            font=self._f_mono_xs,
        )
        self._top_session_label.pack(side="left")

        right = tk.Frame(self._topbar, bg=_PALETTE["bg_panel"])
        right.pack(side="right", padx=14)

        provider = str(self.config.get("translation", {}).get("provider", "local_nllb"))
        provider_tag = "LOCAL · NLLB" if provider == "local_nllb" else f"CLOUD · {provider.upper()}"
        self._provider_pill = tk.Label(
            right,
            text=provider_tag,
            bg=_PALETTE["green_dim"],
            fg=_PALETTE["green"],
            font=self._f_mono_xs,
            padx=8,
            pady=3,
            highlightthickness=1,
            highlightbackground="#365314",
        )
        self._provider_pill.pack(side="left", padx=(0, 8))

        self._focus_btn = self._make_btn(
            right,
            "FOCUS MODE",
            self._toggle_focus_mode,
            font=self._f_mono_xs,
            padx=9,
            pady=3,
        )
        self._focus_btn.pack(side="left")

    def _build_body(self) -> None:
        self._body = tk.Frame(self.root, bg=_PALETTE["bg_root"])
        self._body.columnconfigure(1, weight=1)
        self._body.rowconfigure(0, weight=1)

        self._build_left_rail()
        self._build_center_area()
        self._build_right_panel()

    def _build_left_rail(self) -> None:
        self._left_rail = tk.Frame(
            self._body,
            bg=_PALETTE["bg_panel"],
            width=56,
            highlightthickness=0,
        )
        self._left_rail.grid(row=0, column=0, sticky="nsw")
        self._left_rail.grid_propagate(False)

        tk.Frame(self._left_rail, bg=_PALETTE["border"], width=1).pack(fill="y", side="right")

        rail_inner = tk.Frame(self._left_rail, bg=_PALETTE["bg_panel"])
        rail_inner.pack(fill="both", expand=True, pady=12, padx=6)

        self._nav_stage_btn = self._make_btn(
            rail_inner,
            "LIVE",
            lambda: self._switch_tab("stage"),
            bg=_PALETTE["green_dim"],
            fg=_PALETTE["green"],
            border_color=_PALETTE["green"],
            font=self._f_mono_xs,
            padx=2,
            pady=8,
        )
        self._nav_stage_btn.pack(fill="x", pady=(0, 8))

        self._nav_history_btn = self._make_btn(
            rail_inner,
            "LOG",
            lambda: self._switch_tab("history"),
            bg=_PALETTE["bg_card"],
            fg=_PALETTE["text_secondary"],
            font=self._f_mono_xs,
            padx=2,
            pady=8,
        )
        self._nav_history_btn.pack(fill="x", pady=(0, 8))

        self._nav_cfg_btn = self._make_btn(
            rail_inner,
            "CFG",
            self._open_config,
            bg=_PALETTE["bg_card"],
            fg=_PALETTE["text_secondary"],
            font=self._f_mono_xs,
            padx=2,
            pady=8,
        )
        self._nav_cfg_btn.pack(fill="x", pady=(0, 8))

        self._nav_focus_btn = self._make_btn(
            rail_inner,
            "FM",
            self._toggle_focus_mode,
            bg=_PALETTE["bg_card"],
            fg=_PALETTE["cyan"],
            font=self._f_mono_xs,
            padx=2,
            pady=8,
        )
        self._nav_focus_btn.pack(side="bottom", fill="x")

    def _build_center_area(self) -> None:
        self._center_area = tk.Frame(self._body, bg=_PALETTE["bg_root"])
        self._center_area.grid(row=0, column=1, sticky="nsew", padx=12, pady=10)
        self._center_area.columnconfigure(0, weight=1)
        self._center_area.rowconfigure(0, weight=1)

        # Stage view
        self._stage_view = tk.Frame(self._center_area, bg=_PALETTE["bg_root"])
        self._stage_view.grid(row=0, column=0, sticky="nsew")
        self._stage_view.columnconfigure(0, weight=1)
        self._stage_view.rowconfigure(1, weight=1)

        stage_hdr = tk.Frame(self._stage_view, bg=_PALETTE["bg_root"])
        stage_hdr.grid(row=0, column=0, sticky="ew", pady=(0, 8))

        tk.Label(
            stage_hdr,
            text="ECHO",
            bg=_PALETTE["bg_root"],
            fg=_PALETTE["text_primary"],
            font=self._f_brand,
        ).pack(side="left")
        tk.Label(
            stage_hdr,
            text="REAL-TIME INTERPRETER",
            bg=_PALETTE["bg_root"],
            fg=_PALETTE["text_muted"],
            font=self._f_mono_xs,
        ).pack(side="left", padx=(8, 0))

        self._stage_live_pill = tk.Label(
            stage_hdr,
            text="● STANDBY",
            bg=_PALETTE["bg_card"],
            fg=_PALETTE["text_muted"],
            font=self._f_mono_xs,
            padx=8,
            pady=3,
            highlightthickness=1,
            highlightbackground=_PALETTE["border"],
        )
        self._stage_live_pill.pack(side="right")

        self._stage_canvas = tk.Canvas(
            self._stage_view,
            bg=_PALETTE["bg_stage"],
            highlightthickness=1,
            highlightbackground=_PALETTE["border"],
            bd=0,
        )
        self._stage_canvas.grid(row=1, column=0, sticky="nsew")
        self._build_stage_canvas_items()
        self._stage_canvas.bind("<Configure>", self._on_stage_configure)

        # History view (stacked in same cell)
        self._history_view = tk.Frame(
            self._center_area,
            bg=_PALETTE["bg_stage"],
            highlightthickness=1,
            highlightbackground=_PALETTE["border"],
        )
        self._history_view.grid(row=0, column=0, sticky="nsew")

        hist_hdr = tk.Frame(self._history_view, bg=_PALETTE["bg_card"])
        hist_hdr.pack(fill="x")
        tk.Label(
            hist_hdr,
            text="SESSION TRANSCRIPT · 本次记录",
            bg=_PALETTE["bg_card"],
            fg=_PALETTE["cyan"],
            font=self._f_mono_sm,
            padx=12,
            pady=8,
        ).pack(side="left")
        self._make_btn(
            hist_hdr,
            "返回舞台",
            lambda: self._switch_tab("stage"),
            font=self._f_ui,
            padx=8,
            pady=2,
        ).pack(side="right", padx=10, pady=4)

        hist_body = tk.Frame(self._history_view, bg=_PALETTE["bg_stage"])
        hist_body.pack(fill="both", expand=True, padx=8, pady=8)

        self._history = tk.Text(
            hist_body,
            wrap="word",
            state="disabled",
            bg=_PALETTE["bg_stage"],
            fg=_PALETTE["text_primary"],
            insertbackground=_PALETTE["cyan"],
            selectbackground=_PALETTE["cyan_dim"],
            font=self._f_history,
            relief="flat",
            bd=0,
            padx=10,
            pady=8,
        )
        scrollbar = ttk.Scrollbar(
            hist_body,
            orient="vertical",
            style="Echo.Vertical.TScrollbar",
            command=self._history.yview,
        )
        self._history.configure(yscrollcommand=scrollbar.set)
        self._history.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        self._stage_view.tkraise()

    def _build_stage_canvas_items(self) -> None:
        c = self._stage_canvas
        self._stage_lang_id = c.create_text(
            18,
            16,
            text="EN → 中文",
            anchor="nw",
            fill=_PALETTE["cyan"],
            font=self._f_mono_xs,
        )
        self._stage_latency_id = c.create_text(
            500,
            16,
            text="— LATENCY",
            anchor="ne",
            fill=_PALETTE["text_muted"],
            font=self._f_mono_xs,
        )

        # Breathing orb items
        self._orb_pulse_outer = c.create_oval(
            0, 0, 10, 10, outline=_PALETTE["border"], width=1
        )
        self._orb_pulse_inner = c.create_oval(
            0, 0, 10, 10, outline=_PALETTE["border_bright"], width=1
        )
        self._orb_arc_green = c.create_arc(
            0, 0, 10, 10, start=0, extent=110, style="arc", outline=_PALETTE["green"], width=3
        )
        self._orb_arc_cyan = c.create_arc(
            0, 0, 10, 10, start=120, extent=110, style="arc", outline=_PALETTE["cyan"], width=3
        )
        self._orb_arc_violet = c.create_arc(
            0, 0, 10, 10, start=240, extent=110, style="arc", outline=_PALETTE["violet"], width=3
        )
        self._orb_core = c.create_oval(
            0, 0, 10, 10, fill=_PALETTE["green_dim"], outline=_PALETTE["green"], width=1
        )

        # Caption activity waveform bars
        self._wave_bars: list[int] = []
        for _ in range(_WAVE_BAR_COUNT):
            bar_id = c.create_rectangle(0, 0, 2, 2, fill=_PALETTE["cyan_dim"], outline="")
            self._wave_bars.append(bar_id)

        # Subtitles (ghost EN, current EN, giant ZH)
        self._stage_ghost_en_id = c.create_text(
            300,
            260,
            text=self._prev_english,
            anchor="s",
            justify="center",
            fill=_PALETTE["text_ghost"],
            font=self._f_stage_ghost,
            width=600,
        )
        self._stage_curr_en_id = c.create_text(
            300,
            290,
            text=self._curr_english,
            anchor="s",
            justify="center",
            fill=_PALETTE["text_secondary"],
            font=self._f_stage_en,
            width=640,
        )
        self._stage_curr_zh_id = c.create_text(
            300,
            350,
            text=self._curr_chinese,
            anchor="s",
            justify="center",
            fill=_PALETTE["text_primary"],
            font=self._f_stage_zh,
            width=680,
        )

        # Bottom corner metadata
        self._stage_hint_id = c.create_text(
            18,
            400,
            text="CTRL + ALT + S  开始 / 停止",
            anchor="sw",
            fill=_PALETTE["text_muted"],
            font=self._f_mono_xs,
        )
        self._stage_stats_id = c.create_text(
            500,
            400,
            text="0 WORDS  |  0 CAPTIONS",
            anchor="se",
            fill=_PALETTE["cyan"],
            font=self._f_mono_xs,
        )

    def _build_right_panel(self) -> None:
        self._right_panel = tk.Frame(self._body, bg=_PALETTE["bg_panel"], width=272)
        self._right_panel.grid(row=0, column=2, sticky="nse")
        self._right_panel.grid_propagate(False)

        tk.Frame(self._right_panel, bg=_PALETTE["border"], width=1).pack(fill="y", side="left")

        scroll_shell = tk.Frame(self._right_panel, bg=_PALETTE["bg_panel"])
        scroll_shell.pack(fill="both", expand=True)

        self._right_canvas = tk.Canvas(
            scroll_shell,
            bg=_PALETTE["bg_panel"],
            highlightthickness=0,
            bd=0,
            width=244,
            height=200,
        )
        self._right_canvas.pack(side="left", fill="both", expand=True)
        self._right_scroll = ttk.Scrollbar(
            scroll_shell,
            orient="vertical",
            command=self._right_canvas.yview,
            style="Echo.Vertical.TScrollbar",
        )
        self._right_scroll.pack(side="right", fill="y")
        self._right_canvas.configure(yscrollcommand=self._right_scroll.set)

        content = tk.Frame(self._right_canvas, bg=_PALETTE["bg_panel"])
        self._right_inner_window = self._right_canvas.create_window(
            (0, 0),
            window=content,
            anchor="nw",
        )
        inner = tk.Frame(content, bg=_PALETTE["bg_panel"])
        inner.pack(fill="both", expand=True, padx=12, pady=12)
        content.bind("<Configure>", self._on_right_content_configure)
        self._right_canvas.bind("<Configure>", self._on_right_canvas_configure)

        # Header
        hdr = tk.Frame(inner, bg=_PALETTE["bg_panel"])
        hdr.pack(fill="x", pady=(0, 10))
        tk.Label(
            hdr,
            text="SESSION / 01",
            bg=_PALETTE["bg_panel"],
            fg=_PALETTE["text_muted"],
            font=self._f_mono_xs,
        ).pack(anchor="w")
        title_row = tk.Frame(hdr, bg=_PALETTE["bg_panel"])
        title_row.pack(fill="x")
        tk.Label(
            title_row,
            text="LIVE TELEMETRY",
            bg=_PALETTE["bg_panel"],
            fg=_PALETTE["text_primary"],
            font=self._f_mono_sm,
        ).pack(side="left")
        self._tele_dot = tk.Label(
            title_row,
            text="●",
            bg=_PALETTE["bg_panel"],
            fg=_PALETTE["text_muted"],
            font=self._f_mono_sm,
        )
        self._tele_dot.pack(side="right")

        # Duration & Captions cards
        metrics = tk.Frame(inner, bg=_PALETTE["bg_panel"])
        metrics.pack(fill="x", pady=(0, 8))
        metrics.columnconfigure(0, weight=1)
        metrics.columnconfigure(1, weight=1)

        dur_card = tk.Frame(
            metrics,
            bg=_PALETTE["bg_card"],
            highlightthickness=1,
            highlightbackground=_PALETTE["border"],
            padx=10,
            pady=8,
        )
        dur_card.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        tk.Label(
            dur_card,
            text="DURATION",
            bg=_PALETTE["bg_card"],
            fg=_PALETTE["text_muted"],
            font=self._f_mono_xs,
        ).pack(anchor="w")
        self._tele_duration = tk.Label(
            dur_card,
            text="00:00",
            bg=_PALETTE["bg_card"],
            fg=_PALETTE["text_primary"],
            font=self._f_mono_lg,
        )
        self._tele_duration.pack(anchor="w", pady=(2, 0))

        cap_card = tk.Frame(
            metrics,
            bg=_PALETTE["bg_card"],
            highlightthickness=1,
            highlightbackground=_PALETTE["border"],
            padx=10,
            pady=8,
        )
        cap_card.grid(row=0, column=1, sticky="ew", padx=(4, 0))
        tk.Label(
            cap_card,
            text="CAPTIONS",
            bg=_PALETTE["bg_card"],
            fg=_PALETTE["text_muted"],
            font=self._f_mono_xs,
        ).pack(anchor="w")
        self._tele_captions = tk.Label(
            cap_card,
            text="0",
            bg=_PALETTE["bg_card"],
            fg=_PALETTE["text_primary"],
            font=self._f_mono_lg,
        )
        self._tele_captions.pack(anchor="w", pady=(2, 0))

        # Caption Activity card (no fake audio levels)
        act_card = tk.Frame(
            inner,
            bg=_PALETTE["bg_card"],
            highlightthickness=1,
            highlightbackground=_PALETTE["border"],
            padx=10,
            pady=8,
        )
        act_card.pack(fill="x", pady=(0, 8))
        act_hdr = tk.Frame(act_card, bg=_PALETTE["bg_card"])
        act_hdr.pack(fill="x")
        tk.Label(
            act_hdr,
            text="CAPTION ACTIVITY",
            bg=_PALETTE["bg_card"],
            fg=_PALETTE["text_muted"],
            font=self._f_mono_xs,
        ).pack(side="left")
        self._tele_activity_state = tk.Label(
            act_hdr,
            text="IDLE",
            bg=_PALETTE["bg_card"],
            fg=_PALETTE["text_muted"],
            font=self._f_mono_xs,
        )
        self._tele_activity_state.pack(side="right")

        self._tele_canvas = tk.Canvas(
            act_card,
            width=220,
            height=34,
            bg=_PALETTE["bg_card"],
            highlightthickness=0,
            bd=0,
        )
        self._tele_canvas.pack(fill="x", pady=(6, 0))
        self._tele_bars: list[int] = []
        for idx in range(_TELEMETRY_BAR_COUNT):
            x0 = idx * 14 + 2
            bar_id = self._tele_canvas.create_rectangle(
                x0,
                28,
                x0 + 8,
                32,
                fill=_PALETTE["bg_card_alt"],
                outline="",
            )
            self._tele_bars.append(bar_id)

        # Latency & Confidence (honest: "—" when unavailable)
        lat_card = tk.Frame(
            inner,
            bg=_PALETTE["bg_card"],
            highlightthickness=1,
            highlightbackground=_PALETTE["border"],
            padx=10,
            pady=6,
        )
        lat_card.pack(fill="x", pady=(0, 8))
        lat_row = tk.Frame(lat_card, bg=_PALETTE["bg_card"])
        lat_row.pack(fill="x")
        tk.Label(
            lat_row,
            text="LATENCY",
            bg=_PALETTE["bg_card"],
            fg=_PALETTE["text_muted"],
            font=self._f_mono_xs,
        ).pack(side="left")
        self._tele_latency = tk.Label(
            lat_row,
            text="—",
            bg=_PALETTE["bg_card"],
            fg=_PALETTE["cyan"],
            font=self._f_mono_xs,
        )
        self._tele_latency.pack(side="right")

        conf_row = tk.Frame(lat_card, bg=_PALETTE["bg_card"])
        conf_row.pack(fill="x", pady=(2, 0))
        tk.Label(
            conf_row,
            text="CONFIDENCE",
            bg=_PALETTE["bg_card"],
            fg=_PALETTE["text_muted"],
            font=self._f_mono_xs,
        ).pack(side="left")
        tk.Label(
            conf_row,
            text="—",
            bg=_PALETTE["bg_card"],
            fg=_PALETTE["text_muted"],
            font=self._f_mono_xs,
        ).pack(side="right")

        # Audio input summary card
        tk.Label(
            inner,
            text="AUDIO INPUT",
            bg=_PALETTE["bg_panel"],
            fg=_PALETTE["text_muted"],
            font=self._f_mono_xs,
        ).pack(anchor="w", pady=(2, 4))
        dev_card = tk.Frame(
            inner,
            bg=_PALETTE["bg_card"],
            highlightthickness=1,
            highlightbackground=_PALETTE["border"],
            padx=10,
            pady=8,
        )
        dev_card.pack(fill="x", pady=(0, 8))
        self._tele_device = tk.Label(
            dev_card,
            text="—",
            bg=_PALETTE["bg_card"],
            fg=_PALETTE["text_primary"],
            font=self._f_ui,
            anchor="w",
            wraplength=170,
            justify="left",
        )
        self._tele_device.pack(side="left", fill="x", expand=True)
        self._refresh_btn_side = self._make_btn(
            dev_card,
            "刷新",
            self._refresh_devices,
            fg=_PALETTE["cyan"],
            font=self._f_ui,
            padx=6,
            pady=2,
        )
        self._refresh_btn_side.pack(side="right", padx=(6, 0))

        # Global Hotkeys card
        tk.Label(
            inner,
            text="GLOBAL HOTKEYS",
            bg=_PALETTE["bg_panel"],
            fg=_PALETTE["text_muted"],
            font=self._f_mono_xs,
        ).pack(anchor="w", pady=(2, 4))
        hk_card = tk.Frame(
            inner,
            bg=_PALETTE["bg_card"],
            highlightthickness=1,
            highlightbackground=_PALETTE["border"],
            padx=10,
            pady=6,
        )
        hk_card.pack(fill="x", pady=(0, 8))
        for label_text, key_text in (
            ("开始 / 停止", "Ctrl+Alt+S"),
            ("显示 / 隐藏字幕", "Ctrl+Alt+H"),
            ("退出", "Ctrl+Alt+Q"),
        ):
            row = tk.Frame(hk_card, bg=_PALETTE["bg_card"])
            row.pack(fill="x", pady=1)
            tk.Label(
                row,
                text=label_text,
                bg=_PALETTE["bg_card"],
                fg=_PALETTE["text_secondary"],
                font=self._f_ui,
            ).pack(side="left")
            tk.Label(
                row,
                text=key_text,
                bg=_PALETTE["bg_card_alt"],
                fg=_PALETTE["text_primary"],
                font=self._f_mono_xs,
                padx=5,
                pady=1,
            ).pack(side="right")

        # Output card
        tk.Label(
            inner,
            text="OUTPUT",
            bg=_PALETTE["bg_panel"],
            fg=_PALETTE["text_muted"],
            font=self._f_mono_xs,
        ).pack(anchor="w", pady=(2, 4))
        out_card = tk.Frame(
            inner,
            bg=_PALETTE["bg_card"],
            highlightthickness=1,
            highlightbackground=_PALETTE["border"],
            padx=10,
            pady=6,
        )
        out_card.pack(fill="x")
        self._tele_output = tk.Label(
            out_card,
            text="尚未导出",
            bg=_PALETTE["bg_card"],
            fg=_PALETTE["text_secondary"],
            font=self._f_mono_xs,
            anchor="w",
            justify="left",
            wraplength=220,
        )
        self._tele_output.pack(fill="x")

        tk.Label(
            inner,
            text="LOCAL ONLY · OFFLINE FIRST",
            bg=_PALETTE["bg_panel"],
            fg=_PALETTE["text_ghost"],
            font=self._f_mono_xs,
        ).pack(side="bottom", anchor="w", pady=(6, 0))

        self._bind_right_mousewheel(inner)

    def _on_right_content_configure(self, _event: tk.Event[Any]) -> None:
        bbox = self._right_canvas.bbox("all")
        if bbox:
            self._right_canvas.configure(scrollregion=bbox)

    def _on_right_canvas_configure(self, event: tk.Event[Any]) -> None:
        self._right_canvas.itemconfigure(self._right_inner_window, width=event.width)

    def _on_right_mousewheel(self, event: tk.Event[Any]) -> str:
        self._right_canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
        return "break"

    def _bind_right_mousewheel(self, widget: tk.Widget) -> None:
        widget.bind("<MouseWheel>", self._on_right_mousewheel)
        for child in widget.winfo_children():
            self._bind_right_mousewheel(child)

    def _build_dock(self) -> None:
        self._dock_sep = tk.Frame(self.root, bg=_PALETTE["border"], height=1)

        self._dock = tk.Frame(self.root, bg=_PALETTE["bg_panel"], height=56)
        self._dock.pack(fill="x", side="bottom")
        self._dock_sep.pack(fill="x", side="bottom", after=self._dock)
        self._dock.pack_propagate(False)

        inner = tk.Frame(self._dock, bg=_PALETTE["bg_panel"])
        inner.pack(fill="both", expand=True, padx=12, pady=8)

        self._device_var = tk.StringVar()
        self._device_box = ttk.Combobox(
            inner,
            textvariable=self._device_var,
            state="readonly",
            style="Echo.TCombobox",
            width=18,
        )
        self._device_box.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self._device_box.bind("<<ComboboxSelected>>", lambda _e: self._sync_device_label())

        self._start_button = self._make_btn(
            inner,
            "▶ 开始字幕",
            self._toggle_pipeline,
            bg=_PALETTE["green"],
            fg="#06090e",
            active_bg="#d9ff7a",
            active_fg="#06090e",
            border_color=_PALETTE["green"],
            font=self._f_cta,
            padx=12,
            pady=5,
        )
        self._start_button.pack(side="left", padx=(0, 6))

        self._overlay_button = self._make_btn(
            inner,
            "显示字幕",
            self._toggle_overlay,
            padx=9,
            pady=5,
        )
        self._overlay_button.pack(side="left", padx=(0, 6))

        self._export_button = self._make_btn(
            inner,
            "导出记录",
            self._export,
            padx=9,
            pady=5,
        )
        self._export_button.pack(side="left", padx=(0, 6))

        self._config_button = self._make_btn(
            inner,
            "配置",
            self._open_config,
            padx=8,
            pady=5,
        )
        self._config_button.pack(side="left", padx=(0, 6))

        # Font stepper
        font_box = tk.Frame(
            inner,
            bg=_PALETTE["bg_card"],
            highlightthickness=1,
            highlightbackground=_PALETTE["border_bright"],
        )
        font_box.pack(side="left", padx=(0, 6))
        self._make_btn(
            font_box,
            "A-",
            lambda: self._change_font(-2),
            bg=_PALETTE["bg_card"],
            border_color=_PALETTE["bg_card"],
            font=self._f_mono_xs,
            padx=6,
            pady=4,
        ).pack(side="left")
        self._font_size_label = tk.Label(
            font_box,
            text=str(self._stage_zh_size),
            bg=_PALETTE["bg_card"],
            fg=_PALETTE["text_primary"],
            font=self._f_mono_sm,
            width=3,
        )
        self._font_size_label.pack(side="left")
        self._make_btn(
            font_box,
            "A+",
            lambda: self._change_font(2),
            bg=_PALETTE["bg_card"],
            border_color=_PALETTE["bg_card"],
            font=self._f_mono_xs,
            padx=6,
            pady=4,
        ).pack(side="left")

        self._quit_button = self._make_btn(
            inner,
            "退出",
            self.quit,
            fg=_PALETTE["text_secondary"],
            padx=8,
            pady=5,
        )
        self._quit_button.pack(side="right")

    def _build_statusbar(self) -> None:
        self._statusbar = tk.Frame(self.root, bg=_PALETTE["bg_root"], height=24)
        self._statusbar.pack(fill="x", side="bottom")
        self._statusbar.pack_propagate(False)

        self._status = tk.StringVar(value="准备就绪")
        self._status_dot = tk.Label(
            self._statusbar,
            text="●",
            bg=_PALETTE["bg_root"],
            fg=_PALETTE["green"],
            font=self._f_mono_xs,
        )
        self._status_dot.pack(side="left", padx=(14, 6))
        tk.Label(
            self._statusbar,
            textvariable=self._status,
            bg=_PALETTE["bg_root"],
            fg=_PALETTE["text_secondary"],
            font=self._f_ui,
        ).pack(side="left")

        tk.Label(
            self._statusbar,
            text="ECHO COCKPIT",
            bg=_PALETTE["bg_root"],
            fg=_PALETTE["text_ghost"],
            font=self._f_mono_xs,
        ).pack(side="right", padx=14)

    # --- Layout & Responsiveness ---

    def _on_root_configure(self, event: tk.Event[Any]) -> None:
        if event.widget is not self.root or self._closing:
            return
        if self._resize_after_id is not None:
            try:
                self.root.after_cancel(self._resize_after_id)
            except tk.TclError:
                pass
        self._resize_after_id = self.root.after(_RESIZE_DEBOUNCE_MS, self._on_resize_debounced)

    def _on_resize_debounced(self) -> None:
        self._resize_after_id = None
        if self._closing:
            return
        self._apply_breakpoints()

    def _apply_breakpoints(self) -> None:
        if self._focus_mode:
            if self._show_right:
                self._right_panel.grid_remove()
                self._show_right = False
            if self._show_left:
                self._left_rail.grid_remove()
                self._show_left = False
            return

        width = self.root.winfo_width()
        if width <= 1:
            width = 1080
        want_right = width >= 1000
        want_left = width >= 820

        if want_right != self._show_right:
            self._show_right = want_right
            if want_right:
                self._right_panel.grid()
            else:
                self._right_panel.grid_remove()

        if want_left != self._show_left:
            self._show_left = want_left
            if want_left:
                self._left_rail.grid()
            else:
                self._left_rail.grid_remove()

    def _on_stage_configure(self, event: tk.Event[Any]) -> None:
        w = max(200, int(event.width))
        h = max(200, int(event.height))
        if (w, h) == self._canvas_size:
            return
        self._canvas_size = (w, h)
        self._draw_static_stage_bg(w, h)
        self._layout_stage_items(w, h)

    def _draw_static_stage_bg(self, w: int, h: int) -> None:
        c = self._stage_canvas
        c.delete("static_bg")

        step = 48
        for x in range(step, w, step):
            c.create_line(x, 0, x, h, fill=_PALETTE["grid"], tags="static_bg")
        for y in range(step, h, step):
            c.create_line(0, y, w, y, fill=_PALETTE["grid"], tags="static_bg")

        cx = w // 2
        cy = max(78, int(h * 0.27))
        for r in (62, 92, 122):
            c.create_oval(
                cx - r,
                cy - r,
                cx + r,
                cy + r,
                outline=_PALETTE["ring_static"],
                width=1,
                tags="static_bg",
            )
        c.tag_lower("static_bg")

    def _layout_stage_items(self, w: int, h: int) -> None:
        c = self._stage_canvas
        c.coords(self._stage_lang_id, 18, 16)
        c.coords(self._stage_latency_id, w - 18, 16)
        c.coords(self._stage_hint_id, 18, h - 14)
        c.coords(self._stage_stats_id, w - 18, h - 14)

        cx = w // 2
        wrap = max(260, w - 72)
        c.itemconfigure(self._stage_curr_zh_id, width=wrap)
        c.coords(self._stage_curr_zh_id, cx, h - 46)
        zh_box = c.bbox(self._stage_curr_zh_id)
        zh_top = zh_box[1] if zh_box else h - 46

        en_y = max(150, zh_top - 14)
        c.itemconfigure(self._stage_curr_en_id, width=wrap)
        c.coords(self._stage_curr_en_id, cx, en_y)
        en_box = c.bbox(self._stage_curr_en_id)
        en_top = en_box[1] if en_box else en_y

        ghost_y = max(120, en_top - 8)
        c.itemconfigure(self._stage_ghost_en_id, width=wrap)
        c.coords(self._stage_ghost_en_id, cx, ghost_y)

    def _switch_tab(self, tab: str) -> None:
        if tab == self._active_tab:
            return
        self._active_tab = tab
        if tab == "stage":
            self._stage_view.tkraise()
            self._nav_stage_btn.configure(
                bg=_PALETTE["green_dim"],
                fg=_PALETTE["green"],
                highlightbackground=_PALETTE["green"],
            )
            self._nav_history_btn.configure(
                bg=_PALETTE["bg_card"],
                fg=_PALETTE["text_secondary"],
                highlightbackground=_PALETTE["border_bright"],
            )
        else:
            self._history_view.tkraise()
            self._nav_history_btn.configure(
                bg=_PALETTE["cyan_dim"],
                fg=_PALETTE["cyan"],
                highlightbackground=_PALETTE["cyan"],
            )
            self._nav_stage_btn.configure(
                bg=_PALETTE["bg_card"],
                fg=_PALETTE["text_secondary"],
                highlightbackground=_PALETTE["border_bright"],
            )

    def _toggle_focus_mode(self) -> None:
        self._focus_mode = not self._focus_mode
        if self._focus_mode:
            if self._active_tab != "stage":
                self._switch_tab("stage")
            self._dock_sep.pack_forget()
            self._dock.pack_forget()
            self._focus_btn.configure(
                text="EXIT FOCUS (ESC)",
                bg=_PALETTE["green_dim"],
                fg=_PALETTE["green"],
                highlightbackground=_PALETTE["green"],
            )
        else:
            self._dock.pack(fill="x", side="bottom", after=self._statusbar)
            self._dock_sep.pack(fill="x", side="bottom", after=self._dock)
            self._focus_btn.configure(
                text="FOCUS MODE",
                bg=_PALETTE["bg_card_alt"],
                fg=_PALETTE["text_primary"],
                highlightbackground=_PALETTE["border_bright"],
            )
        self._apply_breakpoints()

    def _on_escape(self, _event: tk.Event[Any]) -> None:
        if self._focus_mode:
            self._toggle_focus_mode()

    # --- Animation Loop (Single after loop, 0 FPS when hidden/minimized) ---

    def _is_window_visible(self) -> bool:
        try:
            return self.root.wm_state() != "iconic" and bool(self.root.winfo_viewable())
        except tk.TclError:
            return False

    def _on_root_unmap(self, event: tk.Event[Any]) -> None:
        if event.widget is not self.root:
            return
        if self._anim_after_id is not None:
            try:
                self.root.after_cancel(self._anim_after_id)
            except tk.TclError:
                pass
            self._anim_after_id = None

    def _on_root_map(self, event: tk.Event[Any]) -> None:
        if event.widget is not self.root or self._closing:
            return
        if self._anim_after_id is None:
            self._last_anim_time = time.monotonic()
            self._schedule_anim(16)

    def _schedule_anim(self, delay_ms: int) -> None:
        if self._closing:
            return
        self._anim_after_id = self.root.after(delay_ms, self._anim_tick)

    def _anim_tick(self) -> None:
        self._anim_after_id = None
        if self._closing or not self._is_window_visible():
            return

        now = time.monotonic()
        dt = min(0.12, max(0.0, now - self._last_anim_time))
        self._last_anim_time = now

        is_live = self._pipeline is not None and self._pipeline.is_running
        self._phase += dt * (2.8 if is_live else 1.1)
        if self._activity_energy > 0.0:
            self._activity_energy = max(0.0, self._activity_energy - dt * 0.55)

        if self._active_tab == "stage":
            self._render_stage_anim(is_live)

        if self._show_right and not self._focus_mode:
            active = is_live or self._activity_energy > 0.02
            if active:
                if (now - self._last_telemetry_render) * 1000 >= _TELEMETRY_INTERVAL_MS:
                    self._last_telemetry_render = now
                    self._render_telemetry_bars(is_live)
                    self._telemetry_idle_drawn = False
            elif not self._telemetry_idle_drawn:
                self._render_telemetry_bars(False)
                self._telemetry_idle_drawn = True
            if now - self._last_telemetry_time >= 1.0:
                self._last_telemetry_time = now
                self._update_duration_clock()

        interval = (
            _ANIM_INTERVAL_LIVE_MS
            if (is_live or self._activity_energy > 0.02)
            else _ANIM_INTERVAL_IDLE_MS
        )
        self._schedule_anim(interval)

    def _render_stage_anim(self, is_live: bool) -> None:
        w, h = self._canvas_size
        if w < 100 or h < 100:
            return

        c = self._stage_canvas
        cx = w // 2
        cy = max(78, int(h * 0.27))

        breath = math.sin(self._phase)
        energy = self._activity_energy
        base_r = 28 + (3.0 * breath if is_live else 1.5 * breath) + energy * 5.0
        pulse_r1 = base_r + 14 + 4.0 * math.sin(self._phase * 0.8)
        pulse_r2 = base_r + 28 + 5.0 * math.cos(self._phase * 0.6)

        c.coords(self._orb_pulse_outer, cx - pulse_r2, cy - pulse_r2, cx + pulse_r2, cy + pulse_r2)
        c.coords(self._orb_pulse_inner, cx - pulse_r1, cy - pulse_r1, cx + pulse_r1, cy + pulse_r1)

        rot = (self._phase * (42.0 if is_live else 14.0)) % 360.0
        c.coords(self._orb_arc_green, cx - base_r, cy - base_r, cx + base_r, cy + base_r)
        c.coords(self._orb_arc_cyan, cx - base_r, cy - base_r, cx + base_r, cy + base_r)
        c.coords(self._orb_arc_violet, cx - base_r, cy - base_r, cx + base_r, cy + base_r)
        c.itemconfigure(self._orb_arc_green, start=rot)
        c.itemconfigure(self._orb_arc_cyan, start=(rot + 120.0) % 360.0)
        c.itemconfigure(self._orb_arc_violet, start=(rot + 240.0) % 360.0)

        core_r = 7 + energy * 3.0 + (1.5 * breath if is_live else 0.6 * breath)
        c.coords(self._orb_core, cx - core_r, cy - core_r, cx + core_r, cy + core_r)
        core_fill = _PALETTE["green"] if is_live else _PALETTE["green_dim"]
        c.itemconfigure(self._orb_core, fill=core_fill)

        # Waveform bars below orb (driven by caption activity + subtle live idle)
        if is_live or energy > 0.02:
            wave_y = cy + 56
            total_w = _WAVE_BAR_COUNT * 10
            start_x = cx - total_w // 2 + 3
            for idx, bar_id in enumerate(self._wave_bars):
                dist_center = 1.0 - abs(idx - (_WAVE_BAR_COUNT - 1) / 2.0) / (_WAVE_BAR_COUNT / 2.0)
                wave = 0.5 + 0.5 * math.sin(self._phase * 2.1 + idx * 0.55)
                amp = energy * 16.0 * (0.45 + 0.55 * dist_center) * (0.4 + 0.6 * wave)
                if is_live:
                    amp += 3.5 * dist_center * wave
                half_h = max(1.5, 1.5 + amp)
                x0 = start_x + idx * 10
                c.coords(bar_id, x0, wave_y - half_h, x0 + 4, wave_y + half_h)
                if energy > 0.25:
                    fill = _PALETTE["green"] if idx % 4 == 0 else _PALETTE["cyan"]
                else:
                    fill = _PALETTE["cyan"]
                c.itemconfigure(bar_id, fill=fill)
            self._wave_idle_drawn = False
        elif not self._wave_idle_drawn:
            wave_y = cy + 56
            total_w = _WAVE_BAR_COUNT * 10
            start_x = cx - total_w // 2 + 3
            for idx, bar_id in enumerate(self._wave_bars):
                x0 = start_x + idx * 10
                c.coords(bar_id, x0, wave_y - 1.5, x0 + 4, wave_y + 1.5)
                c.itemconfigure(bar_id, fill=_PALETTE["border_bright"])
            self._wave_idle_drawn = True

    def _render_telemetry_bars(self, is_live: bool) -> None:
        energy = self._activity_energy
        for idx, bar_id in enumerate(self._tele_bars):
            x0 = idx * 14 + 2
            wave = 0.4 + 0.6 * abs(math.sin(self._phase * 1.9 + idx * 0.6))
            height = int(4 + energy * 24 * wave + (4 * wave if is_live else 0))
            height = max(3, min(30, height))
            y0 = 32 - height
            fill = _PALETTE["green"] if energy > 0.25 and idx % 3 == 0 else (
                _PALETTE["cyan"] if (is_live or energy > 0.05) else _PALETTE["bg_card_alt"]
            )
            self._tele_canvas.coords(bar_id, x0, y0, x0 + 8, 32)
            self._tele_canvas.itemconfigure(bar_id, fill=fill)

        state_text = "ACTIVE" if energy > 0.1 else ("LIVE" if is_live else "IDLE")
        state_color = _PALETTE["green"] if energy > 0.1 else (
            _PALETTE["cyan"] if is_live else _PALETTE["text_muted"]
        )
        self._tele_activity_state.configure(text=state_text, fg=state_color)

    def _update_duration_clock(self) -> None:
        if self._session_start_mono is None:
            return
        elapsed = max(0, int(time.monotonic() - self._session_start_mono))
        self._tele_duration.configure(text=self._clock(elapsed))

    # --- Business / Pipeline Wiring (Preserved) ---

    def _refresh_devices(self) -> None:
        if self._pipeline is not None and self._pipeline.is_running:
            return
        try:
            self._devices = list_audio_devices()
        except Exception as exc:
            logger.exception("device enumeration failed")
            self._devices = []
            self._device_box["values"] = ["未找到音频设备"]
            self._device_var.set("未找到音频设备")
            self._status.set(f"音频设备不可用: {exc}")
            self._sync_device_label()
            return

        values = [device.display_name for device in self._devices]
        self._device_box["values"] = values
        if not values:
            self._device_var.set("未找到音频设备")
            self._sync_device_label()
            return

        preferred = str(self.config["audio"].get("device", ""))
        selected = next(
            (
                device.display_name
                for device in self._devices
                if preferred and preferred.lower() in device.name.lower()
            ),
            None,
        )
        if selected is None:
            selected = next(
                (
                    device.display_name
                    for device in self._devices
                    if device.is_loopback
                ),
                values[0],
            )
        self._device_var.set(selected)
        self._sync_device_label()

    def _sync_device_label(self) -> None:
        self._tele_device.configure(text=self._device_var.get() or "—")

    def _selected_device(self) -> AudioDevice | None:
        display = self._device_var.get()
        return next(
            (device for device in self._devices if device.display_name == display),
            None,
        )

    def _toggle_pipeline(self) -> None:
        if self._pipeline is not None and self._pipeline.is_running:
            self._pipeline.stop()
            self._start_button.configure(text="停止中…", state="disabled")
            return

        device = self._selected_device()
        if device is None:
            self._status.set("请先选择音频输入设备")
            return
        source = "loopback" if device.is_loopback else "microphone"
        self._pipeline = CaptionPipeline(
            self.config,
            on_caption=lambda caption: self._events.put(("caption", caption)),
            on_status=lambda text: self._events.put(("status", text)),
            on_error=lambda text: self._events.put(("error", text)),
        )
        self._session_start_mono = time.monotonic()
        self._start_button.configure(
            text="■ 停止字幕",
            bg=_PALETTE["amber"],
            fg="#06090e",
            highlightbackground=_PALETTE["amber"],
        )
        self._device_box.configure(state="disabled")
        self.overlay.show()
        self._overlay_button.configure(text="隐藏字幕")
        self.overlay.set_status("正在加载本地模型…")
        self._set_live_badges("LOADING", _PALETTE["amber"])
        self._pipeline.start(source=source, device_name=device.name)

    def _toggle_overlay(self) -> None:
        visible = self.overlay.toggle()
        self._overlay_button.configure(text="隐藏字幕" if visible else "显示字幕")

    def _change_font(self, delta: int) -> None:
        ui = self.config.setdefault("ui", {})
        english = int(ui.get("english_font_size", 13)) + delta
        chinese = int(ui.get("chinese_font_size", 20)) + delta
        ui["english_font_size"] = max(10, min(28, english))
        ui["chinese_font_size"] = max(14, min(36, chinese))
        self.overlay.set_font_sizes(ui["english_font_size"], ui["chinese_font_size"])

        self._stage_en_size = max(12, min(18, ui["english_font_size"]))
        self._stage_zh_size = max(24, min(44, ui["chinese_font_size"] + 14))
        self._f_stage_en.configure(size=self._stage_en_size)
        self._f_stage_ghost.configure(size=max(11, self._stage_en_size - 1))
        self._f_stage_zh.configure(size=self._stage_zh_size)
        self._font_size_label.configure(text=str(self._stage_zh_size))
        w, h = self._canvas_size
        if w > 0 and h > 0:
            self._layout_stage_items(w, h)

    def _export(self) -> None:
        if not self._captions:
            self._status.set("本次还没有可导出的字幕")
            return
        target_dir = outputs_dir(self.config)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        srt_path = export_srt(self._captions, target_dir / f"captions-{stamp}.srt")
        md_path = export_markdown(self._captions, target_dir / f"transcript-{stamp}.md")
        self._status.set(f"已导出: {srt_path.name} / {md_path.name}")
        self._tele_output.configure(text=f"SRT  {srt_path.name}\nMD   {md_path.name}")
        try:
            os.startfile(str(target_dir))
        except OSError:
            pass

    def _open_config(self) -> None:
        self._status.set("修改 config.json 后重启应用生效")
        try:
            os.startfile(str(self.config_path))
        except OSError as exc:
            self._status.set(f"无法打开配置: {exc}")

    def _on_hotkey(self, action: str) -> None:
        self._events.put(("hotkey", action))

    def _poll_events(self) -> None:
        if self._closing:
            return
        processed = 0
        while processed < _MAX_EVENTS_PER_TICK:
            try:
                kind, payload = self._events.get_nowait()
            except queue.Empty:
                break
            processed += 1
            if kind == "caption":
                self._handle_caption(payload)
            elif kind == "status":
                self._handle_status(str(payload))
            elif kind == "error":
                self._handle_error(str(payload))
            elif kind == "hotkey":
                self._handle_hotkey(str(payload))
        self._poll_after_id = self.root.after(50, self._poll_events)

    def _handle_caption(self, caption: Caption) -> None:
        self._captions.append(caption)
        self.store.add(caption)
        self.overlay.set_caption(caption.english, caption.chinese, caption.latency_ms)

        if self._curr_english and self._curr_english not in {
            "等待语音输入…",
            "Waiting for audio...",
        }:
            self._prev_english = self._curr_english
        self._curr_english = caption.english or ""
        self._curr_chinese = caption.chinese or "…"
        self._word_count += len(self._curr_english.split())
        self._activity_energy = 1.0

        c = self._stage_canvas
        c.itemconfigure(self._stage_ghost_en_id, text=self._prev_english)
        c.itemconfigure(self._stage_curr_en_id, text=self._curr_english)
        c.itemconfigure(self._stage_curr_zh_id, text=self._curr_chinese)

        lat_s = f"{caption.latency_ms / 1000:.1f}S" if caption.latency_ms > 0 else "—"
        c.itemconfigure(self._stage_latency_id, text=f"{lat_s} LATENCY")
        c.itemconfigure(
            self._stage_stats_id,
            text=f"{self._word_count} WORDS  |  {len(self._captions)} CAPTIONS",
        )

        self._tele_captions.configure(text=str(len(self._captions)))
        self._tele_latency.configure(text=f"{caption.latency_ms / 1000:.1f}s" if caption.latency_ms > 0 else "—")

        stamp = self._clock(caption.t0)
        self._append_history(f"[{stamp}] {caption.english}\n{caption.chinese}\n")
        self._status.set(
            f"字幕延迟 {caption.latency_ms / 1000:.1f}s · 本次 {len(self._captions)} 条"
        )
        w, h = self._canvas_size
        if w >= 100 and h >= 100:
            self._layout_stage_items(w, h)

    def _handle_status(self, text: str) -> None:
        self._status.set(text)
        if text == "正在监听":
            self._start_button.configure(
                text="■ 停止字幕",
                state="normal",
                bg=_PALETTE["green"],
                fg="#06090e",
                highlightbackground=_PALETTE["green"],
            )
            self._set_live_badges("LIVE", _PALETTE["green"])
        elif text == "已停止":
            self._session_start_mono = None
            self._start_button.configure(
                text="▶ 开始字幕",
                state="normal",
                bg=_PALETTE["green"],
                fg="#06090e",
                highlightbackground=_PALETTE["green"],
            )
            self._device_box.configure(state="readonly")
            self._pipeline = None
            self.overlay.set_status("已停止")
            self._set_live_badges("STANDBY", _PALETTE["text_muted"])

    def _handle_error(self, text: str) -> None:
        logger.error("UI error: %s", text)
        self._status.set(f"错误: {text}")
        self._append_history(f"[错误] {text}\n")
        if self._pipeline is not None and not self._pipeline.is_running:
            self._session_start_mono = None
            self._start_button.configure(
                text="▶ 开始字幕",
                state="normal",
                bg=_PALETTE["green"],
                fg="#06090e",
                highlightbackground=_PALETTE["green"],
            )
            self._device_box.configure(state="readonly")
            self._set_live_badges("ERROR", _PALETTE["red"])

    def _set_live_badges(self, mode: str, color: str) -> None:
        self._top_session_label.configure(text=mode, fg=color)
        self._stage_live_pill.configure(
            text=f"● {mode}",
            fg=color,
            highlightbackground=color if mode == "LIVE" else _PALETTE["border"],
        )
        self._tele_dot.configure(fg=color)
        self._status_dot.configure(fg=color)

    def _handle_hotkey(self, action: str) -> None:
        if action == "toggle_pipeline":
            self._toggle_pipeline()
        elif action == "toggle_overlay":
            self._toggle_overlay()
        elif action == "quit":
            self.quit()

    def _append_history(self, text: str) -> None:
        self._history.configure(state="normal")
        self._history.insert("end", text)
        self._history.see("end")
        self._history.configure(state="disabled")

    @staticmethod
    def _clock(seconds: float) -> str:
        total = max(0, int(seconds))
        minutes, secs = divmod(total, 60)
        return f"{minutes:02d}:{secs:02d}"

    def _cancel_after_callbacks(self) -> None:
        for attr in ("_poll_after_id", "_anim_after_id", "_resize_after_id"):
            after_id = getattr(self, attr, None)
            if after_id is not None:
                try:
                    self.root.after_cancel(after_id)
                except tk.TclError:
                    pass
                setattr(self, attr, None)

    def quit(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._cancel_after_callbacks()
        if self._pipeline is not None:
            self._pipeline.stop()
        self._hotkeys.stop()
        self.store.close()
        self.root.destroy()
