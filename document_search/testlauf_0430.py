"""Read-only acceptance checks for the 0.43.0 OCR and dictionary changes."""
from .testlauf_wait import wait_ms  # instead of QTest.qWait
from .ui.main.search_words import word_links
from .ui.component_table import ComponentTableTexts, dictionary_state_text
from .search.related_terms import date_label
from .ui.settings_search import SettingsSearchTexts
from dataclasses import replace
from time import perf_counter


def repair_step(runner):
    from pypdf import PdfReader

    from .ocr.discovery import OcrToolchain, capture, environment, find_tool, supports_text_layer
    from .ocr.engine import process_pdf
    from .testlauf_pdf_fixtures import character_map_cases
    from .ui.latency import testlauf_work

    root = runner.directory.resolve() / f'zeichenzuordnung-{runner.report.step_number:03d}'
    root.mkdir(exist_ok=True)
    with testlauf_work():
        cases = character_map_cases(root)
    window = runner.window
    config = replace(window.config, ocr_engine='tesseract', ocr_pdfa=False, ocr_rotate_pages=False,
                     ocr_deskew=False, ocr_placement='adjacent', ocr_name_suffix='_OCR')

    def process(cancelled):
        executable = find_tool('tesseract', config.tesseract_executable)
        env = environment(executable, config.ocr_tessdata) if executable else None
        if not env or not supports_text_layer(executable, env, cancelled):
            return None
        installed = capture([executable, '--list-langs'], env, cancelled).splitlines()[1:]
        if 'eng' not in installed:
            return None
        tools = OcrToolchain('ready', 'Tesseract', tesseract=executable, textonly_pdf=True)
        from pathlib import Path
        from .pdf_audit.cache import signature

        outputs = {}
        for name, source in cases.items():
            result = process_pdf(
                source, root, replace(config, ocr_languages='eng'), tools, cancelled,
                mode='auto', unreadable_action='repair',
                mismatch_pages=(1, 2) if name == 'gemischt' else (1,),
                compared_identity=signature(source.stat(), source),
            )
            if result.status != 'created':
                raise AssertionError(f'{name}: {result.message}')
            extracted = PdfReader(result.output).pages[0].extract_text()
            outputs[name] = (result, extracted, Path(result.output).stat().st_size - source.stat().st_size)
        return outputs

    started = perf_counter()
    results, errors = [], []
    task = window.drive.action('testlauf_ocr_zeichenzuordnung', process, results.append)
    task.signals.failed.connect(lambda _id, _kind, message, _expired: errors.append(message))

    def ready():
        if errors:
            raise AssertionError(errors[0])
        if not results:
            return False
        if results[0] is None:
            runner.active['uebersprungen'] = True
            runner.extra['grund'] = 'Tesseract mit textonly_pdf und Englisch erforderlich.'
            return True
        measurements = {}
        expected = 'SYNTHETIC DOCUMENT TEST\nRECOGNITION SAMPLE'
        for name, (result, text, growth) in results[0].items():
            measurements[name] = {
                'repariert': list(result.repaired_pages), 'textebene': list(result.overlay_pages),
                'reparierter_anteil': len(result.repaired_pages) / result.pages,
                'zeichenabweichung': {page: round(1 - score, 4)
                                      for page, score in (result.repair_similarity or {}).items()},
                'groessenzuwachs_bytes': growth, 'text': text,
            }
        runner.extra.update(dauer_ms=round((perf_counter() - started) * 1000, 2), faelle=measurements)
        for name, result in measurements.items():
            if result['repariert'] != [1] or result['text'].strip() != expected:
                raise AssertionError(f'{name}: The character mapping was not repaired completely.')
            if result['textebene'] != ([2] if name == 'gemischt' else []):
                raise AssertionError(f'{name}: Unexpected pages with an additional text layer.')
            if name != 'gemischt' and result['groessenzuwachs_bytes'] > 4096:
                raise AssertionError(f'{name}: The repaired file has grown by more than 4 KiB.')
        return True

    runner.wait_for(ready, 90)


