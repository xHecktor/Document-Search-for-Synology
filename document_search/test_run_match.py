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
from .test_run_real_way import _wait
from .test_run_stalls import measure_action_stalls
from .test_run_pdf_fixtures import match_pdf
from .test_run_spellcheck import type_text
from .test_run_search_words import finish
from .test_run_wait import wait_ms
from .ui.demo import DemoService
from .ui.latency import test_run_work


CASES = ('hyphenation', 'only_nas', 'paging', 'nas_paging_while_loading', 'own_term',
         'collapse', 'pdf_switch', 'only_name', 'long')
ARTS = {
    'hyphenation': (SPLIT, LINE_END), 'soft_hyphen': (SPLIT, LINE_END), 'space': (SPLIT, SPLIT),
    'ligature': (LIGATURE, LIGATURE), 'umlaut_decomposed': (STORED, STORED),
}
BUTTONS = {
    'area_previous': 'snippet_previous', 'area_next': 'snippet_next',
    'preview_previous': 'match_previous', 'preview_next': 'match_next',
}
COUNTER = r'\d+ / \d+'
EXPECTED = (
    'preview_search_text', 'counter', 'counter_equal', 'jump_to_place', 'source_before', 'source_after',
    'switch_nas_document', 'area_visible_throughout', 'header_text', 'area_visible', 'scroll_bar',
    'area_place', 'above_file_information',
    'collapsed_after_switch', 'counter_in_header', 'collapsed_after_restart',
    'place_in_snippet_visible', 'current_place_highlighted',
)
EXCERPT_CHECKS = {'place_in_snippet_visible', 'current_place_highlighted',
                  'place_centered_deviation_rows_max'}


