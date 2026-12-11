"""Only synthetic manifests and streams; no vendor model download in unit tests."""
from dataclasses import replace
import hashlib
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock
from document_search.errors import ConfigurationError,UserCancelled
from document_search.ocr import paddle_models as models

DATA=b'synthetic model data'

def specs():
    return tuple(models.ModelSpec(name,'a'*40,tuple(models.ModelFile(filename,len(DATA),hashlib.sha256(DATA).hexdigest(),'sha256') for filename in sorted(models.FILES))) for name in models.MODELS)

class ModelTests(unittest.TestCase):
    def setUp(self):self.event=threading.Event()
    def opener(self,data=DATA):return Mock(open=lambda *args,**kwargs:io.BytesIO(data))
    def test_manifest_requires_both_exact_families_hashes_and_immutable_commits(self):
        rows=[dict(rfilename=name,size=len(DATA),lfs=dict(sha256=hashlib.sha256(DATA).hexdigest())) for name in reversed(sorted(models.FILES))]
        opener=self.opener(json.dumps(dict(sha='a'*40,siblings=rows)).encode())
        result=models.manifest(self.event,opener=opener)
        self.assertEqual(result,specs());self.assertEqual(models.validate(result),len(DATA)*6)
        for key,bad in [('sha','main'),('siblings',rows[:-1])]:
            payload=dict(sha='a'*40,siblings=rows);payload[key]=bad
            with self.assertRaises(ConfigurationError):models.manifest(self.event,opener=self.opener(json.dumps(payload).encode()))
    def test_complete_download_verifies_then_publishes_without_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);models.install(root,specs(),self.event,opener=self.opener())
            models.verify(root,specs(),self.event)
            with self.assertRaises(ConfigurationError):models.install(root,specs(),self.event,opener=self.opener())
            self.assertEqual(len(list(root.rglob('inference.*'))),6)
            self.assertFalse(list(root.rglob('*.part')))
    def test_wrong_hash_short_or_oversized_download_is_not_published(self):
        for data in (b'x'*len(DATA),DATA[:-1],DATA+b'overflow'):
            with self.subTest(data=data),tempfile.TemporaryDirectory() as folder:
                root=Path(folder)
                with self.assertRaises(ConfigurationError):models.install(root,specs(),self.event,opener=self.opener(data))
                self.assertFalse(list(root.rglob('*.part')));self.assertFalse(list(root.rglob('inference.pdiparams')))
    def test_cancel_during_transfer_cleans_staging_and_cannot_pass(self):
        event=self.event
        class Cancel(io.BytesIO):
            def read1(self,n):event.set();return super().read(n)
        opener=Mock(open=lambda *a,**k:Cancel(DATA))
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(UserCancelled):models.install(Path(folder),specs(),event,opener=opener)
            self.assertFalse(list(Path(folder).rglob('*.part')))
    def test_timeout_and_network_failure_are_bounded_and_generic(self):
        with tempfile.TemporaryDirectory() as folder:
            opener=Mock();opener.open.side_effect=TimeoutError('private network detail')
            with self.assertRaises(ConfigurationError) as error:models.install(folder,specs(),self.event,opener=opener)
            self.assertNotIn('private network detail',str(error.exception))
    def test_reparse_or_symlink_model_folders_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);models.install(root,specs(),self.event,opener=self.opener())
            first=root/models.MODELS[0];moved=root/'other';first.rename(moved)
            try:first.symlink_to(moved,target_is_directory=True)
            except OSError:self.skipTest('Symbolische Verknüpfungen nicht verfügbar')
            with self.assertRaises(ConfigurationError):models.verify(root,specs(),self.event)
    def test_invalid_source_is_rejected_before_network_call(self):
        for url in ('http://huggingface.co/model','https://example.invalid/model','https://token:@huggingface.co/model','https://huggingface.co:4430/model'):
            opener=Mock()
            with self.assertRaises(ConfigurationError):models.fetch(url,self.event,opener)
            opener.open.assert_not_called()
    def test_git_blob_digest_and_sha256_weights_are_distinguished(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'data';path.write_bytes(DATA)
            file=models.ModelFile('inference.yml',len(DATA),hashlib.sha1(b'blob '+str(len(DATA)).encode()+b'\0'+DATA).hexdigest(),'git-sha1')
            self.assertEqual(models.digest(path,file),file.digest)
            current=specs();first=current[0];files=tuple(replace(f,algorithm='git-sha1',digest='a'*40) if f.name=='inference.pdiparams' else f for f in first.files)
            with self.assertRaises(ConfigurationError):models.validate((replace(first,files=files),current[1]))