def ocr_policy_step(runner):
    from .ocr.discovery import OcrToolchain
    from .ocr.engines import resolve

    class Availability:
        def __init__(self, toolchain):
            self.toolchain = toolchain

        def probe(self, config, cancelled):
            return self.toolchain

    config = replace(runner.window.config, ocr_engine='auto')
    tess = Availability(OcrToolchain('ready', 'Tesseract', engine='tesseract'))
    ready = Availability(OcrToolchain('ready', 'PaddleOCR', engine='paddleocr'))
    offline = Availability(OcrToolchain('paddle_unavailable', 'Keine geprüfte Laufzeit', engine='paddleocr'))
    choices = tuple(resolve(config, engines={'paddleocr': paddle, 'tesseract': tess}).engine
                    for paddle in (ready, offline))
    runner.extra.update(selbsttest_bestanden=choices[0], ohne_gepruefte_laufzeit=choices[1])
    if choices != ('paddleocr', 'tesseract'):
        raise AssertionError('The automatic OCR choice differs from the setting.')


def thesauri_step(runner):
    """Record the installed language packs and current language selection."""
    dictionary = runner.window._runtime.dictionary
    runner.extra.update(
        sprachpakete=[{
            'sprache': thesaurus.language,
            'aktiv': thesaurus.language not in dictionary.disabled_thesauri,
            'lizenzdatei': bool(thesaurus.license_text()),
        } for thesaurus in dictionary.mythes],
        abgewahlt=list(dictionary.disabled_thesauri),
        libreoffice_thesauri_vorhanden=bool(dictionary.mythes),
    )


def vocabulary_step(runner):
    from .testlauf_vocabulary import vocabulary_example

    runner.extra.update(vocabulary_example(runner.directory / 'synthetische-woerterbuecher'))


def open_thesaurus_step(runner):
    from io import BytesIO
    from zipfile import ZipFile

    from .search.expansion import SearchExpansionPlanner
    from .search.nas_query import NasQuery
    from .search.related_terms import Thesaurus
    from .testlauf_vocabulary import fixture
    from .ui.latency import testlauf_work

    root = runner.directory / 'synthetisches-openthesaurus'
    with testlauf_work():
        sources = fixture(root)
        # Neither spelling package contains Abrechnung. Its entry in the
        # German synonym source must win even with spelling packages loaded.
        archive = BytesIO()
        with ZipFile(archive, 'w') as files:
            files.writestr('OpenThesaurus.txt', 'Abrechnung;Beleg;Faktura\nAbrechnung;Aufstellung\n')
            files.writestr('LICENSE.txt', 'Synthetischer Lizenztext für den Testlauf')
        dictionary = Thesaurus(root / 'OpenThesaurus.txt', background=True)
        dictionary.install_zip(archive.getvalue(), source_date='2026-11-26')
        path, lookup, senses, status = dictionary.open_thesaurus_snapshot()
        dictionary._active_path, dictionary.lookup, dictionary._open_senses, dictionary.program_data = path, lookup, senses, status
        dictionary.spelling = sources.spelling
        from threading import Event
        dictionary.publish_words(dictionary.read_words(('Abrechnung',), Event()))
    variants = SearchExpansionPlanner(dictionary=dictionary).plan(NasQuery(text='Abrechnung', expand=True))
    actual = {variant.related_word: not variant.excluded for variant in variants if variant.category == 'synonym'}
    runner.extra.update(openthesaurus_synonyme=actual, installiert=dictionary.status(),
                        verfuegbar=dictionary.available_status())
    if actual != {'Beleg': False, 'Faktura': False, 'Aufstellung': False}:
        raise AssertionError(f'OpenThesaurus suggestions or their checkmarks differ: {actual}')
    if dictionary.status() != dictionary.available_status() or dictionary.status() != '2026-11-26':
        raise AssertionError('Both dictionary data sets must show the date of their source.')


