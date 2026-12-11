"""Auftrag 42 Z1. Zeichnen der produktiven Trefferliste mit erfundenen Daten."""
import json
import platform
from statistics import median
import subprocess

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QAbstractSlider

from . import console_process, diagnostics
from .config.settings import Config, SettingsStore
from .search.counts import NativeCounts
from .search.models import SearchHit, SearchPage
from .search.service import SearchResults
from .testlauf_echter_weg import _wait
from .testlauf_wait import wait_ms
from .ui.demo import DemoService
from .ui.latency import testlauf_work


class DrawingService(DemoService):
    def __init__(self, config, count):
        super().__init__(config)
        self.count = count
        self.pages = []

    def search(self, keyword, mode, offset, cancelled, *, size=None, **options):
        size = size or self.config.page_size
        hits = tuple(
            SearchHit(
                f'Rechnung {number:04d} – erfundenes Dokument.pdf',
                f'/erfunden/Ordner {number % 50:02d}/Rechnung {number:04d}.pdf',
                '', False, 'pdf', number * 1024, '2026-10-01', doc_id=f'erfunden-{number}',
                snippets=(f'Seite {number % 10 + 1} · Die <em>Rechnung</em> für die fiktive Bestellung '
                          f'{number} wurde geprüft und im Beispielordner für Oktober abgelegt.',),
                match_source='both',
            )
            for number in range(offset + 1, min(offset + size, self.count) + 1)
        )
        self.pages.append(len(hits))
        return SearchResults(SearchPage(hits, self.count, offset, size), (None,) * len(hits), keyword, mode)

    def indicate(self, query, cancelled):
        return NativeCounts(self.count, 0, 0, 0, 0)


def measurement_installed():
    from .ui.result_delegate import SafeResultDelegate, SnippetDelegate, SnippetDelegateContent
    from .ui.results_model import ResultsModel, ResultsProxy

    methods = (ResultsModel.row_data, ResultsProxy.paint_role_data,
               SafeResultDelegate.paint, SafeResultDelegate.paint_cell,
               SnippetDelegate.paint, SnippetDelegateContent.paint_base, SnippetDelegateContent.paint_group)
    return any(hasattr(method, '__wrapped__') for method in methods)


def probe_measurement():
    from .testlauf_startbild import main_command

    output = console_process.check_output(main_command('--zeichnen-messhuelle'),
                                         purpose='zeichnen_messhuelle', stderr=subprocess.DEVNULL,
                                         text=True, encoding='utf-8', timeout=20)
    value = json.loads(output)
    if type(value) is not bool:
        raise AssertionError('Messhüllen-Prüfung lieferte keinen Wahrheitswert.')
    return value


def paint_summary(samples):
    elapsed = [frame['elapsed_ms'] for frame in samples]
    return dict(bilder=len(samples), median_ms=round(median(elapsed), 2), hoechstens_ms=max(elapsed),
                bilder_ms=elapsed)


def paint_step(runner, step):
    if 'messhuelle_ausserhalb_testlauf' in step:
        installed = probe_measurement()
        runner.extra['messhuelle_ausserhalb_testlauf'] = installed
        if installed != step['messhuelle_ausserhalb_testlauf']:
            raise AssertionError(f'Messhülle außerhalb des Testlaufs: {installed}.')
        return

    from .ui.exceptions import PaintWarnings

    with PaintWarnings() as warnings:
        try:
            measure_window_paint(runner, step)
        finally:
            if warnings.count:
                runner.extra['qt_end_paint_warnungen'] = warnings.count
    if warnings.count:
        raise AssertionError('Qt meldet einen aktiven Painter am Ende des Zeichnens.')


