"""Auftrag 42, Teil S-a: Hunspell direkt (S1), Wortlisten und Aufbau (S2 bis S4), Prüfung (S5), Entfernen (S7)."""
import os
from pathlib import Path
import re
import threading
import unittest

from tests.vocabulary_fixture import VocabularyDirectory
from threading import Event
from types import SimpleNamespace

from document_search.search import hunspell, wordlists

ROOT = Path(__file__).resolve().parents[1]


def needs_hunspell(case):
    if hunspell.library() is None:
        case.skipTest('libhunspell fehlt')


def write_dictionary(folder, name, words, *, encoding='utf-8', affix=''):
    folder.mkdir(parents=True, exist_ok=True)
    label = {'utf-8': 'UTF-8', 'iso-8859-1': 'ISO8859-1'}[encoding]
    (folder / f'{name}.aff').write_bytes(f'SET {label}\n{affix}'.encode(encoding))
    (folder / f'{name}.dic').write_bytes('\n'.join([str(len(words)), *words, '']).encode(encoding))
    return folder / f'{name}.aff', folder / f'{name}.dic'


class HunspellCrashTests(unittest.TestCase):
    """S1: Tests gegen Abstürze (ein Fehler in ctypes beendet das Programm)."""

    def setUp(self):
        needs_hunspell(self)
        folder = VocabularyDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_paths_with_umlauts_and_foreign_script(self):
        for name in ('Prüfung Ä ö ß', 'Prüfung 日本'):
            affix, dictionary = write_dictionary(self.root / name, 'de_DE', ['Rechnung', 'Ärger'])
            try:
                speller = hunspell.Speller(affix, dictionary)
            except OSError:
                if os.name == 'nt':
                    raise
                continue
            self.assertTrue(speller.check('Rechnung'), name)
            self.assertFalse(speller.check('Rechung'), name)
            speller.close()

    def test_windows_path_falls_back_to_an_ascii_copy(self):
        affix, dictionary = write_dictionary(self.root / 'Prüfung 日本', 'de_DE', ['Rechnung'])
        if os.name != 'nt':
            self.assertEqual(hunspell.native_paths(affix, dictionary)[0], os.fsencode(os.path.abspath(affix)))
            return
        paths = hunspell.native_paths(affix, dictionary, copy_folder=self.root / 'kopie')
        self.assertTrue(all(isinstance(path, bytes) for path in paths))

    def test_latin1_dictionary_and_unrepresentable_words(self):
        affix, dictionary = write_dictionary(self.root / 'latin', 'de_DE', ['Ärger', 'Straße', 'Haus'],
                                             encoding='iso-8859-1')
        speller = hunspell.Speller(affix, dictionary)
        self.assertEqual(speller.encoding, 'iso-8859-1')
        self.assertTrue(speller.check('Ärger'))
        self.assertTrue(speller.known('straße'))
        for word in ('日本語', '😀', 'Rechnung​', 'a\0b', '', 'x' * 101):
            self.assertFalse(speller.check(word), repr(word))
            self.assertEqual(speller.suggest(word), [], repr(word))
        self.assertIn('Ärger', speller.suggest('Arger'))

    def test_long_words_empty_lists_and_freed_lists(self):
        affix, dictionary = write_dictionary(self.root / 'de', 'de_DE', ['Rechnung', 'Reifen'])
        speller = hunspell.Speller(affix, dictionary)
        self.assertFalse(speller.check('a' * 80))
        self.assertIsInstance(speller.suggest('a' * 80), list)
        self.assertEqual(speller.suggest('qqqqqqqqqqqqqqqqqqqq'), [])
        for _ in range(500):  # jede Liste wird freigegeben (kein Absturz, kein Wachstum ohne Grenze)
            speller.suggest('rechung')
        self.assertIn('Rechnung', speller.suggest('Rechung'))

    def test_two_threads_share_one_dictionary(self):
        affix, dictionary = write_dictionary(self.root / 'de', 'de_DE', ['Rechnung', 'Urlaub', 'Reifen'])
        speller = hunspell.Speller(affix, dictionary)
        errors = []

        def work(offset):
            try:
                for number in range(1500):
                    word = ('Rechnung', 'rechung', 'Urlaub', 'reifn')[(number + offset) % 4]
                    speller.check(word)
                    if number % 10 == 0:
                        speller.suggest(word)
            except Exception as error:  # noqa: BLE001
                errors.append(repr(error))

        threads = [threading.Thread(target=work, args=(offset,)) for offset in (0, 1)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])

    def test_known_means_lower_or_capitalized_and_spelling(self):
        affix, dictionary = write_dictionary(self.root / 'de', 'de_DE', ['Rechnung', 'und'])
        speller = hunspell.Speller(affix, dictionary)
        self.assertEqual(speller.spelling('rechnung'), 'Rechnung')
        self.assertEqual(speller.spelling('Und'), 'und')
        self.assertIsNone(speller.spelling('rechung'))
        speller.close()
        self.assertFalse(speller.check('Rechnung'), 'nach dem Schließen keine Aufrufe')

    def test_missing_files_raise_instead_of_crashing(self):
        with self.assertRaises(OSError):
            hunspell.Speller(self.root / 'fehlt.aff', self.root / 'fehlt.dic')


