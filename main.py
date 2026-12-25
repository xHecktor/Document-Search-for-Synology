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

if sys.argv[1:] == ["--painting-measurement-check"]:
    from document_search.test_run_painting import measurement_installed

    os.write(1, b"true\n" if measurement_installed() else b"false\n")
    raise SystemExit(0)

if len(sys.argv) == 4 and sys.argv[1] == "--memory-measurement":
    # Memory per result in a fresh process (test run, invented results).
    from document_search.test_run_loading import measure_child

    raise SystemExit(measure_child(int(sys.argv[2]), int(sys.argv[3])))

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
    # Build the suggestion search in its own process (packaged: through the app's .exe).
    from document_search.search.wordlists import run_worker
    raise SystemExit(run_worker(sys.argv[2]))

if len(sys.argv) == 4 and sys.argv[1] == "--tool-process":
    from document_search.tool_processes import run_job
    raise SystemExit(run_job(sys.argv[2], sys.argv[3]))

from document_search.config import legacy_names

if len(sys.argv) in (3, 4) and sys.argv[1] in ("--splash", legacy_names.SPLASH_OPTION):
    # Splash screen as its own process; loads only QApplication and kit.StartScreen.
    from document_search.ui.splash_window import run as run_splash
    raise SystemExit(run_splash(sys.argv[2:]))

# Take over the splash screen from the bootstrap or start it here (packaged: the app's .exe), then
# "Loading program parts …". Test run, check jobs and --no-splash stay without it.
from document_search import splash
from document_search import __version__ as APP_VERSION

SPLASH = (splash.connect(sys.argv[1:], version=APP_VERSION)
             if __name__ == "__main__" else None)  # importing in tests starts no splash screen
START = splash.StartSteps(SPLASH, STARTED_AT)

from PySide6.QtCore import QObject, QStandardPaths
from PySide6.QtGui import QIcon
from document_search.ui.splitter_metrics import MeasuredApplication as QApplication
from document_search.ui.splitter_metrics import QtEventApplication, TestRunApplication
from document_search.ui.latency import run_event_loop

from document_search.config.settings import Config, SettingsStore
from document_search.errors import SearchError
from document_search import __version__, diagnostics
from document_search.ui.demo import DemoService

IMPORTS_FINISHED_AT = perf_counter()

from document_search import startup_clock

startup_clock.STARTED_AT = STARTED_AT


class MigrationTexts(QObject):
    pass


def __getattr__(name):
    if name == "MainWindow":
        from document_search.ui.main_window import MainWindow
        return MainWindow
    raise AttributeError(name)


def application_class(*, test_run):
    if test_run:
        return TestRunApplication
    return QtEventApplication if environ.get('SDS_QT_EVENTS') == '1' else QApplication


def print_measurement(**values):
    """Only ``--measure-start``: one JSON line on stdout (times in ``perf_counter``)."""
    import json
    try:
        os.write(1, (json.dumps(values, ensure_ascii=False) + "\n").encode("utf-8"))
    except OSError:
        pass


START_TRACE = None


def open_start_trace(settings):
    """With ``--measure-start``, ``faulthandler`` reports a crash to a file.

    The test run (``update_case``) names the file in the report folder through ``SDS_START_TRACE``;
    otherwise it is next to the settings. Marks (``trace_mark``) show how far the start
    got. ``faulthandler.enable`` writes only on a crash (no stack output at run time like the
    removed ``dump_traceback_later``, which ended the program)."""
    import faulthandler

    global START_TRACE
    path = Path(environ.get('SDS_START_TRACE') or Path(settings).parent / 'start-trace.txt')
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        START_TRACE = open(path, 'w', encoding='utf-8')
    except OSError:
        return None
    faulthandler.enable(START_TRACE, all_threads=True)
    trace_mark('Start')
    return path


