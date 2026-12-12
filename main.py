"""Standalone Qt application; real DSM integration is performed locally on Windows."""

from time import perf_counter

STARTED_AT = perf_counter()

import argparse
import os
import sys
import platform
import sqlite3
from os import environ
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

if getattr(sys, "frozen", False) and sys.argv[1:2] == ["--wait-restart-pid"]:
    from document_search.updates import wait_for_exit

    wait_for_exit(int(sys.argv[2]))
    del sys.argv[1:3]

if sys.argv[1:] == ["--zeichnen-messhuelle"]:
    from document_search.testlauf_zeichnen import measurement_installed

    os.write(1, b"true\n" if measurement_installed() else b"false\n")
    raise SystemExit(0)

if len(sys.argv) == 4 and sys.argv[1] == "--speicher-messung":
    # Abnahme L, Punkt 10: Speicher je Treffer in einem frischen Prozess (Testlauf, erfundene Treffer).
    from document_search.testlauf_laden import measure_child

    raise SystemExit(measure_child(int(sys.argv[2]), int(sys.argv[3])))

if len(sys.argv)>2 and sys.argv[1]=='--preview-probe':
    from scripts.claude.vorschau_probe import main as probe_main
    probe_main(sys.argv[2:])
    raise SystemExit(0)

if len(sys.argv) == 4 and sys.argv[1] == "--preview-worker":
    from document_search.preview.on_demand import run_job

    raise SystemExit(run_job(sys.argv[2], sys.argv[3]))

if len(sys.argv) == 4 and sys.argv[1] == "--pdf-worker":
    from document_search.pdf_audit.worker import run_job

    raise SystemExit(run_job(sys.argv[2], sys.argv[3]))

if sys.argv[1:] == ["--pdf-position-worker"]:
    from document_search.ui.preview.position_worker import run_worker

    raise SystemExit(run_worker())

if len(sys.argv) == 4 and sys.argv[1] == "--ocr-worker":
    from document_search.ocr.worker import run_job

    raise SystemExit(run_job(sys.argv[2], sys.argv[3]))

if len(sys.argv) == 4 and sys.argv[1] == "--ocr-probe":
    from document_search.ocr.discovery import run_probe

    raise SystemExit(run_probe(sys.argv[2], sys.argv[3]))

if len(sys.argv) == 3 and sys.argv[1] == "--vocabulary-worker":
    from document_search.search.vocabulary_index import run_worker
    raise SystemExit(run_worker(sys.argv[2]))

if len(sys.argv) == 3 and sys.argv[1] == "--wordlist-worker":
    # Teil S4: Aufbau der Vorschlagssuche in eigenem Prozess (gepackt über die eigene .exe).
    from document_search.search.wordlists import run_worker
    raise SystemExit(run_worker(sys.argv[2]))

if len(sys.argv) == 4 and sys.argv[1] == "--tool-process":
    from document_search.tool_processes import run_job
    raise SystemExit(run_job(sys.argv[2], sys.argv[3]))

if len(sys.argv) in (3, 4) and sys.argv[1] == "--startbild":
    # Auftrag 42 Q-c: Startbild als eigener Prozess; lädt nur QApplication und kit.StartScreen.
    from document_search.ui.startbild_fenster import run as run_startbild
    raise SystemExit(run_startbild(sys.argv[2:]))

# Auftrag 42 Q-c: Startbild vom Bootstrap übernehmen oder selbst starten (gepackt: eigene .exe),
# dann „Programmteile laden …“. Testlauf, Prüfaufträge und --ohne-startbild bleiben ohne.
from document_search import startbild
from document_search import __version__ as STARTBILD_VERSION

STARTBILD = (startbild.verbinden(sys.argv[1:], version=STARTBILD_VERSION)
             if __name__ == "__main__" else None)  # Import in Tests startet kein Startbild
START = startbild.Startschritte(STARTBILD, STARTED_AT)

