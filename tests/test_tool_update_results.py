"""What each finished program job does with its result."""
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication, QWidget

from document_search.component_lifecycle import RemovalPlan
from document_search.config.settings import Config
from document_search.external_tools import ToolInfo, ToolPlan
from document_search.ocr.model_inventory import ModelLanguage
from document_search.tool_messages import note
from document_search.tool_states import has_status, state_key
from document_search.ui.message_dialog import MessageBox
from document_search.ui.tool_updates import ToolUpdates

YES, NO = MessageBox.StandardButton.Yes, MessageBox.StandardButton.No


class ToolUpdateResultTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.window = QWidget()
        self.addCleanup(self.window.deleteLater)
        self.window.config = Config()
        self.window.settings_store = Mock()
        self.window.settings_store.path = self.folder / 'settings.json'
        self.window.service = SimpleNamespace(config=self.window.config)
        self.window.settings_dialog = None
        self.window.closing = self.window.demo = False
        self.window.request_id = 0
        self.updates = ToolUpdates(self.window, Mock())
        self.updates.pool = Mock()
        self.updates.proofs = Mock()
        self.updates.sync_settings = Mock()
        self.changes = []
        self.updates.changed.connect(lambda: self.changes.append(1))
        self.question = self.enterContext(patch.object(MessageBox, 'question', return_value=YES))

    def job(self, key, kind):
        identifier = self.updates.submit(key, kind, Mock())
        self.changes.clear()
        return identifier

    def complete(self, key, kind, value, **attributes):
        identifier = self.job(key, kind)
        for name, attribute in attributes.items():
            setattr(self.updates.jobs[identifier], name, attribute)
        self.updates.completed(identifier, 'tool_' + kind, value)
        return identifier

    def test_results_without_a_receiver_are_ignored(self):
        updates = self.updates
        updates.completed(99, 'tool_check', None)
        identifier = self.job('libreoffice', 'check')
        updates.jobs[identifier].cancelled.set()
        updates.completed(identifier, 'tool_check', ToolInfo('libreoffice', True))
        updates.jobs[identifier].cancelled.clear()
        self.window.closing = True
        updates.completed(identifier, 'tool_check', ToolInfo('libreoffice', True))
        self.assertFalse(self.changes or updates.checked_bindings)

    def test_changed_path_discards_the_result(self):
        identifier = self.job('libreoffice', 'check')
        self.window.config = replace(self.window.config, office_executable='other')
        self.updates.completed(identifier, 'tool_check', ToolInfo('libreoffice', True))
        self.assertTrue(has_status(self.updates.states['libreoffice'], 'path_changed'))
        self.assertEqual((len(self.changes), self.updates.checked_bindings), (1, {}))

    def test_abbyy_check_brings_state_and_tasks(self):
        info, tasks = ToolInfo('abbyy', True), (object(),)
        self.complete('abbyy', 'abbyy_check', (info, tasks))
        self.assertIs(self.updates.states['abbyy'], info)
        self.assertIs(self.updates.abbyy_tasks, tasks)
        self.assertEqual(self.updates.checked_bindings['abbyy'], self.updates.binding('abbyy'))
        self.updates.proofs.remember.assert_not_called()

    def test_inventory_is_stored_and_handed_over(self):
        rows = (ModelLanguage('deu', 'Example language'),)
        info, callback = ToolInfo('tesseract', True, functional=True), Mock()
        identifier = self.job('tesseract', 'inventory')
        self.updates.custom_callbacks[identifier] = (callback, ToolInfo('tesseract'))
        self.updates.completed(identifier, 'tool_inventory', (info, rows))
        callback.assert_called_once_with(rows)
        self.assertEqual(self.updates.model_inventories, {'tesseract': rows})
        self.assertIs(self.updates.states['tesseract'], info)
        self.assertEqual(self.updates.function_bindings['tesseract'], self.updates.binding('tesseract'))
        stored = json.loads(self.updates.inventory_file.read_text(encoding='utf-8'))
        self.assertEqual([row['code'] for row in stored['tesseract']], ['deu'])
        self.assertEqual([path.name for path in self.folder.iterdir()], ['model-inventory.json'])

    def test_inventory_that_cannot_be_stored_is_still_shown(self):
        callback = Mock()
        identifier = self.job('tesseract', 'inventory')
        self.updates.custom_callbacks[identifier] = (callback, ToolInfo('tesseract'))
        with patch('os.replace', side_effect=OSError('Synthetic failure')):
            self.updates.completed(identifier, 'tool_inventory', (ToolInfo('tesseract', True), ()))
        callback.assert_called_once_with(())
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertNotIn('tesseract', self.updates.function_bindings)

    def test_custom_result_restores_the_state(self):
        baseline, callback = ToolInfo('libreoffice', True), Mock()
        identifier = self.job('libreoffice', 'custom')
        self.updates.custom_callbacks[identifier] = (callback, baseline)
        self.updates.completed(identifier, 'tool_custom', 'value')
        callback.assert_called_once_with('value')
        self.assertIs(self.updates.states['libreoffice'], baseline)
        self.assertNotIn('libreoffice', self.updates.active)

    def test_removal_through_windows_opens_its_settings(self):
        plan = RemovalPlan(ToolInfo('abbyy', True), 'windows')
        with patch('document_search.external.open_url') as opened:
            self.complete('abbyy', 'prepare_remove', (Mock(), plan))
        self.assertEqual(opened.call_args.args[0].toString(), 'ms-settings:appsfeatures')
        self.question.assert_not_called()
        self.assertEqual((self.updates.states['abbyy'], self.updates.active), (plan.info, {}))

    def test_removal_starts_after_the_answer(self):
        provider, plan = Mock(), RemovalPlan(ToolInfo('ocrmypdf', True), 'uv', explanation='Example explanation')
        self.question.return_value = NO
        self.complete('ocrmypdf', 'prepare_remove', (provider, plan))
        self.assertEqual(self.updates.active, {})
        self.assertIn('Example explanation', self.question.call_args.args[2])
        self.assertIn('OCRmyPDF (version unknown)', self.question.call_args.args[2])

        def close(*_):
            self.window.closing = True
            return YES
        self.question.side_effect = close
        self.complete('ocrmypdf', 'prepare_remove', (provider, plan))
        self.assertEqual(self.updates.active, {})
        self.window.closing, self.question.side_effect, self.question.return_value = False, None, YES
        with patch('document_search.component_lifecycle.execute_removal') as execute:
            self.complete('ocrmypdf', 'prepare_remove', (provider, plan))
        started = self.updates.active['ocrmypdf']
        self.assertEqual(self.updates.contexts[started][1], 'remove')
        self.assertIn(started, self.updates.cancel_events)
        self.updates.jobs[started].operation(Event())
        self.assertEqual(execute.call_args.args[:3], (provider, plan, self.updates.cancel_events[started]))

    def plan(self, key, **values):
        return ToolPlan(ToolInfo(key, False, available='2.0', **values), (), self.window.config)

    def test_setup_starts_with_the_selected_languages(self):
        provider = Mock(config=self.window.config)
        self.updates.select_install_languages = Mock(return_value='')
        self.complete('tesseract', 'prepare', (provider, self.plan('tesseract')))
        self.question.assert_not_called()
        self.assertEqual(self.updates.active, {})
        self.updates.select_install_languages.return_value = 'deu+fra'
        plan = self.plan('tesseract')
        self.complete('tesseract', 'prepare', (provider, plan))
        started = self.updates.active['tesseract']
        task = self.updates.jobs[started]
        self.assertEqual((task.initial_info, task.selected_languages), (plan.info, 'deu+fra'))
        self.assertEqual(provider.config.ocr_languages, 'deu+fra')
        self.assertEqual(self.question.call_args.args[1], 'Set up Tesseract')
        self.assertIn('in version 2.0.', self.question.call_args.args[2])
        task.operation(Event())
        executed, event, _ = provider.execute.call_args.args
        self.assertEqual(executed.config.ocr_languages, 'deu+fra')
        self.assertIs(event, self.updates.cancel_events[started])

    def test_setup_keeps_languages_and_stops_after_no_or_changed_settings(self):
        self.updates.select_install_languages = Mock()
        self.question.return_value = NO
        provider = Mock(config=self.window.config)
        self.complete('tesseract', 'prepare', (provider, self.plan('tesseract')), preserve_languages=True)
        self.assertTrue(has_status(self.updates.states['tesseract'], 'not_started'))
        self.complete('libreoffice', 'prepare', (provider, self.plan('libreoffice')))
        self.assertIn('LibreOffice is installed under Program Files', self.question.call_args.args[2])

        def change(*_):
            self.window.config = replace(self.window.config, office_executable='other')
            return YES
        self.question.side_effect = change
        self.complete('libreoffice', 'prepare', (provider, self.plan('libreoffice')))
        self.assertTrue(has_status(self.updates.states['libreoffice'], 'settings_changed'))
        self.assertEqual(self.updates.active, {})
        self.updates.select_install_languages.assert_not_called()

    def test_tesseract_setup_continues_with_the_language_files(self):
        self.updates.install_languages = Mock()
        value = ToolInfo('tesseract', True, **state_key('confirm_languages'))
        self.complete('tesseract', 'install', value, selected_languages='deu+fra')
        self.updates.install_languages.assert_called_once_with('deu+fra', default_after='deu+fra')
        self.assertEqual((self.updates.states['tesseract'], self.updates.active), (value, {}))
        self.complete('tesseract', 'install', value)
        self.updates.install_languages.assert_called_with(self.window.config.ocr_languages, default_after=None)

    def test_check_keeps_an_earlier_function_check(self):
        old = ToolInfo('libreoffice', True, '1.0', 'path', functional=True, checked_at='before', ready_languages=('deu',))
        new = ToolInfo('libreoffice', True, '1.0', 'path', validated=True, **state_key('current'))
        self.complete('libreoffice', 'check', new, baseline_info=old)
        self.assertFalse(self.updates.states['libreoffice'].functional)
        self.updates.proofs.remember.assert_not_called()
        self.updates.active.clear()
        self.updates.function_bindings['libreoffice'] = self.updates.binding('libreoffice')
        self.complete('libreoffice', 'check', replace(new, version='2.0'), baseline_info=old)
        self.assertFalse(self.updates.states['libreoffice'].functional)
        self.updates.active.clear()
        self.complete('libreoffice', 'check', new, baseline_info=old)
        state = self.updates.states['libreoffice']
        self.assertEqual((state.functional, state.ready_languages, state.function_checked_at), (True, ('deu',), 'before'))
        self.updates.proofs.remember.assert_called_once_with(state, self.window.config)

    def test_function_check_is_dated_and_ends_the_manual_setup(self):
        self.updates.manual_pending = {'libreoffice'}
        value = ToolInfo('libreoffice', True, functional=True)
        with patch('document_search.ui.tool_updates.stamp', return_value='now'):
            self.complete('libreoffice', 'function', value)
        self.assertEqual(self.updates.states['libreoffice'], replace(value, function_checked_at='now'))
        self.assertEqual(self.updates.manual_pending, set())
        self.assertEqual(self.updates.function_bindings['libreoffice'], self.updates.binding('libreoffice'))
        self.window.settings_store.save.assert_not_called()

    def install(self, key='libreoffice', **values):
        value = ToolInfo(key, True, path='new path', functional=True, **values)
        with patch('document_search.component_lifecycle.remember_install',
                   side_effect=OSError('Synthetic failure')) as remember:
            self.complete(key, 'install', value, initial_info=ToolInfo(key, False), selected_languages='deu')
        remember.assert_called_once()

    def test_installed_program_is_stored_in_the_settings(self):
        self.install()
        config = self.window.config
        self.assertEqual((config.office_executable, config.ocr_languages), ('new path', 'deu'))
        self.assertIs(self.window.service.config, config)
        self.window.settings_store.save.assert_called_once_with(config)
        self.updates.sync_settings.assert_called_once_with({'office_executable': 'new path', 'ocr_languages': 'deu'})
        self.assertEqual(self.updates.function_bindings['libreoffice'], ('new path',))
        self.assertEqual(len(self.changes), 1)

    def test_unknown_setting_of_an_installation_is_refused(self):
        self.install(settings=(('username', 'example'),))
        self.window.settings_store.save.assert_not_called()
        self.updates.proofs.remember.assert_not_called()
        self.assertFalse(self.changes or self.updates.function_bindings)

    def test_installed_path_that_cannot_be_stored_is_reported(self):
        self.window.settings_store.save.side_effect = OSError('Synthetic failure')
        before = self.window.config
        self.install()
        self.assertIs(self.window.config, before)
        self.assertEqual(self.updates.states['libreoffice'].message, note('path_not_saved'))
        # The proof keeps the result without the note.
        self.assertEqual(self.updates.proofs.remember.call_args.args[0].message, '')

    def test_removed_program_leaves_the_settings(self):
        self.window.config = replace(self.window.config, ocr_executable='old', ocr_engine='ocrmypdf')
        self.complete('ocrmypdf', 'remove', ToolInfo('ocrmypdf', False, message='Removed'))
        self.assertEqual((self.window.config.ocr_executable, self.window.config.ocr_engine), ('', 'auto'))
        self.assertIs(self.window.service.config, self.window.config)
        self.updates.sync_settings.assert_called_once_with({'ocr_executable': '', 'ocr_engine': 'auto'})
        self.assertEqual(self.updates.states['ocrmypdf'].message, note('engine_reset', 'Removed'))
        self.complete('ghostscript', 'remove', ToolInfo('ghostscript', False, message='Removed'))
        self.updates.sync_settings.assert_called_with({})
        self.assertEqual(self.updates.states['ghostscript'].message, 'Removed')

    def test_removal_with_remaining_files_or_a_write_error(self):
        self.complete('ocrmypdf', 'remove', ToolInfo('ocrmypdf', True))
        self.window.settings_store.save.assert_not_called()
        self.window.settings_store.save.side_effect = OSError('Synthetic failure')
        value = ToolInfo('paddleocr', True, settings=(('paddle_runtime', ''),))
        self.complete('paddleocr', 'remove', value)
        self.window.settings_store.save.assert_called_once()
        self.assertEqual(self.updates.states['paddleocr'].message, note('removed_unsaved'))


if __name__ == '__main__':
    unittest.main()
