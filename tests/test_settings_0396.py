"""Metadata-only credentials, explicit mappings and bounded settings cards."""
import os,tempfile,threading,unittest,uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from PySide6.QtCore import Qt,QPoint,QRect
from PySide6.QtWidgets import QApplication,QPushButton,QToolButton,QDialogButtonBox
from document_search.auth import credential_metadata as metadata
from document_search.config.settings import Config
from document_search.drive.paths import PathMapping,PathResolver
from document_search.ui.dialogs import SettingsDialog
from document_search.ui.kit import Section,Form,ButtonRow,Heading,tokens

class Pointer:
    def __init__(self):self.records=[]
    def __getitem__(self,index):return SimpleNamespace(contents=self.records[index])
class ForeignRecord:
    TargetName='ForeignApplication/token'
    def __getattr__(self,key):raise AssertionError('Foreign metadata was accessed: '+key)

class OtherAppRecord(ForeignRecord):
    TargetName='SynologyDocumentSearch/other-synthetic/device'

class SettingsCorrectionsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def dialog(self,config=Config(),owner=None):
        dialog=SettingsDialog(config,owner)
        def close():
            dialog.config=Config.from_settings(dialog.collect_values());dialog.close()
        self.addCleanup(close);return dialog
    def test_enumeration_calls_null_once_and_rejects_foreign_before_other_metadata(self):
        legacy='https://nas.example|nutzer|geraet@synology-document-search-labor'
        record=SimpleNamespace(TargetName=legacy,Type=1,UserName='',Comment='',LastWritten=SimpleNamespace(dwHighDateTime=0,dwLowDateTime=0))
        calls=[];freed=[]
        def enumerate(pattern,flags,count,pointer):calls.append((pattern,flags));count.value=3;pointer.records=[ForeignRecord(),OtherAppRecord(),record];return True
        store=metadata.WindowsMetadataStore.__new__(metadata.WindowsMetadataStore);store.api=SimpleNamespace(CredEnumerateW=enumerate,CredFree=freed.append)
        with patch.object(metadata.ctypes,'POINTER',return_value=Pointer),patch.object(metadata.ctypes,'byref',side_effect=lambda value:value):result=store.enumerate(only_targets={legacy})
        self.assertEqual(calls,[(None,0)]);self.assertEqual(len(freed),1);self.assertEqual(len(result),1)
        self.assertEqual(result[0].target,legacy);self.assertEqual(result[0].kind,'legacy_device')
        self.assertNotIn('CredentialBlob',Path(metadata.__file__).read_text(encoding='utf-8').replace('# Copy only public metadata, never CredentialBlob/size/value.',''))
    @unittest.skipUnless(os.name=='nt','Native Metadatenprüfung benötigt Windows; synthetische Ziele werden wieder entfernt.')
    def test_native_windows_enumerates_both_legacy_namespaces_and_cleans_up(self):
        from document_search.auth.credentials import WindowsCredentialStore
        credential_store=WindowsCredentialStore();suffix=uuid.uuid4().hex
        targets=['https://nas.example|nutzer|geraet@synology-document-search-labor/'+suffix,'synology-document-search-labor/'+suffix+'|passwort']
        try:
            for target in targets:credential_store.write(target,'Synthetischer Testinhalt')
            entries={item.target:item for item in metadata.WindowsMetadataStore().enumerate(only_targets=set(targets))}
            self.assertEqual(entries[targets[0]].kind,'legacy_device');self.assertEqual(entries[targets[1]].kind,'legacy_password')
        finally:
            for target in targets:credential_store.delete(target)
    def test_global_smb_preference_is_ignored_and_mapping_controls_access(self):
        mapping=PathMapping('/team',r'\\nas.example\team')
        config=Config.from_settings({'smb_fallback':False,'smb_mappings':[dict(share_prefix='/team',windows_root=mapping.windows_root)]})
        self.assertTrue(config.smb_fallback);self.assertNotIn('smb_fallback',config.to_settings());self.assertEqual(config.smb_mappings,(mapping,))
        resolver=PathResolver(smb=(mapping,),smb_fallback=False,exists=lambda path:self.fail('Enumeration must not probe SMB'))
        self.assertEqual(resolver.resolve('/team/folder/file.pdf').path,r'\\nas.example\team\folder\file.pdf');self.assertIsNone(resolver.resolve('/unmapped/file.pdf'))
        dialog=self.dialog(config);self.assertFalse(hasattr(dialog,'smb'));self.assertEqual(dialog.mappings.item(0,2).text(),'Network share')
    def test_nonempty_unmapped_drive_directory_is_banner_and_dismissal_roundtrips(self):
        from document_search.drive.inventory import InventorySnapshot
        from document_search.drive.discovery import LocalLocation
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);full=root/'SyntheticDrive';full.mkdir();(full/'synthetic.txt').write_text('Synthetic data', encoding='utf-8');empty=root/'EmptyDrive';empty.mkdir()
            dialog=self.dialog();snapshot=InventorySnapshot((),tuple(LocalLocation(str(path),'local','Synthetische Registrierung') for path in (full,empty,root/'Missing')),False)
            dialog.apply_inventory(snapshot);self.assertEqual(dialog.mappings.rowCount(),0)
            self.assertFalse(hasattr(dialog,'drive_banners'))
            saved=Config.from_settings(dict(dialog.collect_values(),dismissed_drive_paths=[str(full)]))
            self.assertNotIn('dismissed_drive_paths',saved.to_settings())
    def test_network_helper_loads_lazily_marks_existing_and_only_probes_unc(self):
        from document_search.ui.nas_folder_dialog import NasFolderDialog
        config=Config(dsm_url='https://nas.example:5001',username='synthetic',local_mappings=(PathMapping('/mapped',r'C:\Synthetic'),))
        settings=self.dialog(config);jobs={};next_id=[0];cancelled=[]
        service=SimpleNamespace(config=config,locations=lambda event:[dict(path='/mapped'),dict(path='/team'),dict(path='/#recycle'),dict(path='/@eaDir')],folders=lambda path,event,offset=0:dict(folders=(dict(path=path+'/subfolder'),),next_offset=None))
        def submit(kind,operation,receiver):next_id[0]+=1;jobs[next_id[0]]=(kind,operation,receiver);return next_id[0]
        dialog=NasFolderDialog(service,submit,cancelled.append,settings,network_settings=settings);self.addCleanup(dialog.close);dialog.initial_timer.stop()
        self.assertFalse(jobs);dialog.load_roots();kind,operation,receiver=jobs.pop(1);dialog.completed(1,kind,operation(threading.Event()))
        self.assertEqual(dialog.tree.topLevelItemCount(),2)
        mapped=dialog.tree.topLevelItem(0);team=dialog.tree.topLevelItem(1)
        self.assertEqual(mapped.text(1),r'C:\Synthetic');self.assertTrue(mapped.data(0,Qt.ItemDataRole.UserRole)['mapping'])
        self.assertFalse(dialog.pending);dialog.tree.setCurrentItem(team);dialog.expand(team)
        identifier=max(jobs);kind,operation,receiver=jobs.pop(identifier);dialog.completed(identifier,kind,operation(threading.Event()))
        child=team.child(0);dialog.tree.setCurrentItem(child)
        with patch('document_search.drive.inventory.path_available',return_value=True) as probe:
            dialog.check_network();identifier=dialog.network_probe;kind,operation,receiver=jobs.pop(identifier);value=operation(threading.Event());dialog.completed(identifier,kind,value)
            self.assertEqual(probe.call_args.args[0],r'\\nas.example\team\subfolder');self.assertTrue(dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled());dialog.accept()
        self.assertEqual(settings.collect().smb_mappings,(PathMapping('/team/subfolder',r'\\nas.example\team\subfolder'),))
    def test_nas_table_fits_one_complete_row_without_extra_space(self):
        config = Config(dsm_url='https://nas.example.invalid', username='synthetic').with_account_settings()
        dialog = self.dialog(config)
        dialog.resize(1180, 900)
        dialog.show()
        self.app.processEvents()
        dialog.tabs.set_page('connection')
        self.app.processEvents()
        table = dialog.nas_devices.table
        self.assertEqual(table.rowCount(), 1)
        self.assertEqual(table.viewport().height(), table.rowHeight(0))
        self.assertEqual(table.verticalScrollBar().maximum(), 0)

    def test_all_settings_buttons_stay_in_cards_and_button_rows_align(self):
        from tests.main_parts_fixture import composition
        owner=composition(self);owner.update_state='branch';dialog=self.dialog(owner.config,owner)
        dialog.show()
        for width in (1180,2560):
            dialog.resize(width,1000)
            for index in range(dialog.tabs.count()):
                dialog.tabs.setCurrentIndex(index);self.app.processEvents();page=dialog.tabs.widget(index).widget()
                if dialog.tabs.widget(index).property('pageKey')=='storage':
                    cards = {card.title_label.text(): card for card in page.findChildren(Section)}
                    # Teil M2 (Entwurf 0451d): "Assignments of <account>".
                    mappings = next(card for title, card in cards.items() if title.startswith('Assignments of'))
                    account = cards['Storage locations']
                    self.assertLess(account.y(), 80)
                    self.assertLess(account.geometry().bottom(), mappings.y())
                    self.assertLessEqual(mappings.height(),
                                         mappings.heightForWidth(mappings.width()) + tokens.SPACE_L)
                for button in page.findChildren(QPushButton)+page.findChildren(QToolButton):
                    if not button.isVisibleTo(page):continue
                    card=button.parentWidget()
                    while card is not None and card is not page and not isinstance(card,Section):card=card.parentWidget()
                    self.assertIsInstance(card,Section,(width,index,button.text()))
                    rect=QRect(button.mapTo(card,QPoint()),button.size());self.assertTrue(card.rect().contains(rect),(width,index,button.text(),rect,card.rect()))
                for row in page.findChildren(ButtonRow):
                    if not row.isVisibleTo(page):continue
                    form=row.parentWidget()
                    while form is not None and form is not page and not isinstance(form,(Form,Section)):form=form.parentWidget()
                    self.assertIsInstance(form,(Form,Section))
                    expected=(form.label_width+tokens.SPACE_L if isinstance(form,Form) and form.row_of(row) else form.body.mapTo(form,QPoint()).x())
                    self.assertAlmostEqual(row.mapTo(form,QPoint()).x(),expected,delta=2)
        dialog.tabs.set_page('programs');row=dialog.components.keys.index('synology');dialog.components.table.setCurrentCell(row,0);self.app.processEvents()
        self.assertEqual(dialog.components.table.item(row,3).text(),'Ready');self.assertEqual(dialog.components.table.item(row,2).text(),'Development branch (updates only for main)')
        self.assertIsNotNone(dialog.app_preferences.findChild(Form).row_of(dialog.check_updates_on_start))
        dialog.resize(1180,1000)
        for index,key in enumerate(dialog.components.keys):
            dialog.components.table.setCurrentCell(index,0);self.app.processEvents()
            for field,buttons in dialog.program_settings.controls.items():
                for button in buttons:
                    if not button.isVisibleTo(dialog):continue
                    card=button.parentWidget()
                    while card is not None and not isinstance(card,Section):card=card.parentWidget()
                    self.assertIsNotNone(card,(key,field));self.assertTrue(card.rect().contains(QRect(button.mapTo(card,QPoint()),button.size())),(key,field,button.text()))
    def test_processing_width_and_diagnosis_nesting(self):
        dialog=self.dialog();dialog.resize(2560,1200);dialog.tabs.set_page('processing');dialog.show();self.app.processEvents()
        forms=dialog.tabs.widget(dialog.tabs.currentIndex()).widget().findChildren(Form);row=next(form.row_of(dialog.pdf_audit_cache_limit) for form in forms if form.row_of(dialog.pdf_audit_cache_limit))
        self.assertEqual(row.label.width(),tokens.LABEL_COLUMN);self.assertEqual(dialog.pdf_audit_cache_limit.width(),tokens.NUMBER_FIELD)
        self.assertEqual(dialog.pdf_audit_cache_limit.mapTo(row.form,QPoint()).x(),tokens.LABEL_COLUMN+tokens.SPACE_L)
        headings=[widget.text() for widget in dialog.processing_tasks.findChildren(Heading)];self.assertIn('ABBYY Hot Folder',headings)
        dialog.tabs.set_page('diagnosis');page=dialog.tabs.widget(dialog.tabs.currentIndex()).widget();logs=next(card for card in page.findChildren(Section) if card.title_label.text()=='Logs');errors=next(card for card in logs.findChildren(Section) if card.title_label.text()=='Recent errors')
        self.assertIsNotNone(errors)
