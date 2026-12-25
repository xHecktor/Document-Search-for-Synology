"""Lazy settings pages; unvisited values remain in the configuration model."""
from ..formatting import datetime_text
from .kit import ScrollPane
from .kit import ProgressBar, TextView
from PySide6.QtCore import QObject, Qt
from shiboken6 import isValid
from PySide6.QtWidgets import QWidget,QVBoxLayout,QLabel,QScrollArea,QSizePolicy,QFileDialog
from .kit import Form, Section, Button, TextField, Hint, LimitField, MatrixForm, Section as KitSection, tokens
from .theme import set_enabled
from .settings_structure import refresh_connection
from ..config.settings import FILE_LIMIT_DEFAULTS, FILE_LIMIT_PAIRS

SYNOLOGY_PHOTOS = 'Synology Photos'
# Status line states and map providers are keys and product names, not translated.
NEUTRAL, CHECKING = 'neutral', 'checking'
MAP_PROVIDERS = (('OpenStreetMap', 'osm'), ('Google Maps', 'google'))

ATTRIBUTE_PAGES={'url': 'connection', 'username': 'connection', 'keep_connection': 'connection', 'ca': 'connection', 'connection_timer': 'connection', 'connection_status': 'connection', 'mappings': 'storage', 'local_locations': 'storage', 'inventory_snapshot': 'storage', 'storage_loading': 'storage', 'storage_error': 'storage', 'storage_empty': 'storage', 'mapping_actions': 'storage', 'suggestions_status': 'storage', 'include_drive_shared': 'search', 'drive_status': 'search', 'drive_web_url': 'connection', 'doubleclick_action': 'files', 'download_keep_days': 'files', 'download_cache_mb': 'files', 'download_directory': 'files', 'history_enabled': 'search', 'history_limit': 'search', 'history_days': 'search', 'dictionary_status': 'search', 'dictionary_load': 'search', '_refresh_dictionary': 'search', 'remembered_count': 'search', 'remembered_reset': 'search', 'ocr_engine': 'processing', 'ocr_languages': 'processing', 'ocr_default_mode': 'processing', 'ocr_mode_help': 'processing', 'ocr_rotate_pages': 'processing', 'ocr_deskew': 'processing', 'ocr_pdfa': 'processing', 'ocr_option_status': 'processing', 'placement': 'processing', 'processing_tasks': 'processing', 'external_ocr_directory': 'processing', 'external_ocr_structure': 'processing', 'external_ocr_result_directory': 'processing', 'external_ocr_patterns': 'processing', 'pdf_audit_cache_limit': 'processing', 'audit_cache_status': 'processing', 'processing_advanced': 'processing', 'processing_advanced_button': 'processing', 'program_paths': 'programs', 'path_status': 'processing', 'draft_program_states': 'processing', 'ocr_tessdata': 'processing', 'tessdata_status': 'processing', 'abbyy_hotfolder_input': 'processing', 'abbyy_hotfolder_output': 'processing', 'office_status': 'processing', 'office_install_button': 'processing', 'ocr_fallback': 'processing', 'abbyy_page_reserve': 'processing', 'ocr_max_mb': 'processing', 'ocr_timeout_seconds': 'processing', 'ocr_parallel': 'processing', 'ocr_system_label': 'processing', 'ocr_parallel_help': 'processing', 'ocr_duration': 'processing', 'ocr_status': 'processing', 'extra_components': 'programs', 'app_preferences': 'programs', 'check_updates_on_start': 'programs', 'update_check_button': 'programs', 'app_links': 'programs', 'release': 'programs', 'desktop_button': 'programs', 'repository_link': 'programs', 'licenses_link': 'programs', 'github_token': 'programs', 'timeout': 'connection', 'load_step': 'search', 'logging_enabled': 'diagnosis', 'logs_button': 'diagnosis', 'logs_location': 'diagnosis', 'download_destination': 'files', 'preview_local_mb': 'files', 'preview_smb_mb': 'files', 'logout_on_exit': 'connection', 'credentials': 'connection', 'login_status': 'connection', 'session_measure_status': 'connection', 'components': 'programs', 'notes': 'programs', 'update_status': 'programs', 'status': 'programs', 'check': 'programs', 'install': 'programs', 'program_settings': 'programs', 'nas_check_requests': 'diagnosis', 'nas_check_seconds': 'diagnosis', 'test_run_enabled': 'diagnosis', 'diagnosis_states': 'diagnosis', 'errors_table': 'diagnosis', 'refresh_diagnosis': 'diagnosis'}

ATTRIBUTE_PAGES.update({field:'programs' for field in ('office','ocr_executable','tesseract_executable','ghostscript_executable','ocr_tessdata','paddle_runtime','abbyy_executable','abbyy_hotfolder_executable','abbyy_hotfolder_input','abbyy_hotfolder_output')})
ATTRIBUTE_PAGES.update({field:'programs' for field in ('tessdata_status','office_status','office_install_button')})
ATTRIBUTE_PAGES['external_ocr_recursive']='processing'
ATTRIBUTE_PAGES.update({field: 'files' for field in FILE_LIMIT_DEFAULTS})
ATTRIBUTE_PAGES['preview_information']='files'
ATTRIBUTE_PAGES['dsm_browser']='connection'
ATTRIBUTE_PAGES['nas_devices']='connection'
ATTRIBUTE_PAGES['remember_related_choices'] = 'search'
ATTRIBUTE_PAGES['spelling_enabled'] = 'search'
ATTRIBUTE_PAGES['name_spellings'] = 'search'
ATTRIBUTE_PAGES['content_spellings'] = 'search'
ATTRIBUTE_PAGES['ui_language'] = 'general'
ATTRIBUTE_PAGES.update({field: 'photos' for field in (
    'photos_personal', 'photos_shared', 'photos_pair_raw', 'photos_filename_date', 'photos_map_provider', 'photos_tile_url', 'photos_tile_contact',
    'photos_infer_place', 'photos_infer_share', 'photos_infer_days',
    'photos_show_tags', 'photos_show_people', 'photos_show_places', 'photos_show_concepts', 'photos_show_albums',
)})

