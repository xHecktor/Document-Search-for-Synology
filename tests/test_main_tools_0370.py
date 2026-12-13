"""Program orchestration runs with fixed inputs and signals, without MainWindow."""
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock,patch
from PySide6.QtCore import QSettings,QThreadPool
from PySide6.QtWidgets import QApplication,QLabel,QWidget,QMessageBox
from document_search.ui.message_dialog import MessageBox as QMessageBox
from document_search.config.settings import Config,SettingsStore
from document_search.ui.main.runtime import Runtime
from document_search.ui.main.tasks import TaskBus
from document_search.ui.main.dialogs import Dialogs
from document_search.ui.main.tools import ToolControls,ToolState,ToolsController

class ToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.parent=QWidget();self.addCleanup(self.parent.close)
        self.parent.refresh_update_banner=Mock()
        self.status=QLabel(self.parent);self.notice=QLabel(self.parent)
        self.runtime=Runtime(Config(),SettingsStore(Path(self.temp.name)/'settings.json'),Mock(),None)
        self.tasks=TaskBus(QThreadPool());self.state=ToolState(update_checker=lambda:('current',''))
        self.updater=Mock();self.updater.installing=False
        layout = QSettings(str(Path(self.temp.name) / 'layout.ini'), QSettings.Format.IniFormat)
        self.part=ToolsController(self.runtime,self.tasks,self.state,ToolControls(self.status,self.notice,self.parent,layout),Dialogs(),self.updater)
    def test_update_lifecycle_keeps_own_identifier_and_ignores_stale_result(self):
        queued=[]
        with patch.object(self.tasks.pool,'start',side_effect=queued.append):self.part.check_updates()
        self.assertEqual(queued[0].kind,'updates')
        identifier=self.state.update_id
        self.part.completed(identifier+1,'updates',('available','9.0.0','synthetisch'))
        self.assertIsNone(self.state.update_state)
        self.part.completed(identifier,'updates',('available','9.0.0','synthetisch'))
        self.assertEqual(self.state.update_state,'available');self.assertEqual(self.state.available_version,'9.0.0');self.parent.refresh_update_banner.assert_called_once()
        self.assertIsNone(self.state.update_id)
    def test_configuration_is_shared_data_and_a_declined_installation_starts_nothing(self):
        self.state.update_state='available';self.state.available_version='9.0.0'
        requests=[];self.part.request_started.connect(lambda *args:requests.append(args))
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.No),patch('document_search.updates.restart_for_update') as restart:
            self.part.install_update();restart.assert_not_called()
        self.assertEqual(requests,[])
    def test_installation_failure_remains_visible_and_requests_only_ui_busy_change(self):
        self.tasks.action_id=7;busy=[];self.part.busy_requested.connect(busy.append)
        with patch('document_search.installation_scope.launch_update',side_effect=OSError()):
            self.assertTrue(self.part.completed(7,'installer_download',Path(self.temp.name)/'synthetic.exe'))
        self.assertEqual(busy,[False]);self.assertIn('Could not start',self.status.text())
    def test_program_dialog_is_requested_through_a_signal(self):
        value=object();self.part.programs_requested.connect(lambda reply:reply.resolve(value))
        self.assertIs(self.part.programs_window(),value)


class CompositionTests(unittest.TestCase):
    def test_busy_signal_is_wired_to_the_main_window_controls(self):
        from tests.main_parts_fixture import composition
        from unittest.mock import patch
        window=composition(self)
        window.tools.busy_requested.emit(True)
        self.assertFalse(window.login_button.isEnabled())
        window.tools.busy_requested.emit(False)
        self.assertTrue(window.login_button.isEnabled())
