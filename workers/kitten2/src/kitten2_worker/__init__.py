"""KittenTTS 2 speech behind the LocalRouter worker contract, via scuti_tts_kitten2.

A thin adapter over the ``scuti_tts_kitten2.Kitten2`` library; ``load`` builds
the library model from the weights folder and ``run`` hands text (plus an
optional reference clip) to ``Kitten2.synthesize``. Returned WAV bytes are
served as ``audio/wav``.
"""

from .worker import Kitten2Worker

__all__ = ["Kitten2Worker"]
