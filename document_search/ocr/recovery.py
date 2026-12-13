"""Locate interrupted OCR files in the directories involved in an OCR job."""
from dataclasses import dataclass
import json
import re
import stat
from pathlib import Path

from ..errors import ConfigurationError
from .exchange import safe_path
from ..pdf_audit.engine import PLACEHOLDER
from .replacement import digest

from PySide6.QtCore import QObject


class OcrRecoveryCheckTexts(QObject):
    pass


STAGING = re.compile(r'\.sds-ocr-([0-9a-f]{32})\.tmp')
BACKUP = re.compile(r'(.+\.pdf)\.pre-ocr-([0-9a-f]{32})\.bak', re.IGNORECASE)


@dataclass(frozen=True)
class RecoveryFile:
    path: Path
    identity: tuple
    removable: bool


def identity(path):
    info = safe_path(path, allow_smb=True).stat(follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or getattr(info, 'st_file_attributes', 0) & PLACEHOLDER:
        raise ConfigurationError(OcrRecoveryCheckTexts.tr("The file is not completely available locally."))
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def find_files(directories, recorded_backups=()):
    protected = {Path(path) for path in recorded_backups if path}
    for directory in sorted(set(map(Path, directories))):
        try:
            entries = tuple(directory.iterdir())
        except OSError:
            continue
        for path in entries:
            staging = STAGING.fullmatch(path.name)
            backup = BACKUP.fullmatch(path.name)
            if not (staging or backup) or path in protected:
                continue
            try:
                fingerprint = identity(path)
                if staging:
                    yield RecoveryFile(path, fingerprint, True)
                    continue
                source, transaction = backup.groups()
                journal = directory / f'.sds-ocr-{transaction}.json'
                if journal.exists() or journal.is_symlink():
                    try:
                        proof = json.loads(journal.read_text(encoding='utf-8')) if identity(journal)[2] <= 16384 else {}
                    except (OSError, ValueError, ConfigurationError):
                        proof = {}
                    if not isinstance(proof, dict) or proof.get('phase') != 'committed' or proof.get('backup') != str(path):
                        yield RecoveryFile(path, fingerprint, False)
                    continue
                original = directory / source
                # An unaccounted backup can be the only copy of the original.
                # Remove it only if the original still contains the same bytes.
                safe_to_remove = False
                try:
                    identity(original)
                    safe_to_remove = digest(original) == digest(path)
                except (OSError, ConfigurationError):
                    pass
                yield RecoveryFile(path, fingerprint, safe_to_remove)
            except (OSError, ConfigurationError):
                continue


def remove_files(entries, recorded_backups=()):
    from itertools import groupby

    groups = groupby(sorted(entries, key=lambda entry: entry.path.parent),
                     key=lambda entry: entry.path.parent)
    removed = []
    for directory, pending in groups:
        current = set(find_files((directory,), recorded_backups))
        for entry in pending:
            if entry.removable and entry in current:
                try:
                    if identity(entry.path) == entry.identity:
                        entry.path.unlink()
                        removed.append(entry.path)
                except (OSError, ConfigurationError):
                    continue
    return tuple(removed)
