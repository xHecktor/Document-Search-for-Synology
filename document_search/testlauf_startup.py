"""Measure cold typing during the first ten seconds the window can accept input."""
from time import perf_counter

from PySide6.QtCore import QObject, QTimer, Qt
from PySide6.QtTest import QTest

INPUT_READY_LIMIT_MS = 250
GUI_GAP_LIMIT_MS = 100


class StartupTyping(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.field = window.search_input
        self.result = None
        self.gaps = []
        self.late_intervals = []
        self.tasten = []
        self.text = 'rechnung'
        self.heartbeat = QTimer(self)
        self.heartbeat.setTimerType(Qt.TimerType.PreciseTimer)
        self.heartbeat.timeout.connect(self.beat)
        self.keyboard = QTimer(self)
        self.keyboard.setTimerType(Qt.TimerType.PreciseTimer)
        self.keyboard.setInterval(100)
        self.keyboard.timeout.connect(self.type_letter)
        QTimer.singleShot(0, self, self.start_at_first_paint)

    def start_at_first_paint(self):
        if self.window.closing:
            return
        if getattr(self.window, 'first_paint_at', None) is None:
            QTimer.singleShot(10, self, self.start_at_first_paint)
            return
        self.original = self.field.text()
        self.started = self.window.first_paint_at
        self.field.clear()
        self.field.setFocus()
        self.input_ready = self.last = perf_counter()
        self.heartbeat.start(10)
        self.type_letter()
        self.keyboard.start()

    def type_letter(self):
        offset = len(self.tasten)
        started = perf_counter()
        QTest.keyClicks(self.field, self.text[offset])
        self.tasten.append(round((perf_counter() - started) * 1000, 2))
        if len(self.tasten) == len(self.text):
            self.keyboard.stop()

    def beat(self):
        now = perf_counter()
        gap = round((now - self.last) * 1000, 2)
        self.gaps.append(gap)
        if gap > GUI_GAP_LIMIT_MS:
            self.late_intervals.append({
                'beginn_ms': round((self.last - self.started) * 1000, 2),
                'ende_ms': round((now - self.started) * 1000, 2),
            })
        self.last = now
        if now - self.input_ready >= 10:
            self.heartbeat.stop()
            self.keyboard.stop()
            self.result = dict(eingabe=self.field.text(), tasten_ms=self.tasten,
                               gui_intervall_max_ms=max(self.gaps), abstand_ms=100,
                               erstes_bild_bis_eingabebereit_ms=round((self.input_ready - self.started) * 1000, 2),
                               eingabebereit_grenze_ms=INPUT_READY_LIMIT_MS,
                               haenger_ueber_100_ms=[gap for gap in self.gaps if gap > GUI_GAP_LIMIT_MS])
            self.field.setText(self.original)


def check_startup_typing(runner):
    measurement = getattr(runner, 'startup_typing', None)
    if measurement is None or measurement.result is None:
        raise AssertionError('The typing measurement at the start of the program is missing.')
    runner.extra.update(measurement.result, start_diagnose=runner.startup_short_stalls,
                        gui_pausen=measurement.late_intervals, qt_ereignisse=runner.startup_qt)
    if measurement.result['erstes_bild_bis_eingabebereit_ms'] > INPUT_READY_LIMIT_MS:
        raise AssertionError('More than 250 ms passed from the first picture until input was possible.')
    if measurement.result['eingabe'] != 'rechnung' or measurement.result['haenger_ueber_100_ms']:
        raise AssertionError('At the start of the program characters were missing or the GUI tick stalled for more'
                             ' than 100 ms.')
