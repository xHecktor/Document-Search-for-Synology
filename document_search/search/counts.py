"""Native category counts; deliberately independent of Search.total and pagination."""

from dataclasses import dataclass
from ..errors import ProtocolError

CATEGORIES = ("file", "document", "audio", "image", "video")


@dataclass(frozen=True)
class NativeCounts:
    file: int
    document: int
    audio: int
    image: int
    video: int

    @classmethod
    def parse(cls, data):
        if not isinstance(data, dict) or any(
            type(data.get(key)) is not int or data[key] < 0 for key in CATEGORIES
        ):
            raise ProtocolError("DSM liefert keine bestätigte native Trefferzählung.")
        return cls(**{key: data[key] for key in CATEGORIES})

    def to_dict(self):
        return {key: getattr(self, key) for key in CATEGORIES}
