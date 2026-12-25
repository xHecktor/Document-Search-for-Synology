"""Read-only acceptance checks for the 0.42.1 maintenance release."""

from dataclasses import replace
from time import perf_counter

from .testlauf_settings_height import settings_height
from .ui.latency import testlauf_work


def settings_height_step(runner, page):
    window = runner.window
    dialog = window.prepare_settings(page)
    runner.surface_dialogs.add(dialog)
    dialog.show()
    previous = None

    def ready():
        nonlocal previous
        if page in dialog._page_errors:
            raise dialog._page_errors[page]
        if page not in dialog._built_pages or dialog._frame_pending:
            previous = None
            return False
        # Scroll-area and height-for-width updates can still be queued after reveal.
        geometry = settings_height(dialog._page_hosts[page])
        if geometry != previous:
            previous = geometry
            return False
        try:
            runner.extra.update(geometry)
            excess = runner.extra['scrollbarer_leerraum_unten']
            if excess > 40:
                raise AssertionError(f'Settings page {page}: {excess} px of empty scroll range instead of at most 40'
                                     ' px.')
        finally:
            dialog.reject()
            window.finish_settings(dialog, dialog.result())
            runner.surface_dialogs.discard(dialog)
        return True

    runner.wait_for(ready, 30)


def result_filter_step(runner):
    from PySide6.QtCore import QSettings

    from .search.models import SearchHit
    from .search.result_filters import ResultFilters
    from .ui.main.view import result_table
    from .ui.results_model import ResultsModel, ResultsProxy

    window = runner.window
    with testlauf_work():
        model = ResultsModel()
        proxy = ResultsProxy()
        proxy.setSourceModel(model)
        proxy.set_sections(True)
        settings = QSettings(str(runner.directory / 'filtermessung.ini'), QSettings.Format.IniFormat)
        table, _ = result_table(window, model, proxy, settings, lambda _: None)
        try:
            rows = []
            for number in range(5000):
                extension = 'pdf' if number % 2 else 'txt'
                name = f'Synthetisch {number:04d}.{extension}'
                source = 'drive' if number % 3 == 0 else 'universal'
                rows.append((SearchHit(name, '/Synthetisch/' + name, '', False,
                                       extension=extension, source=source), None))
            model.append_rows(rows)
            timings = []
            counts = []
            for filters in (ResultFilters(extensions='pdf'), ResultFilters()):
                started = perf_counter()
                proxy.set_filters(filters)
                timings.append(round((perf_counter() - started) * 1000, 2))
                counts.append(proxy.visible_hits)
                if any(table.columnSpan(row, 0) != proxy.columnCount() for row in proxy.header_positions):
                    raise AssertionError('The group headers do not use all columns.')
        finally:
            table.deleteLater()
    runner.extra.update(filter_ms=max(timings), filter_wechsel_ms=timings, treffer=counts)
    if counts != [2500, 5000] or max(timings) >= 500:
        raise AssertionError('The result filters or their reset exceed the limit for 5000 results.')


def handbook_step(runner):
    from .ui.navigation import handbook_url

    help_menu = runner.window.application_menus[-1]
    actions = help_menu.actions()
    first = actions[0] if actions else None
    runner.extra.update(eintrag=first.text() if first else '', ziel_url='')
    if first is None or first.data() != 'manual':
        raise AssertionError('The manual is missing at the start of the help menu.')

    start = len(runner.action_events)
    first.trigger()
    events = runner.action_events[start:]
    if len(events) == 1 and events[0]['art'] == 'browser':
        runner.extra['ziel_url'] = events[0]['ziel']
    if runner.extra['ziel_url'] != runner.report.clean(handbook_url()):
        raise AssertionError('The manual is missing at the start of the help menu or has another target address.')


def overlay_step(runner):
    from PySide6.QtWidgets import QApplication

    from .ocr.discovery import capture, environment, find_tool, OcrToolchain, supports_text_layer
    from .ocr.engine import process_pdf
    from .testlauf_pdf_fixtures import unreadable_pdf

    window = runner.window
    root = runner.directory.resolve() / f'ocr-reaktion-{runner.report.step_number:03d}'
    root.mkdir(exist_ok=True)
    with testlauf_work():
        source = unreadable_pdf(root / 'Synthetischer Text.pdf', pages=10)
    config = replace(window.config, ocr_engine='tesseract', ocr_pdfa=False, ocr_rotate_pages=False,
                     ocr_deskew=False, ocr_placement='adjacent')

    def process(cancelled):
        executable = find_tool('tesseract', config.tesseract_executable)
        env = environment(executable, config.ocr_tessdata) if executable else None
        if not env or not supports_text_layer(executable, env, cancelled):
            return None
        installed = capture([executable, '--list-langs'], env, cancelled).splitlines()[1:]
        language = next((code for code in ('eng', 'deu') if code in installed), None)
        if language is None:
            return None
        tools = OcrToolchain('ready', 'Tesseract', tesseract=executable, textonly_pdf=True)
        return process_pdf(source, root, replace(config, ocr_languages=language), tools, cancelled, mode='auto',
                           unreadable_action='overlay')

    results = []
    errors = []
    started = perf_counter()
    runner.ocr_reaction_events = []
    task = window.drive.action('testlauf_ocr_reaktion', process, results.append)
    task.signals.failed.connect(lambda _id, _kind, message, _expired: errors.append(message))

    def ready():
        if errors:
            raise AssertionError(errors[0])
        if not results:
            return False
        result = results[0]
        if result is None:
            runner.active['uebersprungen'] = True
            runner.extra['grund'] = 'Für diese Messung ist Tesseract mit textonly_pdf und Englisch oder Deutsch erforderlich.'
            return True
        watchdog = getattr(QApplication.instance(), 'ui_watchdog', None)
        if watchdog is not None:
            watchdog.beat()
        events = runner.ocr_reaction_events
        runner.ocr_reaction_events = None
        stalls = [entry['elapsed_ms'] for entry in events if entry['event'] == 'ui_stall']
        runner.extra.update(ocr_dauer_ms=round((perf_counter() - started) * 1000, 2),
                            ocr_seiten=list(result.overlay_pages), ocr_zustand=result.status,
                            ui_stall_max_ms=max(stalls, default=0),
                            ocr_flow_step=[entry for entry in events if entry['event'] == 'ocr_flow_step'])
        if result.status != 'created' or len(result.overlay_pages) != 10:
            raise AssertionError('The ten synthetic pages did not all get a text layer.')
        if max(stalls, default=0) > 500:
            raise AssertionError('The interface stalled for more than 500 ms during OCR.')
        return True

    runner.wait_for(ready, config.ocr_timeout_seconds + 30)
