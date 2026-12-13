import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from tests.main_parts_fixture import composition

class ConnectionGateTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_every_nonconnected_state_blocks_all_search_entry_points(self):
  w=composition(self);w.search_input.setText('Rechnung')
  for state in ['signed_out','logged_out','expired','offline']:
   with self.subTest(state=state),patch.object(w.service,'search') as search:
    w.set_connection_status(state);w.prepare_query();w.start_search();search.assert_not_called()
    self.assertFalse(w.search_button.isEnabled());self.assertTrue(w.reconnect_button.isVisible())
    self.assertEqual(w.connection.presentation.code, state)
    self.assertEqual(w.reconnect_button.text(),'Sign in' if state in ['signed_out','logged_out','expired'] else 'Reconnect')
  w.set_connection_status('connected');w.prepare_query();self.assertTrue(w.search_button.isEnabled())
 def test_expired_session_action_requests_login(self):
  w=composition(self);w.set_connection_status('expired');calls=[]
  w.search_flow_part.login_requested.disconnect();w.search_flow_part.login_requested.connect(lambda:calls.append(True))
  w.reconnect_button.click();self.assertEqual(calls,[True])
