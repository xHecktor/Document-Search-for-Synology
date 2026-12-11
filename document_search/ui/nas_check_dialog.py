""""NAS prüfen …": one button for users, developer tools behind a setting (3.9)."""
from .kit import Button, ProgressBar, TextField
from .kit import Form, Section, Hint, StatusLine, Banner, ButtonRow
from .dialog_kit import dialog_layout

from .theme import set_enabled

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QLabel, QVBoxLayout, QWidget


from ..api_diagnostics.nas_check import AREAS, GREEN, YELLOW, RED, GREY, run_check, store_result
from ..search import operator_status
from .diagnostic_jobs import DiagnosticJobs

TEXTS = {
    GREEN: "in Ordnung",
    YELLOW: "teilweise geprüft oder offen",
    RED: "Fehler oder Widerspruch",
    GREY: "nicht geprüft",
}


class NasCheckDialog(QDialog):
    status_updated = Signal(object)

    from .latency import measured_open

    @measured_open('nas_pruefung')
    def __init__(self, service, settings_path, config, parent=None, keyword=""):
        super().__init__(parent)
        self.service, self.settings_path, self.config = service, settings_path, config
        self.status_path = settings_path.with_name("operator-status.json")
        self.setWindowTitle("NAS prüfen")
        self.resize(720, 520)
        self.jobs = DiagnosticJobs(self)
        self.jobs.progress.connect(self.update_progress)
        self.jobs.completed.connect(self.completed)
        self.jobs.failed.connect(lambda message:self.result_banner.set_text('error',message))
        self.jobs.settled.connect(self.job_finished)
        self.closing = False
        layout=dialog_layout(self)
        self.result_banner=Banner("info",operator_status.active_note());self.note=self.result_banner.text
        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(0,0,0,0)
        page_layout.addWidget(self.result_banner)
        layout.addWidget(page,1)
        intro = Hint(
            "Prüft Verbindung, Suchfunktion, Ergebnisabruf, Trefferzählung und Suchfilter "
            "einschließlich ODER-Gruppen. Die Prüfung liest nur Daten und verändert keine Dateien. "
            "Bei fehlender Anmeldung zuerst den Verbindungsstatus im Hauptfenster öffnen."
        )
        intro.setWordWrap(True)
        page_layout.addWidget(intro)
        form = Form()
        self.keyword = TextField(keyword)
        self.keyword.setPlaceholderText("Bekanntes Suchwort, z. B. Urlaub")
        form.add_row("Suchwort", self.keyword)
        section=Section("Prüfauftrag");section.add(form);page_layout.addWidget(section)
        settings_hint=QLabel('Technische Grenzen: Einstellungen → Diagnose und Entwicklung.')
        settings_hint.setWordWrap(True);page_layout.addWidget(settings_hint)
        self.lights={};self.status_lines={};steps=Section('Prüfschritte');page_layout.addWidget(steps)
        for key,label,tests in AREAS:
            line=StatusLine('neutral',label,TEXTS[GREY]);steps.add(line);self.status_lines[key]=line
            self.lights[key]=(line.dot,line.detail,label)
            self.set_light(key,GREY)
        self.progress = ProgressBar()
        self.progress.hide()
        page_layout.addWidget(self.progress)
        page_layout.addStretch()
        buttons=[]
        self.start_button = Button("Prüfung starten",primary=True)
        self.start_button.set_primary(True)
        self.start_button.clicked.connect(self.start)
        self.cancel_button = Button("Abbrechen")
        set_enabled(self.cancel_button, False, 'Es läuft kein abbrechbarer Prüflauf.')
        self.cancel_button.clicked.connect(self.cancel)
        layout.addWidget(ButtonRow([self.cancel_button,self.start_button]))
        self.developer = None

    def set_light(self, key, value):
        state={GREEN:'ready',YELLOW:'warning',RED:'error',GREY:'neutral'}[value]
        line=self.status_lines[key];line.set_state(state,self.lights[key][2],TEXTS[value])

    def start(self):
        if self.job:
            return
        if self.service.sessions().trial_active:
            self.note.setText("Kontrollierte Sitzungsmessung läuft; bis zu ihrem Ende keine konkurrierende NAS-Prüfung starten.")
            return
        keyword = self.keyword.text().strip()
        if not keyword:
            self.note.setText("Ein bekanntes Suchwort eingeben; ohne Suchwort antwortet die NAS nicht.")
            return
        requests, seconds = self.config.nas_check_requests, self.config.nas_check_seconds
        service = self.service

        def operation(cancelled, progress):
            return run_check(
                service,
                cancelled,
                keyword=keyword,
                requests=requests,
                seconds=seconds,
                progress=progress,
            )

        for key, label, tests in AREAS:
            self.set_light(key, GREY)
        set_enabled(self.start_button, False, 'Der Prüflauf läuft bereits.')
        set_enabled(self.cancel_button, True, 'Es läuft kein abbrechbarer Prüflauf.')
        self.progress.show()
        self.progress.setRange(0, 0)
        self.jobs.start(operation)

    @property
    def job(self):
        return self.jobs.job

    def update_progress(self, value, total, key, status):
        if total:
            self.progress.setRange(0, total)
            self.progress.setValue(value)

    def completed(self, result):
        report, lights, table = result
        for key, value in lights.items():
            self.set_light(key, value)
        try:
            entry = store_result(self.status_path, self.config.dsm_url, report, table)
        except OSError:
            self.note.setText("Ergebnis konnte nicht lokal gespeichert werden.")
            return
        operator_status.activate(entry)
        self.result_banner.set_text('ready' if all(value==GREEN for value in lights.values()) else 'warning','')
        self.note.setText(operator_status.active_note())
        from ..api_diagnostics.store import DiagnosticStore
        import sqlite3
        try:
            DiagnosticStore(self.settings_path.with_name("api-diagnostics.sqlite")).save(report)
        except (OSError, sqlite3.Error):
            self.note.setText(self.note.text() + " · Berichtsverlauf konnte nicht gespeichert werden.")
        self.status_updated.emit(entry)

    def job_finished(self):
        set_enabled(self.start_button, True, 'Der Prüflauf läuft bereits.')
        set_enabled(self.cancel_button, False, 'Es läuft kein abbrechbarer Prüflauf.')
        self.progress.setRange(0, 1)
        self.progress.setValue(1)
        if self.closing:
            self.close()

    def cancel(self):
        self.jobs.cancel()

    def closeEvent(self, event):
        if self.job:
            self.closing = True
            self.cancel()
            event.ignore()
            return
        event.accept()
