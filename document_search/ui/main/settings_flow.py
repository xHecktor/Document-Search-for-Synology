"""SettingsFlow: fixed inputs for one application task group."""


from ..theme import set_enabled

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QDialog

from ...errors import SearchError
from ... import diagnostics
from ..dialogs import SettingsDialog


from dataclasses import dataclass, replace
from typing import Any



# Pages that other parts of the app name differently.
PAGE_OF = {'components': 'programs', 'abbyy': 'programs'}
# Settings each program depends on; after a change the program is checked again.
PROGRAM_FIELDS = {
    'libreoffice': ('office_executable',),
    'tesseract': ('tesseract_executable', 'ocr_tessdata', 'ocr_languages'),
    'ghostscript': ('ghostscript_executable',),
    'ocrmypdf': ('ocr_executable', 'tesseract_executable', 'ocr_tessdata', 'ocr_languages'),
    'paddleocr': ('paddle_runtime', 'ocr_languages'),
    'abbyy': ('abbyy_executable', 'abbyy_hotfolder_executable', 'abbyy_task_name'),
}
CONNECTION_FIELDS = ('dsm_url', 'username', 'ca_bundle', 'drive_web_url', 'timeout_seconds')
STORAGE_FIELDS = ('local_mappings', 'smb_mappings', 'smb_fallback', 'storage_pin_strategy')


def changed(previous, config, *fields):
    return any(getattr(previous, field) != getattr(config, field) for field in fields)


class SettingsFlowTexts(QObject):
    pass


class LanguageRestartTexts(QObject):
    pass


@dataclass
class SettingsFlowControls:
    entry_edit_settings: Any
    entry_finish_settings: Any
    entry_mapping_suggestions: Any
    entry_open_update_dialog: Any
    entry_prepare_settings: Any
    entry_programs_window: Any
    entry_settings_forget_device: Any
    entry_test_mapping: Any
    busy: Any
    cancel: Any
    check_updates: Any
    clear_audit_cache: Any
    clear_history: Any
    clear_preview: Any
    completer: Any
    create_shortcut: Any
    dialog_parent: Any
    install_office: Any
    login: Any
    model: Any
    open_logs: Any
    open_ocr_setup: Any
    preview: Any
    probe_ocr: Any
    probe_office: Any
    save_github_access: Any
    search_history: Any
    set_connection_status: Any
    set_preview_position: Any
    set_result_view: Any
    show_update_state: Any
    start: Any
    status: Any
    total: Any
    update_tool_controls: Any
    width: Any


