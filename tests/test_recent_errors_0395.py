import tempfile,unittest
from unittest.mock import patch
from datetime import datetime,timedelta
from document_search import diagnostics
from document_search.errors import ConfigurationError
from document_search.ui.settings_diagnosis import friendly_error

class RecentErrorTests(unittest.TestCase):
 def test_release_reason_survives_and_repetitions_within_minute_fold(self):
  diagnostics.RECENT_ERRORS.clear();self.addCleanup(diagnostics.RECENT_ERRORS.clear)
  with tempfile.TemporaryDirectory() as folder:
   diagnostics.configure(folder)
   try:
    error=ConfigurationError('private raw text');error.diagnostic_area='Ghostscript';error.diagnostic_state='Release';error.diagnostic_reason='GitHub begrenzt Abfragen';error.http_status=403
    start=datetime.now().astimezone()-timedelta(seconds=1)
    # Distinct times keep separate failures from folding into the same log record.
    with patch.object(diagnostics,'datetime',wraps=datetime) as clock:
     clock.now.side_effect=[start+timedelta(milliseconds=i) for i in range(5)]
     for _ in range(5):diagnostics.failure('tool_install',error)
    rows=diagnostics.recent_errors();self.assertEqual(len(rows),1);self.assertEqual(rows[0]['count'],5)
    stamp,area,message=friendly_error(rows[0]);self.assertEqual(area,'Ghostscript');self.assertIn('Release: GitHub begrenzt Abfragen (HTTP 403)',message);self.assertIn('5 ×',message);self.assertNotIn('private',message)
    earlier=dict(diagnostics.RECENT_ERRORS[0],occurred_at=(start-timedelta(seconds=70)).isoformat());diagnostics.RECENT_ERRORS.append(earlier)
    self.assertEqual(len(diagnostics.recent_errors()),2)
   finally:diagnostics.shutdown()
 def test_expected_failures_have_no_unexpected_caption(self):
  for kind in ('ConfigurationError','TransportError','TimeoutError'):
   self.assertNotIn('Unerwartet',friendly_error(('12:00','unknown',kind))[2])
