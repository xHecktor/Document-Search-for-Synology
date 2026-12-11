"""Runde K: Karte unter überschriebenem ``notify`` laden, im eigenen Prozess.

Aufruf aus ``tests/test_karte_k.py`` mit Zeitgrenze (ein Deadlock lässt sich im selben Prozess nicht
abbrechen). ``python -m tests.karte_k_probe <art> <qml>``; Ausgabe eine JSON-Zeile.

Arten: ``ansicht`` (``qml_loading.load_view`` in einer ``QQuickView``), ``karte`` (``PhotoMap`` über den
Testlauf-Schritt ``karten_start`` mit ``TestlaufApplication``), ``setsource`` (altes synchrones
``setSource``, nur zum Nachstellen des Deadlocks), ``setsource_testlauf`` (dasselbe mit
``TestlaufApplication``). Seit Runde A überschreibt keine Hülle mehr ``notify``: ``setsource`` und
``setsource_testlauf`` laufen durch (Test in ``tests/test_runde_a_huelle.py``).
"""
import json
import os
import sys
import time
import unittest


def run_view(app, qml):
    from PySide6.QtCore import QTimer
    from PySide6.QtQuick import QQuickView
    from shiboken6 import delete

    from document_search.ui.qml_loading import load_view

    view = QQuickView()
    result = {}
    started = time.perf_counter()
    try:
        load_view(view, qml, ready=lambda root: result.update(status='ready', root=root is view.rootObject()),
                  failed=lambda text: result.update(status='failed', error=text))
        result['zurueck_ms'] = round((time.perf_counter() - started) * 1000)
        deadline = time.monotonic() + 15
        while 'status' not in result and time.monotonic() < deadline:
            QTimer.singleShot(20, app.quit)
            app.exec()
    finally:
        delete(view)
    result['dauer_ms'] = round((time.perf_counter() - started) * 1000)
    return result


def run_setsource(app, qml):
    from PySide6.QtCore import QUrl
    from PySide6.QtQuick import QQuickView

    view = QQuickView()
    view.setSource(QUrl.fromLocalFile(qml))
    return dict(status=view.status().name)


def run_map(app, qml):
    from pathlib import Path
    from unittest import mock

    from PySide6.QtTest import QTest

    from document_search.testlauf_karte_start import map_start_step
    from document_search.ui import photo_map
    from tests.test_nachtrag_42_r import window_runner

    case = unittest.TestCase()
    try:
        runner = window_runner(case)
        window = runner.window
        app.watch_window(window)
        window.resize(1200, 800)
        window.show()
        events = []
        real = photo_map.diagnostics.event
        record = lambda name, **values: (events.append(dict(name=name, **values)), real(name, **values))[1]
        with mock.patch.object(photo_map, 'embedded_map_available', lambda: True), \
                mock.patch.object(photo_map, 'MAP_QML', Path(qml)), \
                mock.patch.object(photo_map.diagnostics, 'event', record):
            started = time.perf_counter()
            map_start_step(runner, verify_webview=False)
            view = window.tiles.photo_map
            deadline = time.monotonic() + 15
            states = lambda: [e.get('state') for e in events if e['name'] == 'photo_map_load']
            while time.monotonic() < deadline and not {'qml_ready', 'qml'} & set(states()):
                QTest.qWait(20)
            result = dict(zustaende=states(), dauer_ms=round((time.perf_counter() - started) * 1000),
                          wurzel=view.webview is not None and view.webview.rootObject() is not None,
                          hinweis=view.notice.text(),
                          fehler=[e for e in events if e['name'] == 'photo_map_error'])
            view.shutdown()
        # Auftrag 44 S: Unter Windows stürzte der Prozess gelegentlich erst beim Abbau des Fensters ab
        # (``tearDown``, ``delete(window)``, Rückgabe 3), nachdem das Ergebnis feststand. Geprüft wird hier
        # das Laden der Karte, nicht der Abbau: Ergebnis ausgeben und den Prozess ohne Abbau beenden.
        print(json.dumps(result, ensure_ascii=False, default=str), flush=True)
        sys.stderr.flush()
        import shutil
        shutil.rmtree(runner.directory, ignore_errors=True)
        os._exit(0)
    finally:
        case.doCleanups()


def main(kind, qml):
    from document_search.ui.splitter_metrics import QtEventApplication, TestlaufApplication

    app = (TestlaufApplication if kind in ('karte', 'setsource_testlauf') else QtEventApplication)([])
    runs = {'ansicht': run_view, 'karte': run_map, 'setsource': run_setsource, 'setsource_testlauf': run_setsource}
    result = runs[kind](app, qml)
    print(json.dumps(result, ensure_ascii=False, default=str), flush=True)


if __name__ == '__main__':
    main(*sys.argv[1:3])
