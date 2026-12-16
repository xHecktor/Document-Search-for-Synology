"""SMB checks use fake OS adapters and synthetic addresses only."""
import threading,unittest
from unittest.mock import patch
from dataclasses import replace
from document_search.drive.windows_shares import Connection,change_connection,ERRORS
from document_search.drive.share_probe import probe_share,ShareProbe
from document_search.drive.share_migration import migrate_mappings,share_target
from document_search.drive.paths import PathMapping
from document_search.config.settings import Config
from document_search.errors import ConfigurationError
class FakeWindows:
    def __init__(self):self.rows=[Connection(r'\\nas.invalid\music','Z:','synthetic')];self.calls=[]
    def resolve(self,path):return path.replace('Z:',r'\\nas.invalid\music') if path.startswith('Z:') else path if path.startswith('\\\\') else ''
    def connections(self,server,event):return tuple(row for row in self.rows if row.remote.startswith('\\\\'+server+'\\'))
    def connect(self,remote,local='',**kwargs):self.calls.append(('connect',remote,local))
    def disconnect(self,row):self.calls.append(('disconnect',row.remote,row.local))
class WindowsShareTests(unittest.TestCase):
    def test_probe_routes_denial_empty_and_unreachable(self):
        event=threading.Event();backend=FakeWindows();read=lambda *args:None
        result=probe_share(r'Z:\empty',event,backend=backend,reader=read)
        self.assertTrue(result);self.assertEqual((result.state,result.route),('ready','Z:'))
        backend.rows=[Connection(r'\\nas.invalid\music','','synthetic')]
        result=probe_share(r'\\nas.invalid\music',event,backend=backend,reader=read)
        self.assertEqual((result.state,result.route,result.username),('ready','','synthetic'))
        for error,state in ((PermissionError(),'denied'),(TimeoutError(),'unreachable'),(FileNotFoundError(),'unreachable')):
            def reader(*args):raise error
            self.assertEqual(probe_share('synthetic',event,backend=backend,reader=reader).state,state)
        self.assertEqual(ShareProbe().state,'unchecked')
    def test_migration_preserves_unresolved_and_derives_subfolder(self):
        cfg=Config(smb_mappings=(PathMapping('/music',r'Z:\sub'),PathMapping('/docs',r'Y:\docs')))
        migrated,warnings=migrate_mappings(cfg,FakeWindows())
        self.assertEqual(migrated.smb_mappings[0].windows_root,r'\\nas.invalid\music\sub')
        self.assertEqual(migrated.smb_mappings[1],cfg.smb_mappings[1]);self.assertEqual(warnings,('/docs',))
        self.assertEqual(share_target('/music/one/two',r'\\nas.invalid\music'),r'\\nas.invalid\music\one\two')
    def test_readable_probe_uses_native_drive_even_when_sessions_fail(self):
        from document_search.drive.windows_shares import WindowsShares,WindowsShareError
        backend=WindowsShares();row=Connection(r'\\nas.invalid\web_packages','V:')
        with patch.object(backend,'native_connections',return_value=(row,)),patch.object(backend,'sessions',side_effect=WindowsShareError(5)) as sessions:
            result=probe_share(row.remote,threading.Event(),backend=backend,reader=lambda *args:None)
        self.assertEqual((result.state,result.route),('ready','V:'));sessions.assert_not_called()
    def test_route_metadata_failure_never_revokes_successful_directory_read(self):
        from document_search.drive.windows_shares import WindowsShareError
        backend=FakeWindows()
        for path,route in ((r'\\nas.invalid\music',''),(r'Z:\empty','Z:')):
            with patch.object(backend,'connections',side_effect=WindowsShareError(5)),patch('document_search.diagnostics.event') as log:
                result=probe_share(path,threading.Event(),backend=backend,reader=lambda *args:None)
            self.assertEqual((result.state,result.route),('ready',route));self.assertEqual(log.call_args.kwargs['code'],5)
        event=threading.Event()
        def read(*args):event.set()
        from document_search.errors import UserCancelled
        with self.assertRaises(UserCancelled):probe_share(r'Z:\empty',event,backend=backend,reader=read)
    def test_other_server_is_never_modified(self):
        backend=FakeWindows()
        with self.assertRaises(ConfigurationError):change_connection(backend,Connection(r'\\other.invalid\data','X:'),'Y:',server='nas.invalid')
        self.assertFalse(backend.calls)
        change_connection(backend,backend.rows[0],'Y:',server='nas.invalid')
        self.assertEqual([row[0] for row in backend.calls],['disconnect','connect'])
        self.assertEqual(set(ERRORS),{5,53,67,1219,1223,2401,2250})
    def test_native_errors_and_user_cancellation_are_explained(self):
        from types import SimpleNamespace
        from document_search.drive.windows_shares import WindowsShares
        for code in (5,53,67,1219,1223):
            backend=WindowsShares();backend._mpr=lambda:SimpleNamespace(WNetAddConnection3W=lambda *args:code)
            with self.assertRaisesRegex(ConfigurationError,str(code) if code not in ERRORS else ERRORS[code]().split('.')[0]):backend.connect(r'\\nas.invalid\music')
