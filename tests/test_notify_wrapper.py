"""Measuring wrapper without a Python override of ``notify``.

A Qt helper thread (QML loader thread) delivers events while the main thread, holding the GIL, waits for it in the
synchronous ``QQuickView.setSource``. With the former wrapper (``QtEventApplication.notify``) the helper thread needed
the GIL for every event: deadlock. Each case runs in a process of its own with a time limit (modeled on
``tests/test_photo_map_load.py``).
"""
import unittest

from tests.test_photo_map_load import MINIMAL, probe


class HelperThreadTests(unittest.TestCase):
    def test_qt_event_application_does_not_block_a_helper_thread(self):
        self.assertEqual(probe('setsource', MINIMAL), dict(status='Ready'))

    def test_testlauf_application_does_not_block_a_helper_thread(self):
        self.assertEqual(probe('setsource_testlauf', MINIMAL), dict(status='Ready'))
