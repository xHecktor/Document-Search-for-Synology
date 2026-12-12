"""Real GUI/client pagination with synthetic metadata and bounded fake network."""
import json
import time
import unittest
from unittest.mock import patch
from PySide6.QtCore import QTimer
from document_search.errors import ConfigurationError
from tests import test_native_counts_ui as fixture
from tests.test_client import hit,page


class PaginationStabilityTests(unittest.TestCase):
    setUpClass=classmethod(fixture.NativeCountUiTests.setUpClass.__func__)
    setUp=fixture.NativeCountUiTests.setUp
    wait=fixture.NativeCountUiTests.wait
    dispose=fixture.NativeCountUiTests.dispose
    def test_many_pages_partial_duplicates_and_observed_end_remain_responsive(self):
        rows=[hit(f'Datei{i}.txt',f'/synthetic/{i}.txt') for i in range(1500)]
        rows.insert(900,rows[100]);self.backend.native_override=1500
        original=self.backend.post;offsets=[];beats=[]
        def post(values):
            if not values['api'].endswith('.Search'):return original(values)
            offset=json.loads(values['from']);size=json.loads(values['size']);offsets.append(offset)
            return page(rows[offset:offset+size],90000)
        self.backend.post=post
        timer=QTimer();timer.setInterval(5);timer.timeout.connect(lambda:beats.append(time.monotonic()));timer.start()
        try:
            self.window.search_input.setText('first');self.window.search_button.click()
            self.wait(lambda:self.window.end_state=='observed' and not self.window.jobs and not self.window.prefetch_pending,seconds=30)
        finally:timer.stop()
        self.assertEqual(len(self.window.model.rows),1500)
        self.assertEqual(len({h.share_path for h,p in self.window.model.rows}),1500)
        self.assertEqual(offsets[-2:],[1501,1501]);self.assertIn('Abrufstatus: vollständig',self.window.result_status.extra)
        self.assertGreater(len(beats),2);self.assertLess(max(b-a for a,b in zip(beats,beats[1:])),.250)

    def test_interrupted_page_resumes_at_same_offset_then_finishes(self):
        rows=[hit(f'Datei{i}.txt',f'/synthetic/{i}.txt') for i in range(250)]
        original=self.backend.post;offsets=[];blocked=[True]
        def post(values):
            if not values['api'].endswith('.Search'):return original(values)
            offset=json.loads(values['from']);offsets.append(offset)
            if offset>=102 and blocked[0]:raise ConfigurationError('Synthetische Unterbrechung.')
            return page(rows[offset:offset+json.loads(values['size'])],90000)
        self.backend.post=post
        window = self.window
        progress = window.search_flow_part.search_progress

        def idle():
            return not window.jobs and not progress.loading and not progress.prefetch_pending

        def pagination_state():
            return (f'end_state={progress.end_state}, paused={progress.paused}, jobs={len(window.jobs)}, '
                    f'loading={progress.loading}, prefetch_pending={progress.prefetch_pending}, '
                    f'count_state={progress.count_state}, stalled_offset={progress.stalled_offset}, '
                    f'step_done={progress.step_done}, memory_full={progress.memory_full}, offsets={offsets}')

        self.window.search_input.setText('first');self.window.search_button.click()
        self.wait(lambda: progress.paused and idle(), state=pagination_state)
        saved=self.window.stalled_offset;self.assertEqual(saved,102)
        self.assertNotIn('Universal Search, Abrufstatus: vollständig',self.window.result_status.extra)
        blocked[0]=False;self.window.resume_loading()
        self.wait(lambda: progress.end_state == 'observed' and idle(), state=pagination_state)
        self.assertEqual(offsets.count(saved),2);self.assertEqual(len(self.window.model.rows),250)

    def test_reordered_repeated_page_pauses_without_duplicate_append(self):
        rows=[hit(f'Datei{i}.txt',f'/synthetic/{i}.txt') for i in range(2)]
        original=self.backend.post
        def post(values):
            if not values['api'].endswith('.Search'):return original(values)
            return page(rows if json.loads(values['from'])==0 else list(reversed(rows)),90000)
        self.backend.post=post
        self.window.search_input.setText('first');self.window.search_button.click()
        self.wait(lambda:self.window.paused and not self.window.jobs)
        self.assertEqual(len(self.window.model.rows),2)
        self.assertNotEqual(self.window.end_state,'observed');self.assertEqual(self.window.stalled_offset,2)
