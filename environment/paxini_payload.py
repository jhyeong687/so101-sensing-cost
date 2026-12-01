"""Interpret one CP-M3025-Core sensor's 77 already-extracted auto-push taxels.

The caller verifies board framing/length/LRC, removes the per-sensor resultant
and separates module blocks first. No port access, calibration or board writes.
"""
from struct import iter_unpack

TAXEL_COUNT = 77
BYTES_PER_TAXEL = 3


def decode_pad(payload):
    """Return 77 XYZ tuples in newtons. Index 0 is vendor distribution point 1."""
    if len(payload) != TAXEL_COUNT * BYTES_PER_TAXEL:
        raise ValueError("Expected exactly 231 distributed-force bytes for one M3025 pad")
    return [(fx / 10, fy / 10, fz / 10) for fx, fy, fz in iter_unpack("bbB", payload)]
