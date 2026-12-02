from __future__ import annotations

import ctypes
from ctypes import wintypes
import logging
import sys
import threading
from collections.abc import Callable

logger = logging.getLogger(__name__)

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002


class HotkeyManager:
    def __init__(
        self,
        bindings: dict[str, tuple[int, int]],
        on_action: Callable[[str], None],
    ) -> None:
        self._bindings = bindings
        self._on_action = on_action
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._running = False
        if sys.platform == "win32":
            self._start()

    def _start(self) -> None:
        self._running = True
        self._thread = threading.Thread(
            target=self._run,
            name="global-hotkeys",
            daemon=True,
        )
        self._thread.start()

    def _run(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = int(kernel32.GetCurrentThreadId())
        registered: list[int] = []
        actions: dict[int, str] = {}
        try:
            for index, (action, (modifiers, vk)) in enumerate(
                self._bindings.items(),
                start=1,
            ):
                if user32.RegisterHotKey(None, index, modifiers, vk):
                    registered.append(index)
                    actions[index] = action
                else:
                    logger.warning("failed to register hotkey %s", action)

            msg = wintypes.MSG()
            while self._running and user32.GetMessageW(
                ctypes.byref(msg),
                None,
                0,
                0,
            ) > 0:
                if msg.message == WM_HOTKEY:
                    action = actions.get(int(msg.wParam))
                    if action:
                        self._on_action(action)
        finally:
            for index in registered:
                user32.UnregisterHotKey(None, index)

    def stop(self) -> None:
        self._running = False
        if self._thread_id is not None:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        if self._thread is not None:
            self._thread.join(timeout=1.0)
