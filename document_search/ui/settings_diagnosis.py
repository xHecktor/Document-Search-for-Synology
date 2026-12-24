"""Automatic diagnosis and opt-in, geometry-only PDF rendering evidence."""
from datetime import datetime
from PySide6.QtCore import QObject,QTimer,QUrl
from PySide6.QtWidgets import QLabel,QTableWidgetItem,QApplication,QWidget,QHBoxLayout
from ..formatting import datetime_text, number
from ..data_paths import laboratory,acceptance
from .. import external,diagnostics
from ..tool_states import has_status
from .layout_items import clear_layout
from .kit import Section,Form,StatusLine,Button,CheckBox,NumberField,PathLabel,Hint,TableWidget

class DiagnosisShareTexts(QObject):
    pass


SYNOLOGY_PHOTOS = 'Synology Photos'
CHECKING = 'checking'
# Rows of the state section, in their order.
STATES = ('connection', 'last_search', 'dictionary', 'programs', 'updates')


def state_title(key):
    titles = {
        'connection': lambda: DiagnosisShareTexts.tr("Connection"),
        'last_search': lambda: DiagnosisShareTexts.tr("Last search"),
        'dictionary': lambda: DiagnosisShareTexts.tr("Dictionary"),
        'programs': lambda: DiagnosisShareTexts.tr("Programs"),
        'updates': lambda: DiagnosisShareTexts.tr("Updates"),
    }
    return titles[key]()


def development_summary():
    return DiagnosisShareTexts.tr("Testlauf interface, laboratory and acceptance folders, NAS check")


def attach(dialog, page):
    for _ in attach_steps(dialog,page):pass


