"""Plan 0550: Find and navigate document excerpts through the preview controls."""

from contextlib import contextmanager
import gc
from dataclasses import replace

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QRectF, Qt
from PySide6.QtGui import QFont, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QScrollArea

from .errors import UserCancelled
from .preview.reader import Preview
from .search.content_spellings import LIGATURE, LINE_END, SPLIT, STORED, snippet_marks
from .search.models import SearchHit
from .testlauf_echter_weg import _wait
from .testlauf_haenger import measure_action_stalls
from .testlauf_pdf_fixtures import fundstelle_pdf
from .testlauf_rechtschreibung import type_text
from .testlauf_suchwoerter import finish
from .testlauf_wait import wait_ms
from .ui.demo import DemoService
from .ui.latency import testlauf_work


CASES = ('trennung', 'nur_nas', 'blaettern', 'nas_blaettern_beim_laden', 'eigener_begriff',
         'einklappen', 'pdf_wechsel', 'nur_name', 'lang')
ARTS = {
    'trennung': (SPLIT, LINE_END), 'weicher_trennstrich': (SPLIT, LINE_END), 'leerzeichen': (SPLIT, SPLIT),
    'ligatur': (LIGATURE, LIGATURE), 'umlaut_zerlegt': (STORED, STORED),
}
BUTTONS = {
    'bereich_zurueck': 'snippet_previous', 'bereich_weiter': 'snippet_next',
    'vorschau_zurueck': 'match_previous', 'vorschau_weiter': 'match_next',
}
COUNTER = r'\d+ / \d+'
EXPECTED = (
    'vorschau_suche_text', 'zaehler', 'zaehler_gleich', 'sprung_zur_stelle', 'quelle_vorher', 'quelle_nachher',
    'wechsel_nas_dokument', 'bereich_sichtbar_durchgehend', 'kopf_text', 'bereich_sichtbar', 'rollbalken',
    'bereich_ort', 'ueber_dateiinformationen',
    'eingeklappt_nach_wechsel', 'zaehler_im_kopf', 'eingeklappt_nach_neustart',
    'stelle_im_ausschnitt_sichtbar', 'aktuelle_stelle_hervorgehoben',
)
EXCERPT_CHECKS = {'stelle_im_ausschnitt_sichtbar', 'aktuelle_stelle_hervorgehoben',
                  'stelle_mittig_abweichung_zeilen_hoechstens'}


def match_source(info):
    """Source of the shown match with the name of the plans and the report."""
    return 'dokument' if info.snippet_source == 'document' else info.snippet_source


class FundstelleProbe(QObject):
    def __init__(self, pane):
        super().__init__(pane)
        self.info = pane.info
        self.section = pane.info.match_section
        self.sources = []
        self.ever_shown = self.section.isVisible()
        self.visibility_changes = 0
        self.section.installEventFilter(self)
        self.info.snippet_changed.connect(self.sample_source)

    def sample_source(self):
        source = match_source(self.info)
        if not self.sources or self.sources[-1] != source:
            self.sources.append(source)

    @property
    def source_switches(self):
        return sum((before, after) == ('nas', 'dokument') for before, after in zip(self.sources, self.sources[1:]))

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Show:
            self.visibility_changes += int(self.ever_shown)
            self.ever_shown = True
        elif event.type() == QEvent.Type.Hide and self.ever_shown:
            self.visibility_changes += 1
        return False

    def stop(self):
        self.section.removeEventFilter(self)
        self.info.snippet_changed.disconnect(self.sample_source)
        self.deleteLater()


class FixtureService(DemoService):
    def __init__(self, config, files, delay_ms):
        super().__init__(config)
        self.files = files
        self.delay = delay_ms / 1000

    def preview(self, hit, cancelled):
        if cancelled.wait(self.delay):
            raise UserCancelled()
        return Preview('pdf', self.files[hit.doc_id].read_bytes())

    def highlight(self, hit, keyword, offset, event):
        return {'total': len(hit.snippets), 'text': hit.snippets[offset] if offset < len(hit.snippets) else ''}


