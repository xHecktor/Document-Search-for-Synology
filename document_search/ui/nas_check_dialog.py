""""NAS prüfen …": one button for users, developer tools behind a setting (3.9)."""
from .kit import Button, ProgressBar, TextField
from .kit import Form, Section, Hint, StatusLine, Banner, ButtonRow
from .dialog_kit import dialog_layout

from .theme import set_enabled

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QDialog, QLabel, QVBoxLayout, QWidget


from ..api_diagnostics.nas_check import AREAS, GREEN, YELLOW, RED, GREY, run_check, store_result
from ..search import operator_status
from .diagnostic_jobs import DiagnosticJobs, error_text


class NasCheckTexts(QObject):
    pass


def light_text(value):
    """Meaning of a traffic light value."""
    texts = {
        GREEN: lambda: NasCheckTexts.tr("OK"),
        YELLOW: lambda: NasCheckTexts.tr("partly checked or open"),
        RED: lambda: NasCheckTexts.tr("error or contradiction"),
        GREY: lambda: NasCheckTexts.tr("not checked"),
    }
    return texts[value]()


def area_label(key, label=""):
    """Name of a check area; ``label`` is the fallback for an unknown area."""
    texts = {
        "connection": lambda: NasCheckTexts.tr("Connection"),
        "count": lambda: NasCheckTexts.tr("Result count"),
        "pagination": lambda: NasCheckTexts.tr("Pagination to the end"),
        "filters": lambda: NasCheckTexts.tr("Open filter combinations"),
    }
    return texts[key]() if key in texts else label


class NasCheckDialog(QDialog):
    status_updated = Signal(object)

    from .latency import measured_open

    @measured_open('nas_pruefung')
    def __init__(self, service, settings_path, config, parent=None, keyword=""):
        super().__init__(parent)
        self.service, self.settings_path, self.config = service, settings_path, config
        self.status_path = settings_path.with_name("operator-status.json")
        self.setWindowTitle(NasCheckTexts.tr("Check NAS"))
        self.resize(720, 520)
        self.jobs = DiagnosticJobs(self)
        self.jobs.progress.connect(self.update_progress)
        self.jobs.completed.connect(self.completed)
        self.jobs.failed.connect(lambda key:self.result_banner.set_text(kind='error',text=error_text(key)))
        self.jobs.settled.connect(self.job_finished)
        self.closing = False
        layout=dialog_layout(self)
        self.result_banner=Banner(kind="info",text=operator_status.active_note());self.note=self.result_banner.text
        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(0,0,0,0)
        page_layout.addWidget(self.result_banner)
        layout.addWidget(page,1)
        intro = Hint(NasCheckTexts.tr(
            "Checks the connection, search function, result retrieval, result count and search filters including OR groups. The check only reads data and changes no files. If the sign-in is missing, first open the connection status in the main window."))
        intro.setWordWrap(True)
        page_layout.addWidget(intro)
        form = Form()
        self.keyword = TextField(keyword)
        #: The example is a search word that exists on many NAS.
        self.keyword.setPlaceholderText(NasCheckTexts.tr("Known search word, e.g. vacation"))
        form.add_row(NasCheckTexts.tr("Search word"), self.keyword)
        section=Section(NasCheckTexts.tr("Check job"));section.add(form);page_layout.addWidget(section)
        settings_hint=QLabel(NasCheckTexts.tr("Technical limits: Settings → Diagnostics and development."))
        settings_hint.setWordWrap(True);page_layout.addWidget(settings_hint)
        self.lights={};self.status_lines={};steps=Section(NasCheckTexts.tr("Check steps"));page_layout.addWidget(steps)
        for key,label,tests in AREAS:
            label=area_label(key,label)
            line=StatusLine(state='neutral',word=label,detail=light_text(GREY));steps.add(line);self.status_lines[key]=line
            self.lights[key]=(line.dot,line.detail,label)
            self.set_light(key,GREY)
        self.progress = ProgressBar()
        self.progress.hide()
        page_layout.addWidget(self.progress)
        page_layout.addStretch()
        buttons=[]
        self.start_button = Button(NasCheckTexts.tr("Start check"),primary=True)
        self.start_button.set_primary(True)
        self.start_button.clicked.connect(self.start)
        self.cancel_button = Button(NasCheckTexts.tr("Cancel"))
        set_enabled(self.cancel_button, False, NasCheckTexts.tr("No cancellable check is running."))
        self.cancel_button.clicked.connect(self.cancel)
        layout.addWidget(ButtonRow([self.cancel_button,self.start_button]))
        self.developer = None

    def set_light(self, key, value):
        state={GREEN:'ready',YELLOW:'warning',RED:'error',GREY:'neutral'}[value]
        line=self.status_lines[key];line.set_state(state,self.lights[key][2],light_text(value))

    def start(self):
        if self.job:
            return
        if self.service.sessions().trial_active:
            self.note.setText(NasCheckTexts.tr("A controlled session measurement is running; do not start a competing NAS check until it ends."))
            return
        keyword = self.keyword.text().strip()
        if not keyword:
            self.note.setText(NasCheckTexts.tr("Enter a known search word; without a search word the NAS does not answer."))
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
        set_enabled(self.start_button, False, NasCheckTexts.tr("The check is already running."))
        set_enabled(self.cancel_button, True, NasCheckTexts.tr("No cancellable check is running."))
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
            self.note.setText(NasCheckTexts.tr("The result could not be saved locally."))
            return
        operator_status.activate(entry)
        self.result_banner.set_text(kind='ready' if all(value==GREEN for value in lights.values()) else 'warning',text='')
        self.note.setText(operator_status.active_note())
        from ..api_diagnostics.store import DiagnosticStore
        import sqlite3
        try:
            DiagnosticStore(self.settings_path.with_name("api-diagnostics.sqlite")).save(report)
        except (OSError, sqlite3.Error):
            #: %1 status of the check.
            self.note.setText(NasCheckTexts.tr("%1 · The report history could not be saved.").replace("%1", self.note.text()))
        self.status_updated.emit(entry)

    def job_finished(self):
        set_enabled(self.start_button, True, NasCheckTexts.tr("The check is already running."))
        set_enabled(self.cancel_button, False, NasCheckTexts.tr("No cancellable check is running."))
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
