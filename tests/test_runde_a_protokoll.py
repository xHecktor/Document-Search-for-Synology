"""Runde A, Punkt 2: ``protokoll_pruefen`` zählt Messereignisse nur, wenn der Plan sie nennt."""
import threading
import unittest
from collections import Counter
from types import SimpleNamespace

from document_search.testlauf_steps import ExtendedSteps

MEASUREMENTS = ('qt_ui_event', 'ui_stall', 'ui_startup_stall', 'gil_wait', 'result_table_paint')


def runner():
    counts = Counter({name: 3 for name in MEASUREMENTS})
    counts['ui_exception'] = 0
    durations = {name: Counter({113: 2, 250: 1}) for name in MEASUREMENTS}
    return SimpleNamespace(report=SimpleNamespace(lock=threading.Lock()), diagnostic_counts=counts,
                           diagnostic_durations=durations, diagnostic_events=[], extra={})


class ProtocolStepTests(unittest.TestCase):
    def test_unnamed_measurement_events_do_not_count(self):
        fake = runner()
        ExtendedSteps.protocol_step(fake, dict(ereignisse=['ui_exception'], hoechstens=0))
        self.assertEqual(fake.extra['ereignis_anzahlen'], {'ui_exception': 0})

    def test_named_measurement_events_count_from_ab_ms(self):
        fake = runner()
        with self.assertRaises(AssertionError):
            ExtendedSteps.protocol_step(fake, dict(ereignisse=['qt_ui_event'], hoechstens=0, ab_ms=200))
        self.assertEqual(fake.extra['ereignis_anzahlen'], {'qt_ui_event': 1})
        fake = runner()
        ExtendedSteps.protocol_step(fake, dict(ereignisse=['qt_ui_event'], hoechstens=0, ab_ms=300))
        self.assertEqual(fake.extra['ereignis_anzahl'], 0)
