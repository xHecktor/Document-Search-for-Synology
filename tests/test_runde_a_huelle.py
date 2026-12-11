"""Runde A, Punkt 1: Mess-Hülle ohne Python-Überschreibung von ``notify``.

Ein Qt-Hilfsthread (QML-Lade-Thread) stellt Ereignisse zu, während der Haupt-Thread im synchronen
``QQuickView.setSource`` mit der GIL auf ihn wartet. Mit der früheren Hülle (``QtEventApplication.notify``)
brauchte der Hilfsthread für jedes Ereignis die GIL: Deadlock (K). Jeder Fall läuft in einem eigenen Prozess
mit Zeitgrenze (Vorbild ``tests/test_karte_k.py``).
"""
import unittest

from tests.test_karte_k import MINIMAL, probe


class HelperThreadTests(unittest.TestCase):
    def test_qt_event_application_does_not_block_a_helper_thread(self):
        self.assertEqual(probe('setsource', MINIMAL), dict(status='Ready'))

    def test_testlauf_application_does_not_block_a_helper_thread(self):
        self.assertEqual(probe('setsource_testlauf', MINIMAL), dict(status='Ready'))
