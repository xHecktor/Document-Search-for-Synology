"""Synthetic spelling, synonym and translation scenario for the acceptance plan."""
import re
from contextlib import closing
import sqlite3
from pathlib import Path

from .search.expansion import SearchExpansionPlanner
from .search.mythes import discover, discover_spelling
from .search.nas_query import NasQuery
from .search.related_terms import TermsStore, Thesaurus
from .testlauf_report_names import CHECK_WAYS, in_report


# "reifn" has several corrections (Reifen, rein, Reif: unclear), "rechung" exactly one (Rechnung). "Reihung" is left
# out: it is one error away from "rechung".
MEANT_WORDS = {
    'Rechnung': ['(n)|Beleg|Quittung|Abrechnung|Faktura|Zahlungsbeleg', '(n)|Berechnung|Kalkulation'],
    'Reifen': ['(n)|Bereifung|Winterreifen|Sommerreifen|Pneu'],
    'rein': ['(adj)|sauber|pur'],
    'Reif': ['(n)|Raureif'],
    'Lager': ['(n)|Depot|Speicher'],
}


def fixture(root, *, extra=None):
    """Generated dictionary (German, English, WikDict de-en) without user data; ``extra`` adds German words with
    meanings (e.g. ``MEANT_WORDS``)."""
    folder = root / 'share' / 'extensions' / 'dict-demo'
    folder.mkdir(parents=True, exist_ok=True)
    packages = {
        'de_DE': {'Team': ['(n)|Mannschaft'], 'Teams': ['(n)|Mannschaften'], 'Rechnung': ['(n)|Beleg'], 'Rechnungen': ['(n)|Belege'],
                  **(extra or {})},
        'en_US_v2': {'Team': ['(n)|crew'], 'holiday': [
            '(n)|vacation|break|work (antonym)|event (generic term)|travel (similar term)',
            '(n)|festival',
        ], 'invoice': ['(n)|bill']},
    }
    for package, words in packages.items():
        data = bytearray(b'UTF-8\n')
        offsets = []
        for word, senses in words.items():
            offsets.append(f'{word}|{len(data)}')
            data.extend(('\n'.join([f'{word}|{len(senses)}', *senses]) + '\n').encode())
        (folder / f'th_{package}.dat').write_bytes(data)
        (folder / f'th_{package}.idx').write_text('\n'.join(['UTF-8', str(len(offsets)), *offsets, '']), encoding='utf-8')
        rules = 'SFX S Y 1\nSFX S 0 s .\n' if package == 'de_DE' else ''
        stems = ['Team/S' if word == 'Team' and rules else word for word in words if word != 'Teams']
        (folder / f'{package}.aff').write_text('SET UTF-8\n' + rules, encoding='utf-8')
        (folder / f'{package}.dic').write_text('\n'.join([str(len(stems)), *stems, '']), encoding='utf-8')
    dictionary = Thesaurus(root / 'OpenThesaurus.txt')
    dictionary.spelling_region = 'de-de'  # Scenarios expect German as the main language on en-US runners too.
    dictionary.mythes = discover([root])
    dictionary.spelling = tuple(discover_spelling([root]))
    dictionary.spelling_engines = fixture_engines(root, dictionary.spelling)
    path = dictionary.wikdict.path('en')
    path.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS senses(language, word, translations, score, position)')
        db.execute('DELETE FROM senses')
        db.executemany('INSERT INTO senses VALUES (?, ?, ?, ?, ?)', [
            ('de', 'rechnung', 'invoice', .95, 1), ('de', 'rechnung', 'calculation', .8, 2),
            ('en', 'invoice', 'Rechnung', .95, 1),
        ])
    return dictionary