PAGE_KEYS=('general','connection','accounts','storage','search','photos','files','processing','programs','diagnosis')


class SettingsLanguageTexts(QObject):
    pass


def page_title(key):
    titles={
        'general':lambda:SettingsLanguageTexts.tr("General"),
        'connection':lambda:SettingsLanguageTexts.tr("Connection"),
        'accounts':lambda:SettingsLanguageTexts.tr("Accounts"),
        'storage':lambda:SettingsLanguageTexts.tr("Storage locations"),
        'search':lambda:SettingsLanguageTexts.tr("Search"),
        #: Settings page of Synology Photos; the product name may stay.
        'photos':lambda:SettingsLanguageTexts.tr("Photos"),
        'files':lambda:SettingsLanguageTexts.tr("Files and downloads"),
        'processing':lambda:SettingsLanguageTexts.tr("Document processing"),
        'programs':lambda:SettingsLanguageTexts.tr("Programs and updates"),
        'diagnosis':lambda:SettingsLanguageTexts.tr("Diagnosis and development"),
    }
    return titles[key]()


def pages():
    return tuple((key,page_title(key)) for key in PAGE_KEYS)


def initialize(dialog):
    dialog._built_pages=set();dialog._page_hosts={};dialog._building_page=None;dialog._page_builders={};dialog._page_pending=set();dialog._page_errors={};dialog._stepwise=set()
    for key,label in pages():
        host=QWidget();host.setProperty('pageKey',key)
        dialog._page_hosts[key]=host;dialog.tabs.addTab(host,label)
    dialog.tabs.page_requested.connect(lambda key:request_page(dialog,key))
    if not dialog._defer_build:ensure_page(dialog,pages()[0][0])

def ensure_host(dialog,key):
    host=dialog._page_hosts[key]
    if isinstance(host,ScrollPane):return host
    replacement=ScrollPane(surface='window');replacement.setFrameShape(QScrollArea.Shape.NoFrame)
    body=QWidget();QVBoxLayout(body);replacement.setWidget(body);replacement.setProperty('pageKey',key)
    body.hide()
    stack=dialog.tabs.stack;index=stack.indexOf(host);current=stack.currentWidget() is host
    stack.removeWidget(host);stack.insertWidget(index,replacement)
    if current:stack.setCurrentWidget(replacement)
    dialog._page_hosts[key]=replacement;host.hide();host.deleteLater()
    return replacement


def bind_dirty(dialog,host):
    for _ in bind_dirty_steps(dialog,host):pass

def bind_dirty_steps(dialog,host):
    for widget in host.findChildren(QWidget):
        if not isValid(widget):continue
        if widget.property('settingsTransient'):continue
        if widget.property('dirtyBound'):continue
        for name in ('textChanged','valueChanged','currentIndexChanged','toggled','itemChanged'):
            signal=getattr(widget,name,None)
            if signal is not None:signal.connect(dialog.update_dirty);widget.setProperty('dirtyBound',True);break
        yield


def show_finished_page(host):
    body=host.widget();body.show()
    layout=body.layout()
    layout.setContentsMargins(*([tokens.SPACE_XL]*4));layout.setSpacing(tokens.SPACE_L)
    layout.setProperty('marginMode','kit');layout.setProperty('spacingMode','inherited')
    spacers=[layout.takeAt(i) for i in reversed(range(layout.count())) if layout.itemAt(i).spacerItem() is not None]
    for item in reversed(spacers):layout.addItem(item)
    loading=host.__dict__.get('_loading')
    if loading:loading.hide()
    from .splitter_metrics import watch_splitters
    watch_splitters(host)
    from PySide6.QtWidgets import QApplication
    routing=getattr(QApplication.instance(),'_sds_wheel_routing',None)
    if routing:routing.register_tree(host)


def show_failed_page(host):
    loading=host.__dict__.get('_loading')
    if loading:
        loading.setText(SettingsLanguageTexts.tr("This page could not be loaded. Close the settings and open them again."))
        loading.set_tone('error');loading.show()


def current_step(builder):
    """Function and line where a page builder waits, for the log."""
    while getattr(builder,'gi_yieldfrom',None) is not None:builder=builder.gi_yieldfrom
    frame=getattr(builder,'gi_frame',None)
    return frame.f_code.co_name+':'+str(frame.f_lineno) if frame else 'complete'


