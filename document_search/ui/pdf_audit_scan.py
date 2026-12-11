"""AuditScan: fixed inputs for one application task group."""
"""Independent PDF quality workspace with background jobs and a metadata-only cache."""


from .theme import set_enabled

from PySide6.QtCore import QItemSelectionModel, QTimer
from PySide6.QtWidgets import QFileDialog
from document_search.ui.message_dialog import MessageBox
from ..pdf_audit.cache import AuditCache


from .pdf_audit_workers import AuditThread, FileAuditThread, OcrThread, RestoreThread
LABELS = {
    "text": "Durchsuchbar",
    "partial": "Teilweise durchsuchbar",
    "none": "Kein extrahierbarer Text",
    "uncheckable": "Nicht prüfbar",
}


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

    def accept_files(self, paths, *, smb=frozenset(), skipped=0, source_accounts=None):
        if self.audit_state.worker:
            self.controls.status.setText('Eine Prüfung oder ein OCR-Auftrag läuft bereits. Auswahl nach Abschluss übernehmen.')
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
        self.audit_state.worker.stage.connect(self.controls.status.setText)
        self.audit_state.worker.loaded.connect(owner.select_direct_results)
        self.audit_state.worker.ended.connect(self.controls.status.setText)
        self.audit_state.worker.finished.connect(self.controls.entry_on_worker_finished)
        for widget in (self.controls.start, self.controls.clear, self.controls.add, self.controls.remove, self.controls.smb, self.controls.csv, self.controls.ocr_controls):
            set_enabled(widget, False, 'Während der Prüfung oder OCR-Verarbeitung nicht änderbar.')
        self.controls.cancel.show()
        set_enabled(self.controls.cancel, True, 'Es läuft kein abbrechbarer Auftrag.')
        self.controls.progress.show()
        self.controls.progress.setRange(0, len(paths))
        self.controls.status.setText('Ausgewählte PDFs werden geprüft. Kein Ordnerscan.')
        self.audit_state.worker.start()
        self.controls.open_section(2)
        return True

    def load_last_scan(self):
        if self.audit_state.worker:
            return
        self.audit_state.worker = AuditThread(self.controls.cache_path, [], False, self.controls.dialog_parent, load=True)
        self.audit_state.worker.snapshot_loaded.connect(self.controls.entry_restore_snapshot)
        self.audit_state.worker.ended.connect(self.controls.status.setText)
        self.audit_state.worker.finished.connect(self.controls.entry_on_worker_finished)
        for widget in (self.controls.start, self.controls.clear, self.controls.add, self.controls.remove, self.controls.smb, self.controls.csv, self.controls.ocr_button, self.controls.ocr_probe, self.controls.ocr_controls):
            set_enabled(widget, False, 'Während der Prüfung oder OCR-Verarbeitung nicht änderbar.')
        self.controls.status.setText('Gespeicherte Prüfergebnisse werden geladen; PDFs werden nicht gelesen …')
        measurement=self.controls.dialog_parent.__dict__.get('_open_measurement')
        if measurement and not measurement.reported:measurement.pending.add('pdf_restore')
        self.audit_state.worker.start()

    def restore_snapshot(self, snapshot):
        self.audit_state.source_accounts.clear()
        if snapshot is None:
            if self.controls.model.saved_snapshot:
                self.controls.model.clear()
                self.controls.model.roots = ()
                self.audit_state.last_check_at = ''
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
        self.audit_state.last_check_at = datetime.fromtimestamp(snapshot['saved_at']).strftime('%d.%m.%Y %H:%M')
        self.controls.model.endResetModel()
        self.controls.open_section(1)
        self.controls.present_results()
        self.controls.refresh_result_count()
        self.controls.model.roots = tuple(snapshot['roots'])
        self.controls.result_count.setToolTip('Gespeicherte Ordner:\n' + '\n'.join(snapshot['roots']))
        self.controls.show_details()

    def restore_original(self):
        if self.audit_state.worker:
            return
        selected = self.controls.selected()
        previous = self.controls.model.ocr_results.get(selected.path) if selected else None
        journal = previous.journal if previous else ''
        if not journal:
            journal, _ = QFileDialog.getOpenFileName(self.controls.dialog_parent, 'Wiederherstellungsnachweis auswählen', '', 'OCR-Wiederherstellung (.sds-ocr-*.json)')
        if not journal:
            return
        if MessageBox.question(self.controls.dialog_parent, 'Original wiederherstellen', 'Gesichertes Original wiederherstellen? Die aktuelle OCR-Version wird ebenfalls gesichert. Bei nachträglich geänderten Dateien ist die Wiederherstellung gesperrt.\n' + journal, MessageBox.StandardButton.Yes | MessageBox.StandardButton.No, MessageBox.StandardButton.No) != MessageBox.StandardButton.Yes:
            return
        owner = self.controls.dialog_parent
        _account, check_write = owner.exchange.write_scope()
        self.audit_state.worker = RestoreThread(journal, owner, check_write=check_write)
        self.audit_state.worker.ended.connect(self.controls.status.setText)
        self.audit_state.worker.finished.connect(self.controls.entry_on_worker_finished)
        set_enabled(self.controls.ocr_controls, False, 'Während der Prüfung oder OCR-Verarbeitung nicht änderbar.')
        self.controls.cancel.show()
        set_enabled(self.controls.cancel, True, 'Es läuft kein abbrechbarer Auftrag.')
        self.audit_state.worker.start()

    def begin_thorough(self):
        if self.audit_state.worker or not self.controls.roots.count():
            if not self.audit_state.worker:
                self.controls.status.setText('Mindestens einen Ordner wählen.')
            return
        question = self.thorough_decision()
        accepted = question.exec() == question.DialogCode.Accepted
        question.deleteLater()
        if accepted:
            self.begin(thorough=True)

    def thorough_decision(self):
        from .kit import DecisionDialog

        known = sum(bool(row.text_page and not row.compared) for row in self.controls.model.rows)
        estimate = (f'Geschätzte Zusatzdauer für {known} PDFs mit Text: rund {3 * known} Sekunden.'
                    if known else 'Geschätzte Zusatzdauer: rund 3 Sekunden je PDF mit Text, etwa 5 Minuten für 100 PDFs.')
        return DecisionDialog('Gründlich prüfen (langsamer)', estimate, self.controls.dialog_parent,
                              accept='Gründlich prüfen')

    def begin(self, *args, clear=False, thorough=False):
        if self.audit_state.worker:
            return
        roots = [self.controls.roots.item(i).text() for i in range(self.controls.roots.count())]
        if not roots and (not clear):
            self.controls.status.setText('Mindestens einen Ordner wählen.')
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
        self.controls.status.setText('PDF-Dateien werden ermittelt …' if not clear else 'Prüfcache wird gelöscht …')
        owner = self.controls.dialog_parent
        self.audit_state.worker = AuditThread(self.controls.cache_path, roots, self.controls.smb.isChecked(), owner,
                                              clear=clear, cache_limit=self.audit_state.config.pdf_audit_cache_limit,
                                              config=self.audit_state.config, thorough=thorough)
        self.audit_state.worker.progress.connect(self.controls.entry_receive)
        self.audit_state.worker.comparison_updated.connect(owner.receive_comparison)
        self.audit_state.worker.stage.connect(self.controls.status.setText)
        self.audit_state.worker.ended.connect(self.controls.status.setText)
        self.audit_state.worker.finished.connect(self.controls.entry_on_worker_finished)
        for widget in (self.controls.start, self.controls.clear, self.controls.add, self.controls.remove, self.controls.smb, self.controls.csv, self.controls.ocr_button, self.controls.ocr_probe, self.controls.ocr_language):
            set_enabled(widget, False, 'Während der Prüfung oder OCR-Verarbeitung nicht änderbar.')
        self.controls.cancel.show()
        set_enabled(self.controls.cancel, True, 'Es läuft kein abbrechbarer Auftrag.')
        set_enabled(self.controls.ocr_controls, False, 'Während der Prüfung oder OCR-Verarbeitung nicht änderbar.')
        self.audit_state.worker.start()

    def receive(self, count, total, result):
        if result:
            self.controls.model.add(result)
        self.controls.refresh_result_count()
        self.controls.show_details()
        self.controls.progress.setRange(0, max(total, 1))
        self.controls.progress.setValue(count)
        self.controls.progress.setFormat(f'{count} geprüft · {max(0, total - count)} verbleibend')

    def pause(self):
        if self.audit_state.worker:
            self.audit_state.worker.cancelled.set()
            self.controls.status.setText('Auftrag wird beendet …')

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
        set_enabled(self.controls.ocr_controls, True, 'Während der Prüfung oder OCR-Verarbeitung nicht änderbar.')
        worker = self.audit_state.worker
        if isinstance(worker, AuditThread) and (not worker.load) and (not worker.clear) and (not worker.export):
            from datetime import datetime
            self.audit_state.last_check_at = datetime.now().strftime('%d.%m.%Y %H:%M')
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
                self.controls.status.setText(f'{self.controls.model.rowCount()} ausgewählte PDFs geprüft. '
                                             f'{self.audit_state.source_skipped} Dateien übersprungen: geschützt oder nicht lesbar. '
                                             'OCR ist noch nicht gestartet.')
        for widget in (self.controls.start, self.controls.clear, self.controls.add, self.controls.remove, self.controls.smb, self.controls.csv, self.controls.ocr_button, self.controls.ocr_probe, self.controls.ocr_language):
            set_enabled(widget, True, 'Während der Prüfung oder OCR-Verarbeitung nicht änderbar.')
        set_enabled(self.controls.cancel, False, 'Es läuft kein abbrechbarer Auftrag.')
        self.controls.cancel.hide()
        self.controls.show_details()
        if isinstance(worker, AuditThread) and (not isinstance(worker, FileAuditThread)) and self.controls.model.rows:
            self.controls.present_results()
        measurement=self.controls.dialog_parent.__dict__.get('_open_measurement')
        if measurement:measurement.done('pdf_restore')
        if self.audit_state.closing:
            QTimer.singleShot(0, self.controls.close)

    def export(self):
        if self.audit_state.worker:
            return
        path, _ = QFileDialog.getSaveFileName(self.controls.dialog_parent, 'Prüfergebnisse exportieren', 'PDF-Prüfung.csv', 'CSV (*.csv)')
        if path:
            self.audit_state.worker = AuditThread(self.controls.cache_path, [], False, self.controls.dialog_parent, export=(path, tuple(self.controls.model.rows)))
            self.audit_state.worker.ended.connect(self.controls.status.setText)
            self.audit_state.worker.finished.connect(self.controls.entry_on_worker_finished)
            for widget in (self.controls.start, self.controls.clear, self.controls.add, self.controls.remove, self.controls.smb, self.controls.csv, self.controls.ocr_button, self.controls.ocr_probe, self.controls.ocr_language):
                set_enabled(widget, False, 'Während der Prüfung oder OCR-Verarbeitung nicht änderbar.')
            set_enabled(self.controls.cancel, False, 'Es läuft kein abbrechbarer Auftrag.')
            set_enabled(self.controls.ocr_controls, False, 'Während der Prüfung oder OCR-Verarbeitung nicht änderbar.')
            self.audit_state.worker.start()
            self.controls.status.setText('CSV wird geschrieben …')