def fixture_engines(root, spelling):
    """Small suggestion search per synthetic language (no network, no separate process); frequency from the word list
    of the dictionary. Without libhunspell there is none (then no check)."""
    from .search import hunspell, wordlists

    if hunspell.library() is None:
        return {}
    engines = {}
    for item in spelling:
        code = wordlists.code_for(item.language)
        source = root / 'listen' / f'{code}.txt'
        source.parent.mkdir(parents=True, exist_ok=True)
        # Frequency in the order of the .dic file (front = more frequent), so that fixtures control the order.
        lines = Path(item.dictionary).read_text(encoding='utf-8').splitlines()[1:]
        stems = list(dict.fromkeys(line.split('/')[0].casefold() for line in lines if line.strip()))
        source.write_text(''.join(f'{stem} {1000 - index}\n' for index, stem in enumerate(stems)), encoding='utf-8')
        target = root / 'cache' / f'symspell-{code}.sqlite3'
        if not target.is_file():
            wordlists.build(dict(code=code, dictionary=str(item.dictionary), affix=str(item.affix),
                                 source=str(source), target=str(target)))
        engines[code] = target
    return engines


def vocabulary_example(root):
    dictionary = fixture(root)
    try:
        return _vocabulary_example(root, dictionary)
    finally:
        dictionary.spelling_engines = {}


def _vocabulary_example(root, dictionary):
    from .ui.related_terms_panel import RelatedTermsPanel

    store = TermsStore(root / 'choices.json')
    planner = SearchExpansionPlanner(dictionary=dictionary, store=store)
    if dictionary.terms('Team') != ('Mannschaft',) or dictionary.language('Teams') != 'de':
        raise AssertionError('German takes precedence for the same search word.')
    dictionary.lookup = dictionary.parse('Team;Gruppe')
    if dictionary.terms('Team') != ('Gruppe',):
        raise AssertionError('OpenThesaurus takes precedence over LibreOffice.')
    query = NasQuery(text='holiday', expand=True)
    synonyms = {variant.related_word: not variant.excluded for variant in planner.plan(query)
                if variant.category == 'synonym'}
    if list(synonyms.items()) != [('vacation', False), ('break', False), ('festival', False)]:
        raise AssertionError(f'Unexpected synonyms and checkmarks: {synonyms}')
    store.choose('holiday', 'festival', True)
    store.choose('holiday', 'vacation', False)
    restored_store = TermsStore(store.path)
    restored = SearchExpansionPlanner(dictionary=dictionary, store=restored_store, remember_choices=True)
    learned = {variant.related_word: not variant.excluded
               for variant in restored.plan(query) if variant.category}
    if not learned['festival'] or learned['vacation'] or any(
            not variant.excluded for variant in planner.plan(query) if variant.category):
        raise AssertionError('The choice of synonyms must apply only while remembering is switched on.')
    translations = {}
    panel = RelatedTermsPanel()
    try:
        panel.show()
        for word in ('holiday', 'Rechnung', 'invoice'):
            variants = planner.plan(NasQuery(text=word, expand=True))
            categories = {(item.source_word, item.related_word): item.category for item in variants if item.category}
            excluded = {item.index for item in variants if item.excluded}
            labels = {(item.source_word, item.related_word): 'Englisch'
                      for item in variants if item.category == 'translation' and word == 'Rechnung'}
            panel.present(variants, {}, excluded, preview=True, categories=categories, language_labels=labels)
            group = panel.suggestions
            title = group.title_label.text()
            # Title in the interface language; the check uses the panel's own text, not German.
            from .ui.related_terms_panel import RelatedTermsTexts

            expected = RelatedTermsTexts.tr('More suggestions (%1)').split('%1')[0]
            if group.isHidden() or group.expanded or not title.startswith(expected):
                raise AssertionError('Exactly one group for more suggestions must be collapsed.')
            previous_rows = panel.row_changes
            old_checks = panel.checks.copy()
            panel.content.activate()
            previous_position = panel.add_button.pos()
            selected = {item.index for item in variants if not item.excluded}
            for count in (10, 100, 1300):
                panel.present(variants, {0: count}, excluded, selected=selected,
                              categories=categories, language_labels=labels)
            panel.content.activate()
            if (previous_position != panel.add_button.pos() or panel.row_changes != previous_rows
                    or panel.checks != old_checks):
                raise AssertionError('Result pages changed rows or the position of + term.')
            if word != 'holiday':
                translations[word] = {item.related_word: panel.checks[item.index][0].isChecked()
                                      for item in variants if item.category == 'translation'}
        if translations != {'Rechnung': {'invoice': False, 'calculation': False}, 'invoice': {'Rechnung': False}}:
            raise AssertionError(f'Unexpected translations: {translations}')
        return {'sprache_team': dictionary.language('Team'), 'synonyme': synonyms,
                'gemerkt': learned, 'uebersetzungen': translations, 'gruppen_eingeklappt': True,
                'hinzufuegen_position': [previous_position.x(), previous_position.y()],
                'zeilenupdates_bei_folgeseiten': panel.row_changes - previous_rows}
    finally:
        panel.close()
        panel.deleteLater()


