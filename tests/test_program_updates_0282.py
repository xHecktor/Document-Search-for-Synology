"""Readiness, file preservation and update outcomes without installing anything."""
import hashlib
import io
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.error
from unittest.mock import Mock, patch

from document_search import installer_updates as updates
from document_search.errors import SearchError
from document_search.updates import check_for_updates,release_notes_placeholder
from tests import test_bootstrap as git_fixture


class UpdateNotesTests(unittest.TestCase):
    def test_current_state_has_no_false_loading_error(self):
        self.assertIn('aktuell',release_notes_placeholder('current'))
        self.assertNotIn('nicht geladen',release_notes_placeholder('current'))
        self.assertIn('nicht geladen',release_notes_placeholder('available'))
        self.assertIn('Updateprüfung',release_notes_placeholder('offline'))


class ReleaseSafetyTests(unittest.TestCase):
    def setUp(self):
        self.version='9.0.0'
        self.name=f'Synology-Document-Search-{self.version}-Windows-x64.exe'
        self.payload=b'MZsynthetic installer'
        self.digest=hashlib.sha256(self.payload).hexdigest()
        self.release={'assets':[
            {'name':self.name,'url':updates.BASE+'/releases/assets/1'},
            {'name':'SHA256SUMS','url':updates.BASE+'/releases/assets/2'}]}
        self.latest=patch.object(updates,'latest',return_value=(self.version,self.release))
        self.latest.start();self.addCleanup(self.latest.stop)
        self.access=patch.object(updates,'token',return_value='')
        self.access.start();self.addCleanup(self.access.stop)

    def asset(self,url,**kwargs):
        return io.BytesIO((self.digest+'  '+self.name+'\n').encode() if url.endswith('/2') else self.payload)

    def test_available_requires_readable_version_specific_checksum(self):
        with patch.object(updates,'_open',side_effect=self.asset) as request:
            self.assertEqual(updates.check(),('available',self.version))
        self.assertEqual([c.args[0] for c in request.call_args_list],[updates.BASE+'/releases/assets/2'])
        # A check never downloads the installer itself.
        for assets in ([],self.release['assets'][:1],self.release['assets'][1:]):
            with self.subTest(assets=assets), patch.object(updates,'latest',return_value=(self.version,{'assets':assets})),patch.object(updates,'_open') as request:
                self.assertEqual(updates.check()[0],'incomplete')
                request.assert_not_called()

    def test_mismatched_duplicate_invalid_and_oversized_checksums_fail_closed(self):
        checksum=self.digest+'  '+self.name+'\n'
        for content in (b'invalid',checksum.replace(self.version,'8.0.0').encode(),
            (checksum+checksum).encode(),b'x'*65537):
            with self.subTest(size=len(content)),patch.object(updates,'_open',return_value=io.BytesIO(content)):
                self.assertEqual(updates.check()[0],'incomplete')
        for changed in ({'size':updates.MAX_INSTALLER+1},{'size':0},{'state':'new'},
            {'url':'https://api.github.com/repos/other/synthetic/releases/assets/1'}):
            release={'assets':[dict(self.release['assets'][0],**changed),self.release['assets'][1]]}
            with patch.object(updates,'latest',return_value=(self.version,release)):
                self.assertEqual(updates.check()[0],'incomplete')

    def test_no_release_private_offline_timeout_and_rate_limit_are_distinct(self):
        def error(code,headers=None):
            return urllib.error.HTTPError(updates.BASE+'/releases/latest',code,'',headers or {},None)
        with patch.object(updates,'latest',side_effect=error(404)),patch.object(updates,'_open',return_value=io.BytesIO(('{"full_name":"'+updates.REPOSITORY+'"}').encode())):
            self.assertEqual(updates.check()[0],'no_release')
        with patch.object(updates,'latest',side_effect=error(404)),patch.object(updates,'_open',side_effect=error(404)):
            self.assertEqual(updates.check()[0],'private')
        for failure,expected in ((error(401),'private'),(OSError(),'offline'),(TimeoutError(),'timeout'),
            (urllib.error.URLError(TimeoutError()),'timeout'),(error(429),'rate_limited'),
            (error(403,{'X-RateLimit-Remaining':'0'}),'rate_limited')):
            with self.subTest(state=expected),patch.object(updates,'latest',side_effect=failure):
                self.assertEqual(updates.check()[0],expected)
        # Missing asset != missing release.
        with patch.object(updates,'_open',side_effect=error(404)):
            self.assertEqual(updates.check()[0],'incomplete')

    def test_metadata_deadline_and_unverified_repository_do_not_claim_current(self):
        with patch.object(updates,'_open',side_effect=self.asset),patch.object(updates.time,'monotonic',side_effect=[0,16]):
            self.assertEqual(updates.check()[0],'timeout')
        missing=urllib.error.HTTPError(updates.BASE+'/releases/latest',404,'',{},None)
        with patch.object(updates,'latest',side_effect=missing),patch.object(updates,'_open',return_value=io.BytesIO(b'not repository metadata')):
            self.assertEqual(updates.check()[0],'incomplete')

    def test_changed_offered_version_is_not_silently_replaced(self):
        with tempfile.TemporaryDirectory() as directory,patch.object(updates,'_open') as request:
            with self.assertRaisesRegex(SearchError,'geändert'):
                updates.download(threading.Event(),directory,expected_version='8.0.0')
            request.assert_not_called()
            self.assertEqual(list(Path(directory).iterdir()),[])

    def test_corruption_network_error_abort_and_publication_failure_preserve_old_files(self):
        for scenario in ('digest','network','cancel','publish'):
            with self.subTest(scenario=scenario),tempfile.TemporaryDirectory() as directory:
                root=Path(directory)
                application=root/'Anwendung.exe';application.write_bytes(b'old app')
                settings=root/'settings.json';settings.write_text('synthetic preferences', encoding='utf-8')
                destination=root/'Updates';destination.mkdir()
                event=threading.Event()
                def opened(url,**kwargs):
                    if url.endswith('/2'):return self.asset(url,**kwargs)
                    if scenario=='network':raise OSError('synthetic network error')
                    if scenario=='cancel':event.set()
                    return io.BytesIO(b'corrupt' if scenario=='digest' else self.payload)
                with patch.object(updates,'_open',side_effect=opened),patch.object(updates.os,'rename' if updates.os.name=='nt' else 'link',side_effect=OSError('synthetic file lock')) if scenario=='publish' else patch.object(updates,'MAX_INSTALLER',updates.MAX_INSTALLER):
                    with self.assertRaises(SearchError):updates.download(event,destination)
                self.assertEqual(application.read_bytes(),b'old app')
                self.assertEqual(settings.read_text(encoding='utf-8'),'synthetic preferences')
                self.assertEqual(list(destination.iterdir()),[])

    def test_existing_installer_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as directory,patch.object(updates,'_open',side_effect=self.asset):
            old=Path(directory)/self.name;old.write_bytes(b'preserve previous file')
            result=updates.download(threading.Event(),directory,expected_version=self.version)
            self.assertNotEqual(old,result)
            self.assertEqual(old.read_bytes(),b'preserve previous file')
            self.assertEqual(result.read_bytes(),self.payload)
            self.assertFalse(list(Path(directory).glob('*.part')))

    def test_redirect_chain_wrong_repository_and_nonstandard_port_are_rejected(self):
        endpoint=updates.BASE+'/releases/assets/1'
        storage='https://release-assets.githubusercontent.com/synthetic'
        opener=Mock()
        opener.open.side_effect=[urllib.error.HTTPError(endpoint,302,'',{'Location':storage},None),
                                 urllib.error.HTTPError(storage,302,'',{'Location':storage},None)]
        with patch.object(updates.urllib.request,'build_opener',return_value=opener):
            with self.assertRaises(SearchError):updates._open(endpoint,access='synthetic',binary=True)
        self.assertEqual(opener.open.call_count,2)
        self.assertIsNone(opener.open.call_args_list[1].args[0].get_header('Authorization'))
        for url in ('https://api.github.com:8443/repos/'+updates.REPOSITORY,
                    'https://api.github.com/repos/other/synthetic',storage+'#fragment'):
            with self.assertRaises(SearchError):updates._open(url,access='synthetic')

    def test_installed_mode_uses_release_checks_and_git_mode_keeps_git_states(self):
        import sys
        from document_search import updates as application
        with patch.object(sys,'frozen',True,create=True),patch.object(updates,'check',return_value=('no_release','')) as check:
            self.assertEqual(application.check_update_details(),('no_release',''))
            check.assert_called_once()
        with patch.object(sys,'frozen',False,create=True),patch.object(application,'check_for_updates',return_value='modified'),patch.object(updates,'check') as check:
            self.assertEqual(application.check_update_details(),('modified',''))
            check.assert_not_called()