def fixtures(root, step):
    word = step.get('suchwort', 'rechnung')
    found = step.get('gefunden_als', '')
    spelling, detail = ARTS.get(step.get('art'), ('', ''))
    lines = step.get('pdf_text', ['Text ohne lokale Fundstelle.'] if step['fall'] == 'lang' else [f'Erste Stelle: {word}.'])
    count = step.get('dateien', max(1, step.get('treffer_wechseln', 0) + 1))
    files, hits = {}, []
    for index in range(count):
        identifier = f'0550-{index + 1}'
        filename = step.get('datei', f'Fundstelle {index + 1}.pdf')
        file = fundstelle_pdf(root / f'{identifier}.pdf', lines)
        files[identifier] = file
        snippets = []
        for offset in range(step.get('nas_ausschnitte', 1)):
            snippet = f'NAS-Ausschnitt {offset + 1}: «{found or word}».'
            if 'nas_ausschnitt_zeichen' in step:
                length = step['nas_ausschnitt_zeichen']
                snippet = (snippet + ' Text aus dem Index.' * length)[:length]
            snippets.append(snippet_marks(snippet))
        hits.append(SearchHit(
            filename, f'/probe/{index}/{filename}', f'/probe/{index}/{filename}', False, extension='pdf',
            size=file.stat().st_size, doc_id=identifier, snippets=tuple(snippets), variant_text=word,
            spelling_source='content' if found else '', spelling_found=found, spelling=spelling, spelling_detail=detail,
            match_source='content' if snippets else 'name',
        ))
    return files, hits


@contextmanager
def fixture_window(root, step, files, hits, previous_layout):
    from .config.settings import Config, SettingsStore
    from .ui.kit import set_layout_settings
    from .ui.main_window import MainWindow

    with testlauf_work():
        config = Config(preview_default='right', default_zoom='page', result_view='compact',
                        spelling_enabled=False, history_enabled=False, photos_tile_contact='')
        service = FixtureService(config, files, step.get('laden_verzoegert_ms', 0))
        window = MainWindow(config, SettingsStore(root / 'settings.json'), service=service, demo=True)
    try:
        with testlauf_work():
            started = False

            def preload_finished(_identifier, kind, _value):
                nonlocal started
                if kind == 'search_preload':
                    started = True

            # The action starts in a running window. Wait for the startup
            # imports so their background work cannot overlap the delayed PDF.
            window._tasks.completed.connect(preload_finished)
            try:
                window.show()
                _wait(lambda: started, 10, 'The staged main window is still starting.')
            finally:
                window._tasks.completed.disconnect(preload_finished)
            right_column = step.get('bereich_ort') == 'rechte_spalte'
            window.resize(1640 if right_column else 1360, 900)
            window.model.append_rows((hit, None) for hit in hits)
            window.start_panel.hide()
            window.preview_button.setChecked(True)
            window.right_splitter.setSizes([560, 940 if right_column else 660])
            if step.get('dateiinformationen_aus'):
                window.preview.details_button.setChecked(False)
            wait_ms(20)
        yield window
    finally:
        with testlauf_work():
            window.close()
            _wait(lambda: not window.isVisible(), 7, 'The staged main window was not closed.')
            window.deleteLater()
            QCoreApplication.sendPostedEvents(window, QEvent.Type.DeferredDelete)
            set_layout_settings(previous_layout)
            gc.collect()


def choose_hit(window, predicate):
    for row in range(window.proxy.rowCount()):
        index = window.proxy.index(row, 0)
        hit = index.data(Qt.ItemDataRole.UserRole)
        if isinstance(hit, SearchHit) and predicate(hit):
            window.table.scrollTo(index)
            QTest.mouseClick(window.table.viewport(), Qt.MouseButton.LeftButton, pos=window.table.visualRect(index).center())
            return window.selected()[0] == hit
    return False


def click(button):
    if not button.isVisibleTo(button.window()) or not button.isEnabled():
        raise AssertionError(f'The match button cannot be used: {button.accessibleName() or button.text()}')
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)


def pdf_ready(pane):
    return pane.preview_state == 'loaded' and pane.stack.currentWidget() is pane.pdf and not pane.search_model.searching


def first_match_visible(pane):
    if pane.pdf.currentSearchResultIndex() != 0 or not pane.search_model.count():
        return False
    link = pane.search_model.resultAtIndex(0)
    viewport = QRectF(pane.pdf.viewport().rect())
    for rect in link.rectangles():
        location = pane.pdf.viewport_point(link.page(), rect.topLeft())
        if not viewport.contains(QRectF(location, rect.size() * pane.pdf.scale)):
            return False
    return True


