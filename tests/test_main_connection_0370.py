"""The connection part can run with ordinary widgets and synthetic services."""
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication,QDialog,QWidget
from document_search.ui.kit import StatusButton
from document_search.config.settings import Config
from document_search.ui.main.connection import ConnectionController,ConnectionControls,connection_presentation
from document_search.ui.main.runtime import Runtime

class ConnectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.parent=QWidget();self.addCleanup(self.parent.close)
        self.button=StatusButton(parent=self.parent)
        self.information=tuple(QAction(self.parent) for _ in range(3))
        self.manager=SimpleNamespace(keepalive_evidence=None,last_activity=1,state='Verbunden',keepalive_interval=lambda *a,**k:60)
        self.service=Mock();self.service.sessions.return_value=self.manager
        self.runtime=Runtime(Config(dsm_url='https://nas.example.invalid:5001',username='synthetisch'),None,self.service,None)
        self.part=ConnectionController(self.runtime,ConnectionControls(self.button,self.information,self.parent))
    def test_presentation_is_pure_and_keeps_the_existing_states(self):
        self.assertEqual(connection_presentation('Verbunden ●').state,'connected')
        self.assertEqual(connection_presentation('DSM nicht erreichbar ○').state,'error')
        self.assertEqual(connection_presentation('Verbindung wird geprüft ○').state,'checking')
        self.assertEqual(connection_presentation('Abgemeldet ○',demo=True).text,'Demo · keine NAS-Verbindung')
    def test_status_and_information_need_no_window_subclass(self):
        changed=[];self.part.presentation_changed.connect(lambda:changed.append(True))
        self.part.set_connection_status('Verbunden ●');self.part.refresh_connection_information()
        self.assertEqual(self.button.property('connectionState'),'connected')
        self.assertEqual(self.information[1].text(),'NAS: nas.example.invalid:5001')
        self.assertEqual(len(changed),1)
        self.part.set_connection_status('Verbunden ●');self.assertEqual(len(changed),1)
    def test_keepalive_emits_a_request_only_when_idle_without_starting_network_work(self):
        requests=[];self.part.request_started.connect(lambda kind,operation:requests.append((kind,operation)))
        with patch('document_search.ui.main.connection.time.monotonic',return_value=100),patch('document_search.ui.main.connection.time.time',return_value=100):
            self.part.poll_session(jobs_active=True);self.assertEqual(requests,[])
            self.part.poll_session();self.assertEqual(requests[0][0],'session_check')
        self.service.check_session.assert_not_called()
    def test_outage_checks_at_three_ten_and_thirty_seconds(self):
        requests = []
        self.part.request_started.connect(lambda kind, operation: requests.append(kind))
        self.manager.keepalive_interval = lambda **_: None
        self.manager.state = 'DSM nicht erreichbar'
        with patch('document_search.ui.main.connection.time.monotonic') as clock:
            for second, expected in ((0, 0), (2, 0), (3, 1), (9, 1),
                                     (10, 2), (29, 2), (30, 3), (31, 3)):
                clock.return_value = second
                self.part.poll_session()
                self.assertEqual(requests, ['session_check'] * expected)
            self.manager.state = 'Verbunden'
            self.part.poll_session()
        self.assertEqual(self.button.property('connectionState'), 'connected')

    def test_declining_login_drops_credentials_and_emits_no_request(self):
        dialog=Mock();dialog.exec.return_value=QDialog.DialogCode.Rejected
        requests=[];reset=[]
        self.part.request_started.connect(lambda *args:requests.append(args))
        self.part.reauthentication_changed.connect(reset.append)
        with patch('document_search.ui.main.connection.LoginDialog',return_value=dialog):self.part.login()
        dialog.take_credentials.assert_called_once();self.assertEqual(requests,[]);self.assertEqual(reset,[False])

class CompositionTests(unittest.TestCase):
    def test_connection_request_is_wired_to_the_real_main_task_entry(self):
        from tests import test_ui as fixture
        fixture.UiTests.app=QApplication.instance() or QApplication([])
        case=fixture.UiTests();case.setUp()
        try:
            seen=[]
            with patch.object(case.window.pool,'start',side_effect=lambda task:seen.append(task)):
                case.window.connection.request_started.emit('session_check',lambda event:None)
            self.assertEqual(seen[-1].kind,'session_check')
            self.assertIsNone(case.window.action_id)
            self.assertIn(seen[-1].identifier,case.window.jobs)
            case.window.finished(seen[-1].identifier)
        finally:case.tearDown()