from PySide6.QtCore import QStandardPaths
from PySide6.QtGui import QIcon
from document_search.ui.splitter_metrics import MeasuredApplication as QApplication
from document_search.ui.splitter_metrics import QtEventApplication, TestlaufApplication
from document_search.ui.latency import run_event_loop

from document_search.config.settings import Config, SettingsStore
from document_search.errors import SearchError
from document_search import __version__, diagnostics
from document_search.ui.demo import DemoService

IMPORTS_FINISHED_AT = perf_counter()

from document_search import startup_clock

startup_clock.STARTED_AT = STARTED_AT


def __getattr__(name):
    if name == "MainWindow":
        from document_search.ui.main_window import MainWindow
        return MainWindow
    raise AttributeError(name)


def application_class(*, testlauf):
    if testlauf:
        return TestlaufApplication
    return QtEventApplication if environ.get('SDS_QT_EREIGNISSE') == '1' else QApplication


def startmessung_ausgeben(**values):
    """Nur ``--startmessung``: eine JSON-Zeile auf stdout (Zeiten in ``perf_counter``)."""
    import json
    try:
        os.write(1, (json.dumps(values, ensure_ascii=False) + "\n").encode("utf-8"))
    except OSError:
        pass


STARTMESSUNG_PROTOKOLL = None


def startmessung_protokoll(settings):
    """Runde A, Punkt 5: bei ``--startmessung`` meldet ``faulthandler`` einen Absturz in eine Datei.

    Der Testlauf (``update_case``) nennt die Datei im Berichtsordner über ``SDS_STARTMESSUNG_PROTOKOLL``;
    sonst liegt sie neben den Einstellungen. Wegmarken (``startmessung_marke``) zeigen, wie weit der Start
    kam. ``faulthandler.enable`` schreibt nur bei einem Absturz (keine Stapelausgabe zur Laufzeit wie das
    entfernte ``dump_traceback_later``, Runde nach 0461 c)."""
    import faulthandler

    global STARTMESSUNG_PROTOKOLL
    path = Path(environ.get('SDS_STARTMESSUNG_PROTOKOLL') or Path(settings).parent / 'startmessung-faulthandler.txt')
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        STARTMESSUNG_PROTOKOLL = open(path, 'w', encoding='utf-8')
    except OSError:
        return None
    faulthandler.enable(STARTMESSUNG_PROTOKOLL, all_threads=True)
    startmessung_marke('Start')
    return path


def startmessung_marke(text):
    handle = STARTMESSUNG_PROTOKOLL
    if handle is not None:
        try:
            handle.write(f'{round((perf_counter() - STARTED_AT) * 1000)} ms: {text}\n')
            handle.flush()
        except (OSError, ValueError):
            pass


def startmessung_beenden():
    """Runde A, Punkt 5: ``--startmessung`` endet nach dem sichtbaren Fenster sofort.

    Unter Windows endet ``os._exit`` über ``ExitProcess``: Es beendet die anderen Threads mitten in ihrer
    Arbeit und ruft danach die Abmelderoutinen aller DLLs (Qt, Python, COM) mit dem noch lebenden
    ``QApplication``. Das ist die wahrscheinliche Quelle von ``0xC0000005`` (0500c ``update_lang``,
    06.12.). ``TerminateProcess`` beendet den Prozess ohne diese Routinen; die Messzeilen stehen schon
    ungepuffert auf stdout."""
    if os.name == 'nt':
        import ctypes

        startmessung_marke('Ende über TerminateProcess')
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        kernel32.TerminateProcess.argtypes = (ctypes.c_void_p, ctypes.c_uint)
        kernel32.TerminateProcess(kernel32.GetCurrentProcess(), 0)
    startmessung_marke('Ende über os._exit')
    os._exit(0)


