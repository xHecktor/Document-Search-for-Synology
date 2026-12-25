"""SettingsFlow: fixed inputs for one application task group."""


from ..theme import set_enabled

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QDialog

from ...errors import SearchError
from ... import diagnostics
from ..dialogs import SettingsDialog


from dataclasses import dataclass, replace
from typing import Any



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
                current.tabs.set_page({'components': 'programs', 'abbyy': 'programs'}.get(page, page))
            if page == 'storage':
                self.apply_storage_account(current)
            current.raise_()
            current.activateWindow()
            return
        dialog = self.controls.entry_prepare_settings(page)
        self.controls.entry_finish_settings(dialog, dialog.exec())

    def prepare_settings(self, page=None):
        import time
        started = time.perf_counter()
        from shiboken6 import isValid
        from ..settings_session import reload_values
        dialog = self.cached_dialog
        if dialog is None or not isValid(dialog):
            dialog = SettingsDialog(self.runtime.config, self.controls.dialog_parent,defer_build=True)
            self.cached_dialog = dialog
            self.dialogs.cached_settings_dialog = dialog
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
        if page:
            dialog.tabs.set_page({'components': 'programs', 'abbyy': 'programs', 'credentials': 'connection'}.get(page, page))
            if page == 'storage':
                self.apply_storage_account(dialog)
        else:
            from ..settings_pages import request_page
            request_page(dialog,dialog.tabs.stack.currentWidget().property('pageKey'))
        if page == 'credentials':
            QTimer.singleShot(0, dialog, lambda: dialog.tabs.stack.currentWidget().ensureWidgetVisible(dialog.credentials))
        if page == 'abbyy' and hasattr(dialog, 'extra_components'):
            dialog.extra_components.table.setCurrentCell(dialog.extra_components.keys.index('abbyy'), 0)
        self.dialogs.settings_dialog = dialog
        if not dialog.__dict__.get('_session_bound'):
            dialog._session_bound = True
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
        self.controls.update_tool_controls()
        if not dialog.__dict__.get('_actions_bound'):
            dialog._actions_bound = True
            dialog.history_clear_requested.connect(self.controls.clear_history)
            dialog.ocr_probe_requested.connect(self.controls.probe_ocr)
            dialog.audit_cache_clear_requested.connect(self.controls.clear_audit_cache)
        if self.tool_state.update_state:
            self.controls.show_update_state(self.tool_state.update_state)
        if self.tool_state.update_id is not None and 'programs' in dialog._built_pages:
            set_enabled(dialog.update_check_button, False, SettingsFlowTexts.tr("Check for updates first; wait while checking or installing."))
            dialog.refresh()

        def check(config):
            service = self.runtime.service_factory(config)
            self.controls.start('connection', lambda event: service.check_connection())
        if not dialog.__dict__.get('_connection_bound'):
            dialog._connection_bound = True
            dialog.connection_requested.connect(check)
        dialog._storage_check_pending = True
        return dialog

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
        program_action_allowed = result != QDialog.DialogCode.Accepted
        if result == QDialog.DialogCode.Accepted:
            try:
                self.runtime.settings_store.save(dialog.config)
                previous_config = self.runtime.config
                self.runtime.config = dialog.config
                if previous_config.spelling_enabled and not dialog.config.spelling_enabled:
                    owner = self.controls.dialog_parent
                    owner.search_flow_part.related.cancel_warm_up()
                    owner.search_flow_part.related.stop_wordlists()
                    owner.search_flow_part.related.clear_spelling()
                    owner.query_bar_part.set_spelling_suggestions('', ())
                    owner.completer.popup().hide()
                if any(getattr(previous_config, field) != getattr(dialog.config, field)
                       for field in ('photos_tile_url', 'photos_tile_contact')):
                    tile_controller = getattr(self.controls.dialog_parent, 'tiles', None)
                    photo_map = getattr(tile_controller, 'photo_map', None)
                    if photo_map is not None:
                        photo_map.tile_settings_changed()
                if previous_config.photos_pair_raw != dialog.config.photos_pair_raw:
                    self.controls.model.pair_photos = dialog.config.photos_pair_raw
                    self.controls.model.update_photo_pairs()
                    owner = self.controls.dialog_parent
                    owner.refresh_facets()
                    owner.update_load_controls()
                self.runtime.dictionary.document_languages = dialog.config.document_languages
                self.runtime.dictionary.disabled_thesauri = dialog.config.disabled_thesauri
                self.runtime.dictionary.disabled_translations = dialog.config.disabled_translations
                if any(getattr(previous_config, field) != getattr(dialog.config, field)
                       for field in ('document_languages', 'disabled_thesauri')):
                    # Prepare (and warm up) the selected languages again, release deselected ones.
                    self.runtime.dictionary.invalidate_vocabulary()
                    flow = getattr(self.controls.dialog_parent, 'search_flow_part', None)
                    if flow is not None:
                        flow.related.cancel_content_spellings('languages_changed')
                        flow.related.load_sources(include_open=False)
                elif previous_config.office_executable != dialog.config.office_executable:
                    flow = getattr(self.controls.dialog_parent, 'search_flow_part', None)
                    if flow is not None:
                        flow.related.load_sources(include_open=False)
                elif previous_config.disabled_translations != dialog.config.disabled_translations:
                    self.runtime.dictionary.invalidate_vocabulary()
                if not previous_config.spelling_enabled and dialog.config.spelling_enabled:
                    flow = getattr(self.controls.dialog_parent, 'search_flow_part', None)
                    if flow is not None and self.runtime.dictionary.sources_ready:
                        flow.related.start_wordlists()
                for key, fields in {'libreoffice': ('office_executable',), 'tesseract': ('tesseract_executable', 'ocr_tessdata', 'ocr_languages'), 'ghostscript': ('ghostscript_executable',), 'ocrmypdf': ('ocr_executable', 'tesseract_executable', 'ocr_tessdata', 'ocr_languages'), 'paddleocr': ('paddle_runtime', 'ocr_languages'), 'abbyy': ('abbyy_executable', 'abbyy_hotfolder_executable', 'abbyy_task_name')}.items():
                    if any((getattr(previous_config, name) != getattr(self.runtime.config, name) for name in fields)):
                        QTimer.singleShot(0, self.controls.dialog_parent, lambda k=key: self.services.tool_updates.check(k, updates=False))
                if any(getattr(previous_config, field) != getattr(dialog.config, field)
                       for field in ('office_executable', 'document_languages', 'disabled_thesauri', 'disabled_translations')):
                    flow = getattr(self.controls.dialog_parent, 'search_flow_part', None)
                    if flow is not None:
                        flow.related.store_changed()
                audit = getattr(self.dialogs, 'pdf_audit_dialog', None)
                if audit is not None:
                    audit.refresh_option_summary()
                if self.runtime.config.include_drive_shared != previous_config.include_drive_shared:
                    self.query_state.history_drive_shared = None
                self.controls.search_history.enabled = self.runtime.config.history_enabled
                self.controls.search_history.limit = self.runtime.config.history_limit
                self.controls.search_history.days = self.runtime.config.history_days
                if not self.runtime.config.history_enabled:
                    self.controls.completer.update([])
                    self.controls.completer.popup().hide()
                pass
                if self.runtime.config.preview_default != previous_config.preview_default:
                    self.controls.set_preview_position(self.runtime.config.preview_default if self.runtime.config.preview_default != 'auto' else 'right' if self.controls.width() >= 1500 else 'bottom')
                if self.runtime.config.default_zoom != previous_config.default_zoom:
                    zoom = self.runtime.config.default_zoom if self.runtime.config.default_zoom != 'auto' else 'page' if self.preview_state.preview_position == 'right' else 'width'
                    self.controls.preview.zoom.setCurrentIndex(self.controls.preview.zoom.findData(zoom))
                if self.runtime.config.preview_information != previous_config.preview_information:
                    self.controls.preview.set_information_mode(self.runtime.config.preview_information)
                if self.runtime.config.info_visible != previous_config.info_visible:
                    self.controls.preview.details_button.setChecked(self.runtime.config.info_visible)
                if self.runtime.config.result_view != previous_config.result_view:
                    self.controls.set_result_view(self.runtime.config.result_view, save=False)
                diagnostics.configure(self.runtime.settings_store.path.parent / 'logs', self.runtime.config.diagnostic_logging)
                trial = getattr(self.dialogs, 'session_trial_run', None)
                if trial:
                    trial.connection_changed()
                nas_check = getattr(self.dialogs, 'nas_check_dialog', None)
                if nas_check:
                    nas_check.jobs.invalidate()
                    nas_check.close()
                identity_changed = (previous_config.dsm_url, previous_config.username) != (self.runtime.config.dsm_url, self.runtime.config.username)
                connection_changed = any((getattr(previous_config, key) != getattr(self.runtime.config, key) for key in ('dsm_url', 'username', 'ca_bundle', 'drive_web_url', 'timeout_seconds')))
                if connection_changed:
                    flow = getattr(self.controls.dialog_parent, 'search_flow_part', None)
                    if flow is not None:
                        flow.stop_loading(cancel_batches=False)
                    self.runtime.account_search = None
                    self.runtime.search_account_ids = ()
                    approvals = getattr(self.runtime.service, 'preview_approvals', None)
                    self.runtime.service = self.runtime.service_factory(self.runtime.config)
                    if not identity_changed and approvals and hasattr(self.runtime.service, 'preview_approvals'):
                        self.runtime.service.preview_approvals.update(approvals)
                    self.services.transfers.bind_service(self.runtime.service)
                    location = getattr(self.controls.dialog_parent, 'network_location', None)
                    if location is not None:
                        location.invalidate()
                else:
                    self.runtime.service.config = self.runtime.config
                    if any((getattr(previous_config, key) != getattr(self.runtime.config, key) for key in ('local_mappings', 'smb_mappings', 'smb_fallback', 'storage_pin_strategy'))):
                        make_resolver = getattr(self.runtime.service, 'make_resolver', None)
                        if make_resolver is not None:
                            self.runtime.service.resolver = make_resolver()
                        else:
                            from ...drive.paths import PathResolver
                            config = self.runtime.config
                            self.runtime.service.resolver = PathResolver(config.local_mappings, config.smb_mappings,
                                                                         pin_strategy=config.storage_pin_strategy)
                if identity_changed:
                    window = self.controls.dialog_parent
                    directory = self.runtime.settings_store.account_data(self.runtime.config)
                    self.controls.search_history.path = directory / 'search-history.json'
                    window.saved_store.path = directory / 'saved-searches.json'
                    self.controls.completer.update([])
                    self.controls.completer.popup().hide()
                    self.progress.last_results = None
                    self.progress.stalled_offset = None
                    self.progress.server_warning = False
                    self.controls.model.clear()
                    self.controls.clear_preview()
                    self.controls.total.setText(SettingsFlowTexts.tr("0 results"))
                    self.controls.busy(False)
                    self.controls.set_connection_status('signed_out')
                    self.controls.status.setText(SettingsFlowTexts.tr("Settings saved. Sign in to DSM."))
                elif connection_changed:
                    self.controls.status.setText(SettingsFlowTexts.tr("Connection re-established; displayed results come from the previous session."))
                else:
                    self.controls.status.setText(SettingsFlowTexts.tr("Settings saved."))
                account_controls = getattr(self.controls.dialog_parent, 'account_controls', None)
                if account_controls is not None:
                    account_controls.refresh()
                program_action_allowed = True
            except (SearchError, OSError):
                self.controls.status.setText(SettingsFlowTexts.tr("Could not save settings."))
        self.dialogs.settings_dialog = None
        dialog.hide()
        if program_action_allowed and result == QDialog.DialogCode.Accepted and getattr(dialog, 'restart_language', False):
            self.restart_for_language()
            return
        requested = getattr(dialog, 'requested_tool', '')
        if requested and program_action_allowed:
            if requested == 'ocr_setup':
                self.controls.open_ocr_setup()
            else:
                self.controls.entry_open_update_dialog()
                self.services.tool_updates.request(requested)

    def restart_for_language(self):
        from ...language_session import restart

        try:
            restart(self.controls.dialog_parent)
        except (OSError, SearchError):
            self.controls.status.setText(LanguageRestartTexts.tr("The app could not restart."))
            self.controls.status.show()

    def language_change_blocked(self):
        """The locks of the settings: none while the app closes or a connection action runs."""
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
