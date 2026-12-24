"""Credential overview reads metadata only and explicit removal reports uncertainty."""
from dataclasses import replace
from datetime import datetime,timezone
import ctypes
from ctypes import wintypes
import json
import threading
import unittest
from unittest.mock import Mock,patch
from document_search.auth.credential_metadata import (CredentialMetadata,WindowsMetadataStore,
    describe,namespace,remove_entries)
from document_search.auth.credentials import _CREDENTIALW,WindowsCredentialStore
from document_search.config.settings import Config
from document_search.errors import CredentialError
from tests import test_ui as fixture


class MetadataTests(unittest.TestCase):
    def setUp(self):
        self.config=Config(dsm_url='https://nas.example.invalid',username='synthetic')
        self.target=namespace(self.config.dsm_url,self.config.username)+'/session'
    def test_metadata_binding_and_legacy_mapping_never_require_a_value(self):
        comment=json.dumps(dict(schema=1,nas=self.config.dsm_url,user=self.config.username,created='2026-01-01T12:00:00+00:00'))
        item=describe(self.target,1,'',comment)
        self.assertEqual((item.kind,item.nas,item.user),('session',self.config.dsm_url,self.config.username))
        self.assertTrue(item.mapped);self.assertNotIn(self.target,repr(item))
        bad=describe(self.target,1,'',comment.replace('nas.example.invalid','other.example.invalid'))
        self.assertFalse(bad.mapped)
        current=describe(self.target,1,'','',current=self.config);self.assertTrue(current.mapped);self.assertFalse(current.created)
        legacy=describe('synology-document-search-labor',1,'https://nas.example.invalid|synthetic|geraet','')
        self.assertTrue(legacy.legacy);self.assertEqual(legacy.nas,self.config.dsm_url)
        self.assertIsNone(describe('UnrelatedApp/credential',1,'',''))
    def test_native_enumeration_binds_no_read_api_and_never_dereferences_blob(self):
        class Call:
            def __init__(self,operation):self.operation=operation
            def __call__(self,*args):return self.operation(*args)
        record=_CREDENTIALW();record.Type=1;record.TargetName=self.target
        record.UserName='synthetic';record.Comment=''
        secret=(ctypes.c_ubyte*24).from_buffer_copy(b'synthetic-secret-value!!')
        record.CredentialBlob=secret;record.CredentialBlobSize=24
        pointers=(ctypes.POINTER(_CREDENTIALW)*1)(ctypes.pointer(record))
        free=Mock()
        def enumerate_native(pattern,flags,count,pointer):
            ctypes.cast(count,ctypes.POINTER(wintypes.DWORD))[0]=1
            ctypes.cast(pointer,ctypes.POINTER(ctypes.POINTER(ctypes.POINTER(_CREDENTIALW))))[0]=ctypes.cast(pointers,ctypes.POINTER(ctypes.POINTER(_CREDENTIALW)))
            return True
        class Api:
            CredEnumerateW=Call(enumerate_native);CredFree=Call(free);CredDeleteW=Call(lambda *args:True)
            def __getattr__(self,name):raise AssertionError('Unexpected credential API access')
        with patch('document_search.auth.credential_metadata.os.name','nt'),patch('ctypes.WinDLL',return_value=Api(),create=True),patch('ctypes.string_at',side_effect=AssertionError('No credential value reads')):
            store=WindowsMetadataStore();rows=store.enumerate(current=self.config)
        self.assertEqual(len(rows),1);self.assertEqual(rows[0].user,'synthetic');self.assertEqual(free.call_count,1)
    def test_metadata_length_or_unavailable_enumeration_does_not_block_secure_write(self):
        store=WindowsCredentialStore.__new__(WindowsCredentialStore);store._write=Mock()
        metadata=Mock();metadata.enumerate.return_value=()
        with patch('document_search.auth.credential_metadata.WindowsMetadataStore',return_value=metadata):
            store.write_with_metadata(self.target,'synthetic secret',self.config.dsm_url,self.config.username)
            self.assertIsNotNone(store._write.call_args.kwargs['comment'])
            store.write_with_metadata(self.target,'synthetic secret','https://nas.example.invalid/'+500*'a',self.config.username)
            self.assertIsNone(store._write.call_args.kwargs['comment'])
            metadata.enumerate.side_effect=CredentialError('Synthetischer Fehler')
            store.write_with_metadata(self.target,'synthetic secret',self.config.dsm_url,self.config.username)
        self.assertEqual(store._write.call_count,3)
    def test_remove_logs_out_each_known_session_and_reports_unknown_or_failed_logout(self):
        session=describe(self.target,1,'','',current=self.config)
        device=replace(session,target=self.target.rsplit('/',1)[0]+'/device',kind='device')
        unknown=CredentialMetadata('SynologyDocumentSearch/synthetic-unmapped/session',1,'session')
        store=Mock();logout=Mock(side_effect=CredentialError('Synthetisch nicht erreichbar'))
        result=remove_entries((session,device,unknown),store,logout,threading.Event())
        logout.assert_called_once_with(self.config.dsm_url,self.config.username)
        self.assertEqual(result,{'deleted':3,'unconfirmed':2})
        with self.assertRaises(CredentialError):remove_entries((replace(device,target='OtherApp/secret'),),store,logout,threading.Event())


class CredentialPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=fixture.QApplication.instance() or fixture.QApplication([])
    setUp=fixture.UiTests.setUp
    tearDown=fixture.UiTests.tearDown
    wait=fixture.UiTests.wait
    def test_panel_enumerates_only_metadata_and_delete_requires_explicit_confirmation(self):
        from document_search.ui.credential_panel import CredentialPanel
        from document_search.ui.dialogs import SettingsDialog
        from PySide6.QtWidgets import QMessageBox
        from document_search.ui.message_dialog import MessageBox as QMessageBox
        w=self.window;backend=Mock()
        item=describe(namespace(w.config.dsm_url,w.config.username)+'/device',1,'','',current=w.config)
        backend.enumerate.return_value=(item,)
        with patch.object(CredentialPanel, 'reload'):
            dialog = SettingsDialog(w.config, w)
            dialog.tabs.set_page('connection')
            panel=dialog.credentials
        self.addCleanup(dialog.close)
        panel.factory=lambda:backend;dialog.show()
        self.wait(lambda:panel.loaded and panel.active is None)
        self.assertEqual(panel.states['device'].text(),'yes')
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.No):panel.remove(False,'device')
        backend.delete.assert_not_called()
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes),patch.object(w.service,'logout') as logout:
            panel.remove(False,'device');self.wait(lambda:panel.active is None)
            backend.delete.assert_called_once_with(item);logout.assert_not_called()
        self.assertEqual(dialog.changed_notice.text(),'No unsaved changes.')
    def test_legacy_offer_is_once_and_decline_never_deletes(self):
        from document_search.ui.credential_panel import offer_legacy_cleanup
        from PySide6.QtWidgets import QMessageBox
        from document_search.ui.message_dialog import MessageBox as QMessageBox
        w=self.window;backend=Mock();backend.enumerate.return_value=(describe('synology-document-search-labor',1,'https://nas.example.invalid|synthetic|passwort',''),)
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.No) as question:
            offer_legacy_cleanup(w,factory=lambda:backend);self.wait(lambda:not w.jobs)
            self.assertTrue(w.config.legacy_credentials_checked)
            offer_legacy_cleanup(w,factory=lambda:backend)
            self.assertEqual(question.call_count,1);backend.delete.assert_not_called()