def faktura_evidence(dictionary, cancelled):
    """Distinguish the installed source, its import rules and the current index."""
    import re

    tagged = []
    accepted = False
    try:
        with dictionary.path.open(encoding='utf-8-sig') as source:
            for line in source:
                if cancelled.is_set():
                    return {'quelle': 'abgebrochen'}
                if line.startswith('#') or 'faktura' not in line.casefold() or ';' not in line:
                    continue
                words = {re.sub(r'\s*\([^)]*\)', '', term).strip().casefold(): term.strip()
                         for term in line.split(';')}
                if {'rechnung', 'faktura'} <= words.keys():
                    tagged.append(words['faktura'])
                    lookup, _ = Thesaurus.parse_open_thesaurus(line)
                    accepted |= any(term.casefold() == 'faktura' for term in lookup.get('rechnung', ()))
    except (OSError, UnicodeError):
        return {'quelle': 'nicht lesbar'}
    groups = dictionary.open_word('Rechnung').synonyms
    indexed = any(term.casefold() == 'faktura' for group in groups for term in group)
    return {'rohbestand': tagged, 'nach_importregeln': accepted,
            'im_index': indexed, 'gruppen_im_index': len(groups)}



VOCABULARY_SOURCES_WAIT_S = 180
VOCABULARY_WORDLIST_WAIT_S = 900
VOCABULARY_WARMUP_WAIT_S = 120
VOCABULARY_MEASURE_WAIT_S = 60


def expected_wordlists(spelling):
    from .search.wordlists import SOURCES

    return {code: item.language for item in spelling.dictionaries
            if (code := spelling.code(item)) in SOURCES}


def prepared_vocabulary_spelling(related):
    """Use the app snapshot only when its selected frequency indexes are available."""
    spelling = related.spelling_inputs()[2]
    missing = expected_wordlists(spelling).keys() - spelling.engines.keys()
    if missing:
        raise AssertionError('Frequency lists for the correction are missing: ' + ', '.join(sorted(missing)))
    return spelling


def vocabulary_wordlist_report(related, spelling, *, enabled):
    report = in_report(related.wordlist_report())
    languages = {}
    for code, language in sorted(expected_wordlists(spelling).items()):
        entry = report['sprachen'].get(code, {})
        source_state = entry.get('zustand', 'wartet')
        if code in spelling.engines:
            status = 'fertig'
        elif not enabled or source_state in ('fehler', 'keine_liste', 'fehlt'):
            status = 'fehlt'
        else:
            status = 'im_aufbau'
        languages[code] = dict(entry, sprache=language, zustand=status, aufbau_zustand=source_state)
        if not enabled and status == 'fehlt':
            languages[code]['meldung'] = 'Rechtschreibprüfung ist ausgeschaltet.'
    return dict(report, sprachen=languages)