def advance_page(dialog,key):
    import inspect,time
    from .latency import _opening
    from ..diagnostics import event
    ensure_host(dialog,key)
    previous=dialog._building_page;ready=dialog._dirty_ready
    dialog._building_page=key;dialog._dirty_ready=False
    tasks=[];token=_opening.set(tasks);started=time.perf_counter()
    complete=False
    try:
        if key not in dialog._page_builders:
            builder=globals()['build_'+key](dialog)
            def steps(builder=builder):
                if inspect.isgenerator(builder):yield from builder
                yield from bind_dirty_steps(dialog,dialog._page_hosts[key])
            dialog._page_builders[key]=steps()
        try:next(dialog._page_builders[key])
        except StopIteration:
            complete=True;dialog._built_pages.add(key)
            show_finished_page(dialog._page_hosts[key])
            dialog.page_ready.emit(key)
    except Exception as error:
        dialog._built_pages.discard(key)
        dialog._page_errors[key]=error
        from ..diagnostics import failure
        failure('settings_page',error,name=key)
        show_failed_page(dialog._page_hosts[key])
        raise
    finally:
        _opening.reset(token);dialog._building_page=previous;dialog._dirty_ready=ready
        measurement=dialog.__dict__.get('_open_measurement')
        page_measurement=dialog._page_hosts[key].viewport().__dict__.get('_open_measurement')
        if complete and page_measurement:page_measurement.done('page:'+key)
        for task in tasks:
            for meter in (measurement,page_measurement):
                if meter and not meter.reported:meter.track(task)
        if complete and measurement:measurement.done('page:'+key)
        phase=current_step(dialog._page_builders.get(key))
        elapsed=round((time.perf_counter()-started)*1000,2)
        # Keep acceptance reports and the rotating log available for real errors.
        if elapsed>50:event('ui_prepare',name=key,phase=phase,elapsed_ms=elapsed)
    return complete


def ensure_page(dialog,key):
    if key in dialog._page_errors:raise dialog._page_errors[key]
    if key in dialog._built_pages or dialog._building_page==key:return
    while not advance_page(dialog,key):pass
    if dialog._dirty_ready:dialog.update_dirty()


def builds_in_steps(dialog,key):
    """A click shows the frame at once and the contents follow; a hidden dialog is built completely.

    Only the dialog of the application (``defer_build``); without it a page is complete when ``set_page`` returns."""
    return (dialog._defer_build and dialog.isVisible() and bool(key) and key not in dialog._built_pages and key not in dialog._page_errors
            and dialog._building_page is None)


def request_page(dialog,key):
    if not key or key in dialog._built_pages:return
    if builds_in_steps(dialog,key):build_visible(dialog,key)
    else:ensure_page(dialog,key)


def build_visible(dialog,key):
    """Build the page the user looks at: no waiting for idle time, but events are handled between the steps."""
    from PySide6.QtCore import QTimer
    import time
    host=ensure_host(dialog,key)
    if '_loading' not in host.__dict__:
        from .deferred_dialog import loading_hint
        host._loading=loading_hint(host)
        host._loading.move(tokens.SPACE_XL,tokens.SPACE_XL);host._loading.adjustSize();host._loading.show()
    if key in dialog._stepwise:return
    dialog._stepwise.add(key)
    def tick():
        if (key in dialog._built_pages or key in dialog._page_errors or key not in dialog._stepwise
                or getattr(dialog.parentWidget(),'closing',False)):return
        if not dialog.isVisible() or dialog.tabs.stack.currentWidget() is not dialog._page_hosts[key]:
            # The user went on; the rest is built when the application is idle.
            dialog._stepwise.discard(key);schedule_page(dialog,key,track_opening=False);return
        started=time.monotonic();complete=advance_page(dialog,key)
        while not complete and time.monotonic()-started<.008:complete=advance_page(dialog,key)
        if complete:dialog.update_dirty()
        else:QTimer.singleShot(0,dialog,tick)
    from .main.search_preload import preload_settings,settings_modules_missing
    tasks=getattr(dialog.parentWidget(),'_tasks',None)
    if tasks is not None and settings_modules_missing():
        preload_settings(tasks,lambda:QTimer.singleShot(0,dialog,tick) if isValid(dialog) else None)
    else:QTimer.singleShot(0,dialog,tick)


def window_busy(owner):
    """The main window works on a search or the user is typing."""
    import time
    activity=getattr(owner,'activity',None)
    return bool(getattr(owner,'jobs',None) or getattr(owner,'prefetch_pending',False)
                or activity is not None and time.monotonic()-activity.last_input_at<.35)


def schedule_page(dialog,key,*,track_opening=True):
    if key in dialog._built_pages or key in dialog._page_pending:return
    from PySide6.QtCore import QTimer
    import time
    ensure_host(dialog,key)
    dialog._page_pending.add(key)
    measurement=dialog.__dict__.get('_open_measurement') if track_opening else None
    if measurement and not measurement.reported:measurement.pending.add('page:'+key)
    def tick():
        dialog._page_pending.discard(key)
        owner=dialog.parentWidget()
        if getattr(owner,'closing',False):return
        if key in dialog._built_pages or key in dialog._page_errors:return
        visible_search = key == 'search' and dialog.isVisible() and dialog.tabs.stack.currentWidget() is dialog._page_hosts[key]
        if not visible_search and window_busy(owner):
            dialog._page_pending.add(key);QTimer.singleShot(50,dialog,tick);return
        # Positive timer intervals leave native input and debounce timers time
        # to run. Batch tiny bookkeeping yields within a short idle slice.
        started=time.monotonic();complete=advance_page(dialog,key)
        while not complete and time.monotonic()-started<.008:
            complete=advance_page(dialog,key)
        if not complete:
            dialog._page_pending.add(key);QTimer.singleShot(10,dialog,tick)
        else:
            dialog.update_dirty()
            if measurement:measurement.done('page:'+key)
            if dialog.__dict__.get('_prebuild_requested'):
                start_background(dialog)
    QTimer.singleShot(10,dialog,tick)


def start_background(dialog):
    dialog._prebuild_requested = True
    if dialog._page_pending:return
    keys=[key for key,_ in pages()] if dialog._defer_build else ['processing']
    key=next((key for key in keys if key not in dialog._built_pages and key not in dialog._page_errors),None)
    if key:schedule_page(dialog,key)


def language_options():
    """Labels and values of the interface language, for the settings and the Help menu."""
    return [(SettingsLanguageTexts.tr("Automatic"), "auto"), ("English", "en"), ("Deutsch", "de")]