class GitSafetyTests(unittest.TestCase):
    setUp=git_fixture.GitUpdateTests.setUp
    tearDown=git_fixture.GitUpdateTests.tearDown
    git=git_fixture.GitUpdateTests.git
    identity=git_fixture.GitUpdateTests.identity
    update=git_fixture.GitUpdateTests.update

    def conflict(self,name,*,ignored=False):
        if ignored:
            (self.publisher/'.gitignore').write_text(name+'\n', encoding='utf-8')
            self.git(self.publisher,'add','.gitignore')
            self.git(self.publisher,'commit','-m','Ignore synthetic local note')
            self.git(self.publisher,'push','origin','main')
            self.assertEqual(self.update(),'updated')
        local=self.checkout/name;local.write_text('preserve local synthetic note', encoding='utf-8')
        (self.publisher/name).write_text('remote synthetic content', encoding='utf-8')
        self.git(self.publisher,'add','-f',name)
        self.git(self.publisher,'commit','-m','Publish synthetic conflict')
        self.git(self.publisher,'push','origin','main')
        head=self.git(self.checkout,'rev-parse','HEAD')
        self.assertEqual(self.update(),'diverged')
        self.assertEqual(local.read_text(encoding='utf-8'),'preserve local synthetic note')
        self.assertEqual(self.git(self.checkout,'rev-parse','HEAD'),head)

    def test_untracked_user_conflict_keeps_file_and_old_commit(self):
        self.conflict('notes.txt')

    def test_ignored_user_conflict_keeps_file_and_old_commit(self):
        self.conflict('ignored-notes.txt',ignored=True)

    def test_non_main_upstream_is_not_fetched_or_installed(self):
        self.git(self.checkout,'config','branch.main.merge','refs/heads/other')
        head=self.git(self.checkout,'rev-parse','HEAD')
        self.assertEqual(check_for_updates(self.checkout),'upstream')
        self.assertEqual(self.update(),'upstream')
        self.assertEqual(self.git(self.checkout,'rev-parse','HEAD'),head)

    def test_readonly_bootstrap_lock_is_distinct_from_network_error(self):
        with patch('document_search.updates.setup_lock',side_effect=PermissionError()):
            self.assertEqual(check_for_updates(self.checkout),'locked')


class UpdateFlowUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app=QApplication.instance() or QApplication([])

    from tests import test_ui as _fixture
    setUp=_fixture.UiTests.setUp
    tearDown=_fixture.UiTests.tearDown
    wait=_fixture.UiTests.wait

    def test_failed_checksum_keeps_old_window_and_settings_and_never_spawns(self):
        import sys
        from PySide6.QtWidgets import QMessageBox
        from document_search.ui.message_dialog import MessageBox as QMessageBox
        w=self.window
        w.settings_store.save(w.config)
        original=w.settings_store.path.read_bytes()
        w.show_update_state('available','9.0.0')
        with patch.object(sys,'frozen',True,create=True), \
             patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes), \
             patch.object(updates,'download',side_effect=SearchError('Installer-Prüfsumme stimmt nicht.')), \
             patch('subprocess.Popen') as spawn,patch.object(w,'close') as close:
            w.install_update()
            self.wait(lambda:not w.jobs)
            spawn.assert_not_called()
            close.assert_not_called()
        self.assertEqual(w.settings_store.path.read_bytes(),original)
        self.assertTrue(w.isVisible())
        self.assertIn('Prüfsumme',w.status.text())

    def test_repeated_click_does_not_duplicate_install_and_cancel_never_launches(self):
        import sys
        from PySide6.QtWidgets import QMessageBox
        from document_search.ui.message_dialog import MessageBox as QMessageBox
        w=self.window
        w.show_update_state('available','9.0.0')
        started=threading.Event()
        def blocked(event,directory,*,expected_version):
            self.assertEqual(expected_version,'9.0.0')
            started.set()
            event.wait(3)
            raise SearchError('Update-Download abgebrochen.')
        with patch.object(sys,'frozen',True,create=True), \
             patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes) as question, \
             patch.object(updates,'download',side_effect=blocked) as download, \
             patch('subprocess.Popen') as spawn:
            w.install_update()
            self.wait(started.is_set)
            w.install_update()
            self.assertEqual(download.call_count,1)
            self.assertEqual(question.call_count,1)
            with patch.object(w.tools.state, "update_checker") as checker:
                w.check_updates()
                checker.assert_not_called()
            w.cancel()
            self.wait(lambda:not w.jobs)
            spawn.assert_not_called()