def installed_vocabulary_step(runner):
    """Read the published installation without importing or replacing its sources."""
    from queue import Empty, SimpleQueue
    from time import perf_counter

    from .search.spelling_correction import eligible, warm_up, word_check
    WORD_MS = 400  # at most 400 ms per word
    from .ui.deferred import lane, submit
    from .ui.related_terms_panel import translation_caption

    runtime = runner.window._runtime
    dictionary = runtime.dictionary
    related = runner.window.search_flow_part.related
    result = []
    progress = SimpleQueue()
    partial = runner.extra.setdefault('woerter', {})
    source_started = perf_counter()
    wordlists_started = None
    wordlists_ready = None
    wikdict_started = None
    warmup_started = None
    task = None
    measurement_started = None
    spelling = None

    def measure(cancelled):
        # Own name; ``spelling`` is the check from ``await_sources``. A local set with the same name hid it, and
        # ``word_check`` got the language codes.
        hunspell = {item.language.split('-')[0] for item in dictionary.spelling}
        thesauri = {item.language.split('-')[0] for item in dictionary.mythes}
        pairs = set(dictionary.wikdict_status)
        languages = hunspell | thesauri | pairs
        missing = []
        for present, label in ((('de' in hunspell), 'LibreOffice Deutsch'),
                               (dictionary.installed(), 'OpenThesaurus'), ('en' in pairs, 'WikDict Deutsch–Englisch')):
            if not present:
                missing.append(label)
        report = {'sprachen': sorted(languages), 'hunspell': sorted(hunspell),
                  'mythes': sorted(thesauri), 'wikdict': sorted(pairs), 'woerter': {}}
        if missing:
            return report, missing, []

        corrections = {
            'Rechnung': None, 'rechnung': None, 'RECHNUNG': None, 'Nebenkostenabrechnung': None,
            'Steuererklärung': None, 'rechung': 'Rechnung', 'Quitung': 'Quittung',
            'Kontoauszgu': 'Kontoauszug', 'invoice': None,
        }
        report['korrektur_wortlisten'] = sorted(spelling.engines)
        # Work on the spelling lane, whose SQLite connections are thread-local.
        warm_up(spelling, cancelled)
        optional = {'en': {'recieve': 'receive'}, 'fr': {'facture': None, 'factrue': 'facture'},
                    'es': {'fatcura': 'factura'}}
        for code, expected in optional.items():
            if code in spelling.engines:
                corrections.update(expected)
        report['optionale_quellen_fehlen'] = sorted(
            [f'Häufigkeitsliste {code}' for code in optional.keys() - spelling.engines.keys()] +
            [f'WikDict {code}' for code in {'fr', 'es', 'it'} - pairs] +
            ([] if 'en' in thesauri else ['MyThes en']))
        expected_languages = dict.fromkeys(('Rechnung', 'Urlaub', 'Team', 'Chef', 'Budget', 'Gift'), 'de')
        expected_languages.update(holiday='en', invoice='en')
        expected_translations = {'holiday': ('de', {'urlaub', 'feiertag'})}
        for code, word in (('fr', 'facture'), ('es', 'factura'), ('it', 'fattura')):
            if code in pairs:
                expected_translations[word] = 'de', {'rechnung'}
                expected_languages[word] = code
        words = dict.fromkeys((*corrections, *expected_languages))
        failures = []
        planner = SearchExpansionPlanner(dictionary=dictionary, all_suggestions=True)
        rows = report['woerter']
        for word in words:
            progress.put((word, None))
            if cancelled.is_set():
                break
            start = perf_counter()
            data = dictionary.read_word(word)
            correction_start = perf_counter()
            checked = word_check(word, spelling, cancelled) if word in corrections else {}
            proposal = (checked.get('candidates') or (None,))[0]
            correction_ms = (perf_counter() - correction_start) * 1000
            synonyms = [list(group) for group in data.synonyms]
            translations = [{'sprache': code, 'beschreibung': sense.description, 'woerter': list(sense)}
                            for code, senses in data.translations for sense in senses]
            forms = dictionary.inflections(word, data=data) if word in {'Urlaub', 'Rechnung'} else ()
            rows[word] = {'wortformen': forms, 'sprache': data.language, 'quelle': 'OpenThesaurus' if data.open_thesaurus else 'LibreOffice/WikDict',
                          'synonyme': synonyms, 'uebersetzungen': translations, 'korrektur': proposal,
                          'korrektur_weg': CHECK_WAYS.get(checked.get('way', ''), checked.get('way', '')),
                          'korrektur_vorschlaege': list(checked.get('candidates', ())),
                          'korrektur_ms': round(correction_ms, 2), 'dauer_ms': round((perf_counter() - start) * 1000, 2)}
            if word == 'Rechnung':
                rows[word]['faktura_nachweis'] = faktura_evidence(dictionary, cancelled)
            progress.put((word, rows[word]))
            if word == 'Urlaub' and any(form.casefold() == 'urlauber' for form in forms):
                failures.append('Urlaub: Urlauber is not an inflected form')
            if word == 'Rechnung' and not any(form.casefold() == 'rechnungen' for form in forms):
                failures.append('Rechnung: Rechnungen is missing as an inflected form')
            # Report suggestion and duration separately (a combined message did not say which of the two was wrong).
            if word in corrections and proposal != corrections[word]:
                failures.append(f'{word}: correction {proposal!r} instead of {corrections[word]!r}')
            elif word in corrections and correction_ms > WORD_MS:
                failures.append(f'{word}: duration {correction_ms:.0f} ms (at most {WORD_MS})')
            if word in expected_languages and data.language != expected_languages[word]:
                failures.append(f'{word}: language')
            if word in expected_translations:
                language, terms = expected_translations[word]
                actual = {term.casefold() for group in translations if group['sprache'] == language for term in group['woerter']}
                if not actual & terms:
                    failures.append(f'{word}: translation')
        if cancelled.is_set():
            return report, [], failures

        for query in ('Rechnung', 'Urlaub', 'Rechnung invoice'):
            data = {word.casefold(): dictionary.read_word(word) for word in query.split()}
            variants = planner.build_plan(NasQuery(text=query, expand=True), vocabulary=data)
            groups = {}
            for variant in variants:
                if variant.meaning is not None:
                    groups.setdefault(variant.meaning, []).append(variant.related_word)
                    if not variant.excluded:
                        failures.append(f'{query}: suggestion selected in advance')
            report[query + ' Gruppen'] = [
                {'suchwort': meaning.word, 'sprache': meaning.language,
                 'ueberschrift': translation_caption(meaning, ', '.join(terms)) if meaning.category == 'translation' else ', '.join(terms),
                 'begriffe': terms}
                for meaning, terms in groups.items()]
            if query == 'Urlaub' and any(
                    meaning.category == 'translation' and ':' not in meaning.description and meaning.topic
                    for meaning in groups):
                failures.append('Urlaub: a description was shown as a subject area')
            if query == 'Rechnung invoice' and any(meaning.category == 'synonym' and
                    meaning.language != {'Rechnung': 'de', 'invoice': 'en'}.get(meaning.word) for meaning in groups):
                failures.append('Rechnung invoice: synonyms mixed up')

        started = perf_counter()
        text = 'qy zor reifn rechung'
        marked = [match.start() for match in re.finditer(r'\w+', text) if eligible(match[0])
                  and word_check(match[0], spelling, cancelled)['candidates']]
        duration = perf_counter() - started
        report['mehrwortkorrektur'] = {'markiert': len(marked), 'dauer_ms': round(duration * 1000, 2)}
        if marked != [7, 13]:
            failures.append(f'qy zor reifn rechung: marked at {marked} instead of [7, 13]')
        elif duration * 1000 > 2 * WORD_MS:
            failures.append(f'qy zor reifn rechung: duration {duration * 1000:.0f} ms (at most {2 * WORD_MS})')

        senses = [{term.casefold() for term in group} for group in rows['Rechnung']['synonyme']]
        if len(senses) < 4 or not any('liquidation' in group and 'formel' not in group for group in senses) or not (
                any('zeche' in group for group in senses) and any('formel' in group for group in senses)) or any(
                    {'zeche', 'formel'} <= group for group in senses):
            failures.append('Rechnung: synonym groups')
        for topic, term in [('handel', 'invoice'), ('gastronomie', 'check'), ('mathematik', 'arithmetic')]:
            if not any(group['ueberschrift'].casefold().startswith(topic + ' · englisch:') and
                       term in group['begriffe'] for group in report['Rechnung Gruppen']):
                failures.append(f'Rechnung: subject area {topic}')
        if 'en' in thesauri and not any('bill' in group for group in rows['invoice']['synonyme']):
            failures.append('invoice: synonym bill')
        if any('present' in group for group in rows['Gift']['synonyme']):
            failures.append('Gift: English synonym')
        return report, [], failures

    def ready():
        if not result:
            return False
        if result[0] is None:
            raise AssertionError('The installed dictionaries could not be read.')
        report, missing, failures = result[0]
        runner.extra.update(report)
        if missing:
            runner.active['uebersprungen'] = True
            runner.extra['grund'] = 'Fehlende Quellen: ' + ', '.join(missing)
        if failures:
            raise AssertionError(', '.join(dict.fromkeys(failures)))
        return True

    def await_sources():
        nonlocal task, measurement_started, spelling, wordlists_started, wordlists_ready, wikdict_started, warmup_started
        now = perf_counter()
        if task is None:
            runner.extra['quellen_wartezeit_ms'] = round((now - source_started) * 1000, 2)
            if not dictionary.sources_ready or len(dictionary.program_data) < 4:
                runner.extra['stand'] = 'Wörterbuchindizes werden vorbereitet'
                if now - source_started >= VOCABULARY_SOURCES_WAIT_S:
                    raise TimeoutError(f'The dictionary sources are not ready after {VOCABULARY_SOURCES_WAIT_S} s.')
                return False
            if wordlists_started is None:
                wordlists_started = now
            related.poll_wordlists()
            snapshot = related.spelling_inputs()[2]
            wordlists = vocabulary_wordlist_report(related, snapshot, enabled=runtime.config.spelling_enabled)
            runner.extra['wortlisten'] = wordlists
            if wordlists_ready is None:
                runner.extra['wortlisten_wartezeit_ms'] = round((now - wordlists_started) * 1000, 2)
            missing = [code for code, item in wordlists['sprachen'].items() if item['zustand'] == 'fehlt']
            if missing:
                runner.extra['stand'] = 'Wortlisten fehlen'
                raise AssertionError('Frequency lists for the correction are missing: ' + ', '.join(missing))
            waiting = [code for code, item in wordlists['sprachen'].items() if item['zustand'] == 'im_aufbau']
            if waiting:
                wordlists_ready = None
                warmup_started = None
                runner.extra['stand'] = 'Wortlisten werden aufgebaut'
                if now - wordlists_started >= VOCABULARY_WORDLIST_WAIT_S:
                    codes = ', '.join(waiting)
                    raise TimeoutError(f'Frequency lists not ready after {VOCABULARY_WORDLIST_WAIT_S} s: {codes}')
                return False
            if wordlists_ready is None:
                wordlists_ready = now
            if dictionary.wikdict_loading:
                if wikdict_started is None:
                    wikdict_started = now
                runner.extra['stand'] = 'WikDict wird eingelesen'
                runner.extra['wikdict_wird_eingelesen'] = sorted(dictionary.wikdict_loading)
                if now - wikdict_started >= VOCABULARY_SOURCES_WAIT_S:
                    raise TimeoutError(f'WikDict is not ready after {VOCABULARY_SOURCES_WAIT_S} s.')
                return False
            runner.extra.pop('wikdict_wird_eingelesen', None)
            if warmup_started is None:
                warmup_started = now
            if related.warm_up_running():
                runner.extra['stand'] = 'Rechtschreibung wird vorgewärmt'
                if now - warmup_started >= VOCABULARY_WARMUP_WAIT_S:
                    raise TimeoutError(f'Warming up is not finished after {VOCABULARY_WARMUP_WAIT_S} s.')
                return False
            spelling = prepared_vocabulary_spelling(related)
            runner.extra['stand'] = 'Prüfwörter werden gelesen'
            measurement_started = now
            task = submit(runner.window, 'begriffe_echt', measure, result.append, lambda _: result.append(None),
                          pool=lane(runner.window, 'spelling'))
        while True:
            try:
                word, row = progress.get_nowait()
            except Empty:
                break
            if row is None:
                runner.extra['aktuelles_wort'] = word
            else:
                partial[word] = row
                runner.extra.pop('aktuelles_wort', None)
        if result:
            runner.extra['stand'] = 'Prüfwörter ausgewertet' if result[0] is not None else 'Lesefehler'
            return ready()
        if now - measurement_started >= VOCABULARY_MEASURE_WAIT_S:
            task.cancelled.set()
            raise TimeoutError(f'The measurement of the check words exceeded {VOCABULARY_MEASURE_WAIT_S} s.')
        return False

    runner.wait_for(await_sources, 2 * VOCABULARY_SOURCES_WAIT_S + VOCABULARY_WORDLIST_WAIT_S
                    + VOCABULARY_WARMUP_WAIT_S + VOCABULARY_MEASURE_WAIT_S + 5)
