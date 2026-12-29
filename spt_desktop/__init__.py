"""Windows launcher boundaries. Worker dependencies are imported lazily."""

from enum import IntEnum


class MergeSedotanStatus(IntEnum):
    """Exit codes for the desktop merge worker."""

    WITH_MPN = 0
    FAILED = 1
    WITHOUT_MPN = 3
    INVALID_MPN = 4
