"""Synthetic upstream databases exercise versioned directions and atomic setup."""
from contextlib import closing
from io import BytesIO
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
import unittest

from document_search.errors import ConfigurationError, UserCancelled
from document_search.search.wikdict import WikDict


class WikDictTests(unittest.TestCase):
    def test_pair_honors_weight_and_keeps_previous_copy_after_invalid_update(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            store = WikDict(root / 'installed')
            datasets = {
                'de-en': [('Rechnung', 'calculation', .8), ('Rechnung', 'invoice | bill', .96)],
                'en-de': [('invoice', 'Rechnung', .96)],
            }
            for name, rows in datasets.items():
                with closing(sqlite3.connect(root / name)) as db, db:
                    db.execute('CREATE TABLE translation(written_rep, trans_list, score)')
                    db.executemany('INSERT INTO translation VALUES (?, ?, ?)', rows)

            def opener(url, **kwargs):
                response = BytesIO((root / Path(url).stem).read_bytes())
                response.url = url
                return response

            self.assertTrue(store.install('en', Event(), opener))
            self.assertEqual(store.senses('Rechnung', 'de', 'en'), (('invoice', 'bill'), ('calculation',)))
            self.assertEqual(store.senses('invoice', 'en', 'de'), (('Rechnung',),))
            before = store.path('en').read_bytes()
            (root / 'en-de').write_bytes(b'invalid')
            with self.assertRaises(ConfigurationError):
                store.install('en', Event(), opener)
            self.assertEqual(store.path('en').read_bytes(), before)
            cancelled = Event()
            cancelled.set()
            with self.assertRaises(UserCancelled):
                store.install('en', cancelled, opener)
            self.assertEqual(store.path('en').read_bytes(), before)