def attach_steps(dialog, page):
    layout = page.layout()
    owner = dialog.parentWidget()
    layout.setContentsMargins(16, 16, 16, 16)
    yield
    layout.setSpacing(12)
    dialog.logging_enabled = CheckBox(DiagnosisShareTexts.tr("Local diagnosis without search texts, paths or credentials"), parent=page)
    dialog.logging_enabled.setChecked(dialog.config.diagnostic_logging)
    yield
    logging = dialog.logging_enabled
    path = str(owner.settings_store.path.parent / 'logs') if owner and hasattr(owner, 'settings_store') else ''
    dialog.logs_location = PathLabel(path, parent=page)
    yield
    status = Section(DiagnosisShareTexts.tr("State"))
    checked = Hint('')
    checked.setWordWrap(True)
    yield
    status.add_action(checked)
    layout.addWidget(status)
    form = Form()
    yield
    status.add(form)
    dialog.diagnosis_states = {}
    for key in STATES:
        value = StatusLine(CHECKING, DiagnosisShareTexts.tr("Being checked"))
        dialog.diagnosis_states[key] = value
        field = value
        if key in ('programs', 'updates'):
            button = Button(DiagnosisShareTexts.tr("Programs and updates"))
            button.clicked.connect(lambda: dialog.tabs.set_page('programs'))
            # The button shares the field, so rows without one keep the whole width for the state.
            field = QWidget()
            row = QHBoxLayout(field)
            row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(value, 1)
            row.addWidget(button)
        form.add_row(state_title(key), field)
        yield
    yield
    logs = Section(DiagnosisShareTexts.tr("Logs"))
    layout.addWidget(logs)
    errors = Section(DiagnosisShareTexts.tr("Recent errors"))
    yield
    copy = Button(DiagnosisShareTexts.tr("Share diagnosis"))
    copy.setObjectName('diagnosisShareButton')
    errors.add_action(copy)
    dialog.diagnosis_share = copy
    logs.add(errors)
    yield
    dialog.errors_table = TableWidget(0, 3, fill=2, key='diagnosis-errors')
    dialog.errors_table.setHorizontalHeaderLabels([DiagnosisShareTexts.tr("Time"), DiagnosisShareTexts.tr("Area"), DiagnosisShareTexts.tr("Message")])
    errors.add(dialog.errors_table)
    yield
    dialog.errors_empty = Hint(DiagnosisShareTexts.tr("No errors in the last 7 days."))
    errors.add(dialog.errors_empty)
    dialog.diagnosis_share_full = CheckBox(DiagnosisShareTexts.tr("Share in full (with filenames, paths and search words)"), parent=page)
    dialog.diagnosis_share_full.setObjectName('diagnosisShareFull')
    errors.add(dialog.diagnosis_share_full)
    copy.clicked.connect(lambda: share_diagnosis(dialog))
    yield
    errors.add(Hint(DiagnosisShareTexts.tr("From the log of the last 7 days. Share diagnosis copies state, errors and app version without credentials. Filenames, paths, search words, host names and user names are replaced unless you choose to share in full.")))
    logs.add(logging)
    form = Form()
    yield
    logs.add(form)
    button = Button(DiagnosisShareTexts.tr("Open folder"))
    button.clicked.connect(dialog.logs_requested.emit)
    yield
    dialog.logs_button = button
    form.add_row(DiagnosisShareTexts.tr("Logs"), dialog.logs_location, button)
    development = Section(DiagnosisShareTexts.tr("Development"), collapsible=True, expanded=False, summary=development_summary())
    yield
    layout.addWidget(development)
    development.add(Hint(development_summary()))
    form = Form()
    yield
    development.add(form)
    dialog.testlauf_enabled = CheckBox(DiagnosisShareTexts.tr("Allow the Testlauf interface"))
    dialog.testlauf_enabled.setChecked(dialog.config.testlauf_enabled)
    yield
    form.add_row(DiagnosisShareTexts.tr("Testlauf interface"), dialog.testlauf_enabled, help_text=DiagnosisShareTexts.tr("Every Testlauf needs your confirmation on screen within 60 seconds."))
    if owner is not None and hasattr(owner, '_runtime'):
        from .deferred import submit

        reset_photos = Button(DiagnosisShareTexts.tr("Rebuild Photos cache"))
        reset_status = Hint(DiagnosisShareTexts.tr("Applies to the currently active account."))
        form.add_row(SYNOLOGY_PHOTOS, reset_status, reset_photos)

        def reset_photo_indexes():
            runtime = owner._runtime
            service = runtime.service_for_account(runtime.config.account_id)
            reset_photos.setEnabled(False)

            def finish(message):
                reset_photos.setEnabled(True)
                reset_status.setText(message)

            submit(dialog, 'photos_cache_reset', service.clear_photo_indexes,
                   lambda _: finish(DiagnosisShareTexts.tr("Cache cleared. It is rebuilt when needed.")),
                   lambda _: finish(DiagnosisShareTexts.tr("The Photos cache could not be cleared.")))

        reset_photos.clicked.connect(reset_photo_indexes)
        reset_photos.setEnabled(bool(dialog.config.account_id))
        yield
    probe = Button(DiagnosisShareTexts.tr("Check current PDF …"))
    form.add_row(DiagnosisShareTexts.tr("Check preview"), Hint(DiagnosisShareTexts.tr("Compares the current PDF with pdfium and opens the result folder.")), probe)
    yield
    probe.clicked.connect(lambda: __import__('document_search.preview_probe', fromlist=['check_current']).check_current(owner))
    for title, path in ((DiagnosisShareTexts.tr("Laboratory folder"), laboratory()), (DiagnosisShareTexts.tr("Acceptance folder"), acceptance())):
        button = Button(DiagnosisShareTexts.tr("Open folder"))

        def open_folder(checked=False, path=path):
            path.mkdir(parents=True, exist_ok=True)
            external.open_url(QUrl.fromLocalFile(str(path)))
        button.clicked.connect(open_folder)
        form.add_row(title, PathLabel(str(path)), button)
        yield
    dialog.nas_check_requests = NumberField(minimum=20, maximum=1000, value=dialog.config.nas_check_requests)
    yield
    dialog.nas_check_seconds = NumberField(minimum=60, maximum=1800, value=dialog.config.nas_check_seconds)
    button = Button(DiagnosisShareTexts.tr("Check NAS …"))
    button.clicked.connect(lambda: owner.open_nas_check() if owner and hasattr(owner, 'open_nas_check') else None)
    yield
    limits = QWidget()
    row = QHBoxLayout(limits)
    row.setContentsMargins(0, 0, 0, 0)
    yield
    row.setSpacing(6)
    #: Row "At most [number] requests, [number] seconds" of the NAS check limits.
    for child in (QLabel(DiagnosisShareTexts.tr("At most")), dialog.nas_check_requests, QLabel(DiagnosisShareTexts.tr("requests,")), dialog.nas_check_seconds, QLabel(DiagnosisShareTexts.tr("seconds"))):
        row.addWidget(child)
        yield
    row.addStretch()
    yield
    form.add_row(DiagnosisShareTexts.tr("NAS check"), limits, button)
    dialog.diagnosis_result = Hint('')
    layout.addStretch()
    yield
    def refresh():
        #: %1 is the date and time of the last automatic check.
        checked.setText(DiagnosisShareTexts.tr("checked automatically · last %1").replace('%1', datetime_text(datetime.now().astimezone())))
        service = getattr(owner, 'service', None)
        manager = service.sessions() if hasattr(service, 'sessions') else None
        values = dialog.diagnosis_states
        from .main.connection import connection_presentation, session_code
        from .settings_structure import connected
        values['connection'].set_state('ready' if connected(manager) else 'warning', connection_presentation(session_code(manager)).text if manager else DiagnosisShareTexts.tr("Not signed in"))
        progress = getattr(getattr(owner, 'search_flow_part', None), 'search_progress', None)
        last = getattr(progress, 'last_successful_at', None)
        values['last_search'].set_state('ready' if last else 'neutral', DiagnosisShareTexts.tr("Successful") if last else DiagnosisShareTexts.tr("No successful search yet"), datetime_text(datetime.fromtimestamp(last)) if last else '')
        dictionary = getattr(getattr(owner, '_runtime', None), 'dictionary', None)
        from .settings_dictionaries import search_status, state_text
        values['dictionary'].set_state('ready' if dictionary and dictionary.installed() else 'neutral', state_text('ready') if dictionary and dictionary.installed() else state_text('not_loaded'), search_status(dictionary) if dictionary else '')
        tools = getattr(getattr(owner, 'tool_updates', None), 'states', {})
        from ..external_tools import NAMES
        from .theme import update_available
        failed = [NAMES.get(key, key.title()) for key, info in tools.items() if info.installed is False or has_status(info, 'error')]
        updates = [key for key, info in tools.items() if update_available(info)]
        values['programs'].set_state('error' if failed else 'ready', DiagnosisShareTexts.tr("%n error(s)", '', len(failed)) if failed else state_text('ready'), ', '.join(failed))
        #: %1 counts the available updates.
        values['updates'].set_state('warning' if updates else 'neutral', DiagnosisShareTexts.tr("%1 available").replace('%1', str(len(updates))) if updates else DiagnosisShareTexts.tr("No confirmed update"))
        rows = [friendly_error(entry) for entry in diagnostics.recent_errors()]
        dialog.errors_table.setRowCount(len(rows))
        for row, entry in enumerate(rows):
            for col, value in enumerate(entry):
                dialog.errors_table.setItem(row, col, QTableWidgetItem(str(value)))
        dialog.errors_table.setVisible(bool(rows))
        dialog.errors_empty.setVisible(not rows)
        dialog.errors_table.setFixedHeight(dialog.errors_table.horizontalHeader().height() + max(1, min(10, len(rows))) * 32 + 2 * dialog.errors_table.frameWidth())
    refresh()
    timer = QTimer(dialog)
    yield
    timer.setInterval(2000)
    timer.timeout.connect(lambda: refresh() if dialog.isVisible() else None)
    timer.start()
    yield
    dialog.diagnosis_timer = timer
    dialog.refresh_diagnosis = refresh
    yield


