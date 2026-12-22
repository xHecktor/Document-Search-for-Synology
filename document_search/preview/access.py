"""A metadata snapshot and single-use permission for one explicit preview read."""

from dataclasses import asdict, dataclass
import ntpath
import os
from pathlib import Path
import stat
import threading

from ..drive.metadata import metadata_realpath
from ..errors import ConfigurationError
from PySide6.QtCore import QObject


class AccessTexts(QObject):
    pass



def canonical(path):
    return metadata_realpath(path) if os.name == "nt" else str(Path(path).resolve(strict=True))


def identity(info):
    return (info.st_size, info.st_mtime_ns, info.st_dev, info.st_ino)


@dataclass(frozen=True)
class PreviewRequest:
    path: str
    root: str
    canonical_path: str
    fingerprint: tuple

    @property
    def size(self):
        return self.fingerprint[0]

    @classmethod
    def capture(cls, path, root):
        target, root = canonical(path), canonical(root)
        info = os.lstat(target)
        if not stat.S_ISREG(info.st_mode):
            raise ConfigurationError(lambda: AccessTexts.tr("No full preview is available for this file."))
        request = cls(str(path), root, target, identity(info))
        request.check(path)
        return request

    def check(self, path):
        paths = ntpath if os.name == "nt" else os.path
        if paths.normcase(str(path)) != paths.normcase(self.path):
            raise ConfigurationError(lambda: AccessTexts.tr("The preview approval applies only to the selected file."))
        root, target = canonical(self.root), canonical(path)
        try:
            inside = paths.commonpath([root, target]) == paths.normpath(root)
        except ValueError:
            inside = False
        if (not inside or paths.normcase(root) != paths.normcase(self.root)
                or paths.normcase(target) != paths.normcase(self.canonical_path)):
            raise ConfigurationError(lambda: AccessTexts.tr("The file no longer lies within the approved path mapping."))
        info = os.lstat(target)
        if not stat.S_ISREG(info.st_mode) or identity(info) != self.fingerprint:
            raise ConfigurationError(lambda: AccessTexts.tr("The file was changed. Select it again and request the preview again."))
        return info

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, value):
        if (not isinstance(value, dict) or set(value) != {"path", "root", "canonical_path", "fingerprint"}
                or not all(isinstance(value[key], str) and Path(value[key]).is_absolute()
                           for key in ("path", "root", "canonical_path"))
                or not isinstance(value["fingerprint"], (list, tuple))
                or len(value["fingerprint"]) != 4
                or not all(type(number) is int for number in value["fingerprint"])
                or value["fingerprint"][0] < 0):
            raise ConfigurationError(lambda: AccessTexts.tr("The preview approval is invalid."))
        return cls(value["path"], value["root"], value["canonical_path"], tuple(value["fingerprint"]))


class ReadPermission:
    """Created only for a confirmed user request, never stored as a global flag."""

    def __init__(self, request):
        self.request = request
        self._used = False
        self._lock = threading.Lock()

    def consume(self, path):
        with self._lock:
            if self._used:
                raise ConfigurationError(lambda: AccessTexts.tr("This preview approval has already been used."))
            self._used = True
        return self.request.check(path)
