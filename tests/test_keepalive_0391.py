import tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from document_search.auth.manager import SessionManager
from document_search.ui.credential_panel import confirmed_session_text

class KeepaliveTests(unittest.TestCase):
 def manager(self):
  self.now=10000
  return SessionManager(SimpleNamespace(config=SimpleNamespace(dsm_idle_minutes=0)),clock=lambda:self.now)
 def test_no_measurement_needed_and_user_idle_stops_requests(self):
  manager=self.manager();manager.state='Verbunden';self.assertEqual(manager.keepalive_interval(),300)
  manager.service.config.dsm_idle_minutes=3;self.assertEqual(manager.keepalive_interval(),60)
  self.now+=1800;self.assertIsNone(manager.keepalive_interval())
 def test_expiry_after_pings_persists_and_version_update_retries(self):
  with tempfile.TemporaryDirectory() as folder:
   manager=self.manager();path=Path(folder)/'policy.json';manager.configure_keepalive(path);manager.state='Verbunden';manager.observe_version('7.3');manager.last_keepalive_at=self.now
   manager.expired_despite_keepalive();self.assertIsNone(manager.keepalive_interval());self.assertIn('Abgeschaltet',manager.keepalive_status())
   restored=self.manager();restored.configure_keepalive(path);restored.state='Verbunden';restored.observe_version('7.3');self.assertIsNone(restored.keepalive_interval())
   restored.observe_version('7.4');self.assertEqual(restored.keepalive_interval(),300)
 def test_unverified_activity_has_no_confirmation_timestamp(self):
  manager=self.manager();manager.activity(verified=False);self.assertEqual(confirmed_session_text(manager),'aktiv, noch nicht bestätigt')
  manager.activity();self.assertIn('zuletzt bestätigt',confirmed_session_text(manager))

 def test_expected_idle_expiry_does_not_disable_the_next_active_session(self):
  manager=self.manager();manager.state='Verbunden';manager.last_keepalive_at=self.now;self.now+=1800
  manager.expired_despite_keepalive();self.assertIsNone(manager.keepalive_blocked)