def confirm_language_restart(parent):
    """Question of the Help menu; the settings show the same text below the field."""
    from .message_dialog import MessageDialog, StandardButton

    dialog = MessageDialog(
        parent, SettingsLanguageTexts.tr("Language"),
        SettingsLanguageTexts.tr("When the language changes, the app restarts after saving and restores your search."),
        StandardButton.Yes | StandardButton.Cancel, StandardButton.Yes,
        captions={StandardButton.Yes: SettingsLanguageTexts.tr("Restart now")})
    dialog.setObjectName("languageRestartDialog")
    dialog.exec()
    chosen = dialog.chosen
    dialog.deleteLater()
    return chosen == StandardButton.Yes


def build_general(dialog):
    layout = dialog._page_hosts["general"].widget().layout()
    section = Section(SettingsLanguageTexts.tr("Interface"))
    layout.addWidget(section)
    form = section.add(Form())
    dialog.ui_language = dialog.choice(language_options(), dialog.config.ui_language)
    dialog.ui_language.setObjectName("uiLanguageChoice")
    dialog.restart_language_button = Button(SettingsLanguageTexts.tr("Restart now"))
    dialog.restart_language_button.setObjectName("restartLanguageButton")
    dialog.restart_language_button.clicked.connect(lambda: dialog.save(restart=True))
    form.add_row(SettingsLanguageTexts.tr("Language"), dialog.ui_language, dialog.restart_language_button,
                 help_text=SettingsLanguageTexts.tr("When the language changes, the app restarts after saving and restores your search."))
    layout.addStretch()


def build_connection(dialog):
    from .kit import CheckGroup, StatusLine
    from PySide6.QtCore import QTimer
    layout=dialog._page_hosts['connection'].widget().layout()
    general = Section(SettingsLanguageTexts.tr("Applies to all NAS and accounts"))
    layout.addWidget(general)
    form = general.add(Form())
    dialog.url=TextField(dialog.config.dsm_url)
    dialog.connection_status=Hint(SettingsLanguageTexts.tr("The connection is checked automatically after the address changes."))
    yield
    dialog.connection_timer=QTimer(dialog);dialog.connection_timer.setSingleShot(True);dialog.connection_timer.setInterval(500)
    dialog.url.textChanged.connect(lambda:dialog.connection_timer.start())
    dialog.username=TextField(dialog.config.username)
    dialog.username.hide()
    owner=dialog.parentWidget()
    dialog.login_status=Hint(owner.connection_button.text() if owner is not None and hasattr(owner,'connection_button') else SettingsLanguageTexts.tr("Not signed in"))
    dialog.login_status.hide()
    yield
    from ..drive.browser_profiles import BROWSER_NAMES, installed_browsers

    available = installed_browsers()
    options = [(SettingsLanguageTexts.tr("Windows default"), 'windows')]
    options.extend((name, key) for key, name in BROWSER_NAMES.items() if key in available)
    if dialog.config.dsm_browser not in ('windows', *available):
        key = dialog.config.dsm_browser
        #: %1 is the name of a browser that is no longer installed.
        options.append((SettingsLanguageTexts.tr("%1 (not installed)").replace('%1', BROWSER_NAMES[key]), key))
    dialog.dsm_browser = dialog.choice(options, dialog.config.dsm_browser)
    form.add_row(SettingsLanguageTexts.tr("Browser for DSM and File Station"), dialog.dsm_browser)
    yield
    dialog.keep_connection = dialog.make_check(SettingsLanguageTexts.tr("Keep sessions open while in use"),
                                                dialog.config.keep_connection)
    dialog.logout_on_exit = dialog.make_check(SettingsLanguageTexts.tr("Sign out of all NAS on exit"),
                                               dialog.config.logout_on_exit)
    form.add_row(SettingsLanguageTexts.tr("Session"), CheckGroup([dialog.keep_connection, dialog.logout_on_exit]),
                 help_text=SettingsLanguageTexts.tr("If a session expires anyway, the app switches keeping it open off and names the reason. New attempt after the next DSM update."))
    manager = owner.service.sessions() if owner is not None and hasattr(getattr(owner, 'service', None), 'sessions') else None
    if manager:
        dialog.keep_connection.toggled.connect(lambda checked: manager.retry_keepalive() if checked else None)
    dialog.session_measure_status = StatusLine(NEUTRAL, SettingsLanguageTexts.tr("Not measured yet"))
    form.add_row(SettingsLanguageTexts.tr("Measurement"), dialog.session_measure_status)
    yield
    advanced=Section(SettingsLanguageTexts.tr("Advanced"),collapsible=True,expanded=False,summary=SettingsLanguageTexts.tr("CA file and network timeout"));advanced_form=Form();advanced.add(advanced_form)
    yield
    dialog.ca=TextField(dialog.config.ca_bundle);advanced_form.add_row(SettingsLanguageTexts.tr("Own CA file (optional, PEM)"),dialog.ca)
    dialog.drive_web_url=TextField(dialog.config.drive_web_url)
    yield
    dialog.timeout=dialog.number(dialog.config.timeout_seconds,1,30);advanced_form.add_row(SettingsLanguageTexts.tr("Network timeout"),dialog.timeout)
    from .settings_nas import NasSettings

    dialog.nas_devices = NasSettings(dialog, layout, advanced)
    dialog.connection_timer.timeout.connect(dialog.nas_devices.check)
    refresh_connection(dialog)
    from .credential_panel import CredentialPanel

    dialog.credentials = CredentialPanel(dialog, deferred=True,
                                         orphan_only=owner is not None and hasattr(owner, '_runtime'))
    dialog.credentials.hide()
    for _ in dialog.credentials.build_steps():
        yield
    layout.addWidget(dialog.credentials)
    dialog.credentials.show()
    dialog.credentials.reload()
    layout.addStretch()