def share_diagnosis(dialog):
    """"Share diagnosis": cleaned up to the clipboard; in full only by choice, which is reset afterwards."""
    full = dialog.diagnosis_share_full.isChecked()
    text = share_report(dialog, full)
    QApplication.clipboard().setText(text)
    dialog.diagnosis_share_full.setChecked(False)
    dialog.diagnosis_shared = text
    return text


def share_report(dialog, full=False):
    from ..api_diagnostics.privacy import share_text
    #: First line of the shared diagnosis; %1 is the app version.
    lines = [DiagnosisShareTexts.tr("App version: %1").replace('%1', __import__('document_search').__version__)]
    for key, value in dialog.diagnosis_states.items():
        detail = value.detail.text()
        lines.append(state_title(key) + ': ' + value.word.text() + (' · ' + detail if detail else ''))
    table = dialog.errors_table
    for row in range(table.rowCount()):
        lines.append('\t'.join(table.item(row, col).text() if table.item(row, col) else '' for col in range(3)))
    return share_text('\n'.join(lines), full=full, **share_context(dialog.parentWidget(), getattr(dialog, 'config', None)))


def share_context(owner, config=None):
    """Known users, hosts and search words of this device for the clean-up."""
    import getpass, os
    from urllib.parse import urlsplit
    config = config or getattr(owner, 'config', None)
    users = [getattr(config, 'username', ''), os.environ.get('USERNAME', ''), os.environ.get('USER', '')]
    try:
        users.append(getpass.getuser())
    except (OSError, KeyError, ImportError):
        pass
    hosts = []
    for url in (getattr(config, 'dsm_url', ''), *(getattr(account, 'dsm_url', '') for account in getattr(config, 'accounts', ()) or ())):
        try:
            hosts.append(urlsplit(str(url or '')).hostname or '')
        except ValueError:
            pass
    words = []
    field = getattr(owner, 'search_input', None)
    if field is not None and hasattr(field, 'text'):
        words.append(field.text())
    history = getattr(owner, 'search_history', None)
    try:
        entries = history.entries() if history is not None else []
    except (OSError, ValueError, TypeError):
        entries = []

    def collect(value, depth=0):
        if depth > 6:
            return
        if isinstance(value, str):
            words.append(value)
        elif isinstance(value, dict):
            for key, item in value.items():
                if key not in ('schema', 'created_at', 'mode', 'kind'):
                    collect(item, depth + 1)
        elif isinstance(value, (list, tuple)):
            for item in value[:50]:
                collect(item, depth + 1)

    for entry in entries[:200]:
        if isinstance(entry, dict):
            collect({key: entry.get(key) for key in ('legacy_text', 'nas_query')})
    return dict(users=users, hosts=hosts, words=words)