def append_results_step(runner, step):
    from PySide6.QtCore import QSettings, QThreadPool, Qt
    from PySide6.QtWidgets import QApplication

    from .search.coordinator import SearchResultCache
    from .search.models import SearchHit, SearchPage
    from .search.service import SearchResults
    from .ui.main.view import result_table
    from .ui.result_delegate import configure_result_delegates
    from .ui.result_load_metrics import load_report, measure_load, observe_load
    from .ui.results_model import ResultsModel, ResultsProxy
    from .ui.search_bar import SearchBar
    from .testlauf_echter_weg import _wait
    from .testlauf_haenger import measure_action_stalls
    from .testlauf_report import report_names, stall_rows

    model = ResultsModel()
    model.cache = SearchResultCache()
    proxy = ResultsProxy()
    proxy.setSourceModel(model)
    table, _ = result_table(runner.window, model, proxy, QSettings(
        str(runner.directory / 'nachladen.ini'), QSettings.Format.IniFormat), lambda _: None, measure_loading=True)
    layout = table.column_layout()
    layout.fit = measure_load('column_layout')(layout.fit)
    layout.content_width = measure_load('column_content_width')(layout.content_width)
    configure_result_delegates(table)
    table.setParent(runner.window, Qt.WindowType.Window)
    table.setWindowTitle('Testlauf – 3000 synthetische Treffer')
    table.resize(1000, 550)
    bar = SearchBar(runner.window.config, window_width=table.width(), parent=table)
    bar.hide()
    facet_limit = step.get('trefferfilter_neu_aufgebaut_hoechstens')
    python_limit = step.get('kein_haenger_python_ueber_ms', 200)
    qt_limit = step.get('kein_haenger_qt_ueber_ms', 200)
    from .ui.main.filters import FiltersController
    from .ui.main.state import FilterState
    from .ui.main.tasks import TaskBus
    from .ui.result_filter_panel import ResultFilterPanel

    panel = ResultFilterPanel(None, table)
    panel.hide()
    tasks = TaskBus(QThreadPool(table))
    existing = runner.window.filters_part
    controls = replace(existing.controls, model=model, proxy=proxy, filters=panel)
    controller = FiltersController(existing.runtime, tasks, controls, existing.dialogs,
                                   existing.services, FilterState())
    tasks.completed.connect(controller.completed)
    tasks.failed.connect(controller.failed)
    tasks.finished.connect(lambda identifier: tasks.jobs.pop(identifier, None))
    runner.result_paint_samples = []
    table.show()
    timings = []
    inserted = []
    proxy.rowsInserted.connect(lambda _parent, first, last: inserted.append(last - first + 1))
    projections = []
    projection = proxy.projection
    started = False
    initial_measurements = 0
    initial_facets = 0
    final_facets = False
    grouping_ms = []
    resets = []
    proxy.modelReset.connect(lambda: resets.append(True))

    def record_heartbeat():
        watchdog = QApplication.instance().ui_watchdog
        watchdog.beat()

    def count_projection():
        projections.append(True)
        return projection()

    proxy.projection = count_projection

    def ready():
        nonlocal started, initial_measurements, initial_facets, final_facets
        if not started:
            # Match the main window: the empty table lays out its columns
            # before the first asynchronous search page reaches it.
            if table.column_layout().pending:
                return False
            record_heartbeat()
            events.records.clear()
            for sample in samples_by_part.values():
                sample[:] = (0, 0.0, 0.0)
            runner.result_paint_samples.clear()
            started = True
            initial_measurements = runner.metrics['suchleiste_neu_gemessen']
            initial_facets = runner.metrics['trefferfilter_neu_aufgebaut']
            return False
        offset = len(timings) * 100
        if offset == 3000:
            if not final_facets:
                final_facets = True
                controller.refresh_facets(flush_pending=True)
                bar.set_searching(False)
                return False
            if tasks.jobs:
                return False
            measurements = runner.metrics['suchleiste_neu_gemessen'] - initial_measurements
            facet_count = runner.metrics['trefferfilter_neu_aufgebaut'] - initial_facets
            proxy.projection = projection
            spans = all(table.columnSpan(row, 0) == proxy.columnCount() for row in proxy.header_positions)
            record_heartbeat()
            stalls = [row for row in events.records if row['event'] == 'ui_stall']
            python_stalls = [row for row in stalls if row.get('kind') == 'python']
            qt_stalls = [row for row in stalls if row.get('kind') == 'qt']
            samples = runner.result_paint_samples
            runner.result_paint_samples = None
            runner.extra.update(treffer=model.rowCount(), seiten=len(timings), nachladen_max_ms=max(timings),
                                eingefuegte_zeilen=sum(inserted), projektionen=len(projections),
                                drive_abschnitte_ms=grouping_ms, modellresets=len(resets),
                                ui_stall=sum(row['elapsed_ms'] >= 200 for row in stalls),
                                suchleiste_neu_gemessen=measurements,
                                trefferfilter_neu_aufgebaut=facet_count,
                                trefferfilter_pdf=panel.extension_counts.get('pdf', 0),
                                python_haenger=stall_rows(python_stalls), qt_haenger=stall_rows(qt_stalls),
                                qt_anteile=report_names({part: report_names(values)
                                                         for part, values in load_report(samples_by_part).items()}),
                                paint_je_bild=samples,
                                paint_ziel_unter_30_ms=all(sample['elapsed_ms'] < 30 for sample in samples) if samples else None)
            if model.rowCount() != 3000 or proxy.visible_hits != 3000 or sum(inserted) != 3002 or max(timings) >= 200 or projections or resets or not spans:
                raise AssertionError('The number of results, the insert signals or the time limit differ when loading'
                                     ' more.')
            if measurements > step.get('suchleiste_neu_gemessen_hoechstens', float('inf')):
                raise AssertionError(f'The search bar was measured again {measurements} time(s).')
            if any(row['elapsed_ms'] > python_limit for row in python_stalls):
                raise AssertionError(f'Python stall above {python_limit} ms while loading more.')
            if any(row['elapsed_ms'] > qt_limit for row in qt_stalls):
                raise AssertionError(f'Qt stall above {qt_limit} ms while loading more.')
            if any(row.get('kind') not in ('python', 'qt') and row['elapsed_ms'] >= 200 for row in stalls):
                raise AssertionError('UI stall of 200 ms or more while loading more.')
            if facet_limit is not None and (facet_count > facet_limit or panel.extension_counts.get('pdf') != 3000):
                raise AssertionError('The result filters were built too often or are out of date after the last page.')
            return True
        if offset == 2700:
            start = perf_counter()
            proxy.set_sections(True, {'universal': 'vollständig', 'drive': 'wird geladen'})
            grouping_ms.append(round((perf_counter() - start) * 1000, 2))
        rows = tuple(SearchHit(f'Dokument {i:04}.pdf', f'/Synthetisch/Dokument {i:04}.pdf', '', False,
                               extension='pdf', doc_id=str(i), source='drive' if offset >= 2700 else 'universal')
                     for i in range(offset, offset + 100))
        start = perf_counter()
        model.append(SearchResults(SearchPage(rows, 3000, offset, 100), (None,) * 100, 'Dokument', 'all'))
        bar.set_searching(True)
        timings.append(round((perf_counter() - start) * 1000, 2))
        controller.refresh_facets(coalesce=True)
        return False

    try:
        with (measure_action_stalls(min(python_limit, qt_limit), heartbeat_ms=10) as events,
              observe_load() as samples_by_part):
            _wait(ready, 30, 'The 3000 synthetic results were not all displayed.')
    finally:
        runner.result_paint_samples = None
        table.deleteLater()