def observe(pane, probe):
    section = pane.info.match_section
    heading = pane.info.metadata_heading
    in_details = pane.details.isAncestorOf(section)
    if in_details:
        location = 'unter_dokument' if pane.splitter.orientation() == Qt.Orientation.Vertical else 'rechte_spalte'
    else:
        location = None
    text = pane.snippet
    line = text.fontMetrics().lineSpacing()
    inner_height = text.height() - 2 * (text.frameWidth() + text.document().documentMargin())
    viewport = pane.details.viewport()
    counter = pane.snippet_counter
    counter_right = counter.mapTo(viewport, counter.rect().topRight()).x() if counter.isVisible() else None
    return dict(
        zaehler=pane.match_counter.text(), bereich_zaehler=pane.snippet_counter.text(),
        quelle_nachher=match_source(pane.info), wechsel_nas_dokument=probe.source_switches,
        bereich_sichtbar=section.isVisible(), bereich_sichtbar_durchgehend=probe.ever_shown and not probe.visibility_changes,
        bereich_ort=location,
        spalte_bildlauf=pane.details.verticalScrollBar().isVisible(),
        dateiinformationen_eigener_bildlauf=bool(pane.details.findChildren(QScrollArea)),
        bereich_zaehler_abgeschnitten=(counter_right is not None
                                       and (counter_right > viewport.rect().right()
                                            or counter.width() < counter.fontMetrics().horizontalAdvance(counter.text()))),
        ueber_dateiinformationen=(in_details and section.isVisible() and heading.isVisible()
                                  and section.geometry().bottom() < heading.geometry().top()),
        sichtbarkeitswechsel=probe.visibility_changes, kopf_text=section.badge.text(),
        fussnote=pane.info.spelling_note.text(), hinweis=pane.info.snippet_warning.text(),
        zeilen=max(0, round(inner_height / line)),
        rollbalken=text.verticalScrollBar().isVisible(), fundstelle_text=text.toPlainText()[:240],
    )


def excerpt_geometry(pane):
    from .ui.kit import tokens
    from .ui.preview.excerpt import span_rect

    text = pane.snippet
    viewport = text.viewport().rect()
    active_rect = None
    active_weight = QFont.Weight.DemiBold
    formatted = True
    marked = []
    for span, role in pane.info.excerpt.spans:
        cursor = QTextCursor(text.document())
        cursor.setPosition(span[0])
        cursor.movePosition(QTextCursor.MoveOperation.NextCharacter)
        char_format = cursor.charFormat()
        is_active = role == 'find_active'
        formatted &= (char_format.background().color() == tokens.color(text, role)
                      and (char_format.fontWeight() >= active_weight) == is_active)
        cursor.setPosition(span[1])
        cursor.setPosition(span[0], QTextCursor.MoveMode.KeepAnchor)
        marked.append(dict(text=cursor.selectedText(), aktiv=is_active))
        if is_active:
            active_rect = span_rect(text, span)
    deviation = None
    if active_rect is not None:
        bar = text.verticalScrollBar()
        delta = active_rect.center().y() - viewport.center().y()
        target = min(bar.maximum(), max(bar.minimum(), bar.value() + delta))
        deviation = abs(target - bar.value()) / text.fontMetrics().lineSpacing()
    return dict(stelle_im_ausschnitt_sichtbar=active_rect is not None and viewport.contains(active_rect),
                stelle_mittig_abweichung_zeilen=deviation,
                aktuelle_stelle_hervorgehoben=formatted and active_rect is not None,
                markierungen=marked)


def run_clicks(pane, sequence, *, loading=False, measure_excerpt=False):
    results = []
    for name, expected in sequence:
        click(getattr(pane, BUTTONS[name]))
        actual = pane.snippet_counter.text()
        result = dict(knopf=name, erwartet=expected, bereich=actual, vorschau=pane.match_counter.text(),
                      stimmt=actual == expected and (not loading or pane.info.snippet_source == 'nas'))
        if measure_excerpt:
            wait_ms(20)
            result.update(excerpt_geometry(pane))
        results.append(result)
    return results


