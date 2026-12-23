"""Strict, bounded PCM WAV ingestion; no external decoder or filename inference."""
import struct

MAX_BYTES = 960_044
MAX_SECONDS = 5
MEDIA_TYPE = 'audio/wav'


class MediaError(ValueError):
    pass


def read_bounded(source):
    parts = []
    size = 0
    while True:
        part = source.read(min(65536, MAX_BYTES + 1 - size))
        if not isinstance(part, bytes):
            raise MediaError('source must yield bytes')
        if not part:
            break
        size += len(part)
        if size > MAX_BYTES:
            raise MediaError('byte limit exceeded')
        parts.append(part)
    return b''.join(parts)


def validate_wav(data, media_type):
    if media_type != MEDIA_TYPE:
        raise MediaError('declared media type must be audio/wav')
    if not data or len(data) > MAX_BYTES:
        raise MediaError('empty or byte limit exceeded')
    if len(data) < 44:
        raise MediaError('truncated WAV header')
    try:
        riff, size, wave, fmt, fmt_len, codec, channels, rate, byte_rate, align, bits, chunk, length = struct.unpack('<4sI4s4sIHHIIHH4sI', data[:44])
    except struct.error as exc:
        raise MediaError('malformed WAV') from exc
    if (riff, wave, fmt, fmt_len, codec, chunk) != (b'RIFF', b'WAVE', b'fmt ', 16, 1, b'data'):
        raise MediaError('unsupported or malformed WAV: require canonical uncompressed PCM')
    if channels not in (1, 2) or bits not in (8, 16) or not 8000 <= rate <= 48000:
        raise MediaError('unsupported PCM format')
    if align != channels * bits // 8 or byte_rate != rate * align:
        raise MediaError('inconsistent PCM format')
    # RIFF chunks are word-aligned: the optional pad is outside the data size,
    # but inside RIFF's size. Its byte value is unspecified.
    if length == 0 or length % align or len(data) != 44 + length + (length & 1) or size != len(data)-8:
        raise MediaError('truncated, empty, mispadded or trailing PCM data')
    if length > rate * align * MAX_SECONDS:
        raise MediaError('duration limit exceeded')
    return length / byte_rate
