import codecs
import hashlib
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DictionaryObject, NameObject, NumberObject, DecodedStreamObject
from document_search.pdf_audit.analyzer import analyze, PdfResult
from document_search.pdf_audit.engine import PdfAudit, candidates, isolated_analysis, export_csv
from document_search.pdf_audit.cache import AuditCache
from document_search.errors import UserCancelled, ConfigurationError
from tests.fakes import searchable_pdf


def fixture(path,kind):
    writer=PdfWriter()
    if kind in {'text','mixed'}: writer.add_page(PdfReader(io.BytesIO(searchable_pdf())).pages[0])
    if kind in {'scan','mixed','blank'}:
        page=writer.add_blank_page(width=595,height=842)
        if kind!='blank':
            image=DecodedStreamObject(); image.set_data(b'\xff\x00\x00')
            image.update({NameObject('/Type'):NameObject('/XObject'),NameObject('/Subtype'):NameObject('/Image'),
                          NameObject('/Width'):NumberObject(1),NameObject('/Height'):NumberObject(1),
                          NameObject('/ColorSpace'):NameObject('/DeviceRGB'),NameObject('/BitsPerComponent'):NumberObject(8)})
            page[NameObject('/Resources')]=DictionaryObject({NameObject('/XObject'):DictionaryObject({NameObject('/Im1'):writer._add_object(image)})})
            content=DecodedStreamObject(); content.set_data(b'q 595 0 0 842 0 0 cm /Im1 Do Q'); page[NameObject('/Contents')]=writer._add_object(content)
    if kind=='encrypted': writer.add_blank_page(width=595,height=842); writer.encrypt('synthetic-test-password')
    with open(path,'wb') as output: writer.write(output)
    return path