def build_accounts(dialog):
    from .settings_accounts import AccountSettings

    dialog.account_settings = AccountSettings(dialog, dialog._page_hosts['accounts'].widget().layout())


def build_storage(dialog):
    host = dialog._page_hosts['storage'].widget()
    layout = host.layout()
    card = KitSection(SettingsLanguageTexts.tr("Assignments"), parent=host)
    layout.addWidget(card)
    dialog.paths_page(intro=False, layout=card.content)
    yield
    layout.setAlignment(Qt.AlignmentFlag.AlignTop)
    from .settings_storage_accounts import StorageAccounts

    dialog.storage_accounts = StorageAccounts(dialog, layout, card)

    yield

    from ..drive.account_bindings import Bindings
    from .kit import Hint, StatusLine
    # hidden-adapter: the detection text stays readable for diagnosis; the bindings are
    # in the "Windows sign-ins" block instead of a row of their own.
    dialog.account_binding_status = Hint(Bindings().description(), dialog)
    dialog.account_binding_status.hide()
    dialog.windows_loading=StatusLine(CHECKING,SettingsLanguageTexts.tr("Reading Windows connections …"));layout.addWidget(dialog.windows_loading)
    dialog.windows_progress=ProgressBar();dialog.windows_progress.setRange(0,0);layout.addWidget(dialog.windows_progress)
    dialog.windows_loading.hide();dialog.windows_progress.hide()
    owner=dialog.parentWidget()
    if owner and hasattr(owner,'storage'):
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0,dialog,owner.storage.read_windows)

def build_search(dialog):
    from .settings_search import build_load_controls
    build_load_controls(dialog)
    from .settings_search import attach_steps
    yield from attach_steps(dialog)

def set_file_limits(dialog, values):
    for _, opening in FILE_LIMIT_PAIRS:
        getattr(dialog, opening).set_limit(values[opening])
    for preview in ('preview_local_mb', *(key for key, _ in FILE_LIMIT_PAIRS)):
        getattr(dialog, preview).set_limit(values[preview])


def build_files(dialog):
    config = dialog.config
    layout, unused_form = dialog.page(page_title('files'))
    unused_form.hide()
    layout.removeWidget(unused_form)
    unused_form.deleteLater()
    yield

    restore = Button(SettingsLanguageTexts.tr("Restore default"))
    limits = Section(SettingsLanguageTexts.tr("Size limits"), actions=[restore])
    matrix = MatrixForm((SettingsLanguageTexts.tr("Home network"), SettingsLanguageTexts.tr("External")))
    limits.add(matrix)
    layout.addWidget(limits)
    for key in FILE_LIMIT_DEFAULTS:
        setattr(dialog, key, LimitField(getattr(config, key), unlimited=True))
        yield
    for preview, opening in FILE_LIMIT_PAIRS:
        getattr(dialog, preview).cap_by(getattr(dialog, opening))
    restore.clicked.connect(lambda: set_file_limits(dialog, FILE_LIMIT_DEFAULTS))
    matrix.add_group(SettingsLanguageTexts.tr("Preview automatically up to"))
    #: Second column of a row that has one value for both networks.
    matrix.add_row(SettingsLanguageTexts.tr("On this PC"), [dialog.preview_local_mb, SettingsLanguageTexts.tr("(same)")],
                   tip=SettingsLanguageTexts.tr("States Local, Always local and Cache. Applies at home and externally."))
    matrix.add_row(SettingsLanguageTexts.tr("Network share"), [dialog.preview_smb_mb, dialog.preview_smb_external_mb])
    matrix.add_row(SettingsLanguageTexts.tr("Online only"), [dialog.preview_online_mb, dialog.preview_online_external_mb],
                   tip=SettingsLanguageTexts.tr("Not on this PC; loaded when opened."))
    matrix.add_group(SettingsLanguageTexts.tr("Open without asking up to"))
    matrix.add_row(SettingsLanguageTexts.tr("Network share"), [dialog.open_smb_mb, dialog.open_smb_external_mb])
    matrix.add_row(SettingsLanguageTexts.tr("Online only"), [dialog.open_download_confirm_mb, dialog.open_online_external_mb])
    matrix.add_note(SettingsLanguageTexts.tr("0 MB: always ask."))
    yield

    cache = Section(SettingsLanguageTexts.tr("Cache"))
    cache_form = Form()
    cache.add(cache_form)
    layout.addWidget(cache)
    dialog.download_cache_mb = LimitField(config.download_cache_mb, maximum=17180)
    dialog.download_cache_mb.setMinimum(1)
    dialog.download_keep_days = dialog.choice(
        #: Choices after "Delete when not used since".
        ((SettingsLanguageTexts.tr("1 day"), 1), (SettingsLanguageTexts.tr("7 days"), 7), (SettingsLanguageTexts.tr("30 days"), 30), (SettingsLanguageTexts.tr("90 days"), 90), (SettingsLanguageTexts.tr("1 year"), 365),
         (SettingsLanguageTexts.tr("Never"), None)),
        config.download_keep_days,
    )
    dialog.open_download_cache = Button(SettingsLanguageTexts.tr("Show files …"))
    owner = dialog.parentWidget()
    if owner is not None and hasattr(owner, 'show_download_history'):
        dialog.open_download_cache.clicked.connect(lambda: owner.show_download_history(parent=dialog))
    else:
        set_enabled(dialog.open_download_cache, False, SettingsLanguageTexts.tr("The main window is not available."))
    cache_form.add_row(SettingsLanguageTexts.tr("At most"), dialog.download_cache_mb)
    cache_form.add_row(SettingsLanguageTexts.tr("Delete when not used since"), dialog.download_keep_days)
    cache_form.add_row('', dialog.open_download_cache)
    yield

    downloads = Section(SettingsLanguageTexts.tr("Downloads"))
    downloads_form = Form()
    downloads.add(downloads_form)
    layout.addWidget(downloads)
    dialog.download_destination = dialog.choice(
        ((SettingsLanguageTexts.tr("Windows downloads"), 'windows'), (SettingsLanguageTexts.tr("Fixed folder …"), 'folder'), (SettingsLanguageTexts.tr("Ask every time"), 'ask')),
        config.download_destination,
    )
    dialog.download_directory = TextField(config.download_directory)
    dialog.download_directory.setPlaceholderText(SettingsLanguageTexts.tr("Windows download folder"))
    choose = Button(SettingsLanguageTexts.tr("Choose folder …"))
    def choose_folder():
        folder = QFileDialog.getExistingDirectory(dialog, SettingsLanguageTexts.tr("Download folder"), dialog.download_directory.text())
        if folder:
            dialog.download_directory.setText(folder)
    choose.clicked.connect(choose_folder)
    downloads_form.add_row(SettingsLanguageTexts.tr("Save downloads in"), dialog.download_destination)
    downloads_form.add_row(SettingsLanguageTexts.tr("Download folder"), dialog.download_directory, choose)
    dialog.download_folder_action = choose
    dialog.download_destination.currentIndexChanged.connect(lambda: update_download_directory(dialog))
    update_download_directory(dialog)
    yield

    from .preview.information import information_options
    behavior = Section(SettingsLanguageTexts.tr("Operation"))
    behavior_form = Form()
    behavior.add(behavior_form)
    layout.addWidget(behavior)
    dialog.doubleclick_action = dialog.choice(
        ((SettingsLanguageTexts.tr("Open"), 'open'), (SettingsLanguageTexts.tr("In the browser"), 'browser'), (SettingsLanguageTexts.tr("Download"), 'download'),
         (SettingsLanguageTexts.tr("Preview"), 'preview'), (SettingsLanguageTexts.tr("Show in the browser"), 'local_browser')),
        'browser' if config.doubleclick_browser and config.doubleclick_action == 'open' else config.doubleclick_action,
    )
    dialog.preview_information = dialog.choice(information_options(), config.preview_information)
    behavior_form.add_row(SettingsLanguageTexts.tr("Double click"), dialog.doubleclick_action)
    behavior_form.add_row(SettingsLanguageTexts.tr("Information in the preview"), dialog.preview_information)
    layout.addStretch()
    yield


