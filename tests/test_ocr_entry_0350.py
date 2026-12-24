"""Metadata-only entry, exact file analysis, automatic mode and conditional notices."""
from dataclasses import replace
from pathlib import Path
import threading
import unittest
from unittest.mock import Mock,patch
from PySide6.QtWidgets import QApplication
from document_search.config.settings import Config
from document_search.i18n import using_region
from document_search.drive.paths import ResolvedPath,Availability
from document_search.search.models import SearchHit
from document_search.ocr.entry import eligible,confirmation
from document_search.ocr.engine import process_pdf
from document_search.ocr.discovery import OcrToolchain
from document_search.pdf_audit.analyzer import PdfResult,analyze
from document_search.ui.pdf_audit_dialog import OcrThread
from tests.ocr_fixtures import pdf
from tests import test_ui as fixture


def hit(name='synthetic.pdf'):
    return SearchHit(name,'/photo/'+name,'',False,extension='pdf')


class EntryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    wait=fixture.UiTests.wait
    setUp=fixture.UiTests.setUp
    tearDown=fixture.UiTests.tearDown
    def test_eligibility_uses_same_status_evidence_and_never_probes_or_downloads(self):
        item=hit();local=ResolvedPath('C:/Synthetisch/a.pdf',True,Availability.LOCAL,drive_mapping=True)
        online=replace(local,availability=Availability.ONLINE)
        unknown=replace(local,availability=Availability.UNKNOWN)
        smb=ResolvedPath('//synthetic.invalid/share/a.pdf',False,Availability.REMOTE,smb_verified=True)
        cache=replace(local,availability=Availability.CACHED)
        with patch('pathlib.Path.open',side_effect=AssertionError('no access to contents while building the menu')):
            self.assertEqual(eligible(((item,local),(item,online),(item,None),(item,unknown),(item,cache),(item,smb))),(('C:/Synthetisch/a.pdf','//synthetic.invalid/share/a.pdf'),frozenset({smb.path}),4))
        for route in (None,online,unknown,cache):
            menu=self.window.result_context_menu(item,route)
            action=next(a for a in menu.actions() if a.objectName() == 'ocr')
            self.assertFalse(action.isEnabled());self.assertEqual(action.toolTip(),'Only for PDFs verified to be available locally.');menu.deleteLater()
    def test_file_entry_selects_exact_files_opens_step_three_and_never_scans_folders(self):
        w=self.window;root=Path(self.directory.name);paths=[pdf(root/f'synthetic-{i}.pdf',scan=True) for i in range(2)]
        rows=[(hit(path.name),ResolvedPath(str(path),True,Availability.LOCAL,drive_mapping=True)) for path in paths]
        rows.append((hit('online.pdf'),ResolvedPath('C:/Synthetisch/online.pdf',True,Availability.ONLINE)))
        with patch.object(w.results_part,'selected_rows',return_value=tuple(rows)),patch('document_search.pdf_audit.engine.candidates',side_effect=AssertionError('no folder scan')),patch('document_search.ui.pdf_audit_dialog.PdfAudit.scan',side_effect=AssertionError('no folder scan')):
            w.ocr_selected();dialog=w.pdf_audit_dialog;self.wait(lambda:dialog.worker is None,timeout=10)
        self.assertEqual({r.path for r in dialog.model.rows},{str(p) for p in paths})
        self.assertEqual(len(dialog.table.selectionModel().selectedRows()),2)
        self.assertIsNotNone(dialog.selected())
        self.wait(lambda: dialog.page_preview.pages.count() == 1)
        self.assertEqual(dialog.page_preview.path, dialog.selected().path)
        self.assertEqual(set(dialog.model.marks) & {str(p) for p in paths}, {str(p) for p in paths})
        self.assertTrue(dialog.sections[2].expanded);self.assertIn('1 file(s) skipped',dialog.status.text())
        self.assertEqual(dialog.source_skipped,1);self.assertFalse(any(dialog.model.ocr_results));dialog.close()
    def test_smb_entry_forces_new_copy_and_keeps_replace_unselectable(self):
        dialog=self.window.open_pdf_audit();path=str(Path(self.directory.name)/'synthetic-smb.pdf');pdf(Path(path),scan=True)
        dialog.accept_files((path,),smb=frozenset({path}));self.wait(lambda:dialog.worker is None,timeout=10)
        self.assertFalse(dialog.ocr_destination.currentData());self.assertTrue(dialog.ocr_destination.model().item(1).isEnabled());dialog.close()
    def test_options_summary_is_live_and_abbyy_has_its_own_text(self):
        w=self.window;w.config=replace(w.config,ocr_rotate_pages=True,ocr_deskew=True,ocr_pdfa=False)
        dialog=w.open_pdf_audit();self.assertIn('Orientation on · Deskew on · PDF/A off',dialog.ocr_options.text())
        dialog.ocr_mode.setCurrentIndex(dialog.ocr_mode.findData('redo'));self.assertIn('redo',dialog.ocr_mode.toolTip());self.assertIn('vectors',dialog.ocr_mode.toolTip())
        dialog.ocr_engine.setCurrentIndex(dialog.ocr_engine.findData('abbyy'))
        self.assertNotIn('abbyy',[dialog.ocr_engine.itemData(i) for i in range(dialog.ocr_engine.count())])
        with patch.object(w,'edit_settings') as edit:dialog.open_processing_settings();edit.assert_called_once_with('processing')
        dialog.close()
    def test_auto_modes_and_output_keep_originals_and_report_effective_mode(self):
        root=Path(self.directory.name);event=threading.Event();tools=OcrToolchain('ready','Synthetic',executable='synthetic',skip=('--mode','skip'),redo=('--mode','redo'))
        seen=[]
        def runner(command,folder,tess,event,timeout,**options):
            seen.append(command);from pypdf import PdfReader,PdfWriter
            from document_search.self_test import portable_pdf
            import io
            count=len(PdfReader(command[-2]).pages);writer=PdfWriter()
            for i in range(count):writer.add_page(PdfReader(io.BytesIO(portable_pdf())).pages[0])
            with Path(command[-1]).open('wb') as out:writer.write(out)
        for name,args,effective in [('scan',dict(scan=True),'missing'),('partial',dict(scan=True,text=True),'mixed'),('text',dict(text=True),None)]:
            path=pdf(root/(name+'.pdf'),**args);before=path.read_bytes()
            result=process_pdf(path,root,Config(),tools,event,mode='auto',runner=runner,analyzer=lambda path,event:analyze(path))
            self.assertEqual(path.read_bytes(),before)
            if effective:self.assertEqual(result.status,'created');self.assertEqual(result.mode,effective);self.assertIn('Text layer: '+effective,result.message)
            else:self.assertEqual(result.status,'skipped')
        self.assertEqual(len(seen),2)
    def test_auto_skips_current_text_file_without_engine_or_ocr_dispatch(self):
        path=str(pdf(Path(self.directory.name)/'synthetic-text.pdf',text=True));thread=OcrThread(Config(),(path,),False,mode='auto')
        ended=[];results=[];thread.ended.connect(ended.append);thread.progress.connect(lambda a,b,r:results.append(r) if r else None)
        with patch('document_search.ocr.discovery.probe',side_effect=AssertionError('no engine for a skipped file')):
            thread.run()
        self.assertEqual(results[0].status,'skipped');self.assertEqual((ended[-1].key,ended[-1].values),('ocr_done',(0,1,0)))
    def test_confirmation_has_five_summary_lines_and_only_relevant_notices(self):
        rows=(PdfResult('/synthetic/a.pdf','none',pages=2),)
        cfg=Config()
        base=dict(engine='Automatisch',language='Deutsch, Englisch',mode='auto',mode_label='Passend je Datei',replace_source=False)
        text=confirmation(rows,cfg,**base)
        self.assertEqual(len(text.split('\n\n')[0].splitlines()),5)
        for word in ('backup','signature','ABBYY page','Deskewing','network shares','skipped','vectors','redo'):
            self.assertNotIn(word,text)
        self.assertTrue(text.endswith('The NAS index updates later.'))
        signed=(replace(rows[0],signed=True),)
        self.enterContext(using_region('de_DE'))
        text=confirmation(signed,replace(cfg,ocr_engine='abbyy'),**dict(base,engine='ABBYY',replace_source=True),smb=True,lossy=True,used_pages=20,skipped=1)
        for phrase in ('recycle bin','signature','lossily','network shares','2 ABBYY page(s)','4.478','1 file(s) are skipped'):self.assertIn(phrase,text)
        text=confirmation(rows,replace(cfg,ocr_deskew=True),**dict(base,replace_source=True))
        self.assertIn('Deskewing changes',text)
        text=confirmation(rows,replace(cfg,ocr_deskew=True),**dict(base,replace_source=True,mode='redo'))
        self.assertNotIn('Deskewing changes',text)
    def test_error_filter_uses_ocr_result_status(self):
        from document_search.ocr.engine import OcrResult
        dialog=self.window.open_pdf_audit();path='/synthetic/error.pdf'
        dialog.model.add(PdfResult(path,'none'));dialog.model.add(PdfResult('/synthetic/ok.pdf','text'))
        dialog.model.record_ocr(OcrResult(path,message='Synthetischer Fehler'))
        dialog.filters.choose('status','error')
        self.assertEqual(dialog.proxy.rowCount(),1);self.assertEqual(dialog.proxy.index(0,0).data(256).path,path);dialog.close()