class LibraryStateTests(unittest.TestCase):
    def test_missing_library_is_reported_without_fallback(self):
        from unittest.mock import patch

        hunspell.reset_library_for_tests()
        self.addCleanup(hunspell.reset_library_for_tests)
        with patch.object(hunspell, 'library_candidates', return_value=['/nicht/da/libhunspell.so']):
            self.assertIsNone(hunspell.library())
            ready, version, message = hunspell.library_state()
        self.assertFalse(ready)
        self.assertTrue(message)

    def test_windows_dlls_are_bundled_with_checksums(self):
        import hashlib
        import json

        manifest = json.loads((ROOT / 'licenses/SHA256.json').read_text(encoding='utf-8'))
        for name in hunspell.WINDOWS_DLLS:
            path = ROOT / 'vendor/hunspell/win64' / name
            self.assertTrue(path.is_file(), name)
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), manifest['../vendor/hunspell/win64/' + name])
        self.assertLess(sum((ROOT / 'vendor/hunspell/win64' / name).stat().st_size for name in hunspell.WINDOWS_DLLS),
                        4 * 2**20)
        for name in ('hunspell-COPYING.MPL', 'hunspell-COPYING.LESSER', 'gcc-COPYING.RUNTIME', 'winpthreads-COPYING'):
            self.assertIn('hunspell/' + name, manifest)


