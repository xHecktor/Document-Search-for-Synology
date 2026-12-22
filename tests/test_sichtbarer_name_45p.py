"""Auftrag 45 P6: sichtbarer Name „Document Search for Synology“, interne Kennungen unverändert."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
NEW = "Document Search for Synology"
OLD = "Synology Document Search"


class VisibleNameTests(unittest.TestCase):
    def test_installer_shows_new_name_and_keeps_identity(self):
        text = (ROOT / "packaging/installer.iss").read_text(encoding="utf-8-sig")
        self.assertIn(f"AppName={NEW}\n", text)
        self.assertIn(f"Name: {{autoprograms}}\\{NEW};", text)
        self.assertIn(f"Name: {{autodesktop}}\\{NEW};", text)
        runs = text.split("[Run]", 1)[1].split("[Code]", 1)[0]
        self.assertIn("Description: {cm:LaunchApplication};", runs)
        messages = text.split("[CustomMessages]", 1)[1].split("[Tasks]", 1)[0].splitlines()
        self.assertIn(f"german.LaunchApplication={NEW} starten", messages)
        self.assertIn(f"english.LaunchApplication=Launch {NEW}", messages)
        # Interne Kennungen: AppId, Installationsordner, Programmdatei, Setup-Sperre.
        self.assertIn("AppId={{C370682C-27CD-4B9F-A625-BC0FB6EE7C72}", text)
        self.assertIn(f"DefaultDirName={{autopf}}\\{OLD}", text)
        self.assertIn("SetupMutex=SynologyDocumentSearchSetup", text)
        self.assertIn("{app}\\SynologyDocumentSearch.exe", text)
        # Alte Startmenü-Verknüpfung wird ersetzt, die alte Desktop-Verknüpfung nur mit neuer Desktop-Verknüpfung.
        self.assertIn(f'Type: files; Name: "{{autoprograms}}\\{OLD}.lnk"', text)
        self.assertRegex(text, re.escape(f'Type: files; Name: "{{autodesktop}}\\{OLD}.lnk"; Tasks: desktopicon'))

    def test_window_titles_about_and_start_screen_use_new_name(self):
        for path, needle in (
            ("document_search/ui/main_window.py", f'MainWindowTexts.tr("{NEW} %1")'),
            ("document_search/ui/dialogs.py", f"Settings · %1\").replace('%1', '{NEW}')"),
            ("document_search/ui/setup_assistant.py", f"Setup guide · %1\").replace('%1', '{NEW}')"),
            ("document_search/ui/setup_overview.py", f"Setup guide · %1\").replace('%1', '{NEW}')"),
            ("document_search/ui/navigation.py", f'AboutTexts.tr("About {NEW}")'),
            ("document_search/ui/startbild_fenster.py", f"PRODUCT = '{NEW}'"),
            ("document_search/updates.py", f"'{NEW}.lnk'"),
            ("scripts/build_windows.py", f"StringStruct('ProductName','{NEW}')"),
        ):
            with self.subTest(path=path):
                text = (ROOT / path).read_text(encoding="utf-8")
                self.assertIn(needle, text)
                self.assertNotIn(f"'{OLD}'", text.replace(f"'{OLD}.lnk'", ""))

    def test_internal_identifiers_stay(self):
        credentials = (ROOT / "document_search/auth/credentials.py").read_text(encoding="utf-8")
        self.assertIn(f'user="{OLD}"', credentials)
        build = (ROOT / "scripts/build_windows.py").read_text(encoding="utf-8")
        self.assertIn("SynologyDocumentSearch", build)


if __name__ == "__main__":
    unittest.main()