def dictionary_programs_step(runner):
    from contextlib import closing
    from io import BytesIO
    from pathlib import Path
    import sqlite3
    from types import SimpleNamespace

    from PySide6.QtCore import Signal
    from PySide6.QtWidgets import QWidget

    from .config.settings import Config, SettingsStore
    from .ui.latency import testlauf_work
    from .search.mythes import MyThes
    from .search.related_terms import Thesaurus
    from .ui.component_table import ComponentTable
    from .ui.kit import Button, Form, GROUP_ROLE
    from .ui.settings_dictionaries import LANGUAGE_COLUMN_WIDTH, change_pair, check_updates, search_options

    window = runner.window
    settings = window.prepare_settings('programs')
    runner.surface_dialogs.add(settings)
    settings.show()
    root = runner.directory / 'synthetische-woerterbuecher'
    root.mkdir(exist_ok=True)
    dictionary = Thesaurus(root / 'openthesaurus.txt', background=True)
    spelling = (SimpleNamespace(language='en-gb'), SimpleNamespace(language='fr-fr'))
    dictionary.spelling = spelling
    dictionary.mythes = tuple(MyThes(code, root / code, root / code)
                              for code in ("de-de", "en-gb", "en-us", "es-es", "fr-fr"))
    dictionary.program_data = (True, '2026-11-01', '2026-11-01')

    class Fixture(QWidget):
        dictionary_changed = Signal()

        def update_dirty(self):
            pass

        def store_changed(self):
            pass

    fixture = Fixture(window)
    fixture.config = Config(disabled_translations=('en',))
    fixture._runtime = SimpleNamespace(dictionary=dictionary, settings_store=SettingsStore(root / 'settings.json'))
    fixture.search_flow_part = SimpleNamespace(related=fixture)
    fixture.tool_updates = window.tool_updates
    fixture.update_id = None
    fixture.update_state = 'current'
    fixture.update_message = ''
    fixture.available_version = ''
    fixture.jobs = {}
    fixture.open_logs = window.open_logs
    fixture.settings_dialog = None
    fixture.tabs = SimpleNamespace(set_page=lambda _: None)
    form = Form(fixture)
    search_options(form, fixture, dictionary, fixture)
    with testlauf_work():
        synthetic_table = ComponentTable(fixture, parent=fixture, management=True)
    fixture.dictionary_changed.connect(synthetic_table.refresh)
    english = fixture.translation_languages['en']
    french = fixture.translation_languages['fr']
    if english.isEnabled() or french.isEnabled() or form.findChildren(Button):
        raise AssertionError('Language pairs that are not loaded must be locked. Load actions belong in the program table.')
    from .ui.kit import tokens
    grids = (english.parentWidget(), fixture.thesaurus_languages['en'].parentWidget())
    runner.extra['sprachspalten'] = []
    for grid_host in grids:
        grid = grid_host.layout()
        for width in (440, 600):
            grid_host.resize(width, 150)
            grid.setGeometry(grid_host.rect())
            columns = [grid.cellRect(0, index) for index in range(2)]
            widths = [column.width() for column in columns]
            spacing = columns[1].left() - columns[0].right() - 1
            runner.extra['sprachspalten'].append(dict(feld_px=width, breiten_px=widths, abstand_px=spacing))
            if widths != [LANGUAGE_COLUMN_WIDTH] * 2 or columns[0].left() != 0 or spacing != tokens.SPACE_XL:
                raise AssertionError('The language columns must stay on the left and equally wide at every window'
                                     ' width.')
    if any('(nicht geladen)' in item.text() for item in (english, french)):
        raise AssertionError('Language pairs that are not loaded are only grayed out.')

    def prepare_files():
        for name, word, translation in (('de-en', 'Rechnung', 'invoice'), ('en-de', 'invoice', 'Rechnung')):
            source = root / (name + '.sqlite3')
            source.unlink(missing_ok=True)
            with closing(sqlite3.connect(source)) as db, db:
                db.execute('CREATE TABLE translation(written_rep, trans_list, score)')
                db.execute('INSERT INTO translation VALUES (?, ?, ?)', (word, translation, 1.0))

    prepare_files()

    def opener(url, **kwargs):
        response = BytesIO((root / Path(url).name).read_bytes())
        response.url = url
        response.headers = {'Last-Modified': ('Sun, 01 Nov 2026 00:00:00 GMT' if Path(url).stem == 'de-en'
                                              else 'Mon, 02 Nov 2026 00:00:00 GMT')}
        return response

    install = dictionary.wikdict.install
    dictionary.wikdict.install = lambda code, event: install(code, event, opener)
    stage = 'table'

    def ready():
        nonlocal stage
        if stage == 'table':
            if 'programs' not in settings._built_pages:
                return False
            table = settings.components
            groups = [key for row, key in enumerate(table.keys)
                      if table.table.item(row, 0).data(GROUP_ROLE)]
            if groups != ['group:programs', 'group:dictionaries']:
                raise AssertionError(f'The groups of the program table differ: {groups}')
            for key in ('synology', 'libreoffice', 'dictionary', 'office-dictionaries',
                        *(key for key in table.keys if key.startswith('wikdict:'))):
                table.table.setCurrentCell(table.keys.index(key), 0)
                if not table.details.values['state'].text():
                    raise AssertionError('The details area must show the state for every kind of row.')
                if key == 'office-dictionaries' and not table.primary_action.isHidden():
                    raise AssertionError('The row of the LibreOffice dictionaries has no load action.')
            runner.extra.update(gruppen=groups, zeilen=[table.table.item(row, 0).text()
                                                        for row in range(table.table.rowCount())])
            settings.tabs.set_page('search')
            stage = 'search-settings'
            return False
        if stage == 'search-settings':
            if 'search' not in settings._built_pages:
                return False
            selection = settings.remember_related_choices
            selection_label = next(row.label.text() for form in settings.findChildren(Form)
                                   for row in form.rows if row.field is selection)
            if selection_label != SettingsSearchTexts.tr('Choice'):
                raise AssertionError('The checkbox row must be named “Choice” on the left.')
            runner.extra['auswahl_beschriftung'] = selection_label
            settings.reject()
            window.finish_settings(settings, settings.result())
            runner.surface_dialogs.discard(settings)
            office_row = synthetic_table.keys.index('office-dictionaries')
            office_installed = synthetic_table.table.item(office_row, 1).text()
            if office_installed != ComponentTableTexts.tr('%n language(s)', '', 4):
                raise AssertionError('LibreOffice must show the number of synonym languages.')
            runner.extra['libreoffice_installiert'] = office_installed
            # Dictionary pairs by their keys; the shown names follow the interface language.
            pairs = [key for key in synthetic_table.keys if key.startswith('wikdict:')]
            if sorted(pairs) != ['wikdict:en', 'wikdict:fr']:
                raise AssertionError('English and French must be offered with their spelling package.')
            synthetic_table.table.setCurrentCell(synthetic_table.keys.index('wikdict:en'), 0)
            if synthetic_table.primary_action.text() != ComponentTableTexts.tr('Load') or not synthetic_table.remove.isHidden():
                raise AssertionError('A missing pair only offers loading.')
            synthetic_table.primary_action.click()
            stage = 'install'
            return False
        if stage == 'install':
            if dictionary.wikdict_loading:
                return False
            if (not english.isEnabled() or not english.isChecked()
                    or fixture._runtime.settings_store.load().disabled_translations):
                raise AssertionError('The language pair just loaded must be switched on.')
            installed_row = synthetic_table.keys.index('wikdict:en')
            if synthetic_table.table.item(installed_row, 1).text() != date_label('2026-11-02'):
                raise AssertionError('The latest source date of the two directions counts as installed.')
            if (synthetic_table.primary_action.text() != ComponentTableTexts.tr('Update')
                    or synthetic_table.remove.isHidden()
                    or 'CC BY-SA' not in synthetic_table.details.values['origin'].text()
                    or synthetic_table.details.values['size'].text() in ('', '–')
                    or not synthetic_table.details.values['path'].text().endswith('de-en.sqlite3')):
                raise AssertionError('Details or actions are missing for the loaded pair.')
            english.setChecked(False)
            from .ui.settings_dictionaries import translation_preference
            if translation_preference(fixture) != ('en',):
                raise AssertionError('Clearing a choice must show in the settings value.')
            dictionary.spelling = ()
            from threading import Event
            with testlauf_work():
                dictionary.publish_words(dictionary.read_words(('invoice',), Event()))
            if dictionary.language('invoice') != 'en':
                raise AssertionError('A WikDict headword that is only English must give English.')
            dictionary.spelling = spelling

            def request_date(url):
                pair = Path(url).stem
                if pair == 'fr-de':
                    raise OSError('synthetisch nicht erreichbar')
                return '2026-11-25' if pair == 'de-fr' else '2026-11-26'

            check_updates(fixture, request_date=request_date)
            stage = 'updates'
            return False
        if stage == 'updates':
            if dictionary.checking_updates:
                return False
            if dictionary.dictionary_updates != {'dictionary', 'en'} or dictionary.status() != '2026-11-01':
                raise AssertionError('The check must detect newer source dates and install no data.')
            for key in ('dictionary', 'wikdict:en'):
                row = synthetic_table.keys.index(key)
                if synthetic_table.table.item(row, 3).text() != dictionary_state_text('update'):
                    raise AssertionError('The program table must show newer source dates.')
            statuses = {}
            for key, expected in (('wikdict:en', (date_label('2026-11-02'), date_label('2026-11-26'), dictionary_state_text('update'))),
                                  ('wikdict:fr', ('–', date_label('2026-11-25'), dictionary_state_text('not_loaded')))):
                row = synthetic_table.keys.index(key)
                statuses[key] = tuple(synthetic_table.table.item(row, col).text() for col in (1, 2, 3))
                if statuses[key] != expected:
                    raise AssertionError(f'Source dates and state for {key} differ: {statuses[key]}')
            runner.extra['wikdict_quellstaende'] = statuses
            change_pair(fixture, 'en', remove=True)
            stage = 'remove'
            return False
        if dictionary.wikdict_loading:
            return False
        if (english.isEnabled() or english.isChecked()
                or 'en' not in fixture._runtime.settings_store.load().disabled_translations):
            raise AssertionError('A removed language pair must be switched off and locked.')
        runner.extra.update(wikdict_erkannt='en', updates=['OpenThesaurus', 'Deutsch – Englisch'],
                            laden_aktiviert=True, entfernen_deaktiviert=True)
        fixture.deleteLater()
        return True

    runner.wait_for(ready, 30)


