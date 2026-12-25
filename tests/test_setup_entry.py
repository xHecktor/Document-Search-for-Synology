"""Which setup window opens (``AuxiliaryWindows.open_setup_assistant``)."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from document_search.ui.main.auxiliary_windows import AuxiliaryWindows


class SetupEntryTests(unittest.TestCase):
    def setUp(self):
        self.assistant = Mock(name='assistant', side_effect=lambda *_args, **_values: self.window())
        self.overview = Mock(name='overview', side_effect=lambda *_args: self.window())
        self.enterContext(patch('document_search.ui.setup_assistant.SetupAssistant', self.assistant))
        self.enterContext(patch('document_search.ui.setup_overview.SetupOverview', self.overview))
        self.enterContext(patch('shiboken6.isValid', lambda window: window.valid))
        self.completed = True
        self.owner = SimpleNamespace(layout_settings=SimpleNamespace(value=lambda *_args, **_values: self.completed),
                                     last_connection_check=None,
                                     connection=SimpleNamespace(presentation=SimpleNamespace(state='connected')))
        self.config = SimpleNamespace(dsm_url='https://nas.example', username='tester')
        self.dialogs = SimpleNamespace(setup_assistant=None, setup_overview=None)
        self.part = AuxiliaryWindows(SimpleNamespace(dialog_parent=self.owner), self.dialogs,
                                     SimpleNamespace(config=self.config), None)

    def window(self):
        return Mock(valid=True, closed=False, pending=None, boxes={'first': Mock(), 'second': Mock()})

    def test_finished_setup_opens_the_overview_once(self):
        first = self.part.open_setup_assistant()
        self.assertIs(self.part.open_setup_assistant(), first)
        self.assertEqual(self.overview.call_count, 1)
        self.assertEqual([name for name, _, _ in first.method_calls], ['show', 'raise_', 'activateWindow'] * 2)
        first.closed = True
        second = self.part.open_setup_assistant()
        self.assertIsNot(second, first)
        second.valid = False
        self.assertIsNot(self.part.open_setup_assistant(), second)
        self.assistant.assert_not_called()

    def test_overview_needs_a_connection_that_was_set_up_or_checked(self):
        cases = ((True, None, 'signed_out', True), (False, None, 'connected', False),
                 (False, 1.0, 'signed_out', False), (False, 1.0, 'connected', True))
        for self.completed, self.owner.last_connection_check, self.owner.connection.presentation.state, overview in cases:
            self.overview.reset_mock()
            self.dialogs.setup_overview = self.dialogs.setup_assistant = None
            self.part.open_setup_assistant()
            self.assertEqual(self.overview.called, overview)
        for name in ('dsm_url', 'username'):
            with patch.object(self.config, name, ''):
                self.overview.reset_mock()
                self.part.open_setup_assistant()
                self.overview.assert_not_called()

    def test_step_selection_or_inspection_opens_the_assistant(self):
        for values in (dict(step=2), dict(selected=('first',)), dict(inspect_only=True)):
            self.dialogs.setup_assistant = None
            self.assistant.reset_mock()
            dialog = self.part.open_setup_assistant(**values)
            self.assistant.assert_called_once_with(self.owner, values.get('selected', ()), step=values.get('step', 0),
                                                   inspect_only=values.get('inspect_only', False))
            self.assertEqual([name for name, _, _ in dialog.method_calls], ['show', 'raise_'])
            self.assertIs(self.dialogs.setup_assistant, None if 'inspect_only' in values else dialog)

    def test_open_assistant_is_reused_with_the_new_selection_and_step(self):
        dialog = self.part.open_setup_assistant(step=1)
        self.assertIs(self.part.open_setup_assistant(('second',), step=3), dialog)
        dialog.boxes['first'].setChecked.assert_called_once_with(False)
        dialog.boxes['second'].setChecked.assert_called_once_with(True)
        dialog.go_to.assert_called_once_with(3, force=True)
        dialog.activateWindow.assert_called_once_with()
        dialog.pending = object()
        self.part.open_setup_assistant(step=2)
        dialog.go_to.assert_called_once()
        dialog.pending, self.config.username = None, ''
        self.part.open_setup_assistant(step=2)
        dialog.go_to.assert_called_with(0, force=True)
        self.assertIsNot(self.part.open_setup_assistant(inspect_only=True), dialog)
        self.assertIs(self.dialogs.setup_assistant, dialog)
        dialog.closed = True
        self.assertIsNot(self.part.open_setup_assistant(step=2), dialog)


if __name__ == '__main__':
    unittest.main()