class PdfAuditTests(unittest.TestCase):
    def setUp(self): self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name); self.event=threading.Event()
    def tearDown(self): self.temp.cleanup()
    def test_all_pages_distinguish_text_scanned_mixed_blank_and_unreadable(self):
        for kind,status,pages,scan in [('text','text',1,False),('scan','none',1,True),('mixed','partial',2,True),('blank','none',1,False),('encrypted','uncheckable',0,False)]:
            with self.subTest(kind=kind):
                path=fixture(self.root/(kind+'.pdf'),kind); before=hashlib.sha256(path.read_bytes()).digest()
                result=analyze(path)
                self.assertEqual(result.status,status); self.assertEqual(result.pages,pages); self.assertEqual(result.suspected_scan,scan)
                self.assertEqual(hashlib.sha256(path.read_bytes()).digest(),before)
                if kind=='mixed': self.assertEqual(result.no_text,(2,)); self.assertEqual(result.image_pages,(2,))
        broken=self.root/'bad.pdf'; broken.write_bytes(b'%PDF-broken')
        self.assertEqual(analyze(broken).status,'uncheckable')
    def test_small_text_is_recorded_separately_without_claiming_missing_ocr(self):
        path=fixture(self.root/'small.pdf','text')
        reader=PdfReader(path); writer=PdfWriter(); page=reader.pages[0]
        content=DecodedStreamObject(); content.set_data(b'BT /F1 18 Tf 72 720 Td (1) Tj ET')
        page[NameObject('/Contents')]=content; writer.add_page(page)
        with path.open('wb') as stream: writer.write(stream)
        result=analyze(path)
        self.assertEqual(result.status,'text'); self.assertEqual(result.sparse,(1,)); self.assertFalse(result.suspected_scan)
    def test_cache_reuses_only_unchanged_files_and_can_be_cleared(self):
        folder=self.root/'docs'; folder.mkdir(); path=fixture(folder/'file.pdf','text'); calls=[]
        def inspect(path,event): calls.append(str(path)); return analyze(path)
        results=[]; audit=PdfAudit(self.root/'cache.sqlite',analyzer=inspect)
        audit.scan([folder],self.event,lambda i,n,r:results.append(r) if r else None)
        audit.scan([folder],self.event,lambda i,n,r:results.append(r) if r else None)
        self.assertEqual(len(calls),1); self.assertTrue(results[-1].cached)
        fixture(path,'mixed'); audit.scan([folder],self.event,lambda *args:None); self.assertEqual(len(calls),2)
        cache=AuditCache(self.root/'cache.sqlite')
        try:
            payload=cache.db.execute('SELECT result FROM checks').fetchone()[0]
            self.assertNotIn('Urlaub',payload); self.assertNotIn('Mueller',payload)
            cache.clear(); self.assertEqual(cache.db.execute('SELECT count(*) FROM checks').fetchone()[0],0)
        finally: cache.close()
    def test_cache_written_before_keys_reads_german_reasons_as_keys(self):
        """An invented cache from 0.46.1 stored German reason and note texts; they still load."""
        import time
        with tempfile.TemporaryDirectory() as directory:
            cache = AuditCache(Path(directory) / 'audit.sqlite')
            old = dict(path='/synthetic/Rechnung-Beispiel.pdf', status='uncheckable', pages=0,
                       reason='Online-Platzhalter; wird nicht heruntergeladen.')
            noted = dict(path='/synthetic/Scan-Beispiel.pdf', status='none', pages=2, no_text=[1, 2],
                         comparison_note='Auffällig, Abgleich nicht möglich (Tesseract fehlt)')
            cache.db.execute('INSERT INTO checks VALUES (?,?,?)', (old['path'], 'sig', json.dumps(old, ensure_ascii=False)))
            scan = dict(algorithm=1, saved_at=time.time(), roots=['/synthetic'], complete=True, total=2,
                        results=[old, noted])
            cache.db.execute('INSERT OR REPLACE INTO last_scan VALUES (1,?)', (json.dumps(scan, ensure_ascii=False),))
            cache.db.commit()
            self.assertEqual(cache.get(old['path'], 'sig').reason, 'placeholder')
            loaded = cache.load_scan()['results']
            self.assertEqual([result.reason for result in loaded], ['placeholder', ''])
            self.assertEqual(loaded[1].comparison_note, 'tesseract_missing')
            # New entries store the key, never a display text.
            cache.put(loaded[0], 'sig')
            stored = json.loads(cache.db.execute('SELECT result FROM checks').fetchone()[0])
            self.assertEqual(stored['reason'], 'placeholder')
            cache.db.close()

    def test_csv_export_writes_the_rows_it_is_given(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'audit.csv'
            export_csv(target, ['path', 'reason'], [('/synthetic/Rechnung-Beispiel.pdf', 'placeholder')])
            self.assertEqual(target.read_bytes(), codecs.BOM_UTF8 + b'path;reason\r\n/synthetic/Rechnung-Beispiel.pdf;placeholder\r\n')

    def test_network_folders_require_explicit_activation(self):
        with patch('document_search.pdf_audit.engine.network_path',return_value=True):
            with self.assertRaises(ConfigurationError): candidates([self.root],self.event)
    def test_placeholder_files_are_never_sent_to_parser(self):
        folder=self.root/'docs'; folder.mkdir(); path=folder/'online.pdf'; path.write_bytes(b'%PDF-test')
        original=Path.stat
        def stat(target,*args,**kwargs):
            if target.name==path.name: return SimpleNamespace(st_file_attributes=0x400000,st_dev=1,st_ino=2,st_size=1,st_mtime_ns=1,st_mode=0o100644)
            return original(target,*args,**kwargs)
        results=[]
        with patch.object(Path,'stat',stat):
            PdfAudit(self.root/'cache.sqlite',analyzer=lambda *args:self.fail('Placeholder read')).scan([folder],self.event,lambda i,n,r:results.append(r) if r else None)
        self.assertEqual(results[0].status,'uncheckable'); self.assertEqual(results[0].reason,'placeholder')
    def test_cancellation_stops_before_next_file_and_isolated_parser_really_works(self):
        folder=self.root/'docs'; folder.mkdir(); path=fixture(folder/'a.pdf','text'); fixture(folder/'b.pdf','text')
        calls=[]
        def inspect(path,event): calls.append(path); event.set(); return analyze(path)
        with self.assertRaises(UserCancelled): PdfAudit(self.root/'cache.sqlite',analyzer=inspect).scan([folder],self.event,lambda *args:None)
        self.assertEqual(len(calls),1)
        result=isolated_analysis(path,threading.Event())
        self.assertEqual(result.status,'text')
    def test_csv_unicode_and_formula_escape_and_only_metadata(self):
        path=self.root/'results.csv'
        from document_search.pdf_audit.labels import csv_report
        export_csv(path,*csv_report([PdfResult('=evil, Müller.pdf','none',1,(1,),(),(1,),reason='Scan-Hinweis')]))
        text=path.read_text(encoding='utf-8-sig'); self.assertIn("'=evil",text); self.assertIn('Müller',text)
        self.assertNotIn('Urlaub',text)