def check_expectations(step, values, problems):
    for key in EXPECTED:
        if key in step and values.get(key) != step[key]:
            problems.append(f'{key}: {values.get(key)!r} instead of {step[key]!r}')
    if step.get('dateiinformationen_aus') and values['bereich_sichtbar']:
        problems.append('Switching off the file information does not hide the match.')
    limit = step.get('stelle_mittig_abweichung_zeilen_hoechstens')
    if limit is not None:
        actual = values['stelle_mittig_abweichung_zeilen']
        if actual is None or actual > limit:
            problems.append(f'Center of the match: {actual} lines off, at most {limit}.')
    for key, observed in (('gefunden_als_text', 'fussnote'), ('hinweis', 'hinweis')):
        if key in step and step[key] not in values[observed]:
            problems.append(f'{key} is missing: {step[key]!r}')
    for key, observed in (('zeilen_hoechstens', 'zeilen'), ('sichtbarkeitswechsel_hoechstens', 'sichtbarkeitswechsel'),
                          ('wechsel_nas_dokument_hoechstens', 'wechsel_nas_dokument')):
        if key in step and values[observed] > step[key]:
            problems.append(f'{observed}: {values[observed]} over {step[key]}')
    for key in ('klicks', 'klicks_beim_laden'):
        if any(not entry['stimmt'] for entry in values.get(key, ())):
            problems.append(f'{key}: The buttons do not show the expected match.')
    if 'zaehler_mindestens' in step and int(values['zaehler'].split(' / ')[1]) < step['zaehler_mindestens']:
        problems.append(f'Too few matches: {values["zaehler"]}')


def fixture_step(runner, step):
    root = runner.directory / f'fundstelle-{runner.report.step_number:03d}'
    with testlauf_work():
        root.mkdir(parents=True, exist_ok=True)
        files, hits = fixtures(root, step)
    limit = step.get('kein_haenger_ueber_ms', 100)
    problems = []
    with fixture_window(root, step, files, hits, runner.window.layout_settings) as window:
        pane = window.preview
        probe = FundstelleProbe(pane)
        measure_excerpt = bool(EXCERPT_CHECKS.intersection(step))

        def select(hit):
            if not choose_hit(window, lambda item: item.doc_id == hit.doc_id):
                raise AssertionError('The staged result could not be selected.')

        try:
            with measure_action_stalls(limit, heartbeat_ms=20) as events:
                select(hits[0])
                values = dict(fall=step['fall'], quelle_vorher=match_source(pane.info),
                              vorschau_suche_text=pane.local_search.text())
                name = pane.metadata.labels.get('Name')
                values['dateiname_beim_laden'] = name.text() if name is not None and name.isVisible() else ''
                values['klicks_beim_laden'] = run_clicks(pane, step.get('klicks_beim_laden', ()), loading=True,
                                                        measure_excerpt=measure_excerpt)
                _wait(lambda: pdf_ready(pane), 10, lambda: f'PDF not loaded ({pane.preview_state}, {pane.message.text()}).')
                wait_ms(50)
                values['sprung_zur_stelle'] = first_match_visible(pane)

                if 'eigener_begriff' in step:
                    pane.local_search.setFocus()
                    pane.local_search.selectAll()
                    type_text(pane.local_search, step['eigener_begriff'])
                    _wait(lambda: not pane.search_model.searching, 5, 'The search in the preview is not finished yet.')
                    wait_ms(50)

                if step.get('einklappen'):
                    click(pane.info.match_section.toggle)
                changes = step.get('wechsel', step.get('treffer_wechseln', 0))
                for number in range(changes):
                    select(hits[(number + 1) % len(hits)])
                    _wait(lambda: pdf_ready(pane), 10, 'A changed PDF did not finish loading.')
                if step.get('einklappen'):
                    values['eingeklappt_nach_wechsel'] = not pane.info.match_section.expanded
                    values['zaehler_im_kopf'] = pane.snippet_counter.isVisible() and pane.snippet_counter.text() == pane.match_counter.text()
                    with testlauf_work():
                        window.layout_settings.sync()

                values.update(observe(pane, probe))
                if measure_excerpt:
                    values['ausschnitt_anfang'] = excerpt_geometry(pane)
                values['klicks'] = run_clicks(pane, step.get('klicks', ()), measure_excerpt=measure_excerpt)
                if measure_excerpt:
                    samples = [values['ausschnitt_anfang'], *values['klicks_beim_laden'], *values['klicks']]
                    for key in ('stelle_im_ausschnitt_sichtbar', 'aktuelle_stelle_hervorgehoben'):
                        values[key] = all(sample[key] for sample in samples)
                    distances = [sample['stelle_mittig_abweichung_zeilen'] for sample in samples]
                    values['stelle_mittig_abweichung_zeilen'] = None if None in distances else max(distances)
                values['zaehler_gleich'] = (values['zaehler'] == values['bereich_zaehler']
                                           and all(row['bereich'] == row['vorschau'] for row in values['klicks']))
        finally:
            probe.stop()

    if 'eingeklappt_nach_neustart' in step:
        with fixture_window(root, step, files, hits, runner.window.layout_settings) as restored:
            choose_hit(restored, lambda item: item.doc_id == hits[0].doc_id)
            _wait(lambda: pdf_ready(restored.preview), 10, 'The PDF did not finish loading after the restart.')
            area = restored.preview.info.match_section
            values['eingeklappt_nach_neustart'] = area.isVisible() and not area.expanded
    check_expectations(step, values, problems)
    values['haenger_rahmen'] = [
        {key: event.get('kind' if key == 'art' else key) for key in ('elapsed_ms', 'art', 'frames', 'end_frames')}
        for event in events.records if event['event'] == 'ui_stall' and (event.get('elapsed_ms') or 0) > limit
    ]
    return finish(values, problems, events, stall_ms=limit)


