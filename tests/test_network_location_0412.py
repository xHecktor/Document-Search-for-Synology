"""Network location in 0.41.2: unknown location, thresholds with a margin, quiet start."""
import unittest

from PySide6.QtWidgets import QApplication

APP = QApplication.instance() or QApplication([])


class NetworkLocation0412Tests(unittest.TestCase):
    def test_unknown_network_location_shows_connected_with_hint(self):
        from document_search.ui.main.connection import connection_presentation
        from tests.main_parts_fixture import composition
        w = composition(self)
        location = w.network_location
        w.connection.presentation = connection_presentation('connected')
        location.set_latency(None)
        self.assertEqual(w.connection_button.text(), 'Connected')
        self.assertEqual(w.connection_button.toolTip(), 'Network location unknown, remote connection limits active')
        self.assertFalse(w.service.network_home)
        location.set_latency(4)
        self.assertEqual(w.connection_button.text(), 'Connected on home network')
        location.set_latency(28)
        self.assertEqual(w.connection_button.text(), 'Connected on home network')
        location.set_latency(31)
        self.assertEqual(w.connection_button.text(), 'Connected remotely')
        location.set_latency(22)
        self.assertEqual(w.connection_button.text(), 'Connected remotely')
        location.set_latency(None)
        self.assertEqual(w.connection_button.text(), 'Connected')

    def test_high_initial_value_needs_confirmation_and_high_values_under_load_defer(self):
        import threading
        from types import SimpleNamespace
        from document_search.ui.main.connection import connection_presentation
        from tests.main_parts_fixture import composition
        w = composition(self)
        location = w.network_location
        w.connection.presentation = connection_presentation('connected')
        location.set_latency(None)
        location.service = w.service
        location.task = SimpleNamespace(cancelled=threading.Event())
        location.completed(1, 'network_location', 27.5)
        self.assertEqual(w.connection_button.text(), 'Connected')
        self.assertTrue(location.retry.isActive())
        location.retry.stop()
        location.completed(1, 'network_location', 6.3)
        self.assertEqual(w.connection_button.text(), 'Connected on home network')
        self.assertAlmostEqual(location.latency, 6.3)
        for attempt in range(1, 4):
            location.completed(1, 'network_location', 45, requests_active=True)
            self.assertEqual(w.connection_button.text(), 'Connected on home network')
            self.assertEqual(location.external_deferrals[w.service.config.dsm_url], attempt)
            self.assertTrue(location.retry.isActive())
            self.assertEqual(location.retry.interval(), 5000)
            location.retry.stop()
        location.completed(1, 'network_location', 40, requests_active=True)
        self.assertEqual(w.connection_button.text(), 'Connected on home network')
        self.assertTrue(location.retry.isActive())
        location.retry.stop()
        location.completed(1, 'network_location', 43, requests_active=True)
        self.assertEqual(w.connection_button.text(), 'Connected remotely')
        self.assertEqual(location.latency, 40)
        self.assertFalse(location.retry.isActive())
        self.assertEqual(location.external_deferrals, {})

    def test_external_confirmation_survives_a_busy_retry(self):
        from threading import Event
        from types import SimpleNamespace
        from tests.main_parts_fixture import composition

        w = composition(self)
        location = w.network_location
        location.set_latency(6)
        location.service = w.service
        location.task = SimpleNamespace(cancelled=Event())
        for latency, busy in ((31, False), (35, True)):
            location.completed(1, 'network_location', latency, requests_active=busy)
            self.assertTrue(location.home)
            self.assertTrue(location.retry.isActive())
            location.retry.stop()
        location.completed(1, 'network_location', 42)
        self.assertFalse(location.home)
        self.assertEqual(location.latency, 31)

    def test_nas_request_during_probe_counts_even_if_it_finishes_first(self):
        import threading
        from document_search.api.transport import HttpsTransport
        from document_search.ui.network_location import measure_with_activity

        url = 'https://nas.example.invalid'
        transport = HttpsTransport(url + ':5001')

        def measure(_url, cancelled):
            with transport.request_slot(cancelled):
                pass
            return 31

        self.assertEqual(measure_with_activity(url, threading.Event(), measure=measure), (31, True))

    def test_measurement_uses_high_resolution_clock(self):
        import inspect, time
        from document_search.ui.network_location import measure_latency
        self.assertIs(inspect.signature(measure_latency).parameters['clock'].default, time.perf_counter)

    def test_first_measurement_waits_for_quiet_start(self):
        from tests.main_parts_fixture import composition
        w = composition(self)
        location = w.network_location
        location.quiet = False
        location.started = True
        location.probe()
        self.assertIsNone(location.task)


class HistoryEnterTests(unittest.TestCase):
    """While the list is open, Windows sends keys to the popup (found in 0.41.1)."""

    def setUp(self):
        from PySide6.QtWidgets import QLineEdit
        from document_search.ui.suggestion_popup import SuggestionCompleter
        self.field = QLineEdit()
        self.completer = SuggestionCompleter(self.field)
        self.field.setCompleter(self.completer)
        self.field.show()
        self.completer.history_mode = True
        entry = dict(schema=2, nas_query={'text': 'Alt'}, result_filters={}, options={}, created_at='')
        self.completer.update([('Alt', 'history', {'history': entry}, 'Alt')])
        self.completer.complete()
        APP.processEvents()
        self.activated, self.returned = [], []
        self.completer.activated[str].connect(self.activated.append)
        self.field.returnPressed.connect(lambda: self.returned.append(self.field.text()))
        self.field.setText('Synthetisch')
        self.completer.popup().setCurrentIndex(self.completer.completionModel().index(0, 0))

    def tearDown(self):
        self.completer.popup().hide()
        self.field.close()

    def key(self, target, key):
        from PySide6.QtCore import QCoreApplication, QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        QCoreApplication.sendEvent(target, QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))
        APP.processEvents()

    def test_enter_on_popup_without_choice_starts_typed_text(self):
        from PySide6.QtCore import Qt
        if not self.completer.popup().isVisible():
            self.skipTest('Popup nicht sichtbar')
        self.key(self.completer.popup(), Qt.Key.Key_Return)
        self.assertEqual(self.activated, [])
        self.assertEqual(self.returned, ['Synthetisch'])
        self.assertFalse(self.completer.popup().isVisible())

    def test_highlight_keeps_typed_text(self):
        self.completer.popup().setCurrentIndex(self.completer.completionModel().index(0, 0))
        self.completer.highlighted[str].emit(self.completer.pathFromIndex(self.completer.completionModel().index(0, 0)))
        APP.processEvents()
        self.assertEqual(self.field.text(), 'Synthetisch')

    def test_empty_field_enter_takes_highlighted_entry(self):
        from PySide6.QtCore import Qt
        if not self.completer.popup().isVisible():
            self.skipTest('Popup nicht sichtbar')
        self.field.setText('')
        self.completer.popup().setCurrentIndex(self.completer.completionModel().index(0, 0))
        self.key(self.completer.popup(), Qt.Key.Key_Return)
        self.assertEqual(len(self.activated), 1)

    def test_arrow_key_then_enter_chooses_entry(self):
        from PySide6.QtCore import Qt
        if not self.completer.popup().isVisible():
            self.skipTest('Popup nicht sichtbar')
        self.key(self.completer.popup(), Qt.Key.Key_Down)
        self.completer.popup().setCurrentIndex(self.completer.completionModel().index(0, 0))
        self.key(self.completer.popup(), Qt.Key.Key_Return)
        self.assertEqual(len(self.activated), 1)


if __name__ == "__main__":
    unittest.main()
