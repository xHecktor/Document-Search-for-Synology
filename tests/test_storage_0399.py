"""21i: resettable kit layout, visible inventory progress and mapping precedence."""
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
from document_search.config.settings import Config
from document_search.drive.paths import PathMapping,PathResolver,Availability
from document_search.drive.inventory import ShareInventory
from document_search.ui.dialogs import SettingsDialog
from document_search.ui.layout_migration import initialize_layout


class Storage0399Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_layout_migration_only_removes_old_kit_keys_once(self):
        with tempfile.TemporaryDirectory() as directory:
            settings=QSettings(str(Path(directory)/'layout.ini'),QSettings.Format.IniFormat)
            old=QSettings(str(Path(directory)/'old.ini'),QSettings.Format.IniFormat)
            old.setValue('tables/other-credentials/widths',[1500]);old.setValue('splitters/a',[200,300]);old.setValue('unrelated/value','keep')
            initialize_layout(settings,legacy=old)
            self.assertFalse(old.contains('tables/other-credentials/widths'));self.assertEqual(old.value('unrelated/value'),'keep')
            old.setValue('tables/later',10);initialize_layout(settings,legacy=old);self.assertEqual(old.value('tables/later'),10)
            from document_search.ui.kit import layout_settings
            self.assertEqual(layout_settings().fileName(),settings.fileName())
    def test_old_registry_fill_width_1500_is_not_restored_at_1100(self):
        from tests.main_parts_fixture import composition
        from document_search.auth.credential_metadata import CredentialMetadata,namespace
        # composition creates a MainWindow with its ordinary startup migration.
        with tempfile.TemporaryDirectory() as directory:
            for format_ in (QSettings.Format.NativeFormat,QSettings.Format.IniFormat):
                QSettings.setPath(format_,QSettings.Scope.UserScope,str(Path(directory)/'qt'))
            legacy=QSettings('SynologyDocumentSearch','Layout')
            legacy.setValue('tables/other-credentials',[1500,80,100,120,100,100]);legacy.sync()
            window=composition(self)
            dialog=SettingsDialog(window.config,window);dialog.resize(1100,900)
            entry=CredentialMetadata(namespace('https://other.example.invalid','synthetic')+'/Passwort',1,'Passwort','https://other.example.invalid','synthetic',created='2026-11-09')
            dialog.credentials.show_entries([entry]);dialog.show()
            for _ in range(15):self.app.processEvents()
            self.assertEqual(dialog.credentials.other_table.horizontalScrollBar().maximum(),0)
            self.assertFalse(legacy.contains('tables/other-credentials'));dialog.close()

    def test_inventory_delayed_read_shows_all_steps_without_discovery(self):
        config=Config(dsm_url='https://nas.example.invalid',username='synthetic',local_mappings=(PathMapping('/home',r'C:\Synthetic'),))
        dialog=SettingsDialog(config);dialog.show();dialog.set_storage_loading(1)
        self.assertFalse(dialog.storage_loading.isHidden());self.assertEqual(dialog.mappings.item(0,3).text(),'Wird geprüft …')
        entered=threading.Event();release=threading.Event()
        def locations(event):entered.set();release.wait(2);return (dict(path='/home'),)
        service=SimpleNamespace(config=config,locations=locations,folders=lambda *args:dict(folders=(),next_offset=None),indexed_folders=lambda event:())
        inventory=ShareInventory();snapshots=[];result=[]
        with patch('document_search.powershell.run_powershell',side_effect=AssertionError('No automatic Windows scan')):
            thread=threading.Thread(target=lambda:result.append(inventory.refresh(service,threading.Event(),updated=snapshots.append)))
            thread.start();self.assertTrue(entered.wait(1));self.assertEqual(snapshots[0].step,1);release.set();thread.join()
        self.assertEqual([s.step for s in snapshots],[1,2,3])
        for snapshot in snapshots:dialog.apply_inventory(snapshot)
        self.assertEqual(dialog.mappings.item(0,3).text(),'Wird geprüft …')
        dialog.apply_inventory(result[0]);self.assertTrue(dialog.storage_loading.isHidden());self.assertEqual(dialog.mappings.item(0,3).text(),'Nicht geprüft');dialog.close()
    def test_longest_mapping_wins_then_local_then_smb_for_online_or_missing(self):
        local=PathMapping('/home',r'C:\Synthetic');smb=PathMapping('/home',r'\\nas.example\home');child=PathMapping('/home/Photos',r'\\nas.example\photos')
        resolver=PathResolver((local,),(smb,child),exists=lambda p:True)
        self.assertFalse(resolver.resolve('/home/Photos/x.jpg').is_local)
        self.assertTrue(resolver.resolve('/home/a.txt').is_local)
        resolver._local_evidence=lambda *args,**kwargs:(Availability.ONLINE,None,None)
        self.assertFalse(resolver.resolve('/home/a.txt').is_local)
        resolver._local_evidence=lambda *args,**kwargs:(Availability.UNAVAILABLE,None,None)
        self.assertFalse(resolver.resolve('/home/a.txt').is_local)
        dialog=SettingsDialog(Config(dsm_url='https://nas.example.invalid',username='synthetic',local_mappings=(local,),smb_mappings=(smb,)))
        self.assertEqual(dialog.mappings.rowCount(),2);self.assertEqual(len(dialog.collect().smb_mappings),1);dialog.close()
