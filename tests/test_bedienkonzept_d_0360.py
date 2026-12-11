"""Migration preserves actual 0.35.1 formats; human approval precedes every test run."""
from dataclasses import replace
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock,patch
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication,QMessageBox
from document_search.ui.message_dialog import MessageBox as QMessageBox
from document_search.config.settings import Config,SettingsStore
from document_search.config.saved_searches import SavedSearches
from document_search.data_migration import migrate,copy_verified,backup_file
from document_search.pdf_audit.cache import AuditCache
from document_search.search.suggestions import SearchHistory
from document_search.ui.testlauf_consent import require_permission,ask_permission
from document_search.errors import ConfigurationError

FIXTURES=Path(__file__).parent/'fixtures/migration'

class MigrationTests(unittest.TestCase):
    from tests import test_ui as _fixture
    wait = _fixture.UiTests.wait

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.home=self.root/'home';self.home.mkdir()
        self.data=self.root/'local';self.settings=self.data/'App/settings.json'
        self.settings.parent.mkdir(parents=True)
        for name in ('settings.json','search-history.json','saved-searches.json','pdf-audit.sqlite'):
            shutil.copyfile(FIXTURES/name,self.settings.with_name(name))
        shutil.copytree(FIXTURES/'SDS-Labor',self.home/'SDS-Labor')
    def migrate(self):migrate(self.settings,home=self.home,root=self.data)
    def test_startup_preserves_all_settings_history_searches_pdf_scan_and_verified_laboratory(self):
        before={name:self.settings.with_name(name).read_bytes() for name in ('settings.json','search-history.json','saved-searches.json')}
        expected=json.loads(before['settings.json'])
        original_scan=sqlite3.connect(self.settings.with_name('pdf-audit.sqlite'))
        self.addCleanup(original_scan.close)
        self.assertEqual({r[0] for r in original_scan.execute('SELECT name FROM sqlite_master WHERE type="table"')},{'checks','last_scan'})
        self.migrate()
        config=SettingsStore(self.settings).load()
        for key,value in expected.items():
            if key=='smb_fallback':
                self.assertNotIn(key,config.to_settings());self.assertTrue(config.smb_fallback)
                continue  # E9: access is configured per mapping; the old global flag is retired.
            if key in ('cache_limit', 'drive_max_hits'):
                self.assertNotIn(key, config.to_settings())  # Abnahme L, Punkt 8: nicht übernommen
                continue
            if key == 'preload_results':
                self.assertNotIn(key, config.to_settings())
                self.assertEqual(config.load_step, 0 if value else 1000)  # Abnahme L, Punkt 8
                continue
            if key in ('drive_max_download_mb', 'download_confirm_mb'):
                self.assertNotIn(key, config.to_settings())
                continue
            if key == 'download_cache_mb':
                self.assertEqual(config.to_settings()['download_cache_unit'], 'MB')
                value = round(value * 1024**2 / 1_000_000)
            self.assertEqual(json.loads(json.dumps(config.to_settings()[key])),('auto' if key=='ocr_default_mode' and value in {'missing','mixed'} else value),key)
        self.assertFalse(config.testlauf_enabled)
        from document_search.ui.main_window import MainWindow
        from document_search.ui.demo import DemoService
        from document_search import diagnostics
        from shiboken6 import delete
        from tests.test_ui import UiTests
        self.app=QApplication.instance() or QApplication([])
        window=MainWindow(config,SettingsStore(self.settings),service=DemoService(config),demo=True,
                          auto_check_updates=False,auto_check_tools=False,check_session_on_start=False)
        try:
            window.show();self.app.processEvents()
            self.assertEqual(window.search_history.load(),['Unterlage','Synthetischer Alttext'])
            self.assertIn('Synthetisch aktuell',window.saved_store.documents())
            self.assertEqual(window.config.synonym_groups[0],('Auto','Kfz','Wagen'))
        finally:
            UiTests.close_window(self, window)
            diagnostics.shutdown()
            delete(window)
        account_data = SettingsStore(self.settings).account_data(config)
        self.assertEqual(SearchHistory(account_data / 'search-history.json').load(),['Unterlage','Synthetischer Alttext'])
        self.assertEqual(SavedSearches(account_data / 'saved-searches.json').documents(),json.loads(before['saved-searches.json']))
        for name,raw in before.items():self.assertEqual(self.settings.with_name(name+'.v0351.bak').read_bytes(),raw)
        cache=AuditCache(self.settings.with_name('pdf-audit.sqlite'));self.addCleanup(cache.close)
        self.assertEqual(cache.load_scan()['total'],1);self.assertEqual(cache.load_marks(),{})
        backup=sqlite3.connect(self.settings.with_name('pdf-audit.sqlite.v0351.bak'));self.addCleanup(backup.close)
        self.assertEqual({r[0] for r in backup.execute('SELECT name FROM sqlite_master WHERE type="table"')},{'checks','last_scan'})
        old=list(self.home.glob('SDS-Labor_alt-*'));self.assertEqual(len(old),1)
        self.assertFalse((self.home/'SDS-Labor').exists())
        for path in (FIXTURES/'SDS-Labor').rglob('*'):
            if path.is_file():
                relative=path.relative_to(FIXTURES/'SDS-Labor')
                self.assertEqual((old[0]/relative).read_bytes(),path.read_bytes())
                self.assertEqual((self.data/'Labor'/relative).read_bytes(),path.read_bytes())
        saved=(account_data / 'search-history.json').read_bytes();self.migrate()
        self.assertEqual((account_data / 'search-history.json').read_bytes(),saved)
        self.assertEqual(len(list(self.home.glob('SDS-Labor_alt-*'))),1)
    def test_real_startup_runs_migration_before_constructing_the_main_window(self):
        import main
        app=QApplication.instance() or QApplication([])
        window=Mock()
        from document_search import data_migration
        original=data_migration.migrate
        def isolated(path):return original(path,home=self.home,root=self.data)
        with patch('sys.argv',['main.py','--settings',str(self.settings),'--setup-extras=tesseract']),patch.object(main,'QApplication',return_value=app),patch.object(main,'MainWindow',return_value=window) as constructor,patch.object(QApplication,'exec',return_value=0),patch.object(data_migration,'migrate',side_effect=isolated):
            self.assertEqual(main.main(),0)
        config=constructor.call_args.args[0]
        self.assertEqual(config.abbyy_page_reserve,3210)
        self.assertEqual(config.synonym_groups[0],('Auto','Kfz','Wagen'))
        self.assertTrue(self.settings.with_name('settings.json.v0351.bak').is_file())
        self.assertTrue((self.data/'Labor/labor.ini').is_file())

    def test_saved_search_legacy_formats_are_backed_up_and_semantics_preserved(self):
        for version in ('v040','v071'):
            with self.subTest(version=version):
                folder=self.root/version;folder.mkdir()
                source=FIXTURES/version/'saved-searches.json';path=folder/source.name
                shutil.copyfile(source,path)
                migrate(folder/'settings.json',home=self.root/'empty',root=self.data)
                self.assertEqual(path.with_name(path.name+'.v0351.bak').read_bytes(),source.read_bytes())
                values=SavedSearches(path).documents();self.assertTrue(values)
                self.assertTrue(all(value['schema']==2 for value in values.values()))
                conditions=[c for value in values.values() for c in value['nas_query']['extra_criteria']]
                self.assertTrue(any(c['field']=='SYNOMDExtension' and 'pdf' in c['value'] for c in conditions))
    def test_collision_and_symlink_do_not_rename_or_overwrite_originals(self):
        source=self.home/'SDS-Labor';target=self.data/'Labor';target.mkdir()
        (target/'labor.ini').write_text('Andere vorhandene Werte', encoding='utf-8')
        original=(source/'labor.ini').read_bytes()
        with self.assertRaises(OSError):copy_verified(source,target)
        self.assertEqual((source/'labor.ini').read_bytes(),original)
        self.assertEqual((target/'labor.ini').read_text(encoding='utf-8'),'Andere vorhandene Werte')
        (target/'labor.ini').unlink();(source/'link').symlink_to(self.root,target_is_directory=True)
        with self.assertRaises(OSError):copy_verified(source,target)
        self.assertTrue(source.exists())
    def test_backup_includes_committed_sqlite_wal_and_never_overwrites_it(self):
        path=self.root/'wal.sqlite';db=sqlite3.connect(path);self.addCleanup(db.close)
        db.execute('PRAGMA journal_mode=WAL');db.execute('CREATE TABLE example(value TEXT)')
        db.execute("INSERT INTO example VALUES ('synthetisch')");db.commit()
        backup_file(path,database=True)
        backup=path.with_name(path.name+'.v0351.bak');raw=backup.read_bytes()
        copied=sqlite3.connect(backup);self.addCleanup(copied.close)
        self.assertEqual(copied.execute('SELECT value FROM example').fetchone()[0],'synthetisch')
        db.execute("INSERT INTO example VALUES ('später')");db.commit();backup_file(path,database=True)
        self.assertEqual(backup.read_bytes(),raw)
    def test_changed_source_before_verification_is_kept_and_no_marker_written(self):
        from document_search import data_migration
        original=data_migration.snapshot;calls=0
        def changed(root):
            nonlocal calls
            calls+=1
            value=original(root)
            if calls==3:value['nachtraeglich.txt']=(1,'synthetisch')
            return value
        with patch.object(data_migration,'snapshot',side_effect=changed),self.assertRaises(OSError):self.migrate()
        self.assertTrue((self.home/'SDS-Labor').is_dir())
        self.assertFalse(self.settings.with_name('migration-0360.json').exists())

class ConsentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_disabled_declined_and_timed_out_runs_cannot_read_credentials_or_create_service(self):
        from document_search.testlauf import run_cli
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);plan=root/'plan.json';plan.write_text('[{"aktion":"suchwort","wert":"synthetisch"}]', encoding='utf-8')
            for enabled,approved in ((False,True),(True,False)):
                with self.subTest(enabled=enabled),patch('document_search.testlauf.make_service') as factory,patch('document_search.ui.testlauf_consent.ask_permission',return_value=approved) as ask:
                    self.assertEqual(run_cli(self.app,replace(Config(),testlauf_enabled=enabled),SettingsStore(root/'settings.json'),plan,root/str(enabled)),1)
                    factory.assert_not_called();self.assertEqual(ask.call_count,int(enabled))
        QTimer.singleShot(0,lambda:QApplication.activeModalWidget().reject())
        with patch('document_search.ui.testlauf_consent.invisible_platform',return_value=''):  # Tests laufen offscreen
            self.assertFalse(ask_permission())
    def test_real_dialog_has_60_second_deadline_and_defaults_to_no_and_asks_every_run(self):
        from document_search.ui import testlauf_consent
        visible=patch.object(testlauf_consent,'invisible_platform',return_value='');visible.start();self.addCleanup(visible.stop)
        real=QTimer
        class FastTimer:
            def __init__(self,parent):self.timer=real(parent)
            def setSingleShot(self,value):self.timer.setSingleShot(value)
            @property
            def timeout(self):return self.timer.timeout
            def start(self,milliseconds):self.requested=milliseconds;self.timer.start(1);seen.append(milliseconds)
            def stop(self):self.timer.stop()
        seen=[]
        with patch.object(testlauf_consent,'QTimer',FastTimer):self.assertFalse(ask_permission())
        self.assertEqual(seen,[60000])
        defaults=[]
        def accept():
            box=QApplication.activeModalWidget();defaults.append(box.buttons[QMessageBox.StandardButton.No].isDefault());box.choose(QMessageBox.StandardButton.Yes)
        for _ in range(2):
            QTimer.singleShot(0,accept);require_permission(replace(Config(),testlauf_enabled=True))
        self.assertEqual(defaults,[True,True])
        with patch.object(testlauf_consent,'ask_permission',return_value=False),self.assertRaises(ConfigurationError):require_permission(replace(Config(),testlauf_enabled=True))

class DiagnosisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_rules_roundtrip_and_automatic_diagnosis_without_trial_results(self):
        from document_search.ui.dialogs import SettingsDialog
        config=Config(dsm_url='https://nas.example.invalid',username='synthetisch')
        dialog=SettingsDialog(config);self.addCleanup(dialog.close)
        self.assertFalse(dialog.testlauf_enabled.isChecked())
        dialog.testlauf_enabled.setChecked(True);dialog.nas_check_requests.setValue(123);dialog.nas_check_seconds.setValue(456)
        saved=dialog.collect();self.assertTrue(saved.testlauf_enabled)
        self.assertEqual((saved.nas_check_requests,saved.nas_check_seconds),(123,456))
        self.assertEqual(set(dialog.diagnosis_states),{'Verbindung','Letzte Suche','Wörterbuch','Programme','Updates'})
        self.assertFalse(any(button.text().startswith('Messen') for button in dialog.findChildren(__import__('PySide6.QtWidgets',fromlist=['QPushButton']).QPushButton)))
    def test_failed_startup_migration_does_not_open_or_save_default_settings(self):
        import main
        with tempfile.TemporaryDirectory() as directory:
            args=['main.py','--settings',str(Path(directory)/'settings.json'),'--setup-extras=tesseract']
            with patch('sys.argv',args),patch.object(main,'QApplication',return_value=self.app),patch('document_search.data_migration.migrate',side_effect=OSError()),patch.object(main,'MainWindow') as window,patch.object(QMessageBox,'critical'),patch.object(SettingsStore,'save') as save:
                self.assertEqual(main.main(),1)
                window.assert_not_called();save.assert_not_called()
