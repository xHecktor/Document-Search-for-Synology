"""One backup policy for in-app and external OCR replacements."""
from PySide6.QtCore import QObject

from ..ocr.recycle import availability


class BackupTexts(QObject):
    pass


def backup_counts(paths, probe=None):
    """Files that go to the recycle bin and all files; safe to run in a worker thread."""
    paths=tuple(paths)
    return sum((probe or availability)(path)[0] for path in paths), len(paths)


def backup_text(trash, total):
    """Displayed backup policy; call it in the GUI thread."""
    if not total:return BackupTexts.tr("Backup: recycle bin, otherwise a backup file next to the original")
    if trash==total:return BackupTexts.tr("Backup: recycle bin")
    if not trash:return BackupTexts.tr("Backup: backup file next to the original")
    #: %1 files moved to the recycle bin, %2 files kept as a backup file.
    return BackupTexts.tr("Backup: %1 to the recycle bin, %2 as a backup file").replace('%2', str(total-trash)).replace('%1', str(trash))


def backup_description(paths, probe=None):
    paths=tuple(paths)
    return backup_text(*backup_counts(paths, probe)) if paths else backup_text(0, 0)


def show_backup_description(label, paths, cache):
    from .deferred import submit

    paths = tuple(paths)
    if getattr(label, '_backup_paths', None) == paths:
        return
    label._backup_paths = paths
    if not paths:
        label.setText(backup_description(()))
        return
    label.setText(BackupTexts.tr("Backup: checking …"))

    def present(text):
        if label._backup_paths is paths:
            label.setText(text)

    submit(label, 'ocr_backup_check',
           lambda _: backup_counts(paths, cache.availability), lambda counts: present(backup_text(*counts)),
           lambda _: present(BackupTexts.tr("Backup: the recycle bin could not be checked.")))