AREAS = {
    'programs': lambda: DiagnosisShareTexts.tr("Programs"),
    'search': lambda: DiagnosisShareTexts.tr("Search"),
    'connection': lambda: DiagnosisShareTexts.tr("Connection"),
    'dictionary': lambda: DiagnosisShareTexts.tr("Dictionary"),
    'preview': lambda: DiagnosisShareTexts.tr("Preview"),
    'app': lambda: DiagnosisShareTexts.tr("App"),
}
# Error kinds of the diagnostics log: area key and message.
KINDS = {
    'tool_install': ('programs', lambda: DiagnosisShareTexts.tr("Program installation failed. Open the log.")),
    'ghostscript_install': ('programs', lambda: DiagnosisShareTexts.tr("Ghostscript installation failed. Check the signature and the log.")),
    'dictionary_download': ('dictionary', lambda: DiagnosisShareTexts.tr("The dictionary could not be loaded.")),
    'search': ('search', lambda: DiagnosisShareTexts.tr("Search request failed. Check the connection and the log.")),
    'pdf_render': ('preview', lambda: DiagnosisShareTexts.tr("The PDF preview could not be rendered.")),
    'connection': ('connection', lambda: DiagnosisShareTexts.tr("The connection could not be confirmed.")),
    'session_check': ('connection', lambda: DiagnosisShareTexts.tr("The session could not be confirmed.")),
}
# Areas stored in German by earlier versions in the diagnostics log.
OLD_AREAS = {'Programme': 'programs', 'Suche': 'search', 'Verbindung': 'connection', 'Wörterbuch': 'dictionary',
             'Vorschau': 'preview'}


def area_text(area):
    """An area key or a stored area name, as shown in the error list."""
    key = OLD_AREAS.get(area, area)
    return AREAS[key]() if key in AREAS else area


def recorded_reason(reason):
    """Display text of a reason the diagnostics log records in German."""
    texts = {
        'Voraussetzung oder Anfrage konnte nicht bestätigt werden.': DiagnosisShareTexts.tr("A requirement or request could not be confirmed."),
        'Netzwerk- oder Dateizugriff fehlgeschlagen.': DiagnosisShareTexts.tr("Network or file access failed."),
        'Ungültiger Wert bei der Darstellung': DiagnosisShareTexts.tr("Invalid value while drawing"),
        'Unpassender Datentyp bei der Darstellung': DiagnosisShareTexts.tr("Wrong data type while drawing"),
        'Erwarteter Wert fehlt': DiagnosisShareTexts.tr("Expected value is missing"),
        'Ungültiger Zellindex': DiagnosisShareTexts.tr("Invalid cell index"),
        'Dateizugriff fehlgeschlagen': DiagnosisShareTexts.tr("File access failed"),
        'Unerwarteter Fehler in der Oberfläche': DiagnosisShareTexts.tr("Unexpected error in the interface"),
    }
    return texts.get(reason, reason)


def friendly_error(entry):
    """(time, area, message) of a diagnostics entry, in the interface language; called when shown."""
    if isinstance(entry, dict):
        stamp = entry['stamp']
        if isinstance(stamp, datetime):
            stamp = datetime_text(stamp, with_year=False)
        kind = entry.get('kind', 'App')
        exception = entry.get('exception', '')
        if entry.get('reason'):
            area = entry.get('area') or {'tool_install': 'programs', 'search': 'search', 'session_check': 'connection'}.get(
                kind, kind if kind in ('Ghostscript', 'Programme') else 'app')
            message = (entry.get('state', '') + ': ' if entry.get('state') else '') + recorded_reason(entry['reason'])
            if entry.get('http_status'):
                message += ' (HTTP ' + str(entry['http_status']) + ')'
            if entry.get('count', 1) > 1:
                message += ' · ' + number(entry['count']) + ' ×'
            return stamp, area_text(area), message
    else:
        stamp, kind, exception = entry
    if kind in KINDS:
        area, message = KINDS[kind]
        return stamp, area_text(area), message()
    if exception in ('ConfigurationError', 'TransportError', 'TimeoutError', 'ConnectionError'):
        return stamp, area_text('app'), DiagnosisShareTexts.tr("Requirement or request failed. Open the log.")
    return stamp, area_text('app'), DiagnosisShareTexts.tr("Unexpected error (open the log)")