def trace_mark(text):
    handle = START_TRACE
    if handle is not None:
        try:
            handle.write(f'{round((perf_counter() - STARTED_AT) * 1000)} ms: {text}\n')
            handle.flush()
        except (OSError, ValueError):
            pass


def end_measured_start():
    """``--measure-start`` ends immediately after the window is visible.

    On Windows ``os._exit`` ends through ``ExitProcess``: it stops the other threads in the middle of
    their work and then calls the detach routines of all DLLs (Qt, Python, COM) with the
    ``QApplication`` still alive. That is the probable source of ``0xC0000005`` (test plan 0500c,
    ``update_lang``). ``TerminateProcess`` ends the process without these routines; the measurement lines are
    already on stdout, unbuffered."""
    if os.name == 'nt':
        import ctypes

        trace_mark('End through TerminateProcess')
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        kernel32.TerminateProcess.argtypes = (ctypes.c_void_p, ctypes.c_uint)
        kernel32.TerminateProcess(kernel32.GetCurrentProcess(), 0)
    trace_mark('End through os._exit')
    os._exit(0)


def argument_parser():
    parser = argparse.ArgumentParser(
        description="Document Search for Synology – standalone Qt application"
    )
    parser.add_argument(
        "--demo", action="store_true", help="start offline with simulated results"
    )
    parser.add_argument(
        "--settings",
        type=Path,
        help="another non-secret local settings file",
    )
    parser.add_argument("--self-test", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--restore-language-session", help=argparse.SUPPRESS)
    parser.add_argument("--language-restart-probe", choices=("auto", "de", "en"), help=argparse.SUPPRESS)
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
        help="local DSM comparison cases (no secrets)",
    )
    parser.add_argument(
        "--verify-dsm-report",
        type=Path,
        help="metadata report of the local DSM comparison",
    )
    parser.add_argument(
        "--benchmark-dsm-cases",
        type=Path,
        help="read-only Search/Indicate run-time comparison with an existing session",
    )
    parser.add_argument(
        "--benchmark-dsm-report", type=Path, help="cleaned JSON run-time report"
    )
    parser.add_argument(
        "--benchmark-mode", choices=["both", "sequential", "parallel"], default="both"
    )
    parser.add_argument("--benchmark-max-seconds", type=int, default=600)
    parser.add_argument("--benchmark-max-pages", type=int, default=200)
    parser.add_argument(
        "--benchmark-cancel-file",
        type=Path,
        help="creating this file ends the comparison after the running requests",
    )
    parser.add_argument('--test-run', legacy_names.TEST_RUN_OPTION, type=Path, action='extend', nargs='+',
                        help='run read-only UI test runs from one or more JSON files')
    parser.add_argument('--report',legacy_names.REPORT_OPTION,type=Path,help='local folder for the test-run report and screenshots')
    parser.add_argument('--test-run-original-destination', legacy_names.ORIGINAL_DESTINATION_OPTION, action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--no-splash', action='store_true', help='start without a splash screen')
    parser.add_argument(legacy_names.SPLASH_OFF_OPTION, action='store_true', help=argparse.SUPPRESS)
    # Test run ``splash``/``real_start``: measure from start to visible window, print the values as a JSON line
    # and end at once; without sign-in, checks and saving.
    parser.add_argument('--measure-start', action='store_true', help=argparse.SUPPRESS)
    from document_search.setup_extras import parse_selection
    parser.add_argument('--setup-extras',type=parse_selection,help='offer optional programs in the visible assistant: libreoffice,tesseract,ocrmypdf,paddleocr')
    return parser


def has_other_job(args):
    return args.demo or args.self_test or args.verify_dsm_cases or args.benchmark_dsm_cases


def check_arguments(parser, args):
    """End with a usage error if the options do not fit together."""
    if args.language_restart_probe and (not args.demo or not args.settings or args.measure_start):
        parser.error("--language-restart-probe needs the demo and separate settings")
    if args.setup_extras and (has_other_job(args) or args.test_run):
        parser.error('start --setup-extras separately, without the demo or a check job')
    if args.report and not args.test_run:
        parser.error('--report needs --test-run')
    if args.test_run_original_destination and not args.test_run:
        parser.error('--test-run-original-destination needs --test-run')
    if args.measure_start and (args.test_run or args.setup_extras or args.self_test or not args.settings):
        parser.error('--measure-start runs separately and only with --settings (own folder)')


def check_jobs(parser, args):
    if args.test_run and has_other_job(args):
        parser.error('--test-run needs an existing real DSM session and runs separately')
    if args.benchmark_dsm_cases and (
        not args.benchmark_dsm_report or args.verify_dsm_cases or args.demo or args.self_test
    ):
        parser.error(
            "the benchmark needs --benchmark-dsm-report and cannot be combined with the demo, self-test or verification"
        )
    if args.self_test and args.self_test_report is None:
        parser.error("--self-test-report is required")


def create_application(*, test_run):
    from document_search.network_trust import configure_https
    configure_https()
    application = application_class(test_run=test_run)
    from document_search.ui.photo_map_web import initialize_webview
    initialize_webview()
    app = application(sys.argv[:1])
    from document_search.ui.theme import apply_application_style

    apply_application_style(app)
    app.setApplicationName("Synology-Document-Search")
    app.setOrganizationName("SynologyDocumentSearch")
    app.setApplicationVersion(__version__)
    app.setWindowIcon(QIcon(str(Path(__file__).resolve().parent / "Images/app.png")))
    return app


def remove_old_captures(folder):
    """Encrypted raw captures of the removed developer window (until 0.17):
    delete leftovers, they must not outlive their one-hour purpose."""
    for capture in (folder / "api-diagnostics-private").glob("*.dpapi"):
        try:
            capture.unlink()
        except OSError:
            pass


def take_over_old_data(app, settings, *, measured):
    """Convert the data of earlier versions; False (after a message) if that failed."""
    from document_search.data_migration import migrate
    try:
        migrate(settings)
    except (SearchError, OSError, ValueError, sqlite3.Error):
        from document_search.i18n import install_translations, resolve_language
        install_translations(app, resolve_language())
        closed = START.before_dialog()
        if measured:
            print_measurement(dialog='take over old data', dialog_at=perf_counter(), splash_closed=closed)
        from document_search.ui.message_dialog import MessageBox as QMessageBox
        QMessageBox.critical(None, MigrationTexts.tr("Take over old data"),
            MigrationTexts.tr("The old data could not be taken over safely. Old files are kept. Check the working folder and write permissions and start the app again. The app does not start with empty substitute values."))
        return False
    return True


def run_benchmark(config, args):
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


def run_verification(config, args):
    from document_search.search.service import DocumentService
    from document_search.verification import run

    return run(DocumentService(config), args.verify_dsm_cases, args.verify_dsm_report)


def run_test_plans(app, config, store, args, imports_elapsed):
    test_run_import_started = perf_counter()
    from document_search.test_run import run_cli

    imports_elapsed += perf_counter() - test_run_import_started
    return run_cli(app,config,store,args.test_run,args.report,
                   configured_download_destination=args.test_run_original_destination,
                   started_at=STARTED_AT, imports_elapsed=imports_elapsed)


def open_window(window_class, config, error, store, args, imports_elapsed):
    """Show the main window; ``error`` is the reason why the settings could not be read."""
    language_session = None
    if args.restore_language_session:
        from document_search import language_session as session_restore

        language_session = session_restore.consume(store.path, args.restore_language_session)
        if language_session is not None:
            config = session_restore.account_config(config, language_session)
    from PySide6.QtCore import QSettings
    from document_search.ui.layout_migration import initialize_layout
    initialize_layout(QSettings(str(store.path.with_name("layout.ini")),QSettings.Format.IniFormat))
    START.step('window')
    trace_mark('Building window')
    window_started_at = perf_counter()
    online = not args.demo and not args.measure_start
    window = window_class(
        config,
        store,
        service=DemoService(config) if args.demo else None,
        demo=args.demo,
        auto_check_updates=online and not args.setup_extras,
        auto_check_tools=online,
        check_session_on_start=online and not args.setup_extras,
    )
    if error is not None:
        window.status.setText(str(error))
        window.status.show()
    if language_session is not None:
        session_restore.restore(window, language_session)
    window.show()
    if args.language_restart_probe:
        from document_search.test_run_44_43_a import run_restart_probe

        run_restart_probe(window, args.language_restart_probe, bool(args.restore_language_session))
    trace_mark('Window visible')
    START.done()
    # Start measurement (two events per start), then the start times for the next splash screen.
    ready = startup_clock.app_ready(imports_finished_at=STARTED_AT + imports_elapsed,
                                   window_started_at=window_started_at, splash=SPLASH is not None)
    startup_clock.watch_search_ready(window.search_flow_part.connection_checked)
    START.save(store.path.parent, __version__)
    if args.measure_start:
        print_measurement(done_at=START.done_at, steps=START.durations, app_ready=ready)
        end_measured_start()
    if not args.demo and not args.setup_extras and config.dsm_url:
        from document_search.ui.credential_panel import offer_legacy_cleanup
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0,window,lambda:offer_legacy_cleanup(window))
    if args.setup_extras:window.open_setup_extras(args.setup_extras)
    return window


