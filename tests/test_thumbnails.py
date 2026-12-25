import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock,patch
from PySide6.QtCore import QBuffer,QIODevice
from PySide6.QtGui import QImage,QColor
from document_search.thumbnails.cache import ThumbnailCache,cache_key,decode_image
from document_search.thumbnails.windows import shell_thumbnail,IN_CACHE_ONLY,THUMBNAIL_ONLY
from document_search.thumbnails.source import load_thumbnail
from document_search.search.models import SearchHit
from document_search.drive.paths import Availability,ResolvedPath
from document_search.drive.api import DriveApi
from document_search.api.client import DsmClient
from document_search.errors import ProtocolError,SessionExpired,UserCancelled
from document_search.auth.session import Session


def image_bytes(color='red'):
    image=QImage(60,40,QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    buffer=QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer,'PNG')
    return bytes(buffer.data())


def file_hit(source='universal',**values):
    options=dict(extension='jpg',size=123,modified='1234',doc_id='drive:synthetic-image' if source=='drive' else 'synthetic-image',source=source)
    options.update(values)
    return SearchHit('Beispiel ä.jpg','/Beispiele/Beispiel ä.jpg','/volume/Beispiele/Beispiel ä.jpg',False,**options)


class ThumbnailTests(TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.event=threading.Event()
        self.image=decode_image(image_bytes())

    def test_key_accounts_metadata_and_stage_drive_one_shared_image(self):
        from dataclasses import replace
        hit=file_hit()
        key=cache_key('one',hit,'tiles_medium')
        for other in (cache_key('two',hit,'tiles_medium'),cache_key('one',replace(hit,modified='999'),'tiles_medium'),cache_key('one',replace(hit,size=999),'tiles_medium')):
            self.assertNotEqual(key,other)
        self.assertEqual(key,cache_key('one',hit,'tiles_large'))
        self.assertEqual(cache_key('one',file_hit('drive'),'tiles_medium'),cache_key('one',file_hit('drive'),'tiles_large'))

    def test_lru_memory_disk_reopen_and_bounded_eviction(self):
        size=self.image.sizeInBytes()
        cache=ThumbnailCache(self.root,memory_bytes=size,disk_bytes=100000)
        a,b='a'*64,'b'*64
        cache.put(a,self.image)
        cache.put(b,self.image)
        self.assertLessEqual(cache.bytes,size)
        self.assertIsNone(cache.memory_get(a))
        self.assertIsNotNone(cache.get(a))
        self.assertIsNone(cache.memory_get(b))
        fresh=ThumbnailCache(self.root)
        self.assertIsNotNone(fresh.get(b))
        import os
        os.utime(fresh.path(a),ns=(1,1))
        fresh.disk_limit=fresh.path(b).stat().st_size
        fresh.trim()
        self.assertFalse(fresh.path(a).exists())
        self.assertTrue(fresh.path(b).exists())
        fresh.disk_limit=0
        fresh.trim()
        self.assertFalse(list(self.root.glob('*.png')))
        self.assertFalse(list(self.root.glob('.thumbnail-*')))
        self.assertNotIn('Beispiel',str(list(self.root.iterdir())))

    def test_folder_of_0470_is_taken_over_once(self):
        account,key='c'*64,'a'*64
        for first_use in ('get','remove'):
            data=self.root/first_use
            # Version 0.47.0: <data>/Miniaturen/<account>/<key>.png
            old=data/'Miniaturen'
            (old/account).mkdir(parents=True)
            self.image.save(str(old/account/(key+'.png')),'PNG')
            with patch('document_search.thumbnails.cache.application_data',return_value=data):
                cache=ThumbnailCache()
                if first_use=='get':
                    self.assertEqual(cache.get(account+'/'+key).size(),self.image.size())
                    cache.put(account+'/'+'b'*64,self.image)
                    self.assertIsNotNone(ThumbnailCache().get(account+'/'+key))
                    self.assertIsNotNone(ThumbnailCache().get(account+'/'+'b'*64))
                else:
                    cache.remove_account(account)
                    self.assertFalse(list(data.rglob('*.png')))
            self.assertEqual([path.name for path in data.iterdir()],['thumbnails'])

    def test_old_folder_next_to_the_new_one_keeps_no_images_of_a_removed_account(self):
        account,key='c'*64,'a'*64
        for folder in ('Miniaturen','thumbnails'):
            (self.root/folder/account).mkdir(parents=True)
            self.image.save(str(self.root/folder/account/(key+'.png')),'PNG')
        with patch('document_search.thumbnails.cache.application_data',return_value=self.root):
            ThumbnailCache().remove_account(account)
        self.assertFalse(list(self.root.rglob('*.png')))

    def test_unusable_data_and_symbolic_cache_path_fail_closed(self):
        for raw in (b'{"success":true}',b'<svg xmlns="http://www.w3.org/2000/svg"><image href="file:///private"/></svg>',b'not an image'):
            with self.assertRaises(ProtocolError):decode_image(raw)
        cache=ThumbnailCache(self.root)
        cache.prepare()
        cache.path('a'*64).write_bytes(b'not an image')
        self.assertIsNone(cache.get('a'*64))
        with self.assertRaises(ValueError):cache.get('../private')

    def test_removing_account_cache_leaves_other_accounts_and_blocks_retired_workers(self):
        cache = ThumbnailCache(self.root)
        first, second = 'a' * 64, 'b' * 64
        one, two = first + '/' + 'c' * 64, second + '/' + 'c' * 64
        for key in (one, two):
            cache.put(key, self.image)
        cache.remove_account(first)
        cache.put(one, self.image)
        self.assertFalse(cache.path(one).exists())
        self.assertIsNone(cache.get(one))
        self.assertIsNotNone(cache.get(two))
        cache.allow_account(first)
        cache.put(one, self.image)
        self.assertTrue(cache.path(one).is_file())

    def test_windows_placeholders_are_cache_only_never_read_original(self):
        factory=Mock(return_value=self.image)
        for attributes in (0x1000,0x40000,0x400000,0x401000):
            with patch('builtins.open',side_effect=AssertionError('the original must not be read')):
                image=shell_thumbnail(r'X:\Synthetisch\Bild.jpg',lstat=lambda p:SimpleNamespace(st_file_attributes=attributes),factory=factory)
            self.assertIs(image,self.image)
            self.assertEqual(factory.call_args.args[2],THUMBNAIL_ONLY|IN_CACHE_ONLY)
        shell_thumbnail(r'X:\Synthetisch\Bild.jpg',lstat=lambda p:SimpleNamespace(st_file_attributes=0),factory=factory)
        self.assertEqual(factory.call_args.args[2],THUMBNAIL_ONLY)
        factory.reset_mock()
        self.assertIsNone(shell_thumbnail('synthetic',lstat=Mock(side_effect=OSError()),factory=factory))
        factory.assert_not_called()

    def test_universal_uses_finder_online_and_local_shell_for_local_content(self):
        client=Mock()
        client.thumbnail.return_value=image_bytes()
        service=Mock()
        service.photos_thumbnail.return_value=None
        service.client.return_value=client
        for path in (None,ResolvedPath('\\\\server.example\\share\\Beispiel.jpg',False)):
            with patch('document_search.thumbnails.source.shell_thumbnail',side_effect=AssertionError('no local Universal Search thumbnail')):
                result=load_thumbnail(service,file_hit(),path,'tiles_medium',self.event)
            self.assertFalse(result.isNull())
        client.thumbnail.assert_called_with(file_hit(),size='large',cancelled=self.event)
        service.drive_api.assert_not_called()
        service.obtain_file.assert_not_called()
        local=ResolvedPath(r'X:\Beispiel.jpg',True,Availability.LOCAL)
        service.resolver.validated.return_value=(local,None)
        client.thumbnail.reset_mock()
        with patch('document_search.thumbnails.source.shell_thumbnail',return_value=self.image):
            self.assertIs(load_thumbnail(service,file_hit(),local,'tiles_medium',self.event),self.image)
        client.thumbnail.assert_not_called()

    def test_drive_local_and_downloads_use_shell_without_network(self):
        service=Mock()
        local=ResolvedPath(r'X:\Beispiele\Bild.jpg',True,Availability.LOCAL)
        service.resolver.validated.return_value=(local,None)
        for route in (local,ResolvedPath(r'X:\Ablage\Bild.jpg',True,Availability.CACHED)):
            with patch('document_search.thumbnails.source.shell_thumbnail',return_value=self.image) as shell:
                self.assertIs(load_thumbnail(service,file_hit('drive'),route,'tiles_large',self.event),self.image)
                shell.assert_called_once_with(route.path)
        service.client.assert_not_called()
        service.drive_api.assert_not_called()
        service.remote_file.assert_not_called()

    def test_drive_remote_exact_json_post_and_cancel(self):
        transport=Mock()
        transport.stream.return_value=iter([image_bytes()])
        client=DsmClient(transport,session=Session('synthetic-sid',9999999999))
        api=DriveApi(client,self.event)
        result=api.thumbnail('synthetic-image')
        self.assertFalse(decode_image(result).isNull())
        params=transport.stream.call_args.args[0]
        self.assertEqual(params,dict(api='SYNO.SynologyDrive.Files',method='get_thumbnail',version='2',path='"id:synthetic-image"',size='"medium"',_sid='synthetic-sid'))
        transport.post.assert_not_called()
        self.event.set()
        with self.assertRaises(UserCancelled):api.thumbnail('synthetic-image')
        self.assertEqual(transport.stream.call_count,1)

    def test_drive_remote_error_and_once_only_session_renewal(self):
        transport=Mock()
        transport.stream.side_effect=[SessionExpired(119),iter([image_bytes()])]
        client=DsmClient(transport,session=Session('synthetic-old',9999999999))
        client.renew_session=Mock(return_value=Session('synthetic-new',9999999999))
        self.assertTrue(DriveApi(client,self.event).thumbnail('synthetic-image'))
        client.renew_session.assert_called_once()
        transport.stream.side_effect=lambda *a,**k:iter([b'{"success":true,"data":{}}'])
        with self.assertRaises(ProtocolError):DriveApi(client,self.event).thumbnail('synthetic-image')

    def test_remote_drive_source_never_uses_finder_or_original_download(self):
        service=Mock()
        service.photos_thumbnail.return_value=None
        service.drive_api.return_value.thumbnail.return_value=image_bytes()
        result=load_thumbnail(service,file_hit('drive'),None,'tiles_large',self.event)
        self.assertFalse(result.isNull())
        service.drive_api.return_value.thumbnail.assert_called_once_with('synthetic-image')
        service.client.assert_not_called()
        service.remote_file.assert_not_called()
        self.event.set()
        with self.assertRaises(UserCancelled):load_thumbnail(service,file_hit(),None,'tiles_large',self.event)

    def test_finder_size_cancel_and_body_only_session(self):
        transport=Mock()
        transport.stream.return_value=iter([image_bytes()])
        client=DsmClient(transport,session=Session('synthetic-sid',9999999999))
        transport.post.return_value=dict(success=True,data={'SYNO.Finder.File.Thumbnail':dict(minVersion=1,maxVersion=1,requestFormat='JSON')})
        self.assertTrue(client.thumbnail(file_hit(),size='small',cancelled=self.event))
        values=transport.stream.call_args.args[0]
        self.assertEqual(json.loads(values['size']),'small')
        self.assertEqual(values['_sid'],'synthetic-sid')
        self.assertEqual(json.loads(values['full_path']),file_hit().share_path)
