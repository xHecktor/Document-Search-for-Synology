"""Auftrag 45 P5: „Diagnose teilen“ bereinigt standardmäßig; vollständig nur nach Wahl."""
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog

from document_search.api_diagnostics.privacy import share_text
from document_search.testlauf_45_p import INVENTED, PLACEHOLDERS, invented_errors
from document_search.testlauf_validation import validate_extended
from document_search.ui.kit import CheckBox, StatusLine, TableWidget
from document_search.ui.settings_diagnosis import friendly_error, share_diagnosis


class ShareTextTests(unittest.TestCase):
    def test_default_replaces_paths_files_hosts_users_and_search_words(self):
        text = "\n".join((
            r"Datei C:\Users\example\Beispielordner\Muster Rechnung.pdf fehlt.",
            r"Freigabe \\nas-test.example\home\Beispiel\Gartenplan.docx, Ordner /Beispiel/Archiv/Garten",
            "Anhang Musterliste.xlsx auf nas-test.example (192.0.2.44) über https://nas-test.example:5001/x",
            "Konto erika@example.com: Suche „Urlaub Beispielland“ von erika, Wort Zorbel",
            "SYNO.FileStation.Search entry.cgi · 3 × (HTTP 404)",
        ))
        cleaned = share_text(text, users=["erika"], words=["Zorbel"], hosts=["nas-test.example"])
        for value in (*INVENTED.values(), "erika", "Zorbel", "Gartenplan", "Users"):
            self.assertNotIn(value.casefold(), cleaned.casefold())
        for mark in (*PLACEHOLDERS, "[Benutzer]", "[Suchwort]"):
            self.assertIn(mark, cleaned)
        self.assertIn("SYNO.FileStation.Search entry.cgi · 3 × (HTTP 404)", cleaned)

    def test_full_keeps_text_but_never_credentials(self):
        text = r"C:\Users\example\Muster.pdf passwort=geheimexample token: abcexample"
        full = share_text(text, full=True)
        self.assertIn(r"C:\Users\example\Muster.pdf", full)
        self.assertNotIn("geheimexample", full)
        self.assertNotIn("abcexample", full)

    def test_placeholders_are_not_replaced_again(self):
        self.assertEqual(share_text("/Pfad/Datei", words=["Pfad", "Datei"]), "[Pfad]")
        self.assertEqual(share_text("Pfad fehlt", words=["Pfad"]), "[Suchwort] fehlt")


class ShareButtonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def dialog(self):
        dialog = QDialog()
        self.addCleanup(dialog.deleteLater)
        dialog.config = type("Config", (), {"username": "erika", "dsm_url": "https://nas-test.example:5001", "accounts": ()})()
        dialog.diagnosis_states = {"connection": StatusLine("ready", "Connected", "nas-test.example")}
        dialog.errors_table = TableWidget(0, 3, fill=2)
        rows = [friendly_error(dict(entry, stamp="11.12. 10:00", count=1)) for entry in invented_errors("erika")]
        dialog.errors_table.setRowCount(len(rows))
        from PySide6.QtWidgets import QTableWidgetItem
        for row, values in enumerate(rows):
            for col, value in enumerate(values):
                dialog.errors_table.setItem(row, col, QTableWidgetItem(str(value)))
        dialog.diagnosis_share_full = CheckBox("Vollständig teilen")
        return dialog

    def test_share_is_cleaned_by_default_and_full_only_once_by_choice(self):
        dialog = self.dialog()
        clipboard = QApplication.clipboard()
        with patch.dict(os.environ, {"USERNAME": "erika"}):
            cleaned = share_diagnosis(dialog)
        self.assertEqual(clipboard.text(), cleaned)
        self.assertTrue(cleaned.startswith("App version: "))
        for value in (*INVENTED.values(), "erika"):
            self.assertNotIn(value.casefold(), cleaned.casefold())
        for mark in PLACEHOLDERS:
            self.assertIn(mark, cleaned)
        dialog.diagnosis_share_full.setChecked(True)
        full = share_diagnosis(dialog)
        self.assertIn(INVENTED["pfad"], full)
        self.assertFalse(dialog.diagnosis_share_full.isChecked())
        self.assertNotIn(INVENTED["pfad"], share_diagnosis(dialog))


class TestRunWiringTests(unittest.TestCase):
    def test_step_is_allowed_dispatched_and_documented(self):
        validate_extended({"aktion": "diagnose_teilen"})
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "document_search", "testlauf_actions.py"), encoding="utf-8") as handle:
            self.assertIn("'diagnose_teilen'", handle.read())
        with open(os.path.join(root, "docs", "testlauf.md"), encoding="utf-8") as handle:
            self.assertIn("`diagnose_teilen`", handle.read())


if __name__ == "__main__":
    unittest.main()
