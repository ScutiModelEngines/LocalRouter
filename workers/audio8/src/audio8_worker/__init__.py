"""Audio8-TTS-Realistic-Air speech behind the LocalRouter worker contract.

A thin adapter over :mod:`scuti_tts_audio8`; the library loads, warms up and
runs the model, including text splitting and zero-shot voice cloning from a
reference clip.
"""

from .worker import Audio8Worker

__all__ = ["Audio8Worker"]
