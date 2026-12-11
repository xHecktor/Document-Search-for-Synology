"""Acceptance actions for draft input and offline dictionary senses."""
from .testlauf_wait import wait_ms  # Runde nach 0461b (7): statt QTest.qWait
from .ui.main.search_words import word_links
from time import perf_counter

from PySide6.QtCore import QObject, QEvent, QTimer, Qt
from PySide6.QtTest import QTest


def typing_step(runner):
    window = runner.window
    field = window.search_input
    flow = window.search_flow_part.related
    field.clear()
    field.setFocus()
    field.repaint()
    wait_ms(100)
    times = []
    gaps = []
    expected = ''
    pressed_at = None
    heartbeat = QTimer(field)
    heartbeat.setTimerType(Qt.TimerType.PreciseTimer)
    previous_beat = perf_counter()

    def beat():
        nonlocal previous_beat
        now = perf_counter()
        gaps.append((now - previous_beat) * 1000)
        previous_beat = now

    class Frames(QObject):
        def eventFilter(self, watched, event):
            nonlocal pressed_at
            if event.type() == QEvent.Type.Paint and pressed_at is not None and field.text() == expected:
                times.append(round((perf_counter() - pressed_at) * 1000, 2))
                pressed_at = None
            return False

    frames = Frames(field)
    field.installEventFilter(frames)
    heartbeat.timeout.connect(beat)
    heartbeat.start(10)
    try:
        for char in 'Rechnung':
            expected += char
            pressed_at = perf_counter()
            QTest.keyClicks(field, char)
            wait_ms(80)
            if pressed_at is not None:
                raise AssertionError('Die Eingabe wurde nicht im nächsten Bild sichtbar.')
            if flow._preview_task is not None:
                raise AssertionError('Wörterbuchabfrage begann während der Eingabefolge.')
        longest = round(max(gaps, default=0), 2)
        runner.extra.update(tasten_ms=times, gui_intervall_max_ms=longest, tastabstand_ms=80)
        if max(times) > 50 or longest > 100:
            raise AssertionError(f'Zeitgrenze für Tasteneingabe oder GUI-Takt überschritten: {times}, {longest} ms.')
    finally:
        heartbeat.stop()
        heartbeat.deleteLater()
        field.removeEventFilter(frames)
        frames.deleteLater()


