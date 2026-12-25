"""Source-only installer scope and reviewed command arguments, never execute setup."""
from dataclasses import replace
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock,patch
from document_search import installation_scope as scope
from document_search.config.settings import Config
from document_search.external_tools import ToolInfo,OfficeProvider
from document_search.ocr.tools import TesseractProvider
from document_search.data_paths import data_root

class ScopeTests(unittest.TestCase):
    def test_git_is_per_user_and_frozen_marker_controls_update_scope_but_not_work_data(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'installation.json').write_text(json.dumps({'schema':1,'scope':'machine'}), encoding='utf-8')
            with patch.object(scope.sys,'executable',str(root/'Synthetic.exe')),patch.object(scope.sys,'frozen',True,create=True),patch.dict(os.environ,{'LOCALAPPDATA':str(root/'local')}):
                self.assertEqual(scope.application_scope(),'machine')
                self.assertIn('administrator rights',scope.update_notice())
                self.assertEqual(data_root(),root/'local/SynologyDocumentSearch')
                with patch.object(scope.subprocess,'Popen') as process:
                    scope.launch_update(root/'update.exe')
                    self.assertEqual(process.call_args.args[0],[str(root/'update.exe'),'/ALLUSERS'])
                (root/'installation.json').write_text('{"schema":1,"scope":"invalid"}', encoding='utf-8')
                self.assertEqual(scope.application_scope(),'user')
            with patch.object(scope.sys,'frozen',False,create=True):self.assertEqual(scope.application_scope(),'user')
    def test_existing_verified_tool_scope_wins_over_application_scope_and_unknown_is_honest(self):
        rows=[{'InstallLocation':'C:/Synthetic/Office','Scope':'machine'}]
        with patch.object(scope,'application_scope',return_value='user'),patch.dict(os.environ,{},clear=True):
            self.assertEqual(scope.tool_scope('C:/Synthetic/Office/program/soffice.exe',rows),'machine')
            self.assertEqual(scope.tool_scope('C:/Synthetic/Other/tool.exe',rows),'')
            self.assertEqual(scope.tool_scope(),'user')
        self.assertEqual(scope.scope_arguments(''),())
        self.assertIn('Not clearly assigned',scope.scope_text(''))
    def test_office_and_tesseract_commands_use_selected_or_existing_scope_without_execution(self):
        event=threading.Event()
        for kind in ('libreoffice','tesseract'):
            provider=OfficeProvider(Config()) if kind=='libreoffice' else TesseractProvider(Config())
            provider.which=lambda name:'winget'
            provider.latest=lambda *args:'9.9.9'
            provider.probe=Mock(return_value=ToolInfo(kind,False,action='Installieren'))
            with patch.object(scope,'application_scope',return_value='machine'):
                plan=provider.prepare(event)
            index=plan.command.index('--scope');self.assertEqual(plan.command[index+1],'machine')
            provider.probe.return_value=ToolInfo(kind,True,'1.0.0','C:/Synthetic/tool.exe',available='9.9.9',action='Aktualisieren',scope='user')
            with patch.object(scope,'application_scope',return_value='machine'):
                plan=provider.prepare(event)
            self.assertEqual(plan.command[plan.command.index('--scope')+1],'user')
    def test_inno_source_offers_both_modes_blocks_opposite_and_keeps_data_outside_program_files(self):
        source=(Path(__file__).parents[1]/'packaging/installer.iss').read_text(encoding='utf-8-sig')
        self.assertIn('PrivilegesRequired=lowest',source)
        self.assertIn('PrivilegesRequiredOverridesAllowed=dialog',source)
        self.assertIn('DefaultDirName={autopf}',source)
        self.assertIn('if IsAdminInstallMode then OtherRoot := HKCU64 else OtherRoot := HKLM64',source)
        guard=source.split('function PrepareToInstall',1)[1].split('procedure CurStepChanged',1)[0]
        self.assertIn("OppositeInstallation <> ''",guard)
        self.assertIn("Result := CustomMessage('OtherInstallMode');", guard)
        messages = source.split('[CustomMessages]', 1)[1].split('[Tasks]', 1)[0].splitlines()
        self.assertIn(
            'german.OtherInstallMode=Document Search for Synology ist bereits im anderen Installationsmodus vorhanden. '
            'Diese Installation zuerst über Windows deinstallieren und danach das Setup erneut starten. '
            'Persönliche Einstellungen und Daten im Benutzerprofil bleiben erhalten. '
            'Es wird keine zweite Installation angelegt.',
            messages,
        )
        self.assertIn(
            'english.OtherInstallMode=Document Search for Synology is already installed in the other installation mode. '
            'First uninstall that installation through Windows, then run Setup again. '
            'Your settings and data in your user profile are kept. Setup will not create a second installation.',
            messages,
        )
        self.assertIn('installation.json',source)
        for private in ('settings.json','search-history.json','saved-searches.json','pdf-audit.sqlite'):
            self.assertNotIn(private,source)
