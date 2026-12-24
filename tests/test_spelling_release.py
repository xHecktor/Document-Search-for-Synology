"""The suggestion search releases its SQLite files (``WinError 32`` in test plan 0440, step 25)."""
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from document_search.search import wordlists


def small_file(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as connection:
        connection.execute('CREATE TABLE words (term TEXT PRIMARY KEY, count INTEGER)')
        connection.execute("INSERT INTO words VALUES ('reifen', 3)")
        connection.commit()
    return path


class EngineReleaseTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)

    def test_close_closes_the_connections_of_all_threads(self):
        engine = wordlists.Engine(small_file(self.root / 'symspell-de.sqlite3'), 'de')
        self.assertEqual(engine.count('reifen'), 3)
        worker = threading.Thread(target=engine.count, args=('reifen',))
        worker.start()
        worker.join()
        connections = list(engine.connections)
        self.assertEqual(len(connections), 2)
        engine.close()
        self.assertEqual(engine.connections, [])
        for connection in connections:
            with self.assertRaises(sqlite3.ProgrammingError):
                connection.execute('SELECT 1')
        # A later call in the same thread opens a new connection instead of the closed one.
        self.assertEqual(engine.count('reifen'), 3)
        engine.close()

    def test_release_engines_only_under_the_folder(self):
        inside = small_file(self.root / 'test' / 'cache' / 'symspell-de.sqlite3')
        outside = small_file(self.root / 'app' / 'symspell-de.sqlite3')
        saved = dict(wordlists._engines)
        self.addCleanup(lambda: (wordlists._engines.clear(), wordlists._engines.update(saved)))
        first = wordlists.engine_for(inside, 'de')
        other = wordlists.engine_for(outside, 'de')
        first.count('reifen')
        other.count('reifen')
        self.assertEqual(wordlists.release_engines(self.root / 'test'), 1)
        self.assertNotIn(inside, wordlists._engines)
        self.assertIs(wordlists.engine_for(outside, 'de'), other)
        self.assertEqual(first.connections, [])
        self.assertEqual(len(other.connections), 1)
        other.close()

    def test_rebuild_retires_old_reader_and_new_reader_sees_new_contents(self):
        path = small_file(self.root / 'symspell-de.sqlite3')
        engine = wordlists.engine_for(path, 'de')
        connection = engine.db()
        wordlists.write_tables(path, [('rechnung', 7)], [], [], {})
        with self.assertRaises(sqlite3.ProgrammingError):
            connection.execute('SELECT 1')
        self.assertEqual(engine.count('reifen'), 0)
        self.assertEqual(engine.connections, [])
        current = wordlists.engine_for(path, 'de')
        self.addCleanup(wordlists.release_engines, self.root)
        self.assertEqual(current.count('rechnung'), 7)


class SpellingStartStepTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_step_closes_its_files_after_the_check_finished(self):
        from document_search.search import hunspell
        from document_search.testlauf_nachtrag_l import spelling_start_step

        if hunspell.library() is None:
            self.skipTest('ohne libhunspell keine Vorschlagssuche')
        before = set(wordlists._engines)
        closed = []
        original = wordlists.Engine.close

        def close(engine):
            closed.append((engine.path, list(engine.connections)))
            return original(engine)

        with mock.patch.object(wordlists.Engine, 'close', close):
            spelling_start_step()
        self.assertEqual(set(wordlists._engines) - before, set())
        self.assertTrue(closed, 'Der Schritt schließt die Vorschlagssuche seines Testordners nicht.')
        path, connections = closed[0]
        self.assertEqual(path.name, 'symspell-de.sqlite3')
        self.assertTrue(connections, 'Die Prüfung hat die Datei nicht geöffnet.')
        for connection in connections:
            with self.assertRaises(sqlite3.ProgrammingError):
                connection.execute('SELECT 1')


class SpellingSettledTests(unittest.TestCase):
    """``begriffe_echt`` (test plan 0440, step 23) and ``rechtschreibung_faelle`` (0470, step 2) measure only once the
    spelling check is ready."""

    def related(self, running, warm):
        polled = []
        setup = type('Setup', (), {'running': lambda self: running[0]})()

        return type('Related', (), dict(
            wordlist_setup=lambda self: setup, poll_wordlists=lambda self: polled.append(True),
            warm_up_running=lambda self: warm[0], wordlist_report=lambda self: {'running': running[0]}))(), polled

    def test_waits_for_setup_poll_and_warm_up(self):
        from document_search.testlauf_rechtschreibung import spelling_settled

        running, warm = [True], [True]
        related, polled = self.related(running, warm)
        self.assertFalse(spelling_settled(related))
        self.assertEqual(polled, [], 'Während des Aufbaus wird nichts eingetragen.')
        running[0] = False
        self.assertFalse(spelling_settled(related))
        self.assertEqual(len(polled), 1, 'Fertige Listen werden sofort eingetragen, nicht erst mit dem Zeitgeber.')
        warm[0] = False
        self.assertTrue(spelling_settled(related))

    def test_await_reports_the_state(self):
        from PySide6.QtWidgets import QApplication
        from document_search.testlauf_rechtschreibung import await_spelling_settled

        QApplication.instance() or QApplication([])
        related, _ = self.related([True], [False])
        with self.assertRaisesRegex(AssertionError, "not ready after .* s: {'running': True}"):
            await_spelling_settled(related, seconds=.05)


    def test_installed_vocabulary_uses_frequency_ranked_app_snapshot(self):
        from contextlib import ExitStack
        from pathlib import Path
        from threading import Event
        from types import SimpleNamespace
        from document_search.search import hunspell, spelling_correction, wordlists
        from document_search.search.mythes import SpellingDictionary
        from document_search.testlauf_vocabulary import fixture_engines, prepared_vocabulary_spelling

        if hunspell.library() is None:
            self.skipTest('libhunspell fehlt')
        with tempfile.TemporaryDirectory() as folder, ExitStack() as cleanup:
            root = Path(folder)
            dictionaries = []
            for language, words in (('de', ['Rechnung', 'Brechung', 'Quittung', 'Quitt', 'Kontoauszug']),
                                    ('en', ['receive', 'receiver', 'retrieve'])):
                affix = root / (language + '.aff')
                affix.write_text('SET UTF-8\n', encoding='utf-8')
                dictionary = affix.with_suffix('.dic')
                dictionary.write_text('\n'.join([str(len(words)), *words, '']), encoding='utf-8')
                dictionaries.append(SpellingDictionary(language, dictionary, affix))
            sources = fixture_engines(root, dictionaries)
            cleanup.callback(wordlists.release_engines, root)
            engines = {code: wordlists.engine_for(path, code) for code, path in sources.items()}
            spelling = spelling_correction.Spelling(dictionaries, main='de')
            related = SimpleNamespace(spelling_inputs=lambda: (None, (), spelling))
            with self.assertRaisesRegex(AssertionError, 'Frequency lists'):
                prepared_vocabulary_spelling(related)
            spelling = spelling_correction.Spelling(dictionaries, engines, main='de')
            prepared = prepared_vocabulary_spelling(related)
            self.assertIs(prepared, spelling)
            spelling_correction.warm_up(prepared, Event())
            for word, expected in (('rechung', 'Rechnung'), ('Quitung', 'Quittung'),
                                   ('Kontoauszgu', 'Kontoauszug'), ('recieve', 'receive')):
                with self.subTest(word=word):
                    result = spelling_correction.word_check(word, prepared, Event())
                    self.assertEqual(result['candidates'][0], expected)
                    self.assertIn('haeufigkeitslisten', result['stage_ms'])


if __name__ == '__main__':
    unittest.main()
