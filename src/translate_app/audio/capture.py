from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator
import threading

import numpy as np


@dataclass(frozen=True, slots=True)
class AudioDevice:
    id: str
    name: str
    is_loopback: bool

    @property
    def display_name(self) -> str:
        prefix = "[系统]" if self.is_loopback else "[麦克风]"
        return f"{prefix} {self.name}"


def list_audio_devices() -> list[AudioDevice]:
    import soundcard as sc

    devices: list[AudioDevice] = []
    for microphone in sc.all_microphones(include_loopback=True):
        is_loopback = bool(getattr(microphone, "isloopback", False))
        devices.append(
            AudioDevice(
                id=str(microphone.id),
                name=str(microphone.name),
                is_loopback=is_loopback,
            )
        )
    devices.sort(key=lambda item: (not item.is_loopback, item.name.lower()))
    return devices


def find_device(source: str, device_name: str = "") -> AudioDevice:
    devices = list_audio_devices()
    want_loopback = source == "loopback"
    candidates = [item for item in devices if item.is_loopback == want_loopback]
    if not candidates:
        label = "系统声音" if want_loopback else "麦克风"
        raise RuntimeError(f"没有找到{label}输入设备")

    if device_name:
        exact = [item for item in candidates if item.name == device_name]
        if exact:
            return exact[0]
        partial = [
            item
            for item in candidates
            if device_name.lower() in item.name.lower()
            or item.name.lower() in device_name.lower()
        ]
        if partial:
            return partial[0]

        device = next((item for item in devices if item.name == device_name), None)
        if device is not None:
            return device
        raise RuntimeError(f"找不到音频设备: {device_name}")

    if want_loopback:
        try:
            import soundcard as sc

            speaker = sc.default_speaker()
            for item in candidates:
                if item.name == str(speaker.name):
                    return item
        except Exception:
            pass
    return candidates[0]


class AudioCapture:
    def __init__(
        self,
        device: AudioDevice,
        samplerate: int = 16000,
        blocksize_ms: int = 30,
    ) -> None:
        self.device = device
        self.samplerate = int(samplerate)
        self.block_frames = max(
            1,
            int(round(self.samplerate * max(10, int(blocksize_ms)) / 1000.0)),
        )

    def blocks(self, stop_event: threading.Event) -> Iterator[np.ndarray]:
        import soundcard as sc
        import warnings

        try:
            from soundcard.mediafoundation import SoundcardRuntimeWarning

            warnings.filterwarnings("ignore", category=SoundcardRuntimeWarning)
        except Exception:
            pass

        microphone = sc.get_microphone(
            self.device.id,
            include_loopback=self.device.is_loopback,
        )
        with microphone.recorder(
            samplerate=self.samplerate,
            channels=1,
            blocksize=self.block_frames,
        ) as recorder:
            while not stop_event.is_set():
                data = recorder.record(numframes=self.block_frames)
                block = np.asarray(data, dtype=np.float32)
                if block.ndim == 2:
                    block = block.mean(axis=1)
                block = block.reshape(-1)
                if block.size:
                    yield block
