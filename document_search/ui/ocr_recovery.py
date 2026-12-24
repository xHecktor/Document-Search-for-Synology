"""Actions for interrupted internal OCR work."""
import sqlite3
from contextlib import closing
from pathlib import Path

from PySide6.QtCore import QObject

from .kit import Button, ButtonRow, Hint, Section, TextView
from .message_dialog import MessageBox
from ..errors import ConfigurationError
from ..ocr.placement import target_path
from ..ocr.recovery import find_files, remove_files
from ..pdf_audit.cache import AuditCache
from ..config.settings import Config


class OcrRecoveryTexts(QObject):
    pass


class OcrRecovery(Section):
    def __init__(self, dialog, queue):
        super().__init__(OcrRecoveryTexts.tr("Unfinished OCR"), parent=dialog)
        self.dialog, self.queue = dialog, queue
        self.files = ()
        self.pending = 0
        self.resume = Button(OcrRecoveryTexts.tr("Resume OCR"))
        self.resume.clicked.connect(dialog.auditOcr.resume)
        self.discard = Button(OcrRecoveryTexts.tr("Discard queue …"))
        self.discard.clicked.connect(self.discard_queue)
        self.clean = Button(OcrRecoveryTexts.tr("Clean up temporary files …"))
        self.clean.clicked.connect(self.cleanup)
        self.add(ButtonRow([self.resume, self.discard, self.clean]))
        self.files_text = TextView('', rich=False)
        self.files_text.setFixedHeight(100)
        self.add(self.files_text)
        self.note = Hint(OcrRecoveryTexts.tr("Only files that are clearly no longer needed can be removed."))
        self.add(self.note)
        self.hide()

    def backup_paths(self):
        with closing(AuditCache(self.dialog.cache_path)) as cache:
            return tuple(result.backup for result in cache.load_ocr().values())

    def inputs(self):
        config = self.dialog.config
        directories = {Path(self.dialog.roots.item(i).text()) for i in range(self.dialog.roots.count())}
        directories.update(Path(row.path).parent for row in self.dialog.model.rows)
        if config.ocr_destination_directory:
            directories.add(Path(config.ocr_destination_directory))
        return config, directories

    def inspect(self, config, directories, cancelled=None):
        lock = self.queue.try_lock()
        if lock is None:
            return None
        try:
            job, entries = self.queue.load()
            if job is not None:
                config = Config.from_settings({**config.to_settings(), **job['config']})
                for path, _ in entries:
                    directories.add(Path(path).parent)
                    try:
                        directories.add(target_path(path, config, roots=job['roots'], collision=False).parent)
                    except ConfigurationError:
                        continue
            directories = {directory for directory in directories if directory.is_absolute()}
            files = find_files(directories, self.backup_paths()) if directories else ()
            results = []
            for entry in files:
                if cancelled is not None and cancelled.is_set():
                    return None
                results.append(entry)
            return len(entries), tuple(results)
        except (sqlite3.Error, ValueError, OSError, ConfigurationError):
            return OcrRecoveryTexts.tr("The OCR queue or temporary files could not be checked.")
        finally:
            lock.unlock()

    def refresh(self):
        self.present(self.inspect(*self.inputs()))

    def refresh_async(self, owner):
        config, directories = self.inputs()
        if not directories and not self.queue.path.exists():
            self.hide()
            return
        def ready(snapshot):
            from shiboken6 import isValid
            if isValid(self) and self.dialog.isVisible() and not self.dialog.closing and not self.dialog.worker:
                self.present(snapshot)
        owner.drive.action('ocr_recovery', lambda event: self.inspect(config, directories, event), ready)

    def present(self, snapshot):
        if snapshot is None:
            return
        if isinstance(snapshot, str):
            self.dialog.status.setText(snapshot)
            return
        self.pending, self.files = snapshot
        self.resume.setText(OcrRecoveryTexts.tr("Resume OCR (%Ln file(s) open)", "", self.pending))
        self.resume.setVisible(bool(self.pending))
        self.discard.setVisible(bool(self.pending))
        self.clean.setVisible(any(entry.removable for entry in self.files))
        self.note.setVisible(bool(self.files))
        self.files_text.setVisible(bool(self.files))
        self.files_text.setPlainText('\n'.join(str(item.path) for item in self.files))
        self.setVisible(bool(self.pending or self.files))

    def confirm(self, title, text):
        return MessageBox.question(self.dialog, title, text,
                                   MessageBox.StandardButton.Yes | MessageBox.StandardButton.No,
                                   MessageBox.StandardButton.No) == MessageBox.StandardButton.Yes

    def discard_queue(self):
        if not self.confirm(OcrRecoveryTexts.tr("Discard the OCR queue?"),
                            OcrRecoveryTexts.tr("Remove open files from the OCR queue?")):
            return
        if (lock := self.queue.try_lock()) is None:
            return
        try:
            self.queue.discard()
        finally:
            lock.unlock()
        self.refresh()

    def cleanup(self):
        if not self.confirm(OcrRecoveryTexts.tr("Clean up OCR temporary files?"),
                            OcrRecoveryTexts.tr("Delete the temporary files shown that are no longer needed?")):
            return
        if (lock := self.queue.try_lock()) is None:
            return
        try:
            removed = remove_files(self.files, self.backup_paths())
        finally:
            lock.unlock()
        self.dialog.status.setText(OcrRecoveryTexts.tr("%Ln OCR temporary file(s) removed.", "", len(removed)))
        self.refresh()