def main():
    parser = argument_parser()
    args = parser.parse_args()
    check_arguments(parser, args)
    if args.measure_start:
        # Own process number first; on Windows the python.exe of the virtual
        # environment starts the real Python as a separate process.
        print_measurement(pid=os.getpid())
        open_start_trace(args.settings)
    check_jobs(parser, args)
    if args.test_run:
        from document_search.ui.result_paint_metrics import enable_measurement
        enable_measurement()
    window_import_started = perf_counter()
    window_class = getattr(sys.modules[__name__], "MainWindow")
    imports_elapsed = (IMPORTS_FINISHED_AT - STARTED_AT
                       + perf_counter() - window_import_started)
    app = create_application(test_run=args.test_run)
    from document_search.i18n import install_translations, resolve_language
    if args.self_test:
        install_translations(app, resolve_language())
        from document_search.self_test import run

        return run(
            app,
            args.self_test_report,
            credential_target=args.credential_test_target,
            credential_mode=args.credential_test_mode,
        )
    default_folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
    store = SettingsStore(args.settings or Path(default_folder) / "settings.json")
    remove_old_captures(store.path.parent)
    # "Taking over settings …" only if old data still has to be taken over.
    START.step('settings',
               'take_over' if not args.demo and not (store.path.parent / 'migration-0360.json').exists() else None)
    if not args.demo and not take_over_old_data(app, store.path, measured=args.measure_start):
        return 1
    error = None
    try:
        config = store.load() if not args.demo or args.restore_language_session or args.language_restart_probe else Config()
    except SearchError as exc:
        config, error = Config(), exc
    diagnostics.configure(store.path.parent / "logs", config.diagnostic_logging)
    install_translations(app, resolve_language(config.ui_language))
    watchdog = getattr(app, 'ui_watchdog', None)
    # No native stack output (faulthandler ended the program);
    # ui_stall and ui_stall_ongoing write the stacks of all threads to the log.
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
            return run_benchmark(config, args)
        if args.verify_dsm_cases:
            if not args.verify_dsm_report:
                parser.error("--verify-dsm-report is required")
            return run_verification(config, args)
        if args.test_run:
            return run_test_plans(app, config, store, args, imports_elapsed)
        window = open_window(window_class, config, error, store, args, imports_elapsed)  # noqa: F841  (keeps it alive)
        return run_event_loop(app)
    finally:
        START.done()
        from document_search.preview.office_service import shutdown as stop_office
        if watchdog is not None:
            watchdog.stop()
        stop_office()
        diagnostics.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