class SettingsFlow:
    def __init__(self, controls, dialogs, preview_state, progress, query_state, runtime, services, tool_state):
        self.controls = controls
        self.dialogs = dialogs
        self.preview_state = preview_state
        self.progress = progress
        self.query_state = query_state
        self.runtime = runtime
        self.services = services
        self.tool_state = tool_state
        self.cached_dialog = None

    def warm_settings(self):
        from ..settings_pages import start_background
        if self.tasks_closing():return
        if self.cached_dialog is None:
            self.cached_dialog = SettingsDialog(self.runtime.config, self.controls.dialog_parent, defer_build=True)
            self.dialogs.cached_settings_dialog = self.cached_dialog
        start_background(self.cached_dialog)

    def tasks_closing(self):
        return bool(getattr(self.controls.dialog_parent, 'closing', False))

    def test_mapping(self, prefix, path):
        self.services.storage.test(prefix, path)

    def mapping_suggestions(self):
        self.services.storage.refresh()

    def settings_forget_device(self):
        if self.services.storage.matches_dialog():
            self.controls.start('forget_device', lambda event: self.runtime.service.forget_device())
        elif self.dialogs.settings_dialog:
            self.dialogs.settings_dialog.connection_status.setText(SettingsFlowTexts.tr("Save connection changes first."))

    def settings_login(self):
        if self.services.storage.matches_dialog():
            self.controls.login()
        elif self.dialogs.settings_dialog:
            self.dialogs.settings_dialog.connection_status.setText(SettingsFlowTexts.tr("Save connection changes first."))

    def edit_storage_settings(self, account_id=None):
        # The page opens with the account of the result or of the call.
        self.storage_account_request = account_id if isinstance(account_id, str) else None
        try:
            self.controls.entry_edit_settings(page='storage')
        finally:
            self.storage_account_request = None

    def apply_storage_account(self, dialog):
        from ..settings_pages import ensure_page
        ensure_page(dialog, 'storage')
        identifier = getattr(self, 'storage_account_request', None)
        accounts = dialog.__dict__.get('storage_accounts')
        if identifier and accounts is not None:
            accounts.select_account(identifier)
        prefill = getattr(self, 'storage_mapping_request', None)
        if prefill is not None:
            self.storage_mapping_request = None
            QTimer.singleShot(0, dialog, lambda: dialog.edit_mapping(prefill=prefill))

    def edit_storage_mapping(self, account_id, prefix, root, kind='SMB'):
        """"Map as storage location …": storage locations page with the account, dialog filled in."""
        self.storage_mapping_request = (prefix, root, kind)
        self.edit_storage_settings(account_id)

    def edit_settings(self, page=None):
        current = self.dialogs.settings_dialog
        if current is not None and current.isVisible():
            if page:
                current.tabs.set_page(PAGE_OF.get(page, page))
            if page == 'storage':
                self.apply_storage_account(current)
            current.raise_()
            current.activateWindow()
            return
        dialog = self.controls.entry_prepare_settings(page)
        self.controls.entry_finish_settings(dialog, dialog.exec())

    def prepare_settings(self, page=None):
        """The settings with the present values, on ``page``; the dialog is built once and reused."""
        import time
        started = time.perf_counter()
        from ..settings_session import reload_values
        dialog = self.settings_window()
        from ..latency import OpenMeasurement
        OpenMeasurement(dialog,'settings',started)
        dialog._settings_open_started=started
        if dialog.config!=self.runtime.config:
            from ..settings_pages import ensure_page
            # Finish the one suspended builder before replacing the config it
            # captured; reload_values then resets every field it produced.
            for key in tuple(dialog._page_builders):
                if key not in dialog._built_pages:ensure_page(dialog,key)
        reload_values(dialog, self.runtime.config)
        if getattr(self.runtime.service, 'drive_available', None) is False and 'search' in dialog._built_pages:
            dialog.drive_status.setText(SettingsFlowTexts.tr("Unavailable on this NAS"))
        self.open_page(dialog, page)
        self.dialogs.settings_dialog = dialog
        if not dialog.__dict__.get('_session_bound'):
            dialog._session_bound = True
            self.connect_dialog(dialog)
        self.controls.update_tool_controls()
        if self.tool_state.update_state:
            self.controls.show_update_state(self.tool_state.update_state)
        if self.tool_state.update_id is not None and 'programs' in dialog._built_pages:
            set_enabled(dialog.update_check_button, False, SettingsFlowTexts.tr("Check for updates first; wait while checking or installing."))
            dialog.refresh()
        dialog._storage_check_pending = True
        return dialog

    def settings_window(self):
        from shiboken6 import isValid
        dialog = self.cached_dialog
        if dialog is None or not isValid(dialog):
            dialog = SettingsDialog(self.runtime.config, self.controls.dialog_parent,defer_build=True)
            self.cached_dialog = dialog
            self.dialogs.cached_settings_dialog = dialog
        return dialog

    def open_page(self, dialog, page):
        if not page:
            from ..settings_pages import request_page
            request_page(dialog,dialog.tabs.stack.currentWidget().property('pageKey'))
            return
        dialog.tabs.set_page('connection' if page == 'credentials' else PAGE_OF.get(page, page))
        if page == 'storage':
            self.apply_storage_account(dialog)
        if page == 'credentials':
            QTimer.singleShot(0, dialog, lambda: dialog.tabs.stack.currentWidget().ensureWidgetVisible(dialog.credentials))
        if page == 'abbyy' and hasattr(dialog, 'extra_components'):
            dialog.extra_components.table.setCurrentCell(dialog.extra_components.keys.index('abbyy'), 0)

    def connect_dialog(self, dialog):
        dialog.opened.connect(lambda: QTimer.singleShot(0, dialog, lambda: self.check_storage_on_open(dialog)))
        def storage_shown(key):
            # A page whose contents still follow in steps reports itself with ``page_ready``.
            if (key == 'storage' and key in dialog._built_pages
                    and dialog.tabs.stack.currentWidget() is dialog._page_hosts[key]):
                QTimer.singleShot(0, dialog, lambda: self.check_storage_on_open(dialog))
        dialog.tabs.page_changed.connect(storage_shown)
        dialog.page_ready.connect(lambda key: storage_shown(key) if dialog.isVisible() else None)
        dialog.forget_device_requested.connect(self.controls.entry_settings_forget_device)
        dialog.update_requested.connect(self.controls.check_updates)
        dialog.mapping_suggestions_requested.connect(self.controls.entry_mapping_suggestions)
        dialog.nas_folder_requested.connect(self.services.storage.browse)
        dialog.mapping_check_requested.connect(self.controls.entry_test_mapping)
        dialog.github_token_requested.connect(self.controls.save_github_access)
        dialog.shortcut_requested.connect(self.controls.create_shortcut)
        dialog.logs_requested.connect(self.controls.open_logs)
        dialog.office_probe_requested.connect(self.controls.probe_office)
        dialog.office_install_requested.connect(self.controls.install_office)
        dialog.history_clear_requested.connect(self.controls.clear_history)
        dialog.ocr_probe_requested.connect(self.controls.probe_ocr)
        dialog.audit_cache_clear_requested.connect(self.controls.clear_audit_cache)
        dialog.connection_requested.connect(self.check_connection)

    def check_connection(self, config):
        service = self.runtime.service_factory(config)
        self.controls.start('connection', lambda event: service.check_connection())

    def check_storage_on_open(self, dialog):
        if (self.dialogs.settings_dialog is not dialog or not dialog.isVisible()
                or not getattr(dialog, '_storage_check_pending', False)):
            return
        if ('storage' not in dialog._built_pages
                or dialog.tabs.stack.currentWidget().property('pageKey') != 'storage'):
            return
        dialog._storage_check_pending = False
        self.services.storage.opened(dialog)

    def finish_settings(self, dialog, result):
        if self.dialogs.settings_dialog is not dialog:
            return
        accepted = result == QDialog.DialogCode.Accepted
        saved = accepted and self.save_settings(dialog.config)
        self.dialogs.settings_dialog = None
        dialog.hide()
        if accepted and not saved:
            return
        if accepted and getattr(dialog, 'restart_language', False):
            self.restart_for_language()
            return
        requested = getattr(dialog, 'requested_tool', '')
        if requested == 'ocr_setup':
            self.controls.open_ocr_setup()
        elif requested:
            self.controls.entry_open_update_dialog()
            self.services.tool_updates.request(requested)

    def save_settings(self, config):
        """Save the settings and apply them to the running app; ``False`` after an error."""
        try:
            self.runtime.settings_store.save(config)
            previous = self.runtime.config
            self.runtime.config = config
            self.apply_settings(previous, config)
        except (SearchError, OSError):
            self.controls.status.setText(SettingsFlowTexts.tr("Could not save settings."))
            return False
        return True

    def apply_settings(self, previous, config):
        """Apply only what changed; the order matters, later steps use the state of earlier ones."""
        if previous.spelling_enabled and not config.spelling_enabled:
            self.stop_spelling()
        self.apply_photo_settings(previous, config)
        self.apply_word_settings(previous, config)
        self.check_changed_programs(previous, config)
        self.apply_history_settings(previous, config)
        self.apply_preview_settings(previous, config)
        diagnostics.configure(self.runtime.settings_store.path.parent / 'logs', config.diagnostic_logging)
        self.reset_connection_windows()
        identity_changed = changed(previous, config, 'dsm_url', 'username')
        connection_changed = changed(previous, config, *CONNECTION_FIELDS)
        if connection_changed:
            self.replace_service(config, keep_approvals=not identity_changed)
        else:
            self.runtime.service.config = config
            if changed(previous, config, *STORAGE_FIELDS):
                self.replace_resolver(config)
        if identity_changed:
            self.show_other_account(config)
        elif connection_changed:
            self.controls.status.setText(SettingsFlowTexts.tr("Connection re-established; displayed results come from the previous session."))
        else:
            self.controls.status.setText(SettingsFlowTexts.tr("Settings saved."))
        account_controls = getattr(self.controls.dialog_parent, 'account_controls', None)
        if account_controls is not None:
            account_controls.refresh()

    def related_terms(self):
        """Related terms of the main window; ``None`` before the search area exists."""
        flow = getattr(self.controls.dialog_parent, 'search_flow_part', None)
        return None if flow is None else flow.related

    def apply_photo_settings(self, previous, config):
        owner = self.controls.dialog_parent
        if changed(previous, config, 'photos_tile_url', 'photos_tile_contact'):
            photo_map = getattr(getattr(owner, 'tiles', None), 'photo_map', None)
            if photo_map is not None:
                photo_map.tile_settings_changed()
        if changed(previous, config, 'photos_pair_raw'):
            self.controls.model.pair_photos = config.photos_pair_raw
            self.controls.model.update_photo_pairs()
            owner.refresh_facets()
            owner.update_load_controls()

    def apply_word_settings(self, previous, config):
        """Document languages, dictionaries and word lists."""
        dictionary = self.runtime.dictionary
        related = self.related_terms()
        dictionary.document_languages = config.document_languages
        dictionary.disabled_thesauri = config.disabled_thesauri
        dictionary.disabled_translations = config.disabled_translations
        if changed(previous, config, 'document_languages', 'disabled_thesauri'):
            # Prepare (and warm up) the selected languages again, release deselected ones.
            dictionary.invalidate_vocabulary()
            if related is not None:
                related.cancel_content_spellings('languages_changed')
                related.load_sources(include_open=False)
        elif changed(previous, config, 'office_executable'):
            if related is not None:
                related.load_sources(include_open=False)
        elif changed(previous, config, 'disabled_translations'):
            dictionary.invalidate_vocabulary()
        if config.spelling_enabled and not previous.spelling_enabled and related is not None and dictionary.sources_ready:
            related.start_wordlists()

    def stop_spelling(self):
        owner = self.controls.dialog_parent
        related = owner.search_flow_part.related
        related.cancel_warm_up()
        related.stop_wordlists()
        related.clear_spelling()
        owner.query_bar_part.set_spelling_suggestions('', ())
        owner.completer.popup().hide()

    def check_changed_programs(self, previous, config):
        for program, fields in PROGRAM_FIELDS.items():
            if changed(previous, config, *fields):
                QTimer.singleShot(0, self.controls.dialog_parent,
                                  lambda key=program: self.services.tool_updates.check(key, updates=False))
        related = self.related_terms()
        if related is not None and changed(previous, config, 'office_executable', 'document_languages',
                                           'disabled_thesauri', 'disabled_translations'):
            related.store_changed()
        audit = getattr(self.dialogs, 'pdf_audit_dialog', None)
        if audit is not None:
            audit.refresh_option_summary()

    def apply_history_settings(self, previous, config):
        if changed(previous, config, 'include_drive_shared'):
            self.query_state.history_drive_shared = None
        history = self.controls.search_history
        history.enabled = config.history_enabled
        history.limit = config.history_limit
        history.days = config.history_days
        if not config.history_enabled:
            self.clear_suggestions()

    def clear_suggestions(self):
        self.controls.completer.update([])
        self.controls.completer.popup().hide()

    def apply_preview_settings(self, previous, config):
        preview = self.controls.preview
        if changed(previous, config, 'preview_default'):
            position = config.preview_default
            if position == 'auto':
                position = 'right' if self.controls.width() >= 1500 else 'bottom'
            self.controls.set_preview_position(position)
        if changed(previous, config, 'default_zoom'):
            zoom = config.default_zoom
            if zoom == 'auto':
                zoom = 'page' if self.preview_state.preview_position == 'right' else 'width'
            preview.zoom.setCurrentIndex(preview.zoom.findData(zoom))
        if changed(previous, config, 'preview_information'):
            preview.set_information_mode(config.preview_information)
        if changed(previous, config, 'info_visible'):
            preview.details_button.setChecked(config.info_visible)
        if changed(previous, config, 'result_view'):
            self.controls.set_result_view(config.result_view, save=False)

    def reset_connection_windows(self):
        """Trial run and NAS check hold results of the previous settings."""
        trial = getattr(self.dialogs, 'session_trial_run', None)
        if trial:
            trial.connection_changed()
        nas_check = getattr(self.dialogs, 'nas_check_dialog', None)
        if nas_check:
            nas_check.jobs.invalidate()
            nas_check.close()

    def replace_service(self, config, *, keep_approvals):
        window = self.controls.dialog_parent
        flow = getattr(window, 'search_flow_part', None)
        if flow is not None:
            flow.stop_loading(cancel_batches=False)
        self.runtime.account_search = None
        self.runtime.search_account_ids = ()
        approvals = getattr(self.runtime.service, 'preview_approvals', None)
        self.runtime.service = self.runtime.service_factory(config)
        if keep_approvals and approvals and hasattr(self.runtime.service, 'preview_approvals'):
            self.runtime.service.preview_approvals.update(approvals)
        self.services.transfers.bind_service(self.runtime.service)
        location = getattr(window, 'network_location', None)
        if location is not None:
            location.invalidate()

    def replace_resolver(self, config):
        service = self.runtime.service
        make_resolver = getattr(service, 'make_resolver', None)
        if make_resolver is not None:
            service.resolver = make_resolver()
            return
        from ...drive.paths import PathResolver
        service.resolver = PathResolver(config.local_mappings, config.smb_mappings,
                                        pin_strategy=config.storage_pin_strategy)

    def show_other_account(self, config):
        """Results, history and saved searches of the previous account disappear."""
        directory = self.runtime.settings_store.account_data(config)
        self.controls.search_history.path = directory / 'search-history.json'
        self.controls.dialog_parent.saved_store.path = directory / 'saved-searches.json'
        self.clear_suggestions()
        self.progress.last_results = None
        self.progress.stalled_offset = None
        self.progress.server_warning = False
        self.controls.model.clear()
        self.controls.clear_preview()
        self.controls.total.setText(SettingsFlowTexts.tr("0 results"))
        self.controls.busy(False)
        self.controls.set_connection_status('signed_out')
        self.controls.status.setText(SettingsFlowTexts.tr("Settings saved. Sign in to DSM."))

    def restart_for_language(self):
        from ...language_session import restart

        try:
            restart(self.controls.dialog_parent)
        except (OSError, SearchError):
            self.controls.status.setText(LanguageRestartTexts.tr("The app could not restart."))
            self.controls.status.show()

    def language_change_blocked(self):
        """Same locks as the settings: the app is closing or a connection action is running."""
        return self.tasks_closing() or self.controls.dialog_parent.account_controls.block_pending_action()

    def change_language(self, preference):
        """Help menu: save only the language; restart in the same cases as the settings."""
        from ...i18n_language import language_changes
        from ..settings_pages import confirm_language_restart

        if preference == self.runtime.config.ui_language or self.language_change_blocked():
            return
        restart = language_changes(preference, self.controls.dialog_parent.started_language_preference)
        # An action can start while the question is open.
        if restart and (not confirm_language_restart(self.controls.dialog_parent) or self.language_change_blocked()):
            return
        config = replace(self.runtime.config, ui_language=preference)
        try:
            self.runtime.settings_store.save(config)
        except (SearchError, OSError):
            self.controls.status.setText(SettingsFlowTexts.tr("Could not save settings."))
            self.controls.status.show()
            return
        self.runtime.config = self.runtime.service.config = config
        self.controls.status.setText(SettingsFlowTexts.tr("Settings saved."))
        self.controls.status.show()
        if restart:
            self.restart_for_language()

    def programs_window(self):
        from shiboken6 import isValid
        dialog = self.dialogs.settings_dialog
        if dialog is not None and (not isValid(dialog)):
            dialog = None
        if dialog is None:
            dialog = self.controls.entry_prepare_settings('programs')

            def finished(result):
                if getattr(self.dialogs, 'update_dialog', None) is dialog:
                    self.dialogs.update_dialog = None
                self.controls.entry_finish_settings(dialog, result)
            if not dialog.__dict__.get('_program_finished_bound'):
                dialog._program_finished_bound=True
                dialog.finished.connect(finished)
        else:
            dialog.tabs.set_page('programs')
        self.dialogs.update_dialog = dialog
        return dialog

    def open_update_dialog(self):
        dialog = self.controls.entry_programs_window()
        dialog.refresh()
        dialog.show()
        dialog.raise_()
        self.controls.check_updates()
