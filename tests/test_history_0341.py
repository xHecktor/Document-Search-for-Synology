"""Versioned local history, complete snapshots, safe migration and no network."""
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from document_search.search.suggestions import SearchHistory
from document_search.search.nas_query import NasQuery
from document_search.search.result_filters import ResultFilters


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'search-history.json';self.history=SearchHistory(self.path)
    def test_legacy_is_read_without_writing_and_migrates_without_losing_strings(self):
        old=['Synthetisch alt','Zweiter Begriff','Dritter Begriff'];self.path.write_text(json.dumps(old), encoding='utf-8')
        before=self.path.read_bytes();self.assertEqual(self.history.load(),old);self.assertEqual(before,self.path.read_bytes())
        self.history.add_query(NasQuery(text='Neu'),ResultFilters())
        self.assertEqual(self.history.load(),['Neu']+old)
        data=json.loads(self.path.read_text(encoding='utf-8'));self.assertEqual(data['schema'],5)
        self.assertEqual(self.path.with_name(self.path.name+'.v0351.bak').read_bytes(),before)
        self.assertEqual([e['legacy_text'] for e in data['entries'][1:]],old)
    def test_removes_only_pre_0401_filters_and_persists_once(self):
        query = NasQuery(text='Synthetisch', mode='name', extensions='pdf')
        old = {'schema': 2, 'nas_query': query.to_dict(), 'result_filters': {'extensions': 'd, oc'},
               'options': {'include_drive_shared': False}, 'created_at': '2026-11-19T12:17:03+00:00'}
        new = dict(old, result_filters={'extensions': 'pdf'}, created_at='2026-11-19T12:17:04+00:00')
        self.path.write_text(json.dumps({'schema': 3, 'migrated_at': '2026-11-20T12:00:00+00:00',
                                         'entries': [old, new]}), encoding='utf-8')
        cleaned, intact = self.history.entries()
        self.assertEqual(cleaned, dict(old, result_filters={}))
        self.assertEqual(intact, new)
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['schema'], 5)
        with patch.object(self.history, 'write') as write:
            self.assertEqual(self.history.entries(), [cleaned, intact])
            write.assert_not_called()

    def test_all_parameters_and_filter_only_queries_roundtrip(self):
        query=NasQuery.from_dict(NasQuery(text='Synthetisch',mode='name',expand=True,exact_terms=('Begriff',),kind='files',extensions='pdf',where='shared',labels=('synthetic-label',)).to_dict())
        filters=ResultFilters(text='Lokal',folders=('/Beispiele/Unterordner',),availability='online',match_source='all')
        self.history.add_query(query,filters,include_drive_shared=False)
        entry=self.history.entries()[0]
        self.assertEqual(NasQuery.from_dict(entry['nas_query']),query)
        self.assertEqual(ResultFilters.from_dict(entry['result_filters']),filters)
        self.assertFalse(entry['options']['include_drive_shared']);self.assertIn('+00:00',entry['created_at'])
        self.history.add_query(NasQuery(labels=('synthetic-label',)),ResultFilters())
        self.assertEqual(self.history.load()[0],'');self.assertEqual(len(self.history.entries()),2)
    def test_same_text_different_parameters_are_distinct_and_mru_is_bounded(self):
        for mode in ('name','content'):self.history.add_query(NasQuery(text='Gleich',mode=mode),ResultFilters())
        self.assertEqual(len(self.history.entries()),2)
        self.history.add_query(NasQuery(text='Gleich',mode='name'),ResultFilters())
        self.assertEqual(len(self.history.entries()),2);self.assertEqual(self.history.entries()[0]['nas_query']['mode'],'name')
        self.history.limit=20
        for i in range(25):self.history.add_query(NasQuery(text='Synthetisch '+str(i)),ResultFilters())
        self.assertEqual(len(self.history.entries()),20);self.assertEqual(self.history.load()[0],'Synthetisch 24')
    def test_delete_one_clear_and_disable_never_records_new_entries(self):
        self.history.add('Eins');self.history.add('Zwei');entry=self.history.entries()[1]
        self.history.remove(entry);self.assertEqual(self.history.load(),['Zwei'])
        before=self.path.read_bytes();self.history.enabled=False
        self.assertEqual(self.history.entries(),[]);self.history.add_query(NasQuery(text='Nicht speichern'),ResultFilters())
        self.assertEqual(self.path.read_bytes(),before)
        self.history.clear();self.assertFalse(self.path.exists())
    def test_malformed_future_unknown_fields_and_unreadable_files_are_not_overwritten(self):
        for raw in ('broken','{"schema":99,"entries":[]}','{"schema":2,"entries":[{}]}'):
            self.path.write_text(raw, encoding='utf-8');self.assertEqual(self.history.entries(),[])
            with self.assertRaises(OSError):self.history.add('Nicht ersetzen')
            self.assertEqual(self.path.read_text(encoding='utf-8'),raw)
        self.path.unlink();self.path.mkdir();self.assertEqual(self.history.entries(),[])
    def test_untrusted_extra_keys_and_invalid_query_are_rejected(self):
        self.history.add_query(NasQuery(text='Beispiel'),ResultFilters());entry=self.history.entries()[0]
        for field in ('_sid','SynoToken','dsm_url','password'):
            entry['nas_query'][field]='synthetic-secret'
            self.path.write_text(json.dumps({'schema':2,'entries':[entry]}), encoding='utf-8')
            self.assertEqual(self.history.entries(),[])
            entry['nas_query'].pop(field)
        entry['nas_query']['mode']='unbekannt'
        self.path.write_text(json.dumps({'schema':2,'entries':[entry]}), encoding='utf-8');self.assertEqual(self.history.entries(),[])
    def test_atomic_write_failure_keeps_original_and_cleans_temporary_file(self):
        self.history.add('Vorhanden');before=self.path.read_bytes()
        with patch('document_search.search.suggestions.os.replace',side_effect=OSError('synthetic failure')):
            with self.assertRaises(OSError):self.history.add('Neu')
        self.assertEqual(self.path.read_bytes(),before);self.assertEqual(list(self.path.parent.glob('*.tmp')),[])