def real_step(runner, step):
    window = runner.window
    flow = window.search_flow_part
    field = window.search_input
    pane = window.preview
    plan_prefix = f'se{step["ordner_wie_plan"]}'
    query = f'{plan_prefix} {step["suchwort"]}'
    previous = field.text(), window.mode.currentIndex(), window.preview_button.isChecked()
    config = window.config
    related = flow.related
    old_spellings = related.__dict__.get('name_spellings_enabled')
    limit = step.get('kein_haenger_ueber_ms', 100)
    _wait(lambda: not flow.search_running(), 60, 'The previous search is still running.')
    probe = None
    problems = []
    try:
        window.config = replace(config, content_spellings=True)
        related.name_spellings_enabled = True
        window.mode.setCurrentIndex(window.mode.findData('content'))
        with measure_action_stalls(limit, heartbeat_ms=20) as events:
            field.setFocus()
            field.selectAll()
            type_text(field, query)
            QTest.keyClick(field, Qt.Key.Key_Return)
            hit_matches = lambda hit: hit.name == step['datei'] and hit.spelling_source == 'content'
            _wait(lambda: any(hit_matches(hit) for hit, _ in window.model.rows), 90,
                  f'{step["datei"]} is missing in “Spellings in content”. The test files from plan {step["ordner_wie_plan"]} must be in the NAS index.')
            window.preview_button.setChecked(True)
            probe = FundstelleProbe(pane)
            if not choose_hit(window, hit_matches):
                raise AssertionError('The S-e result cannot be selected in the result list.')
            _wait(lambda: pane.preview_state in ('loaded', 'error', 'notice') and not pane.search_model.searching,
                  30, 'The preview of the NAS result is not finished yet.')
            wait_ms(50)
            values = observe(pane, probe)
    finally:
        if probe is not None:
            probe.stop()
        flow.cancel_search()
        if old_spellings is None:
            related.__dict__.pop('name_spellings_enabled', None)
        else:
            related.name_spellings_enabled = old_spellings
        window.config = config
        field.setText(previous[0])
        window.mode.setCurrentIndex(previous[1])
        window.preview_button.setChecked(previous[2])
    check_expectations(step, values, problems)
    values['haenger_rahmen'] = [
        {key: event.get('kind' if key == 'art' else key) for key in ('elapsed_ms', 'art', 'frames', 'end_frames')}
        for event in events.records if event['event'] == 'ui_stall' and (event.get('elapsed_ms') or 0) > limit
    ]
    return finish(values, problems, events, stall_ms=limit)