def meaning_step(runner):
    from contextlib import closing
    from dataclasses import replace
    from io import BytesIO
    import sqlite3
    from threading import Event

    from .search.related_terms import TermsStore
    from .testlauf_vocabulary import fixture
    from .ui.latency import testlauf_work

    root = runner.directory / 'synthetische-bedeutungen'
    with testlauf_work():
        dictionary = fixture(root)
        word = 'Abendrechnung'
        dictionary.path.write_text(f'{word};Beleg;Liquidation\n{word};Berechnung;Beleg\n', encoding='utf-8')
        dictionary.ensure_loaded()
        for language, headword in (('de-en', word), ('en-de', 'invoice')):
            source = root / f'{language}.sqlite3'
            source.unlink(missing_ok=True)
            with closing(sqlite3.connect(source)) as db, db:
                db.execute('CREATE TABLE translation (lexentry, sense_num, sense, written_rep, '
                           'trans_list, score, is_good, importance)')
                rows = [
                    (1, 1, 'Mathematik: Ergebnis einer arithmetischen Operation', headword, 'arithmetic', 9, 1, 10),
                    (1, 2, 'Handel: schriftliche Kostenforderung', headword, 'invoice | bill', 2, 1, 90),
                    (1, 3, 'Gastronomie: die Rechnung im Restaurant', headword, 'check | bill', 3, 1, 40),
                    (1, 4, 'Ausgefiltert', headword, 'invalid', 99, 0, 100),
                ]
                db.executemany('INSERT INTO translation VALUES (?, ?, ?, ?, ?, ?, ?, ?)', rows)

        def opener(url, **_):
            response = BytesIO((root / url.rsplit('/', 1)[1]).read_bytes())
            response.url = url
            return response

        dictionary.wikdict_status['en'] = dictionary.wikdict.install('en', Event(), opener)
        terms_store = TermsStore(root / 'auswahl.json')
        terms_store.add(word, 'Rechnungsbeleg')
    window = runner.window
    flow = window.search_flow_part.related
    runtime = flow.runtime
    previous = runtime.dictionary, runtime.related, runtime.config
    panel = window.filters.related_panel
    expanded = window.expand_check.isChecked()
    old_text = window.search_input.text()
    runtime.dictionary, runtime.related = dictionary, terms_store
    runtime.config = replace(runtime.config, remember_related_choices=True)
    try:
        window.search_input.setText(word)
        window.expand_check.setChecked(True)
        flow.preview_timer.stop()
        flow.preview_words = None
        flow.preview_related(vocabulary_prepared=True)
        # Teil M2 (Entwurf suchwoerter-0452): Bedeutungsgruppen stehen im Menü des
        # Wortes in der Zeile „Suchwörter“, nicht mehr in der Seitenleiste.
        from .ui.kit import ChoiceLink
        bar = window.search_bar
        links = word_links(bar)
        if len(links) != 1:
            raise AssertionError('Mit „Ähnliche Begriffe“ braucht das Wort ein Menü in der Zeile „Suchwörter“.')
        links[0].menu_requested.emit()  # Menü entsteht beim Öffnen (0460e, Punkt 5)
        menu = links[0].menu
        # Teil P5: weitere Gruppen stehen hinter „Weitere Begriffe …“; im offenen Menü aufklappen.
        more = next((action for action in menu.actions() if action.text() == 'Weitere Begriffe …'), None)
        if more is not None:
            from PySide6.QtWidgets import QApplication
            menu.popup(window.search_bar.mapToGlobal(window.search_bar.rect().bottomLeft()))
            QApplication.processEvents()
            QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(more).center())
            QApplication.processEvents()
            menu.hide()
        actions = menu.actions()
        # Teil M3: Bedeutungsgruppen sind Unterüberschriften (``CheckMenu.add_caption``).
        from .ui.main.search_words import menu_captions
        headers = menu_captions(menu)
        checks = [action for action in actions if action.isCheckable()]
        terms = [action.data()[5:] for action in checks if str(action.data()).startswith('term:')]
        synonym = [header for header in headers if 'Beleg' in header.split(', ')]
        # Teil S-b (0452e C, Abnahme 10): im Menü nur die erste Bedeutung und höchstens zwei
        # Übersetzungen; die übrigen Bedeutungen öffnet „Weitere Begriffe und Bedeutungen …“ im Fenster.
        translations = [term for term in terms if term in ('invoice', 'bill', 'check', 'arithmetic')]
        if (not synonym or len(synonym[0].split(', ')) < 2 or not any(header.startswith('Übersetzung') for header in headers)
                or not 1 <= len(translations) <= 2
                or not any(action.text() == 'Weitere Begriffe und Bedeutungen …' for action in actions)):
            raise AssertionError(f'Bedeutungsgruppen im Menü weichen ab: {headers}, {terms}')
        if [action.data() for action in checks if action.isChecked()]:
            raise AssertionError('Nichts darf vorab angehakt sein.')
        menu.aboutToShow.emit()
        menu.set_state({'term:Beleg': True, f'remember:{word}': True})
        flow.blockSignals(True)
        try:
            menu.aboutToHide.emit()
        finally:
            flow.blockSignals(False)
        learned = TermsStore(terms_store.path)
        if learned.choice(word, 'Beleg') is not True:
            raise AssertionError('„Auswahl merken“ muss die Wahl speichern.')
        runner.extra.update(bedeutungsgruppen=headers, begriffe=terms, gespeicherte_wahl=True)
    finally:
        dictionary.spelling_engines = {}
        runtime.dictionary, runtime.related, runtime.config = previous
        window.search_input.setText(old_text)
        window.expand_check.setChecked(expanded)


def wikdict_reimport_step():
    from contextlib import closing
    from io import BytesIO
    from pathlib import Path
    import sqlite3
    from tempfile import TemporaryDirectory
    from threading import Event

    from .search.wikdict import WikDict

    with TemporaryDirectory() as directory:
        root = Path(directory)
        store = WikDict(root)
        with closing(sqlite3.connect(store.path('en'))) as db, db:
            db.executescript(
                'CREATE TABLE metadata(installed, license, origin);'
                "INSERT INTO metadata VALUES ('alt', 'CC', 'synthetisch');"
                'CREATE TABLE senses(language, word, translations, score, position);'
                "INSERT INTO senses VALUES ('de', 'rechnung', 'bill', 1, 0);"
            )
        for direction in ('de-en', 'en-de'):
            with closing(sqlite3.connect(root / direction)) as db, db:
                db.execute('CREATE TABLE translation(written_rep, trans_list, score, sense, is_good)')
                word, translation = ('Rechnung', 'bill') if direction == 'de-en' else ('bill', 'Rechnung')
                db.execute('INSERT INTO translation VALUES (?, ?, ?, ?, ?)',
                           (word, translation, 1, 'Gastronomie: Kostenforderung', 1))

        def opener(url, **_kwargs):
            response = BytesIO((root / Path(url).stem).read_bytes())
            response.url = url
            return response

        if not store.needs_reimport('en'):
            raise AssertionError('Der alte WikDict-Tabellenaufbau wurde nicht erkannt.')
        store.reimport_if_needed('en', Event(), opener)
        result = store.meanings('Rechnung', 'de', 'en')
        if store.needs_reimport('en') or not result or result[0].description != 'Gastronomie: Kostenforderung':
            raise AssertionError('WikDict wurde nicht mit Sachgebiet neu eingelesen.')
    return {'alt_erkannt': True, 'neu_eingelesen': True, 'sachgebiet': 'Gastronomie'}
