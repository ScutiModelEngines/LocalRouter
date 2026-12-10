"""Decode uploaded audio for transcription workers."""

from __future__ import annotations

from io import BytesIO
from typing import TYPE_CHECKING, Any

from .contract import WorkerError

if TYPE_CHECKING:
    import numpy as np
    from numpy.typing import NDArray

SAMPLE_RATE = 16000


def decode_audio(data: bytes) -> NDArray[np.float32]:
    """Decode any audio file to 16 kHz mono float32 samples with PyAV.

    Raises ``WorkerError(422, ...)`` when the bytes are not decodable audio.
    """
    import av
    import numpy as np

    try:
        container = av.open(BytesIO(data))
    except av.error.FFmpegError as exc:
        raise WorkerError(422, "uploaded file is not decodable audio") from exc
    resampler = av.AudioResampler(format="fltp", layout="mono", rate=SAMPLE_RATE)
    chunks: list[Any] = []
    try:
        if not container.streams.audio:
            raise WorkerError(422, "uploaded file is not decodable audio")
        for frame in container.decode(audio=0):
            for plane in resampler.resample(frame):
                chunks.append(plane.to_ndarray())
    except av.error.FFmpegError as exc:
        raise WorkerError(422, "uploaded file is not decodable audio") from exc
    finally:
        container.close()
    if not chunks:
        raise WorkerError(422, "uploaded audio holds no frames")
    return np.concatenate([chunk[0] for chunk in chunks]).astype("float32")  # mono: row 0 of each frame
