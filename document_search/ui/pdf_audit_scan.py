"""AuditScan: fixed inputs for one application task group."""
"""Independent PDF quality workspace with background jobs and a metadata-only cache."""


from .theme import set_enabled

from PySide6.QtCore import QItemSelectionModel, QObject, QTimer
from PySide6.QtWidgets import QFileDialog
from document_search.ui.message_dialog import MessageBox
from ..pdf_audit.cache import AuditCache


from .pdf_audit_messages import message_text
from .pdf_audit_workers import AuditThread, FileAuditThread, OcrThread, RestoreThread


class AuditScanTexts(QObject):
    pass


def busy_reason():
    return AuditScanTexts.tr("Cannot be changed during the check or OCR processing.")


def no_job_reason():
    return AuditScanTexts.tr("No job that can be canceled is running.")


from dataclasses import dataclass
from typing import Any

@dataclass
class AuditScanControls:
    entry_on_worker_finished: Any
    entry_receive: Any
    entry_restore_snapshot: Any
    add: Any
    cache_path: Any
    cancel: Any
    clear: Any
    close: Any
    csv: Any
    dialog_parent: Any
    exchange: Any
    filters: Any
    fit_steps: Any
    model: Any
    ocr_button: Any
    ocr_controls: Any
    ocr_destination: Any
    ocr_language: Any
    ocr_probe: Any
    ocr_route: Any
    open_section: Any
    tool_updates: Any
    placement: Any
    present_results: Any
    progress: Any
    proxy: Any
    refresh_result_count: Any
    remove: Any
    result_count: Any
    roots: Any
    sections: Any
    selected: Any
    settings: Any
    show_details: Any
    smb: Any
    start: Any
    status: Any
    table: Any