def main():
    parser = argparse.ArgumentParser(
        description="Document Search for Synology – eigenständige Qt-Anwendung"
    )
    parser.add_argument(
        "--demo", action="store_true", help="Offline mit simulierten Treffern starten"
    )
    parser.add_argument(
        "--settings",
        type=Path,
        help="Alternative nicht geheime lokale Einstellungsdatei",
    )
    parser.add_argument("--self-test", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--restore-language-session", help=argparse.SUPPRESS)
    parser.add_argument("--sprachneustart-probe", choices=("auto", "de", "en"), help=argparse.SUPPRESS)
    parser.add_argument("--self-test-report", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--credential-test-target", help=argparse.SUPPRESS)
    parser.add_argument(
        "--credential-test-mode",
        choices=["write", "read", "delete"],
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--verify-dsm-cases",
        type=Path,
        help="Lokale DSM-Vergleichsfälle (keine Geheimnisse)",
    )
    parser.add_argument(
        "--verify-dsm-report",
        type=Path,
        help="Metadatenbericht des lokalen DSM-Vergleichs",
    )
    parser.add_argument(
        "--benchmark-dsm-cases",
        type=Path,
        help="Lesender Search/Indicate-Laufzeitvergleich mit bestehender Sitzung",
    )
    parser.add_argument(
        "--benchmark-dsm-report", type=Path, help="Bereinigter JSON-Laufzeitbericht"
    )
    parser.add_argument(
        "--benchmark-mode", choices=["both", "sequential", "parallel"], default="both"
    )
    parser.add_argument("--benchmark-max-seconds", type=int, default=600)
    parser.add_argument("--benchmark-max-pages", type=int, default=200)
    parser.add_argument(
        "--benchmark-cancel-file",
        type=Path,
        help="Anlegen dieser Datei beendet den Vergleich nach laufenden Requests",
    )
    parser.add_argument('--testlauf', type=Path, action='extend', nargs='+',
                        help='Lesende UI-Testläufe aus einer oder mehreren JSON-Dateien ausführen')
    parser.add_argument('--bericht',type=Path,help='Lokaler Ordner für Testlauf-Bericht und Screenshots')
    parser.add_argument('--testlauf-downloadziel-original', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--ohne-startbild', action='store_true', help='Ohne Startbild starten')
    # Q-c (Testlauf startbild/echt_start): Start bis sichtbares Fenster messen, Werte als JSON-Zeile
    # ausgeben und sofort enden; ohne Anmeldung, Prüfungen und Speichern.
    parser.add_argument('--startmessung', action='store_true', help=argparse.SUPPRESS)
    from document_search.setup_extras import parse_selection
    parser.add_argument('--setup-extras',type=parse_selection,help='Optionale Zusatzprogramme im sichtbaren Assistenten anbieten: libreoffice,tesseract,ocrmypdf,paddleocr')
    args = parser.parse_args()
    if args.sprachneustart_probe and (not args.demo or not args.settings or args.startmessung):
        parser.error("--sprachneustart-probe benötigt Demo und eigene Einstellungen")
    if args.setup_extras and (args.demo or args.self_test or args.testlauf or args.verify_dsm_cases or args.benchmark_dsm_cases):
        parser.error('--setup-extras separat und ohne Demo oder Prüfauftrag starten')
    if args.bericht and not args.testlauf:
        parser.error('--bericht benötigt --testlauf')
    if args.testlauf_downloadziel_original and not args.testlauf:
        parser.error('--testlauf-downloadziel-original benötigt --testlauf')
    if args.startmessung and (args.testlauf or args.setup_extras or args.self_test or not args.settings):
        parser.error('--startmessung läuft separat und nur mit --settings (eigener Ordner)')
    if args.startmessung:
        # Runde Q-c1 (1): eigene Prozessnummer zuerst; unter Windows startet python.exe der
        # virtuellen Umgebung das echte Python als eigenen Prozess.
        startmessung_ausgeben(pid=os.getpid())
        startmessung_protokoll(args.settings)
    if args.testlauf and (args.demo or args.self_test or args.verify_dsm_cases or args.benchmark_dsm_cases):
        parser.error('--testlauf benötigt eine vorhandene echte DSM-Sitzung und läuft separat')
    if args.benchmark_dsm_cases and (
        not args.benchmark_dsm_report
        or args.verify_dsm_cases
        or args.demo
        or args.self_test
    ):
        parser.error(
            "Benchmark benötigt --benchmark-dsm-report und darf nicht mit Demo, Selbsttest oder Verifikation kombiniert werden"
        )
    if args.self_test and args.self_test_report is None:
        parser.error("--self-test-report erforderlich")
    if args.testlauf:
        from document_search.ui.result_paint_metrics import enable_measurement
        enable_measurement()
    window_import_started = perf_counter()
    window_class = getattr(sys.modules[__name__], "MainWindow")
    imports_elapsed = (IMPORTS_FINISHED_AT - STARTED_AT
                       + perf_counter() - window_import_started)
    from document_search.network_trust import configure_https
    configure_https()
    application = application_class(testlauf=args.testlauf)
    from document_search.ui.photo_map_web import initialize_webview
    initialize_webview()
    app = application(sys.argv[:1])
    from document_search.i18n import application_language, install_translations, resolve_language
    from document_search.ui.theme import apply_application_style

    apply_application_style(app)
    app.setApplicationName("Synology-Document-Search")
    app.setOrganizationName("SynologyDocumentSearch")
    app.setApplicationVersion(__version__)
    app.setWindowIcon(QIcon(str(Path(__file__).resolve().parent / "Images/app.png")))
    if args.self_test:
        install_translations(app, application_language())
        from document_search.self_test import run

        return run(
            app,
            args.self_test_report,
            credential_target=args.credential_test_target,
            credential_mode=args.credential_test_mode,
        )
    store = SettingsStore(
        args.settings
        or Path(
            QStandardPaths.writableLocation(
                QStandardPaths.StandardLocation.AppLocalDataLocation
            )
        )
        / "settings.json"
    )
    # Encrypted raw captures of the removed developer window (until 0.17):
    # delete leftovers, they must not outlive their one-hour purpose.
    for capture in (store.path.parent / "api-diagnostics-private").glob("*.dpapi"):
        try:
            capture.unlink()
        except OSError:
            pass
    error = None
    # Q-c 3: „Einstellungen übernehmen …“ nur, wenn die Übernahme alter Daten noch aussteht.
    START.schritt('einstellungen', startbild.TEXTE[
        'uebernehmen' if not args.demo and not (store.path.parent / 'migration-0360.json').exists() else 'einstellungen'])
    if not args.demo:
        from document_search.data_migration import migrate
        try:
            migrate(store.path)
        except (SearchError, OSError, ValueError, sqlite3.Error):
            install_translations(app, application_language())
            closed = START.vor_dialog()
            if not closed:
                print('Data migration failed and the start screen is still open.', file=sys.stderr)
                return 1
            if args.startmessung:
                startmessung_ausgeben(dialog='Altdaten übernehmen', dialog_um=perf_counter(), startbild_zu=closed)
            from document_search.ui.message_dialog import MessageBox as QMessageBox
            QMessageBox.critical(None,'Altdaten übernehmen',
                'Die Altdaten konnten nicht sicher übernommen werden. Alte Dateien bleiben erhalten. '
                'Arbeitsordner und Schreibrechte prüfen und die App erneut starten. '
                'Die App startet nicht mit leeren Ersatzwerten.')
            return 1
    try:
        config = store.load() if not args.demo or args.restore_language_session or args.sprachneustart_probe else Config()
    except SearchError as exc:
        config, error = Config(), str(exc)
    diagnostics.configure(store.path.parent / "logs", config.diagnostic_logging)
    language = resolve_language(config.ui_language) if args.sprachneustart_probe else application_language(config.ui_language)
    install_translations(app, language)
    watchdog = getattr(app, 'ui_watchdog', None)
    # Runde nach 0461 (c): keine native Stapelausgabe mehr (faulthandler beendete das Programm);
    # ui_stall und ui_stall_ongoing schreiben die Stapel aller Threads ins Protokoll.
    from document_search.ui.exceptions import install as install_exception_hooks
    install_exception_hooks()
    diagnostics.event(
        "app_start",
        version=__version__,
        platform=platform.system(),
        python=platform.python_version(),
    )
    try:
        if args.benchmark_dsm_cases:
            from document_search.search.service import DocumentService
            from document_search.search_benchmark import run

            return run(
                DocumentService(config),
                args.benchmark_dsm_cases,
                args.benchmark_dsm_report,
                mode=args.benchmark_mode,
                max_seconds=args.benchmark_max_seconds,
                max_pages=args.benchmark_max_pages,
                cancel_file=args.benchmark_cancel_file,
            )
        if args.verify_dsm_cases:
            if not args.verify_dsm_report:
                parser.error("--verify-dsm-report erforderlich")
            from document_search.search.service import DocumentService
            from document_search.verification import run

            return run(
                DocumentService(config), args.verify_dsm_cases, args.verify_dsm_report
            )
        if args.testlauf:
            testlauf_import_started = perf_counter()
            from document_search.testlauf import run_cli

            imports_elapsed += perf_counter() - testlauf_import_started
            return run_cli(app,config,store,args.testlauf,args.bericht,
                           configured_download_destination=args.testlauf_downloadziel_original,
                           started_at=STARTED_AT, imports_elapsed=imports_elapsed)
        language_session = None
        if args.restore_language_session:
            from document_search import language_session as session_restore

            language_session = session_restore.consume(store.path, args.restore_language_session)
            if language_session is not None:
                config = session_restore.account_config(config, language_session)
        from PySide6.QtCore import QSettings
        from document_search.ui.layout_migration import initialize_layout
        initialize_layout(QSettings(str(store.path.with_name("layout.ini")),QSettings.Format.IniFormat))
        START.schritt('fenster')
        startmessung_marke('Fenster wird gebaut')
        window_started_at = perf_counter()
        window = window_class(
            config,
            store,
            service=DemoService(config) if args.demo else None,
            demo=args.demo,
            auto_check_updates=not args.demo and not args.setup_extras and not args.startmessung,
            auto_check_tools=not args.demo and not args.startmessung,
            check_session_on_start=not args.demo and not args.setup_extras and not args.startmessung,
        )
        if error:
            window.status.setText(error)
        if language_session is not None:
            session_restore.restore(window, language_session)
        window.show()
        if args.sprachneustart_probe:
            from document_search.testlauf_44_43_a import run_restart_probe

            run_restart_probe(window, args.sprachneustart_probe, bool(args.restore_language_session))
        startmessung_marke('Fenster sichtbar')
        START.fertig()
        # Q-c 5: Startmessung (zwei Ereignisse je Start), dann Startzeiten für das nächste Startbild.
        ready = startup_clock.app_ready(imports_finished_at=STARTED_AT + imports_elapsed,
                                       window_started_at=window_started_at, startbild=STARTBILD is not None)
        startup_clock.watch_search_ready(window.search_flow_part.connection_checked)
        START.sichern(store.path.parent, __version__)
        if args.startmessung:
            startmessung_ausgeben(fertig_um=START.fertig_um, schritte=START.dauer, app_ready=ready)
            startmessung_beenden()
        if not args.demo and not args.setup_extras and config.dsm_url:
            from document_search.ui.credential_panel import offer_legacy_cleanup
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0,window,lambda:offer_legacy_cleanup(window))
        if args.setup_extras:window.open_setup_extras(args.setup_extras)
        return run_event_loop(app)
    finally:
        START.fertig()
        from document_search.preview.office_service import shutdown as stop_office
        if watchdog is not None:
            watchdog.stop()
        stop_office()
        diagnostics.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
