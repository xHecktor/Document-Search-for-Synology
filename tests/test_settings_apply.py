"""What accepting the settings changes in the running app, in order (``ui/main/settings_flow.py``)."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication, QDialog

from document_search.config.settings import Config
from document_search.drive.paths import PathMapping, PathResolver
from document_search.errors import SearchError
from document_search.ui.main import settings_flow
from document_search.ui.main.state import PreviewState, QueryState, SearchProgress

ACCEPTED = QDialog.DialogCode.Accepted
BASE = Config(dsm_url='https://nas.example', username='tester', two_factor=False)
SAVED = 'Settings saved.'


class SettingsApplyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.log = log = Mock()
        timer = SimpleNamespace(singleShot=lambda _delay, _owner, action: action())
        self.enterContext(patch.object(settings_flow, 'QTimer', timer))
        self.enterContext(patch.object(settings_flow.diagnostics, 'configure', log.logging))
        window = log.window
        window.network_location = log.location
        self.store = SimpleNamespace(save=log.save, path=Path('settings.json'), account_data=lambda _config: Path('data'))
        self.service = log.service
        self.runtime = SimpleNamespace(config=BASE, settings_store=self.store, service=self.service,
                                       service_factory=log.new_service, dictionary=log.dictionary,
                                       account_search='accounts', search_account_ids=('a',))
        self.dialogs = SimpleNamespace(settings_dialog=None, pdf_audit_dialog=None, session_trial_run=None, nas_check_dialog=None)
        self.controls = SimpleNamespace(**{name: getattr(log, name) for name in settings_flow.SettingsFlowControls.__dataclass_fields__})
        self.controls.dialog_parent = window
        self.controls.width = lambda: 1600
        self.preview_state = PreviewState(preview_position='right')
        self.query_state = QueryState(history_drive_shared=True)
        self.progress = SearchProgress(last_results=object(), stalled_offset=3, server_warning=True)
        self.flow = settings_flow.SettingsFlow(self.controls, self.dialogs, self.preview_state, self.progress,
                                               self.query_state, self.runtime,
                                               SimpleNamespace(tool_updates=log.tools, transfers=log.transfers), None)

    def finish(self, result=ACCEPTED, *, before=BASE, dialog=None, **changes):
        """Accept the settings with ``changes``; the calls in order without those of every acceptance."""
        self.runtime.config = before
        dialog = dialog or SimpleNamespace(hide=self.log.hide)
        dialog.config = replace(before, **changes)
        self.dialogs.settings_dialog = dialog
        self.log.reset_mock()
        self.flow.finish_settings(dialog, result)
        always = {'save', 'logging', 'status.setText', 'window.account_controls.refresh', 'hide'}
        return [name for name, _, _ in self.log.mock_calls if name not in always and '__' not in name]

    def test_visible_settings_show_the_asked_page(self):
        for page, shown in (('credentials', 'connection'), ('abbyy', 'programs'), ('storage', 'storage')):
            with self.subTest(page):
                self.dialogs.settings_dialog = dialog = Mock()
                dialog.isVisible.return_value = True
                dialog.extra_components.keys = ['abbyy']
                with patch.object(self.flow, 'apply_storage_account') as account:
                    self.flow.edit_settings(page)
                self.assertEqual(account.called, page == 'storage')
                dialog.tabs.set_page.assert_called_once_with(shown)
                dialog.activateWindow.assert_called_once_with()

    def status(self):
        return self.log.status.setText.call_args.args[0]

    def test_unchanged_settings_are_saved_and_shown(self):
        self.assertEqual(self.finish(), [])
        names = [name for name, _, _ in self.log.mock_calls]
        self.assertEqual(names, ['save', 'logging', 'status.setText', 'window.account_controls.refresh', 'hide'])
        self.assertEqual(self.status(), SAVED)
        self.assertIs(self.service.config, self.runtime.config)
        self.assertIsNone(self.dialogs.settings_dialog)

    def test_each_change_updates_its_part_of_the_app(self):
        related = 'window.search_flow_part.related.'
        off = [related + 'cancel_warm_up', related + 'stop_wordlists', related + 'clear_spelling',
               'window.query_bar_part.set_spelling_suggestions', 'window.completer.popup', 'window.completer.popup().hide']
        languages = ['dictionary.invalidate_vocabulary', related + 'cancel_content_spellings', related + 'load_sources']
        cases = (
            ({}, {'spelling_enabled': False}, off),
            ({'spelling_enabled': False}, {'spelling_enabled': True}, [related + 'start_wordlists']),
            ({}, {'photos_tile_contact': 'contact'}, ['window.tiles.photo_map.tile_settings_changed']),
            ({}, {'photos_pair_raw': not BASE.photos_pair_raw},
             ['model.update_photo_pairs', 'window.refresh_facets', 'window.update_load_controls']),
            ({}, {'document_languages': ('de',)}, languages + [related + 'store_changed']),
            ({}, {'disabled_thesauri': ('de',), 'office_executable': 'office'},
             languages + ['tools.check', related + 'store_changed']),
            ({}, {'office_executable': 'office'}, [related + 'load_sources', 'tools.check', related + 'store_changed']),
            ({}, {'disabled_translations': ('de',)}, ['dictionary.invalidate_vocabulary', related + 'store_changed']),
            ({}, {'ocr_languages': 'deu'}, ['tools.check'] * 3),
            ({}, {'abbyy_task_name': 'task'}, ['tools.check']),
            ({}, {'history_enabled': False}, ['completer.update', 'completer.popup', 'completer.popup().hide']),
            ({}, {'preview_default': 'bottom'}, ['set_preview_position']),
            ({}, {'default_zoom': '100'}, ['preview.zoom.findData', 'preview.zoom.setCurrentIndex']),
            ({}, {'preview_information': 'below'}, ['preview.set_information_mode']),
            ({}, {'info_visible': False}, ['preview.details_button.setChecked']),
            ({}, {'result_view': 'compact'}, ['set_result_view']),
            ({}, {'timeout_seconds': 9}, ['window.search_flow_part.stop_loading', 'new_service',
                                         'new_service().preview_approvals.update', 'transfers.bind_service',
                                         'location.invalidate']),
            ({}, {'smb_fallback': False}, ['service.make_resolver']),
        )
        for before, changes, expected in cases:
            with self.subTest(changes=changes):
                self.runtime.service = self.service
                self.assertEqual(self.finish(before=replace(BASE, **before), **changes), expected)

    def test_spelling_waits_for_the_word_lists(self):
        self.log.dictionary.sources_ready = False
        self.assertEqual(self.finish(before=replace(BASE, spelling_enabled=False), spelling_enabled=True), [])

    def test_automatic_preview_and_zoom_follow_window_and_position(self):
        for width, position in ((1500, 'right'), (1499, 'bottom')):
            self.controls.width = lambda width=width: width
            self.finish(before=replace(BASE, preview_default='right'), preview_default='auto')
            self.log.set_preview_position.assert_called_once_with(position)
        for position, zoom in (('right', 'page'), ('bottom', 'width')):
            self.preview_state.preview_position = position
            self.finish(before=replace(BASE, default_zoom='100'), default_zoom='auto')
            self.log.preview.zoom.findData.assert_called_once_with(zoom)

    def test_open_windows_follow_the_settings(self):
        self.dialogs.pdf_audit_dialog = self.log.audit
        self.dialogs.session_trial_run = self.log.trial
        self.dialogs.nas_check_dialog = self.log.nas_check
        self.assertEqual(self.finish(include_drive_shared=not BASE.include_drive_shared),
                         ['audit.refresh_option_summary', 'trial.connection_changed', 'nas_check.jobs.invalidate',
                          'nas_check.close'])
        self.assertIsNone(self.query_state.history_drive_shared)

    def test_other_connection_keeps_results_and_approvals_of_the_same_account(self):
        self.service.preview_approvals = {'approval'}
        self.log.new_service.return_value.preview_approvals = set()
        self.finish(ca_bundle='bundle')
        self.assertEqual(self.runtime.service.preview_approvals, {'approval'})
        self.assertEqual((self.runtime.account_search, self.runtime.search_account_ids), (None, ()))
        self.assertEqual(self.status(), 'Connection re-established; displayed results come from the previous session.')
        self.assertIsNotNone(self.progress.last_results)

    def test_other_account_clears_the_window(self):
        self.service.preview_approvals = {'approval'}
        self.log.new_service.return_value.preview_approvals = set()
        calls = self.finish(username='other')
        self.assertEqual(calls[4:], ['completer.update', 'completer.popup', 'completer.popup().hide', 'model.clear',
                                     'clear_preview', 'total.setText', 'busy', 'set_connection_status'])
        self.assertEqual(self.runtime.service.preview_approvals, set())
        self.assertEqual((self.progress.last_results, self.progress.stalled_offset, self.progress.server_warning),
                         (None, None, False))
        self.assertEqual(self.controls.search_history.path, Path('data/search-history.json'))
        self.assertEqual(self.log.window.saved_store.path, Path('data/saved-searches.json'))
        self.log.set_connection_status.assert_called_once_with('signed_out')
        self.assertEqual(self.status(), 'Settings saved. Sign in to DSM.')

    def test_service_without_its_own_resolver_gets_the_new_mappings(self):
        self.runtime.service = SimpleNamespace(config=None, resolver=None)
        mapping = PathMapping('/share', r'D:\Folder')
        self.finish(local_mappings=(mapping,))
        self.assertIsInstance(self.runtime.service.resolver, PathResolver)
        self.assertEqual(tuple(self.runtime.service.resolver.local), (mapping,))

    def test_failed_saving_keeps_the_app_and_stops_the_program_action(self):
        for error in (SearchError('failed'), OSError()):
            self.log.save.side_effect = error
            dialog = SimpleNamespace(hide=self.log.hide, requested_tool='tesseract', restart_language=True)
            self.assertEqual(self.finish(dialog=dialog, spelling_enabled=False), [])
            self.assertEqual(self.status(), 'Could not save settings.')
            self.assertEqual(self.runtime.config, BASE)
            self.assertIsNone(self.dialogs.settings_dialog)

    def test_requested_program_or_restart_follows_after_closing(self):
        rejected = QDialog.DialogCode.Rejected
        for result in (ACCEPTED, rejected):
            dialog = SimpleNamespace(hide=self.log.hide, requested_tool='tesseract')
            self.assertEqual(self.finish(result, dialog=dialog), ['entry_open_update_dialog', 'tools.request'])
            dialog.requested_tool = 'ocr_setup'
            self.assertEqual(self.finish(result, dialog=dialog), ['open_ocr_setup'])
        dialog.restart_language = True
        with patch.object(self.flow, 'restart_for_language') as restart:
            self.assertEqual(self.finish(rejected, dialog=dialog), ['open_ocr_setup'])
            restart.assert_not_called()
            self.assertEqual(self.finish(dialog=dialog), [])
            restart.assert_called_once_with()

    def test_result_of_a_replaced_dialog_is_ignored(self):
        self.dialogs.settings_dialog = current = object()
        self.flow.finish_settings(SimpleNamespace(config=BASE), ACCEPTED)
        self.assertIs(self.dialogs.settings_dialog, current)
        self.assertEqual(self.log.mock_calls, [])


if __name__ == '__main__':
    unittest.main()
