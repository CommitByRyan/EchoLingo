from __future__ import annotations

import numpy as np

from translate_app.audio.segmenter import SpeechSegmenter


def _blocks(samples: np.ndarray, size: int = 480) -> list[np.ndarray]:
    return [samples[i : i + size] for i in range(0, len(samples), size)]


def test_segmenter_emits_one_utterance() -> None:
    samplerate = 16000
    silence = np.zeros(samplerate, dtype=np.float32)
    tone = 0.08 * np.sin(
        2 * np.pi * 220 * np.arange(samplerate, dtype=np.float32) / samplerate
    )
    audio = np.concatenate([silence, tone, silence * 2])
    segmenter = SpeechSegmenter(
        samplerate,
        min_threshold=0.01,
        noise_multiplier=2.5,
        start_frames=2,
        end_ms=300,
        pre_roll_ms=150,
        min_segment_s=0.3,
        max_segment_s=4.0,
    )

    segments = []
    for block in _blocks(audio):
        segments.extend(segmenter.push(block))

    assert len(segments) == 1
    assert len(segments[0]) >= int(samplerate * 0.5)


def test_segmenter_flush() -> None:
    samplerate = 16000
    tone = 0.1 * np.sin(
        2 * np.pi * 440 * np.arange(samplerate, dtype=np.float32) / samplerate
    )
    segmenter = SpeechSegmenter(
        samplerate,
        min_threshold=0.01,
        noise_multiplier=2.5,
        start_frames=1,
        end_ms=10_000,
        pre_roll_ms=0,
        min_segment_s=0.1,
        max_segment_s=10.0,
    )
    for block in _blocks(tone):
        segmenter.push(block)
    assert segmenter.speaking
    flushed = segmenter.flush()
    assert len(flushed) == 1
    assert not segmenter.speaking