def spelling_step(runner):
    from dataclasses import replace
    from time import monotonic

    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from .search.models import SearchPage
    from .search.service import SearchResults
    from .testlauf_runde_0460g import StagedSearch, _stage_search, _unstage_search
    from .testlauf_vocabulary import fixture
    from .ui.latency import testlauf_work
    from .ui.kit import ChoiceLink

    window = runner.window
    flow = window.search_flow_part
    runtime = flow.runtime
    dictionary, config, service = runtime.dictionary, runtime.config, runtime.service
    bar = window.search_bar
    expanded = bar.expand_check.isChecked()
    requests = []
    previous_timings = runner.diagnostic_durations.get('spelling_foreground', {}).copy()

    class EmptySearch(StagedSearch):
        # Session, configuration and ``resolver`` from the real service as in ``StagedSearch``; otherwise
        # ``StorageRefresh.refresh`` (Windows, every 2 s) raised an error on access to ``service.resolver``.
        def search(self, keyword, mode, offset, event, **options):
            if not options.get('probe_only'):  # probes ("Use as typed") and variant searches (spellings) do not count
                requests.append(keyword)
            return SearchResults(SearchPage((), 0, offset, 20), (), keyword, mode)

    def marked_words():
        return word_links(bar)

    def wait(predicate):
        deadline = monotonic() + 5
        while not predicate():
            if monotonic() >= deadline:
                raise AssertionError(f'The spelling check or the test search did not respond: {requests}, '
                                     f'{window.search_input.text()}, {[word.text_value() for word in marked_words()]}'
                                     f', {window.status.text()}')
            wait_ms(10)

    if dictionary.background:
        wait(lambda: dictionary.sources_ready)
    with testlauf_work():
        runtime.dictionary = fixture(runner.directory / 'synthetische-rechtschreibung')
    try:
        runtime.config = replace(config, spelling_enabled=True, suggest_few=False, include_drive_shared=False)
        # Without photo search and accounts (as in ``_stage_search``); otherwise the Photos task calls
        # ``photos_search`` of the placeholder (AttributeError ``photos_account_error``).
        _stage_search(runtime, EmptySearch(runtime.service))
        # Each finished word is checked; an unambiguous correction replaces it in the field when searching
        # ("Rechnungen +1": the typed word is also searched for).
        def checked_word():
            window.search_input.setText('Rechungen')
            window.search_input.finish_all()
            wait(lambda: flow.related.word_result('Rechungen') is not None)

        checked_word()
        flow.start_search()
        wait(lambda: '(Rechnungen OR Rechungen)' in requests and not flow.search_running())
        words = marked_words()
        if [(word.text_value(), word.kind) for word in words] != [('Rechnungen', 'choice')]:
            raise AssertionError('“Rechungen” must be replaced as “Rechnungen +1”: '
                                 f'{[(word.text_value(), word.kind) for word in words]}')
        text = 'Gesucht wird: Rechnungen +1'
        # Only the correction: uncheck "also search for “Rechungen”"; the field stays "Rechnungen".
        words[0].menu_requested.emit()  # the menu is created when it is opened
        menu = words[0].menu
        menu.aboutToShow.emit()
        menu.set_state({'term:Rechungen': False})
        menu.aboutToHide.emit()
        wait(lambda: requests[-1:] == ['Rechnungen'] and not flow.search_running())
        if window.search_input.text() != 'Rechnungen':
            raise AssertionError(f'The field shows what was meant: {window.search_input.text()!r}')
        bar.word_terms = ('', ())
        window.search_input.clear()  # new input (otherwise the earlier replacement would stay marked)
        window.search_input.setText('Rechnungen')
        window.search_input.finish_all()
        wait(lambda: flow.related.word_result('Rechnungen') is not None)
        flow.start_search()
        wait(lambda: not flow.search_running())
        if any(word.kind in ('typo', 'choice') for word in marked_words()):
            raise AssertionError('A known word must not get a correction: '
                                 f'{[(word.text_value(), word.kind) for word in marked_words()]}')
        # Typing opens no list; Enter right after the last letter searches, the correction appears in the line
        # afterwards.
        flow.related.word_results().clear()
        window.search_input.clear()
        window.search_input.setFocus()
        before = len(requests)
        QTest.keyClicks(window.search_input, 'Rechungen')
        if window.completer.popup().isVisible():
            raise AssertionError('No list may open while typing.')
        if len(requests) != before:
            raise AssertionError('No search may run while typing.')
        QTest.keyClick(window.search_input, Qt.Key.Key_Return)
        wait(lambda: len(requests) > before and not flow.search_running())
        wait(lambda: any(word.text_value() == 'Rechnungen' for word in marked_words()))
        runner.extra['vorschlag_nach_enter'] = True
        runtime.config = replace(runtime.config, spelling_enabled=False)
        bar.word_info = ('', {})
        flow.related.word_results().clear()
        window.search_input.setText('Rechungen')
        flow.start_search()
        wait(lambda: not flow.search_running())
        if any(word.kind in ('typo', 'choice') for word in marked_words()):
            raise AssertionError('With spelling switched off, the line must not show a correction.')
        timings = runner.diagnostic_durations.get('spelling_foreground', {})
        measurements = [elapsed for elapsed, count in timings.items()
                        for _ in range(count - previous_timings.get(elapsed, 0))]
        runner.extra.update(hinweis=text, abgefragte_woerter=requests, bekanntes_wort_ohne_hinweis=True,
                            rechtschreibung_vordergrund_ms=measurements)
        if not measurements or max(measurements) > 50:
            raise AssertionError('The correction display must take at most 50 ms in the foreground.')
    finally:
        flow.related.clear_spelling()
        runtime.dictionary.spelling_engines = {}
        runtime.config, runtime.dictionary = config, dictionary
        _unstage_search(runtime, service)
        bar.expand_check.setChecked(expanded)
