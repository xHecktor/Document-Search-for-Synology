"""21i: exact Drive paths, ambiguity, negative cache and browser account notice."""
import threading
import unittest
from unittest.mock import Mock,patch
from document_search.search.models import SearchHit
from tests import test_drive_open as fixture


class Browser0399Tests(unittest.TestCase):
    service=fixture.DriveOpenTests.service
    def test_root_variants_photos_ambiguity_and_negative_cache(self):
        cases=[('/home/Drive/folder/a.pdf','/mydrive/Drive/folder/a.pdf','home'),('/home/Drive/folder/a.pdf','/mydrive/folder/a.pdf','home_drive'),('/home/Photos/x.jpg','/mydrive/Photos/x.jpg','home')]
        for path,display,root in cases:
            service=self.service();api=Mock();api.request.return_value={'items':[dict(file_id='synthetic',display_path=display)]}
            hit=SearchHit(path.rsplit('/',1)[-1],path,'',False)
            with patch.object(service,'drive_api',return_value=api),patch.object(service,'drive_supported',return_value=True):
                result=service.browser_lookup(hit,threading.Event());self.assertEqual((result.outcome,result.root),('file',root));self.assertTrue(result.url.endswith('file_id%3Dsynthetic'))
                self.assertEqual(service.browser_lookup(hit,threading.Event()),result);self.assertEqual(api.request.call_count,1)
                self.assertEqual(api.request.call_args.args[1]['keyword'],hit.name.rsplit('.',1)[0])
            service.close()
        service=self.service();api=Mock();hit=SearchHit('x.pdf','/home/x.pdf','',False)
        api.request.return_value={'items':[dict(file_id='one',display_path='/mydrive/x.pdf'),dict(file_id='two',display_path='/mydrive/x.pdf')]}
        with patch.object(service,'drive_api',return_value=api),patch.object(service,'drive_supported',return_value=True):
            self.assertEqual(service.browser_lookup(hit,threading.Event()).outcome,'ambiguous')
            service._browser_links.clear();api.reset_mock();api.request.return_value={'items':[]}
            for _ in range(2):self.assertEqual(service.browser_lookup(hit,threading.Event()).outcome,'not_found')
            self.assertEqual(api.request.call_count,1)
        service.close()
    def test_menu_is_always_enabled_and_file_station_reports_app_account(self):
        from tests.main_parts_fixture import composition
        window=composition(self)
        from dataclasses import replace
        window.config=replace(window.config,username='synthetic-account')
        hit=SearchHit('x.jpg','/home/Photos/x.jpg','',False)
        menu=window.result_context_menu(hit,None)
        station=next(a for a in menu.actions() if a.text()=='In File Station zeigen')
        drive=next(a for a in menu.actions() if a.text()=='In Synology Drive öffnen')
        self.assertTrue(drive.isEnabled());self.assertIn('synthetic-account',drive.toolTip());self.assertIn('Zielordner nicht vorhanden',station.toolTip())
        with patch('document_search.external.open_url') as opened:
            station.trigger();opened.assert_called_once()
        self.assertIn('synthetic-account',window.statusBar().currentMessage())
    def test_exact_path_in_capped_response_is_unambiguous(self):
        service=self.service();self.addCleanup(service.close);api=Mock()
        api.request.return_value={'items':[dict(file_id=str(i),display_path='/mydrive/other/'+str(i)) for i in range(499)]+[dict(file_id='exact',display_path='/mydrive/x.pdf')]}
        with patch.object(service,'drive_api',return_value=api),patch.object(service,'drive_supported',return_value=True):
            result=service.browser_lookup(SearchHit('x.pdf','/home/x.pdf','',False),threading.Event())
        self.assertEqual(result.outcome,'file');self.assertIn('launchParam=file_id%3Dexact',result.url)
        self.assertNotIn('#',result.url);self.assertNotIn('sharing',result.url)