class AuditScan:
    def __init__(self, controls, audit_state):
        self.controls = controls
        self.audit_state = audit_state

    def show_message(self, message):
        """Status line for a worker message, translated here in the GUI thread."""
        self.controls.status.setText(message_text(message))

    def accept_files(self, paths, *, smb=frozenset(), skipped=0, source_accounts=None):
        if self.audit_state.worker:
            self.controls.status.setText(AuditScanTexts.tr("A check or an OCR job is already running. Take over the selection when it is done."))
            return False
        self.audit_state.source_accounts = dict(source_accounts or {})
        self.audit_state.source_skipped = skipped
        self.controls.dialog_parent.run_results.tabs.setCurrentIndex(0)
        self.audit_state.source_smb = frozenset(smb)
        self.audit_state._direct_files = True
        self.controls.model.clear()
        self.controls.proxy.choose('all')
        self.controls.filters.rebuild()
        self.controls.smb.setChecked(bool(smb))
        self.controls.ocr_destination.setCurrentIndex(0)
        owner = self.controls.dialog_parent
        self.audit_state.worker = FileAuditThread(self.controls.cache_path, paths, smb, owner, cache_limit=self.audit_state.config.pdf_audit_cache_limit, config=self.audit_state.config)
        self.audit_state.worker.progress.connect(self.controls.entry_receive)
        self.audit_state.worker.comparison_updated.connect(owner.receive_comparison)
        self.audit_state.worker.stage.connect(self.show_message)
        self.audit_state.worker.loaded.connect(owner.select_direct_results)
        self.audit_state.worker.ended.connect(self.show_message)
        self.audit_state.worker.finished.connect(self.controls.entry_on_worker_finished)
        for widget in (self.controls.start, self.controls.clear, self.controls.add, self.controls.remove, self.controls.smb, self.controls.csv, self.controls.ocr_controls):
            set_enabled(widget, False, busy_reason())
        self.controls.cancel.show()
        set_enabled(self.controls.cancel, True, no_job_reason())
        self.controls.progress.show()
        self.controls.progress.setRange(0, len(paths))
        self.controls.status.setText(AuditScanTexts.tr("Checking the selected PDFs. No folder scan."))
        self.audit_state.worker.start()
        self.controls.open_section(2)
        return True

    def load_last_scan(self):
        if self.audit_state.worker:
            return
        self.audit_state.worker = AuditThread(self.controls.cache_path, [], False, self.controls.dialog_parent, load=True)
        self.audit_state.worker.snapshot_loaded.connect(self.controls.entry_restore_snapshot)
        self.audit_state.worker.ended.connect(self.show_message)
        self.audit_state.worker.finished.connect(self.controls.entry_on_worker_finished)
        for widget in (self.controls.start, self.controls.clear, self.controls.add, self.controls.remove, self.controls.smb, self.controls.csv, self.controls.ocr_button, self.controls.ocr_probe, self.controls.ocr_controls):
            set_enabled(widget, False, busy_reason())
        self.controls.status.setText(AuditScanTexts.tr("Loading saved check results; PDFs are not read …"))
        measurement=self.controls.dialog_parent.__dict__.get('_open_measurement')
        if measurement and not measurement.reported:measurement.pending.add('pdf_restore')
        self.audit_state.worker.start()

    def restore_snapshot(self, snapshot):
        self.audit_state.source_accounts.clear()
        if snapshot is None:
            if self.controls.model.saved_snapshot:
                self.controls.model.clear()
                self.controls.model.roots = ()
                self.audit_state.last_check_at = None
                self.controls.result_count.setToolTip('')
                self.controls.refresh_result_count()
            return
        self.controls.model.beginResetModel()
        self.controls.model.rows = list(snapshot['results'])
        cache = AuditCache(self.controls.cache_path)
        try:
            self.controls.model.marks = cache.load_marks()
            self.controls.model.ocr_results = cache.load_ocr()
        finally:
            cache.close()
        self.controls.model.saved_snapshot = True
        from datetime import datetime
        self.audit_state.last_check_at = datetime.fromtimestamp(snapshot['saved_at'])
        self.controls.model.endResetModel()
        self.controls.open_section(1)
        self.controls.present_results()
        self.controls.refresh_result_count()
        self.controls.model.roots = tuple(snapshot['roots'])
        #: %1 is a list of folders, one per line.
        self.controls.result_count.setToolTip(AuditScanTexts.tr("Saved folders:\n%1").replace('%1', '\n'.join(snapshot['roots'])))
        self.controls.show_details()

    def restore_original(self):
        if self.audit_state.worker:
            return
        selected = self.controls.selected()
        previous = self.controls.model.ocr_results.get(selected.path) if selected else None
        journal = previous.journal if previous else ''
        if not journal:
            journal, _ = QFileDialog.getOpenFileName(self.controls.dialog_parent, AuditScanTexts.tr("Select restore proof"), '', AuditScanTexts.tr("OCR restore (.sds-ocr-*.json)"))
        if not journal:
            return
        if MessageBox.question(self.controls.dialog_parent, AuditScanTexts.tr("Restore original"), AuditScanTexts.tr("Restore the backed-up original? The current OCR version is backed up as well. Restoring is blocked for files changed afterwards.\n%1").replace('%1', journal), MessageBox.StandardButton.Yes | MessageBox.StandardButton.No, MessageBox.StandardButton.No) != MessageBox.StandardButton.Yes:
            return
        owner = self.controls.dialog_parent
        _account, check_write = owner.exchange.write_scope()
        self.audit_state.worker = RestoreThread(journal, owner, check_write=check_write)
        self.audit_state.worker.ended.connect(self.show_message)
        self.audit_state.worker.finished.connect(self.controls.entry_on_worker_finished)
        set_enabled(self.controls.ocr_controls, False, busy_reason())
        self.controls.cancel.show()
        set_enabled(self.controls.cancel, True, no_job_reason())
        self.audit_state.worker.start()

    def begin_thorough(self):
        if self.audit_state.worker or not self.controls.roots.count():
            if not self.audit_state.worker:
                self.controls.status.setText(AuditScanTexts.tr("Choose at least one folder."))
            return
        question = self.thorough_decision()
        accepted = question.exec() == question.DialogCode.Accepted
        question.deleteLater()
        if accepted:
            self.begin(thorough=True)

    def thorough_decision(self):
        from .kit import DecisionDialog

        known = sum(bool(row.text_page and not row.compared) for row in self.controls.model.rows)
        #: %1 is at least 3.
        estimate = (AuditScanTexts.tr("Estimated additional time for %Ln PDF(s) with text: about %1 seconds.", "", known).replace('%1', str(3 * known))
                    if known else AuditScanTexts.tr("Estimated additional time: about 3 seconds per PDF with text, about 5 minutes for 100 PDFs."))
        return DecisionDialog(AuditScanTexts.tr("Check thoroughly (slower)"), estimate, self.controls.dialog_parent,
                              accept=AuditScanTexts.tr("Check thoroughly"))

    def begin(self, *args, clear=False, thorough=False):
        if self.audit_state.worker:
            return
        roots = [self.controls.roots.item(i).text() for i in range(self.controls.roots.count())]
        if not roots and (not clear):
            self.controls.status.setText(AuditScanTexts.tr("Choose at least one folder."))
            return
        self.audit_state.source_accounts.clear()
        self.controls.settings.setValue('pdf_roots', roots)
        self.controls.dialog_parent.run_results.tabs.setCurrentIndex(0)
        self.controls.model.roots = tuple(roots)
        self.controls.model.clear()
        if clear:
            self.controls.model.marks.clear()
        self.audit_state._results_presented = False
        self.controls.refresh_result_count()
        if not clear:
            self.controls.open_section(1)
        self.controls.progress.show()
        self.controls.progress.setRange(0, 0)
        self.controls.status.setText(AuditScanTexts.tr("Finding PDF files …") if not clear else AuditScanTexts.tr("Deleting the check cache …"))
        owner = self.controls.dialog_parent
        self.audit_state.worker = AuditThread(self.controls.cache_path, roots, self.controls.smb.isChecked(), owner,
                                              clear=clear, cache_limit=self.audit_state.config.pdf_audit_cache_limit,
                                              config=self.audit_state.config, thorough=thorough)
        self.audit_state.worker.progress.connect(self.controls.entry_receive)
        self.audit_state.worker.comparison_updated.connect(owner.receive_comparison)
        self.audit_state.worker.stage.connect(self.show_message)
        self.audit_state.worker.ended.connect(self.show_message)
        self.audit_state.worker.finished.connect(self.controls.entry_on_worker_finished)
        for widget in (self.controls.start, self.controls.clear, self.controls.add, self.controls.remove, self.controls.smb, self.controls.csv, self.controls.ocr_button, self.controls.ocr_probe, self.controls.ocr_language):
            set_enabled(widget, False, busy_reason())
        self.controls.cancel.show()
        set_enabled(self.controls.cancel, True, no_job_reason())
        set_enabled(self.controls.ocr_controls, False, busy_reason())
        self.audit_state.worker.start()

    def receive(self, count, total, result):
        if result:
            self.controls.model.add(result)
        self.controls.refresh_result_count()
        self.controls.show_details()
        self.controls.progress.setRange(0, max(total, 1))
        self.controls.progress.setValue(count)
        self.controls.progress.setFormat(AuditScanTexts.tr("%1 checked · %2 remaining").replace('%2', str(max(0, total - count))).replace('%1', str(count)))

    def pause(self):
        if self.audit_state.worker:
            self.audit_state.worker.cancelled.set()
            self.controls.status.setText(AuditScanTexts.tr("Ending the job …"))

    def select_direct_results(self):
        if not self.audit_state._direct_files:
            return
        self.audit_state._direct_files = False
        self.controls.proxy.choose('all')
        self.controls.filters.rebuild()
        self.controls.model.change_marks((result.path for result in self.controls.model.rows), True)
        self.controls.table.selectAll()
        first = self.controls.proxy.index(0, 0)
        if first.isValid():
            self.controls.table.selectionModel().setCurrentIndex(first, QItemSelectionModel.SelectionFlag.NoUpdate)
            self.controls.sections[1].set_expanded(True)
        self.controls.open_section(2)
        self.controls.show_details()

    def on_worker_finished(self):
        set_enabled(self.controls.ocr_controls, True, busy_reason())
        worker = self.audit_state.worker
        if isinstance(worker, AuditThread) and (not worker.load) and (not worker.clear) and (not worker.export):
            from datetime import datetime
            self.audit_state.last_check_at = datetime.now()
        self.audit_state.worker = None
        self.controls.progress.hide()
        from .workers import retire_thread
        retire_thread(worker)
        if isinstance(worker, OcrThread) and worker.config.ocr_engine == 'abbyy':
            updates = self.controls.tool_updates
            if updates is not None:
                updates.check('abbyy')
        if isinstance(worker, OcrThread):
            self.controls.dialog_parent.run_results.finish()
        if isinstance(worker, FileAuditThread):
            self.select_direct_results()
            if not worker.cancelled.is_set() and self.audit_state.source_skipped:
                #: %1 is a text such as "2 selected PDFs", %2 a text such as "3 files".
                self.controls.status.setText(AuditScanTexts.tr("%1 checked. %2 skipped: protected or not readable. OCR has not started yet.")
                                             .replace('%2', AuditScanTexts.tr("%Ln file(s)", "", self.audit_state.source_skipped))
                                             .replace('%1', AuditScanTexts.tr("%Ln selected PDF(s)", "", self.controls.model.rowCount())))
        for widget in (self.controls.start, self.controls.clear, self.controls.add, self.controls.remove, self.controls.smb, self.controls.csv, self.controls.ocr_button, self.controls.ocr_probe, self.controls.ocr_language):
            set_enabled(widget, True, busy_reason())
        set_enabled(self.controls.cancel, False, no_job_reason())
        self.controls.cancel.hide()
        self.controls.show_details()
        # "Check now" of the exchange is locked while a worker runs.
        self.controls.dialog_parent.exchange.refresh()
        if isinstance(worker, AuditThread) and (not isinstance(worker, FileAuditThread)) and self.controls.model.rows:
            self.controls.present_results()
        measurement=self.controls.dialog_parent.__dict__.get('_open_measurement')
        if measurement:measurement.done('pdf_restore')
        if self.audit_state.closing:
            QTimer.singleShot(0, self.controls.close)

    def export(self):
        from ..pdf_audit.labels import csv_report

        if self.audit_state.worker:
            return
        path, _ = QFileDialog.getSaveFileName(self.controls.dialog_parent, AuditScanTexts.tr("Export check results"), AuditScanTexts.tr("PDF check.csv"), AuditScanTexts.tr("CSV (*.csv)"))
        if path:
            self.audit_state.worker = AuditThread(self.controls.cache_path, [], False, self.controls.dialog_parent, export=(path, *csv_report(self.controls.model.rows)))
            self.audit_state.worker.ended.connect(self.show_message)
            self.audit_state.worker.finished.connect(self.controls.entry_on_worker_finished)
            for widget in (self.controls.start, self.controls.clear, self.controls.add, self.controls.remove, self.controls.smb, self.controls.csv, self.controls.ocr_button, self.controls.ocr_probe, self.controls.ocr_language):
                set_enabled(widget, False, busy_reason())
            set_enabled(self.controls.cancel, False, no_job_reason())
            set_enabled(self.controls.ocr_controls, False, busy_reason())
            self.audit_state.worker.start()
            self.controls.status.setText(AuditScanTexts.tr("Writing CSV …"))