def match_source(info):
    """Source of the shown match with the name of the plans and the report."""
    return 'document' if info.snippet_source == 'document' else info.snippet_source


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
        return sum((before, after) == ('nas', 'document') for before, after in zip(self.sources, self.sources[1:]))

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
    word = step.get('search_word', 'rechnung')
    found = step.get('found_as', '')
    spelling, detail = ARTS.get(step.get('kind'), ('', ''))
    lines = step.get('pdf_text', ['Text ohne lokale Fundstelle.'] if step['case'] == 'long' else [f'Erste Stelle: {word}.'])
    count = step.get('files', max(1, step.get('results_switch', 0) + 1))
    files, hits = {}, []
    for index in range(count):
        identifier = f'0550-{index + 1}'
        filename = step.get('file', f'Fundstelle {index + 1}.pdf')
        file = match_pdf(root / f'{identifier}.pdf', lines)
        files[identifier] = file
        snippets = []
        for offset in range(step.get('nas_snippets', 1)):
            snippet = f'NAS-Ausschnitt {offset + 1}: «{found or word}».'
            if 'nas_snippet_chars' in step:
                length = step['nas_snippet_chars']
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

    with test_run_work():
        config = Config(preview_default='right', default_zoom='page', result_view='compact',
                        spelling_enabled=False, history_enabled=False, photos_tile_contact='')
        service = FixtureService(config, files, step.get('loading_delayed_ms', 0))
        window = MainWindow(config, SettingsStore(root / 'settings.json'), service=service, demo=True)
    try:
        with test_run_work():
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
            right_column = step.get('area_place') == 'right_column'
            window.resize(1640 if right_column else 1360, 900)
            window.model.append_rows((hit, None) for hit in hits)
            window.start_panel.hide()
            window.preview_button.setChecked(True)
            window.right_splitter.setSizes([560, 940 if right_column else 660])
            if step.get('file_information_off'):
                window.preview.details_button.setChecked(False)
            wait_ms(20)
        yield window
    finally:
        with test_run_work():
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
        location = 'below_document' if pane.splitter.orientation() == Qt.Orientation.Vertical else 'right_column'
    else:
        location = None
    text = pane.snippet
    line = text.fontMetrics().lineSpacing()
    inner_height = text.height() - 2 * (text.frameWidth() + text.document().documentMargin())
    viewport = pane.details.viewport()
    counter = pane.snippet_counter
    counter_right = counter.mapTo(viewport, counter.rect().topRight()).x() if counter.isVisible() else None
    return dict(
        counter=pane.match_counter.text(), area_counter=pane.snippet_counter.text(),
        source_after=match_source(pane.info), switch_nas_document=probe.source_switches,
        area_visible=section.isVisible(), area_visible_throughout=probe.ever_shown and not probe.visibility_changes,
        area_place=location,
        column_scrolling=pane.details.verticalScrollBar().isVisible(),
        file_information_own_scrolling=bool(pane.details.findChildren(QScrollArea)),
        area_counter_clipped=(counter_right is not None
                                       and (counter_right > viewport.rect().right()
                                            or counter.width() < counter.fontMetrics().horizontalAdvance(counter.text()))),
        above_file_information=(in_details and section.isVisible() and heading.isVisible()
                                  and section.geometry().bottom() < heading.geometry().top()),
        visibility_changes=probe.visibility_changes, header_text=section.badge.text(),
        footnote=pane.info.spelling_note.text(), notice=pane.info.snippet_warning.text(),
        rows=max(0, round(inner_height / line)),
        scroll_bar=text.verticalScrollBar().isVisible(), match_text=text.toPlainText()[:240],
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
        marked.append(dict(text=cursor.selectedText(), active=is_active))
        if is_active:
            active_rect = span_rect(text, span)
    deviation = None
    if active_rect is not None:
        bar = text.verticalScrollBar()
        delta = active_rect.center().y() - viewport.center().y()
        target = min(bar.maximum(), max(bar.minimum(), bar.value() + delta))
        deviation = abs(target - bar.value()) / text.fontMetrics().lineSpacing()
    return dict(place_in_snippet_visible=active_rect is not None and viewport.contains(active_rect),
                place_centered_deviation_rows=deviation,
                current_place_highlighted=formatted and active_rect is not None,
                markings=marked)


def run_clicks(pane, sequence, *, loading=False, measure_excerpt=False):
    results = []
    for name, expected in sequence:
        click(getattr(pane, BUTTONS[name]))
        actual = pane.snippet_counter.text()
        result = dict(button=name, expected=expected, area=actual, preview=pane.match_counter.text(),
                      matches=actual == expected and (not loading or pane.info.snippet_source == 'nas'))
        if measure_excerpt:
            wait_ms(20)
            result.update(excerpt_geometry(pane))
        results.append(result)
    return results


def check_expectations(step, values, problems):
    for key in EXPECTED:
        if key in step and values.get(key) != step[key]:
            problems.append(f'{key}: {values.get(key)!r} instead of {step[key]!r}')
    if step.get('file_information_off') and values['area_visible']:
        problems.append('Switching off the file information does not hide the match.')
    limit = step.get('place_centered_deviation_rows_max')
    if limit is not None:
        actual = values['place_centered_deviation_rows']
        if actual is None or actual > limit:
            problems.append(f'Center of the match: {actual} lines off, at most {limit}.')
    for key, observed in (('found_as_text', 'footnote'), ('notice', 'notice')):
        if key in step and step[key] not in values[observed]:
            problems.append(f'{key} is missing: {step[key]!r}')
    for key, observed in (('rows_max', 'rows'), ('visibility_changes_max', 'visibility_changes'),
                          ('switch_nas_document_max', 'switch_nas_document')):
        if key in step and values[observed] > step[key]:
            problems.append(f'{observed}: {values[observed]} over {step[key]}')
    for key in ('clicks', 'clicks_while_loading'):
        if any(not entry['matches'] for entry in values.get(key, ())):
            problems.append(f'{key}: The buttons do not show the expected match.')
    if 'counter_min' in step and int(values['counter'].split(' / ')[1]) < step['counter_min']:
        problems.append(f'Too few matches: {values["counter"]}')


def fixture_step(runner, step):
    root = runner.directory / f'match-{runner.report.step_number:03d}'
    with test_run_work():
        root.mkdir(parents=True, exist_ok=True)
        files, hits = fixtures(root, step)
    limit = step.get('no_stall_over_ms', 100)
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
                values = dict(case=step['case'], source_before=match_source(pane.info),
                              preview_search_text=pane.local_search.text())
                name = pane.metadata.labels.get('Name')
                values['filename_while_loading'] = name.text() if name is not None and name.isVisible() else ''
                values['clicks_while_loading'] = run_clicks(pane, step.get('clicks_while_loading', ()), loading=True,
                                                        measure_excerpt=measure_excerpt)
                _wait(lambda: pdf_ready(pane), 10, lambda: f'PDF not loaded ({pane.preview_state}, {pane.message.text()}).')
                wait_ms(50)
                values['jump_to_place'] = first_match_visible(pane)

                if 'own_term' in step:
                    pane.local_search.setFocus()
                    pane.local_search.selectAll()
                    type_text(pane.local_search, step['own_term'])
                    _wait(lambda: not pane.search_model.searching, 5, 'The search in the preview is not finished yet.')
                    wait_ms(50)

                if step.get('collapse'):
                    click(pane.info.match_section.toggle)
                changes = step.get('switch', step.get('results_switch', 0))
                for number in range(changes):
                    select(hits[(number + 1) % len(hits)])
                    _wait(lambda: pdf_ready(pane), 10, 'A changed PDF did not finish loading.')
                if step.get('collapse'):
                    values['collapsed_after_switch'] = not pane.info.match_section.expanded
                    values['counter_in_header'] = pane.snippet_counter.isVisible() and pane.snippet_counter.text() == pane.match_counter.text()
                    with test_run_work():
                        window.layout_settings.sync()

                values.update(observe(pane, probe))
                if measure_excerpt:
                    values['snippet_beginning'] = excerpt_geometry(pane)
                values['clicks'] = run_clicks(pane, step.get('clicks', ()), measure_excerpt=measure_excerpt)
                if measure_excerpt:
                    samples = [values['snippet_beginning'], *values['clicks_while_loading'], *values['clicks']]
                    for key in ('place_in_snippet_visible', 'current_place_highlighted'):
                        values[key] = all(sample[key] for sample in samples)
                    distances = [sample['place_centered_deviation_rows'] for sample in samples]
                    values['place_centered_deviation_rows'] = None if None in distances else max(distances)
                values['counter_equal'] = (values['counter'] == values['area_counter']
                                           and all(row['area'] == row['preview'] for row in values['clicks']))
        finally:
            probe.stop()

    if 'collapsed_after_restart' in step:
        with fixture_window(root, step, files, hits, runner.window.layout_settings) as restored:
            choose_hit(restored, lambda item: item.doc_id == hits[0].doc_id)
            _wait(lambda: pdf_ready(restored.preview), 10, 'The PDF did not finish loading after the restart.')
            area = restored.preview.info.match_section
            values['collapsed_after_restart'] = area.isVisible() and not area.expanded
    check_expectations(step, values, problems)
    values['stall_frames'] = [
        {key: event.get('kind' if key == 'kind' else key) for key in ('elapsed_ms', 'kind', 'frames', 'end_frames')}
        for event in events.records if event['event'] == 'ui_stall' and (event.get('elapsed_ms') or 0) > limit
    ]
    return finish(values, problems, events, stall_ms=limit)


def real_step(runner, step):
    window = runner.window
    flow = window.search_flow_part
    field = window.search_input
    pane = window.preview
    plan_prefix = f'se{step["folder_like_plan"]}'
    query = f'{plan_prefix} {step["search_word"]}'
    previous = field.text(), window.mode.currentIndex(), window.preview_button.isChecked()
    config = window.config
    related = flow.related
    old_spellings = related.__dict__.get('name_spellings_enabled')
    limit = step.get('no_stall_over_ms', 100)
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
            hit_matches = lambda hit: hit.name == step['file'] and hit.spelling_source == 'content'
            _wait(lambda: any(hit_matches(hit) for hit, _ in window.model.rows), 90,
                  f'{step["file"]} is missing in “Spellings in content”. The test files from plan {step["folder_like_plan"]} must be in the NAS index.')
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
    values['stall_frames'] = [
        {key: event.get('kind' if key == 'kind' else key) for key in ('elapsed_ms', 'kind', 'frames', 'end_frames')}
        for event in events.records if event['event'] == 'ui_stall' and (event.get('elapsed_ms') or 0) > limit
    ]
    return finish(values, problems, events, stall_ms=limit)