def update_download_directory(dialog):
    enabled = dialog.download_destination.currentData() == 'folder'
    for control in (dialog.download_directory, dialog.download_folder_action):
        set_enabled(control, enabled, SettingsLanguageTexts.tr("A fixed folder is only used with “Fixed folder”."))


def build_processing(dialog):
    from .settings_processing import build
    yield from build(dialog)


def finish_processing(dialog):
    ensure_page(dialog,'processing')

def program_fields(dialog):
    if 'program_paths' in dialog.__dict__:return
    dialog.program_paths=QWidget(dialog);QVBoxLayout(dialog.program_paths)
    from .settings_programs import FIELDS
    for key,field,title,folder in FIELDS:
        editor=TextField(getattr(dialog.config,'office_executable' if field=='office' else field),dialog.program_paths)
        setattr(dialog,field,editor)
        if key=='paddleocr':editor.setReadOnly(True)
        editor.editingFinished.connect(lambda k=key:dialog.check_program(k))
    dialog.tessdata_status=QLabel(dialog.program_paths);dialog.tessdata_status.setWordWrap(True)
    dialog.office_status=QLabel(dialog.program_paths)
    dialog.path_status['libreoffice']=dialog.office_status
    dialog.office_install_button=Button(SettingsLanguageTexts.tr("Manage programs"));dialog.office_install_button.setParent(dialog.program_paths)
    for field in ('abbyy_hotfolder_input','abbyy_hotfolder_output'):
        setattr(dialog,field,TextField(getattr(dialog.config,field),dialog.program_paths))
    for editor in dialog.program_paths.findChildren(TextField):editor.textChanged.connect(dialog.refresh_program_paths)
    dialog.program_paths.hide()

def build_programs(dialog):
    layout=dialog._page_hosts['programs'].widget().layout()
    overview=Section(page_title('programs'),fill=True,parent=dialog._page_hosts['programs'].widget())
    layout.addWidget(overview,1)
    owner=dialog.parentWidget();table=None
    if owner is not None and hasattr(owner,'tool_updates'):
        from .component_table import ComponentTable
        table=ComponentTable(owner,parent=overview.body,application=True,action_handler=dialog.setup_extra,management=True,deferred=True,reason_line=True)
        for _ in table.build_steps():yield
        dialog.extra_components=table;table.setProperty('settingsTransient',True)
    yield
    yield from dialog.program_page_steps()
    yield
    program_fields(dialog)
    yield
    if table:
        table.content_layout.insertWidget(1,dialog.app_preferences)
        def show_app():
            current=table.table.currentRow();dialog.app_preferences.setVisible(0<=current<len(table.keys) and table.keys[current]=='synology')
        table.table.itemSelectionChanged.connect(show_app);show_app()
    else:layout.addWidget(dialog.app_preferences);dialog.app_preferences.show()
    if owner is not None and getattr(owner, 'search_flow_part', None) is not None:
        from .settings_dictionaries import check_updates
        dialog.update_check_button.clicked.connect(lambda: check_updates(owner))
    overview.add_action(dialog.update_check_button)
    if table:overview.add(table,1)
    dialog.components=table;dialog.notes=table.change_text if table else TextView()
    dialog.update_status=table.details.values['message'] if table else QLabel(SettingsLanguageTexts.tr("Manage programs in the main window."))
    dialog.status=dialog.update_status;dialog.check=dialog.update_check_button;dialog.install=table.primary_action if table else None
    if table:
        from .settings_programs import ProgramSettings
        dialog.program_settings=ProgramSettings(dialog,table,deferred=True)
        for _ in dialog.program_settings.build_steps():yield
        table.content_layout.insertWidget(3,dialog.program_settings)