def measure_window_paint(runner, step):
    from .ui.main_window import MainWindow

    app = QApplication.instance()
    if not measurement_installed() or not hasattr(app, 'watch_window'):
        raise AssertionError('Für Zeichenzeiten muss die Testlauf-Messung beim Start eingeschaltet sein.')
    config = Config(page_size=100, history_enabled=False, spelling_enabled=False, include_drive_shared=False)
    store = SettingsStore(runner.directory / f'zeichnen-{step["ansicht"]}' / 'settings.json')
    service = DrawingService(config, step['treffer'])
    with testlauf_work():
        window = MainWindow(config, store, service=service, service_factory=DemoService, demo=True)
    table = window.table
    frames = []

    def record(event):
        if event['event'] == 'result_table_paint' and window.model.rowCount():
            frames.append({key: event[key] for key in ('elapsed_ms', 'proxy_ms', 'cell_ms', 'kit_ms', 'delegate_ms')})

    previous_metrics = app.event_metrics
    diagnostics.add_listener(record)
    try:
        app.watch_window(window)
        window.set_result_view(step['ansicht'], save=False)
        window.show()
        _wait(lambda: getattr(window, "first_paint_at", None) is not None, 10, 'Das Zeichenfenster wurde nicht sichtbar.')
        window.resize(*step['fenster'])
        wait_ms(0)
        size = [window.width(), window.height()]
        if size != step['fenster']:
            raise AssertionError(f'Zeichenfenster hat {size} statt {step["fenster"]} Pixel.')
        QTest.keyClicks(window.search_input, 'Rechnung')
        _wait(window.search_button.isEnabled, 10, 'Die gestellte Suche lässt sich nicht starten.')
        QTest.mouseClick(window.search_button, Qt.MouseButton.LeftButton)
        _wait(lambda: window.model.rowCount() == step['treffer'] and not window.search_running(),
              30, lambda: f'Gestellte Suche lieferte {window.model.rowCount()} von {step["treffer"]} Treffern.')
        _wait(lambda: bool(frames), 10, 'Keine gemessenen Bilder mit Treffern.')
        wait_ms(100)

        first = frames[:step.get('bilder', 40)]
        runner.extra.update(treffer=window.model.rowCount(), seitengroessen=service.pages,
                            fenster=[window.width(), window.height()], ansicht=step['ansicht'],
                            plattform=platform.system(), skalierung=table.devicePixelRatioF(),
                            erstes_bild=first[0], erste_bilder=paint_summary(first))
        viewport = table.viewport()
        scroll_bar = table.verticalScrollBar()
        with testlauf_work():
            still = measure_frames(viewport, frames, step.get('bilder', 40))
            runner.extra['ruhe'] = paint_summary(still)
            if step.get('scrollen'):
                if not scroll_bar.maximum():
                    raise AssertionError('Die gestellte Trefferliste kann nicht gescrollt werden.')
                runner.extra['scrollen'] = paint_summary(
                    measure_frames(viewport, frames, step.get('bilder', 40), scroll_bar))
        check_limits(runner.extra, step)
    finally:
        diagnostics.remove_listener(record)
        app.event_metrics = previous_metrics
        window.close()
        window.deleteLater()


def measure_frames(viewport, samples, count, scroll_bar=None):
    results = []
    for _ in range(count):
        before = len(samples)
        if scroll_bar is not None:
            action = (QAbstractSlider.SliderAction.SliderToMinimum if scroll_bar.value() == scroll_bar.maximum()
                      else QAbstractSlider.SliderAction.SliderPageStepAdd)
            scroll_bar.triggerAction(action)
        viewport.repaint()
        if len(samples) <= before:
            raise AssertionError('Das Neuzeichnen der Trefferliste lieferte kein Bild.')
        results.append(max(samples[before:], key=lambda sample: sample['elapsed_ms']))
    return results


def check_limits(values, step):
    median_limit = step.get('median_hoechstens_ms', 20 if step['ansicht'] == 'snippets' else 30)
    max_limit = step.get('hoechstens_ms', 50)
    problems = []
    for key in ('erste_bilder', 'ruhe', 'scrollen'):
        if key not in values:
            continue
        result = values[key]
        if result['median_ms'] > median_limit:
            problems.append(f'{key}: Median {result["median_ms"]} ms statt höchstens {median_limit} ms')
        if result['hoechstens_ms'] > max_limit:
            problems.append(f'{key}: Maximum {result["hoechstens_ms"]} ms statt höchstens {max_limit} ms')
    if problems:
        raise AssertionError('. '.join(problems))