class WordlistTests(unittest.TestCase):
    def setUp(self):
        needs_hunspell(self)
        folder = VocabularyDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.affix, self.dictionary = write_dictionary(self.root / 'dict', 'de_DE', ['Rechnung', 'Reifen', 'rein',
                                                                                    'Urlaub', 'Konto', 'Auszug'])
        self.source = self.root / 'de_full.txt'
        self.source.write_text('rechnung 900\nreifen 500\nrein 400\nurlaub 300\nkonto 200\nauszug 100\n'
                               'brehmer 50\nselten 2\n', encoding='utf-8')

    def job(self, target):
        return dict(code='de', dictionary=str(self.dictionary), affix=str(self.affix), source=str(self.source),
                    target=str(target))

    def test_build_runs_in_own_process_and_reports_progress(self):
        target = wordlists.engine_path(self.root / 'cache', 'de', self.dictionary, self.affix, self.source)
        phases = []
        result = wordlists.run_build(self.job(target), Event(), lambda phase, percent: phases.append(phase))
        self.assertTrue(result['ok'])
        self.assertTrue(target.is_file())
        engine = wordlists.engine_for(target, 'de')
        self.assertEqual([hit.term for hit in engine.lookup('rechung', 1)], ['rechnung'])
        # Häufigkeit je Milliarde; „brehmer“ nimmt Hunspell nicht an (gefiltert), steht aber in der Liste.
        self.assertGreater(engine.count('rechnung'), engine.count('reifen'))
        self.assertEqual(engine.count('brehmer'), 0)
        self.assertTrue(engine.listed('brehmer'))
        self.assertFalse(engine.listed('selten'), 'volle Liste: unter dreimal gilt nicht als gesehen')
        self.assertEqual(engine.metadata()['code'], 'de')

    def test_worker_command_uses_own_executable_when_packed(self):
        from unittest.mock import patch
        import sys

        with patch.object(sys, 'frozen', True, create=True):
            self.assertEqual(wordlists.worker_command('auftrag.json')[1:], ['--wordlist-worker', 'auftrag.json'])
        self.assertEqual(wordlists.worker_command('auftrag.json')[1:3], ['-m', 'document_search.search.wordlists'])
        main = (ROOT / 'main.py').read_text(encoding='utf-8')
        self.assertIn('"--wordlist-worker"', main)
        self.assertNotIn('multiprocessing', (ROOT / 'document_search/search/wordlists.py').read_text(encoding='utf-8')
                         .split('"""', 2)[2])

    def test_engine_name_changes_with_dictionary_or_list(self):
        first = wordlists.engine_path(self.root, 'de', self.dictionary, self.affix, self.source)
        self.source.write_text('rechnung 901\n', encoding='utf-8')
        os.utime(self.source, ns=(1, 2_000_000_000))
        self.assertNotEqual(first, wordlists.engine_path(self.root, 'de', self.dictionary, self.affix, self.source))

    def test_setup_reports_states_and_publishes_ready_languages(self):
        from document_search.search.mythes import SpellingDictionary

        base, cache = self.root / 'listen', self.root / 'cache'
        item = SpellingDictionary('de-de', self.dictionary, self.affix)
        french = SpellingDictionary('xx-yy', self.dictionary, self.affix)

        def download(folder, code, cancelled):
            path = wordlists.list_path(folder, code)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(self.source.read_text(encoding='utf-8'), encoding='utf-8')
            path.with_name(path.stem + '.LICENSE.txt').write_text('CC BY-SA 4.0', encoding='utf-8')
            return path

        def build(job, cancelled, report):
            report('aufbau', 50.0)
            wordlists.build(job)
            return {'ok': True}

        from unittest.mock import patch
        with patch.dict(wordlists.SOURCES, {'de': ('de_full.txt', '0' * 64)}), \
                patch.object(wordlists, 'digest', return_value='0' * 64):
            setup = wordlists.Setup(base, cache, [('de', item), ('xx', french)], download=download, builder=build)
            self.assertEqual(setup.states['xx']['zustand'], 'keine_liste')
            setup.run()
            self.assertEqual(setup.states['de']['zustand'], 'bereit', setup.states)
            self.assertEqual(setup.summary(), (1, 1))
            self.assertEqual(set(setup.ready_paths()), {'de'})
            again = wordlists.Setup(base, cache, [('de', item)], download=download,
                                    builder=lambda *_: self.fail('fertige Sprache nicht neu aufbauen'))
            again.run()
            self.assertEqual(again.states['de']['zustand'], 'bereit')

    def test_setup_error_is_reported_per_language(self):
        from document_search.search.mythes import SpellingDictionary

        def download(*_):
            raise OSError('nicht erreichbar')

        setup = wordlists.Setup(self.root / 'l', self.root / 'c',
                                [('de', SpellingDictionary('de-de', self.dictionary, self.affix))], download=download)
        setup.run()
        self.assertEqual(setup.states['de']['zustand'], 'fehler')
        self.assertIn('nicht erreichbar', setup.states['de']['meldung'])

    def test_source_is_a_fixed_commit(self):
        url = wordlists.BASE_URL.format(code='de', name='de_full.txt')
        self.assertIn('/' + wordlists.SOURCE_COMMIT + '/', url)
        self.assertRegex(wordlists.SOURCE_COMMIT, r'^[0-9a-f]{40}$')
        self.assertNotIn('/master/', url)

    def test_download_checks_size_and_checksum(self):
        import hashlib
        import io
        from unittest.mock import patch

        data = b'rechnung 10\n'

        class Response(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

        good = hashlib.sha256(data).hexdigest()
        with patch.dict(wordlists.SOURCES, {'de': ('de_full.txt', good)}):
            path = wordlists.download_list(self.root, 'de', Event(), opener=lambda *a, **k: Response(data))
            self.assertEqual(path.read_bytes(), data)
            self.assertIn('CC BY-SA 4.0', path.with_name('de_full.LICENSE.txt').read_text(encoding='utf-8'))
        with patch.dict(wordlists.SOURCES, {'en': ('en_full.txt', '0' * 64)}):
            with self.assertRaises(OSError):
                wordlists.download_list(self.root, 'en', Event(), opener=lambda *a, **k: Response(data))
            self.assertFalse(wordlists.list_path(self.root, 'en').exists())


class LookupGilTests(unittest.TestCase):
    """Runde S-a1, Punkt 1: ``Engine.lookup`` hält die GIL nie lange (Hänger 235 ms beim Anwender)."""

    def test_very_long_rows_leave_the_main_thread_free(self):
        import itertools
        import time

        letters = 'abcdefghijklmnopqrstuvwxyz'
        terms = []
        for size in (2, 3, 4, 5):
            for tail in itertools.islice(itertools.product(letters, repeat=size), 60000):
                terms.append('aaaaa' + ''.join(tail))
        # Ein Schlüssel trägt jedes Wort (im alten Format eine Zeile mit über 200.000 Wörtern).
        deletes = [(key, terms) for key in ('aaaaa', 'aaaa', 'aaa')]
        with VocabularyDirectory() as folder:
            target = Path(folder) / 'lang.sqlite3'
            wordlists.write_tables(target, ((term, 2) for term in terms), deletes, (), dict(version=2))
            rows = wordlists.engine_for(target).db().execute('SELECT max(length(terms)) FROM deletes').fetchone()[0]
            self.assertLessEqual(rows, (wordlists.CHUNK + 1) * 12, 'Zeilen sind in Stücke geteilt')
            engine = wordlists.engine_for(target)
            done, results = threading.Event(), []

            def work():
                for word in ('aaaaaxyz', 'aaaaaqqqq', 'aaaaabc'):
                    results.append(len(engine.lookup(word, 2)))
                done.set()

            gaps = []
            thread = threading.Thread(target=work)
            last = time.perf_counter()
            thread.start()
            while not done.is_set():
                time.sleep(.005)  # Zeitgeber im Hauptthread alle 5 ms
                now = time.perf_counter()
                gaps.append((now - last) * 1000 - 5)
                last = now
            thread.join()
        self.assertTrue(all(results), results)
        self.assertLessEqual(max(gaps), 30, f'größte Lücke {max(gaps):.0f} ms')

    def test_lookup_reads_only_lengths_within_the_distance(self):
        with VocabularyDirectory() as folder:
            target = Path(folder) / 'kurz.sqlite3'
            words = ['rechnung', 'rechnungen', 'rechnungsbetrag', 'brechung', 'rech']
            wordlists.write_tables(target, ((word, 5) for word in words),
                                   [('rech', [*words[:3], 'rech']), ('rechu', ['brechung'])], (), {})
            hits = {hit.term: hit.distance for hit in wordlists.engine_for(target).lookup('rechung', 2)}
        self.assertEqual((hits.get('rechnung'), hits.get('brechung')), (1, 1))
        self.assertNotIn('rechnungsbetrag', hits)  # Länge 15: außerhalb des Fehlerabstands


class GlyphTests(unittest.TestCase):
    """Runde S-a1, Punkt 3: Zeichen ohne Glyphe in Segoe UI kosten unter Windows je rund 400 ms."""
    FILES = ('ui/pdf_audit_exchange.py', 'ui/searches_page.py', 'ui/search_bar.py', 'ui/chip_bar.py',
             'ui/results_model.py', 'ui/main/filters.py')

    def test_no_fallback_glyphs_left_in_the_named_places(self):
        found = []
        for name in self.FILES:
            for number, line in enumerate((ROOT / 'document_search' / name).read_text(encoding='utf-8').splitlines(), 1):
                code = line.split('#', 1)[0]
                if re.search('[▾▸▴↳⋯✎⚠✓✕✖⌄◌▲▼►]', code):
                    found.append(f'{name}:{number}: {line.strip()}')
        self.assertEqual(found, [])

    def test_operator_hint_uses_tone_or_word(self):
        from PySide6.QtWidgets import QApplication
        from document_search.ui.chip_bar import Chip

        QApplication.instance() or QApplication([])
        item = SimpleNamespace(text='Größe > 1 MB', tooltip='', editable=True, key='criterion', index=0)
        self.assertEqual(Chip(item, marker='warning').base_text, 'Größe > 1 MB')
        self.assertEqual(Chip(item, marker='open').base_text, 'Größe > 1 MB (unverified)')
        self.assertNotIn('✎', Chip(item).toolTip())


class CheckRuleTests(unittest.TestCase):
    """S4/S5: bis zum Aufbau nur bekannt/unbekannt; Regel C; Teile nie von selbst."""

    def setUp(self):
        needs_hunspell(self)
        folder = VocabularyDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def spelling(self, words, listed=(), *, main='de', ready=True):
        from document_search.search.mythes import SpellingDictionary
        from document_search.search.spelling_correction import Spelling

        affix, dictionary = write_dictionary(self.root / 'dict', 'de_DE', words,
                                             affix='COMPOUNDMIN 3\nCOMPOUNDFLAG C\n')
        item = SpellingDictionary('de-de', dictionary, affix)
        source = self.root / 'de_full.txt'
        plain = [word.split('/')[0].casefold() for word in words]
        source.write_text(''.join(f'{word} {1000 - index}\n' for index, word in enumerate([*plain, *listed])),
                          encoding='utf-8')
        target = self.root / 'symspell-de.sqlite3'
        if ready and not target.exists():
            wordlists.build(dict(code='de', dictionary=str(dictionary), affix=str(affix), source=str(source),
                                 target=str(target)))
        engines = {'de': wordlists.engine_for(target, 'de')} if ready else {}
        return Spelling((item,), engines, main=main)

    def test_until_built_hunspell_proposes_but_never_replaces(self):
        """S-b, Punkt 5 (erweitert S4): vorläufige Vorschläge von Hunspell, nie von selbst ersetzt."""
        from document_search.search.spelling_correction import word_check

        spelling = self.spelling(['Rechnung'], ready=False)
        self.assertTrue(spelling.provisional())
        self.assertEqual(word_check('Rechnung', spelling, Event())['reason'], 'bekannt')
        result = word_check('Rechung', spelling, Event())
        self.assertEqual((result['reason'], result['way'], result['unique']), ('vorschlag', 'vorlaeufig', False))
        self.assertEqual(result['candidates'][0], 'Rechnung')

    def test_rule_c_never_replaces_a_listed_word(self):
        from document_search.search.spelling_correction import word_check

        spelling = self.spelling(['Bremer', 'Rechnung'], listed=['brehmer'])
        self.assertTrue(word_check('Rechung', spelling, Event())['unique'])
        brehmer = word_check('brehmer', spelling, Event())
        self.assertEqual(brehmer['candidates'], ('Bremer',))
        self.assertFalse(brehmer['unique'], 'Name aus der ungefilterten Liste: nur Vorschlag')

    def test_rule_c_only_in_the_main_language(self):
        from document_search.search.spelling_correction import word_check

        spelling = self.spelling(['Rechnung'], main='en')
        result = word_check('Rechung', spelling, Event(), main='en')
        self.assertEqual(result['candidates'], ('Rechnung',))
        self.assertFalse(result['unique'])

    def test_compound_parts_are_proposed_but_never_replaced(self):
        from document_search.search.spelling_correction import word_check

        spelling = self.spelling(['strom/C', 'rechnung/C', 'garten/C'])
        result = word_check('stromrechnug', spelling, Event())
        self.assertEqual(result['way'], 'teile', result)
        self.assertFalse(result['unique'])

    def test_at_most_three_candidates_and_typed_capital_kept(self):
        from document_search.search.spelling_correction import word_check

        spelling = self.spelling(['Reifen', 'rein', 'reif', 'Reife', 'Reifer'])
        result = word_check('Reifn', spelling, Event())
        self.assertLessEqual(len(result['candidates']), 3)
        self.assertTrue(all(value[:1].isupper() for value in result['candidates']))


class RemovedSearchTests(unittest.TestCase):
    """S7: Kandidatensuche durch Ausprobieren, Frist und Teilergebnis sind weg."""

    def test_no_trial_search_deadline_or_partial_result_left(self):
        patterns = re.compile(r'find_suggestions|find_correction|WORD_SECONDS|CORRECTION_SECONDS|'
                              r'vorschlag_teilweise|\bdef edits\b|plausibly_compound|accepts_spelling|'
                              r"'zeitgrenze'|inflected_candidates|standalone_candidates")
        found = []
        for path in (ROOT / 'document_search').rglob('*.py'):
            for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
                if patterns.search(line):
                    found.append(f'{path.relative_to(ROOT)}:{number}: {line.strip()}')
        self.assertEqual(found, [])

    def test_check_runs_only_in_the_background(self):
        source = (ROOT / 'document_search/ui/main/spelling_flow.py').read_text(encoding='utf-8')
        self.assertIn("submit(self.controls.panel, 'spelling_word'", source)
        self.assertEqual(source.count('word_check('), 1)


class ProgramsPageTests(unittest.TestCase):
    """Entwurf 0452e L: Zeilen „Rechtschreibung (Hunspell …)“ und „Wortlisten (FrequencyWords)“."""

    def test_rows_follow_the_states(self):
        from document_search.ui.component_table import spelling_row, wordlist_state_text

        state = lambda kind, **extra: dict(dict(sprache='de-de', zustand=kind, prozent=0.0, groesse=0, meldung='',
                                                voll=True), **extra)
        dictionary = SimpleNamespace(wordlist_states={'de': state('bereit', groesse=94 * 2**20),
                                                      'en': state('bereit'), 'es': state('baut', prozent=60.0),
                                                      'fr': state('wartet'), 'it': state('wartet')})
        flow = SimpleNamespace(wordlist_setup=lambda: SimpleNamespace(running=lambda: True))
        self.assertEqual(spelling_row('wordlists', dictionary, flow),
                         ['Wortlisten (FrequencyWords)', '2 von 5 Sprachen', 'Stand 2018', 'Wird eingerichtet'])
        self.assertEqual(wordlist_state_text(state('baut', prozent=60.0)), 'Wird aufgebaut … 60 %')
        self.assertTrue(wordlist_state_text(state('bereit', groesse=94 * 2**20)).startswith('Bereit · '))
        self.assertEqual(wordlist_state_text(state('wartet')), 'Wartet')
        done = SimpleNamespace(wordlist_states={'de': state('bereit')})
        idle = SimpleNamespace(wordlist_setup=lambda: None)
        self.assertEqual(spelling_row('wordlists', done, idle)[3], 'Bereit')
        failed = SimpleNamespace(wordlist_states={'de': state('fehler', meldung='x')})
        self.assertEqual(spelling_row('wordlists', failed, idle)[3], 'Fehler')
        row = spelling_row('hunspell', done, idle)
        self.assertTrue(row[0].startswith('Rechtschreibung (Hunspell, '))
        self.assertEqual(row[3], 'Bereit' if hunspell.library() is not None else 'Nicht gefunden')


class TestlaufTests(unittest.TestCase):
    def test_plan_0470_is_valid(self):
        import json
        from document_search.testlauf import validate_plan

        plan = json.loads((ROOT / 'tests/fixtures/pruefplaene/0470-rechtschreibung.json').read_text(encoding='utf-8'))
        validate_plan(plan['schritte'])

    def test_invalid_steps_are_rejected(self):
        from document_search.errors import ConfigurationError
        from document_search.testlauf import validate_plan

        for step in (dict(aktion='rechtschreibung_faelle', satz='alles'),
                     dict(aktion='rechtschreibung_faelle', satz='fest', mindestens=-1),
                     dict(aktion='rechtschreibung_aufbau', warten_s=0)):
            with self.subTest(step=step), self.assertRaises(ConfigurationError):
                validate_plan([step])

    def test_setup_step_waits_and_reports(self):
        from document_search import testlauf_rechtschreibung as steps

        running = [True, True, False]
        setup = SimpleNamespace(running=lambda: running.pop(0) if len(running) > 1 else running[0])
        report = dict(laeuft=False, fertig=2, gesamt=2, sprachen={
            'de': dict(sprache='de-de', zustand='bereit', prozent=100.0, groesse_mb=94.0, dauer_s=60.0, meldung=''),
            'en': dict(sprache='en-us', zustand='bereit', prozent=100.0, groesse_mb=20.0, dauer_s=6.0, meldung='')})
        related = SimpleNamespace(wordlist_setup=lambda: setup, wordlist_report=lambda: report,
                                  poll_wordlists=lambda: None)
        runtime = SimpleNamespace(dictionary=SimpleNamespace(background=False), config=SimpleNamespace(spelling_enabled=True))
        runner = SimpleNamespace(window=SimpleNamespace(search_flow_part=SimpleNamespace(runtime=runtime, related=related)),
                                 extra={})
        from unittest.mock import patch
        with patch.object(steps, 'wait_ms', lambda ms: None):
            values = steps.setup_step(runner, dict(warten_s=5))
        self.assertEqual((values['fertig'], values['gesamt']), (2, 2))
        self.assertIn('wartezeit_s', values)
        report['sprachen']['en']['zustand'] = 'fehler'
        with patch.object(steps, 'wait_ms', lambda ms: None), self.assertRaises(AssertionError):
            steps.setup_step(runner, dict(warten_s=5))


if __name__ == '__main__':
    unittest.main()