def build_photos(dialog):
    from .kit import CheckGroup, Choice, NumberField

    layout = dialog._page_hosts['photos'].widget().layout()

    def group(title):
        section = Section(title)
        layout.addWidget(section)
        return section.add(Form())

    dialog.photos_accounts_form = group(SYNOLOGY_PHOTOS)
    load_photo_accounts(dialog)

    sidebar = group(SettingsLanguageTexts.tr("Left bar"))
    sections = CheckGroup()
    facets = (('photo_tags', SettingsLanguageTexts.tr("Tags")), ('photo_people', SettingsLanguageTexts.tr("People")), ('photo_places', SettingsLanguageTexts.tr("Places")),
              ('photo_concepts', SettingsLanguageTexts.tr("Topics")), ('photo_albums', SettingsLanguageTexts.tr("Albums")))
    for key, caption in facets:
        field = 'photos_show_' + key.removeprefix('photo_')
        checkbox = sections.add(dialog.make_check(caption, getattr(dialog.config, field)))
        setattr(dialog, field, checkbox)
    sidebar.add_row(SettingsLanguageTexts.tr("Sections"), sections,
                    help_text=SettingsLanguageTexts.tr("People or topic albums switched off in Photos stay hidden."))

    display = group(SettingsLanguageTexts.tr("Display"))
    dialog.photos_pair_raw = dialog.make_check(SettingsLanguageTexts.tr("Show the same shot as one result"),
                                                dialog.config.photos_pair_raw)
    display.add_row(SettingsLanguageTexts.tr("DNG and JPG"), dialog.photos_pair_raw)
    dialog.photos_map_provider = Choice(MAP_PROVIDERS)
    dialog.photos_map_provider.setCurrentIndex(dialog.photos_map_provider.findData(dialog.config.photos_map_provider))
    dialog.photos_map_provider.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

    whatsapp = group(SettingsLanguageTexts.tr("WhatsApp pictures"))
    dialog.photos_filename_date = dialog.make_check(SettingsLanguageTexts.tr("Use the date from the filename"),
                                                     dialog.config.photos_filename_date)
    dialog.photos_infer_place = dialog.make_check(SettingsLanguageTexts.tr("Guess the place from own GPS photos of the same period"),
                                                  dialog.config.photos_infer_place)
    whatsapp.add_row(SettingsLanguageTexts.tr("Date"), dialog.photos_filename_date,
                     help_text=SettingsLanguageTexts.tr("Only when the date in Photos differs by more than one day. A capture date added in Photos is kept."))
    whatsapp.add_row(SettingsLanguageTexts.tr("Guessed place"), dialog.photos_infer_place)
    dialog.photos_infer_share = NumberField(50, 100, dialog.config.photos_infer_share)
    dialog.photos_infer_days = NumberField(0, 31, dialog.config.photos_infer_days)
    whatsapp.add_row(SettingsLanguageTexts.tr("Share"), dialog.photos_infer_share, help_text=SettingsLanguageTexts.tr("% of the photos in one city"))
    whatsapp.add_row(SettingsLanguageTexts.tr("Days around the date"), dialog.photos_infer_days, help_text=SettingsLanguageTexts.tr("0 = only the same day"))

    map_form = group(SettingsLanguageTexts.tr("Map view"))
    map_form.add_row(SettingsLanguageTexts.tr("Open the place in the browser with"), dialog.photos_map_provider,
                     help_text=SettingsLanguageTexts.tr("Applies to “Open in browser” in the file information. The map in the app always uses OpenStreetMap."))
    dialog.photos_tile_url = TextField(dialog.config.photos_tile_url)
    dialog.photos_tile_contact = TextField(dialog.config.photos_tile_contact)
    map_form.add_row(SettingsLanguageTexts.tr("Address of the map tiles"), dialog.photos_tile_url)
    map_form.add_row(SettingsLanguageTexts.tr("Contact for map tiles"), dialog.photos_tile_contact,
                     help_text=SettingsLanguageTexts.tr("E-mail or HTTPS contact address. It is sent as part of the application identifier."))
    layout.addWidget(Hint(SettingsLanguageTexts.tr("Rebuild the cache: Settings › Diagnosis and development › “Rebuild Photos cache”")))
    layout.addStretch(1)


def load_photo_accounts(dialog):
    from contextlib import closing
    import sqlite3

    from ..photos.inventory import inventory_status
    from .deferred import submit
    from .kit import CheckGroup, StatusLine

    form = dialog.photos_accounts_form
    while form.rows:
        for widget in form.take_row(0).widgets():
            widget.deleteLater()
    config = dialog.config.with_account_settings()
    dialog.photo_account_boxes = {}
    runtime = getattr(dialog.parentWidget(), '_runtime', None)
    for account in config.accounts or (config,):
        identifier = account.id if config.accounts else ''
        name = account.name if config.accounts else SettingsLanguageTexts.tr("Areas")
        if identifier and identifier == config.main_account_id:
            #: %1 is the account name.
            name = SettingsLanguageTexts.tr("%1 (main account)").replace('%1', name)
        personal = dialog.make_check(SettingsLanguageTexts.tr("Personal space"), account.photos_personal)
        shared = dialog.make_check(SettingsLanguageTexts.tr("Shared space"), account.photos_shared)
        personal.toggled.connect(dialog.update_dirty)
        shared.toggled.connect(dialog.update_dirty)
        dialog.photo_account_boxes[identifier] = personal, shared
        if identifier == config.account_id or not config.accounts:
            dialog.photos_personal, dialog.photos_shared = personal, shared
        note = StatusLine(NEUTRAL, SettingsLanguageTexts.tr("Index not built yet"))
        form.add_row(name, CheckGroup([personal, shared]), help_text=note)
        if runtime is None or not identifier:
            continue
        path = (runtime.settings_store.account_data(config.for_account(identifier)) / 'photos.sqlite3').absolute()

        def inventory(cancelled, path=path):
            if cancelled.is_set() or not path.is_file():
                return None
            try:
                with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
                    return inventory_status(db)
            except sqlite3.Error:
                return None

        def present(result, note=note):
            if not isValid(note) or result is None:
                return
            count, stamp = result
            #: %n counts the photos, %1 is the time of the index.
            note.set_state('ready', SettingsLanguageTexts.tr("Ready"), SettingsLanguageTexts.tr("%Ln photo(s) in the index, %1", '', count).replace('%1', inventory_stamp(stamp)))

        submit(dialog, 'photos_index_status', inventory, present)


def inventory_stamp(value):
    """Time of a Photos index, as in "As of 05.03. 10:00"."""
    from datetime import datetime
    from ..photos.inventory import version_seconds

    seconds = version_seconds(value)
    if seconds is not None:
        try:
            #: Time of the Photos index; %1 is date and time.
            return SettingsLanguageTexts.tr("As of %1").replace('%1', datetime_text(datetime.fromtimestamp(seconds), with_year=False))
        except (OSError, OverflowError, ValueError):
            pass
    return SettingsLanguageTexts.tr("As of unknown")


def build_diagnosis(dialog):
    from .settings_diagnosis import attach_steps
    yield from attach_steps(dialog,dialog._page_hosts['diagnosis'].widget())

def field_value(widget,unknown):
    if hasattr(widget,'isChecked'):return widget.isChecked()
    if hasattr(widget,'currentData'):return widget.currentData()
    if isinstance(widget, LimitField):return widget.limit()
    if hasattr(widget,'value') and callable(widget.value):return widget.value()
    if hasattr(widget,'text') and callable(widget.text):return widget.text()
    return unknown


def write_photo_choices(values,photo_boxes):
    for account in values.get('accounts', ()):
        boxes = photo_boxes.get(account['account_storage_id'])
        if boxes is not None:
            account['photos_personal'], account['photos_shared'] = (box.isChecked() for box in boxes)


def write_field_values(dialog,values,managed):
    """Values of the built pages; the managed list of devices has its own address fields."""
    aliases={'url':'dsm_url','timeout':'timeout_seconds','ca':'ca_bundle','office':'office_executable','logging_enabled':'diagnostic_logging'}
    for field,page in ATTRIBUTE_PAGES.items():
        key=aliases.get(field,field)
        if managed and field in {'url', 'ca', 'timeout', 'drive_web_url'}:
            continue
        if key not in values or field not in dialog.__dict__:continue
        if page=='processing' and 'processing' not in dialog._built_pages:continue
        values[key]=field_value(dialog.__dict__[field],values[key])


def collect_values(dialog):
    values=dialog.config.to_settings()
    if "network_servers" in dialog.__dict__ or "network_not_this_nas" in dialog.__dict__:values["network_shares"]={"servers":list(getattr(dialog,"network_servers",dialog.config.network_servers)),"not_this_nas":list(getattr(dialog,"network_not_this_nas",dialog.config.network_not_this_nas))}
    nas = dialog.__dict__.get('nas_devices')
    managed = bool(nas and nas.devices)
    write_field_values(dialog,values,managed)
    if 'processing' in dialog._built_pages and 'placement' in dialog.__dict__:values.update(dialog.placement.values())
    if 'processing_tasks' in dialog.__dict__:values['abbyy_task_name']=dialog.processing_tasks.default_name
    if 'storage' in dialog._built_pages:
        storage = dialog.__dict__.get('storage_accounts')
        if storage:
            storage.write_values(values)
        else:
            values.update(dialog.storage_values())
    if 'result_memory_mb' in dialog.__dict__:
        from .settings_search import chosen_memory
        values['result_memory_mb'] = chosen_memory(dialog)
    if 'search' in dialog._built_pages and 'thesaurus_languages' in dialog.__dict__:
        from .settings_dictionaries import language_preference
        values['document_languages'], values['disabled_thesauri'] = language_preference(dialog)
    if 'translation_languages' in dialog.__dict__:
        from .settings_dictionaries import translation_preference
        values['disabled_translations'] = translation_preference(dialog)
    values.update(synonym_groups=dialog.synonym_groups,disabled_synonym_groups=dialog.disabled_synonym_groups,doubleclick_browser=False)
    if managed:
        from ..config.nas_devices import apply_device_settings
        from ..config.settings import Config

        changes = nas.changes()
        if changes:
            config = Config.from_settings(values)
            values = apply_device_settings(config, changes).to_settings()
    write_photo_choices(values, dialog.__dict__.get('photo_account_boxes', {}))
    account_form = dialog.__dict__.get('account_settings')
    if account_form is not None and (account_form.drafts or account_form.standard_profile is not None):
        from ..config.settings import Config

        values = account_form.apply_drafts(Config.from_settings(values)).to_settings()
    return values
