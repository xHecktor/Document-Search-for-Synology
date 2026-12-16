"""Messages outside windows of task 43 part B6 in German and English.

Workers and stores keep keys or English source texts; the GUI translates them at display time.
Old German values in existing files and objects are still read.
"""

import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from document_search import i18n
from document_search.auth.states import LEGACY_STATES, state_code
from document_search.errors import ConfigurationError, SearchError
from document_search.search.related_terms import TermsStore
from document_search.ui.main.connection import connection_presentation, session_code


class Language:
    def __init__(self, language):
        self.language = language

    def __enter__(self):
        i18n.install_translations(QApplication.instance(), self.language)

    def __exit__(self, *exc):
        i18n.install_translations(QApplication.instance(), None)


def both(make):
    """Text of ``make()`` in German and without catalog (English source)."""
    with Language("de"):
        german = make()
    return german, make()


class RestBMessagesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_terms_store_errors(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "terms.json"
            # Invented old file with an invalid own word.
            path.write_text(json.dumps({"schema": 2, "own_words": {"x": "zwei Wörter"}}), encoding="utf-8")
            with self.assertRaises(ConfigurationError) as caught:
                TermsStore(path)
            self.assertEqual(both(lambda: str(caught.exception)),
                             ("Ungültige eigene Suchwörter.", "Invalid own search words."))
            path.write_text(json.dumps({"schema": 2, "entries": []}), encoding="utf-8")
            with self.assertRaises(ConfigurationError) as caught:
                TermsStore(path)
            self.assertEqual(both(lambda: str(caught.exception)),
                             ("Ungültige gemerkte Begriffe.", "Invalid remembered terms."))
            store = TermsStore(Path(folder) / "new.json")
            with self.assertRaises(ConfigurationError) as caught:
                store.add_word("zwei Wörter")
            self.assertEqual(both(lambda: str(caught.exception)),
                             ("Bitte ein einzelnes Suchwort eingeben.", "Please enter a single search word."))

    def test_session_states_are_keys_and_old_german_states_are_read(self):
        from document_search.auth.manager import SessionManager

        self.assertEqual(state_code("connected"), "connected")
        self.assertEqual(state_code("unbekannt"), "signed_out")
        for german, key in LEGACY_STATES.items():
            self.assertEqual(session_code(SimpleNamespace(state=german)), key)
        manager = SessionManager.__new__(SessionManager)
        manager.state = "Verbunden"
        self.assertEqual(session_code(manager), "connected")
        self.assertEqual(both(lambda: connection_presentation("connected").text), ("Verbunden", "Connected"))
        self.assertEqual(both(lambda: connection_presentation(session_code(SimpleNamespace(state="Sitzung abgelaufen"))).text),
                         ("Sitzung abgelaufen", "Session expired"))

    def test_rejected_password_is_translated_at_display(self):
        error = SearchError(lambda: __import__("document_search.ui.main.accounts", fromlist=["AccountsTexts"]).AccountsTexts.tr("Password rejected"))
        self.assertEqual(both(lambda: str(error)), ("Kennwort abgelehnt", "Password rejected"))

    def test_failed_tool_proof_stores_the_key(self):
        from document_search.config.settings import Config
        from document_search.external_tools import ToolInfo
        from document_search.tool_proofs import ProofStore
        from document_search.tool_states import status_text

        with tempfile.TemporaryDirectory() as folder:
            store = ProofStore(Path(folder) / "proofs.json")
            store.remember(ToolInfo("tesseract"), Config())
            store.invalidate("tesseract", "Synthetischer Fehler")
            info = ProofStore(store.path).latest()["tesseract"]
            self.assertEqual((info.status, info.state), ("error", "error"))
            self.assertEqual(both(lambda: status_text(info)), ("Fehler", "Error"))
            # Old German value of earlier releases.
            old = SimpleNamespace(status="Fehler", state="")
            self.assertEqual(both(lambda: status_text(old)), ("Fehler", "Error"))

    def test_share_states_are_keys(self):
        from document_search.drive import inventory
        from document_search.ui.storage_mappings import status_text

        self.assertEqual(inventory.VISIBILITY_UNCHECKED, "visibility_unchecked")
        self.assertEqual(both(lambda: status_text(inventory.VISIBILITY_UNCHECKED)),
                         ("Sichtbarkeit nicht geprüft", "Visibility not checked"))

    def test_start_screen_steps(self):
        from document_search import startbild
        from document_search.ui.startbild_fenster import step_text

        self.assertEqual(startbild.TEXTE["laden"], "Loading program parts …")
        self.assertEqual(both(lambda: step_text("laden")), ("Programmteile laden …", "Loading program parts …"))
        self.assertEqual(both(lambda: step_text("uebernehmen")),
                         ("Einstellungen übernehmen …", "Taking over settings …"))
        self.assertIsNone(step_text("Alter Schritttext"))

    def test_photo_map_page_texts(self):
        from document_search.ui.photo_map import web_texts

        self.assertEqual(both(lambda: web_texts()["fit"]), ("Alle zeigen", "Show all"))
        self.assertEqual(both(lambda: web_texts()["crop"]), ("Nur Ausschnitt", "Visible area only"))

    def test_api_diagnosis_states_are_keys(self):
        from document_search.api_diagnostics import catalog, reports
        from document_search.api_diagnostics.filter_validation import NOT_VERIFIED

        self.assertEqual(catalog.DOCUMENTED_UNTESTED, "documented_untested")
        self.assertEqual(catalog.EXPERIMENTALLY_CONFIRMED, "experimentally_confirmed")
        self.assertEqual((reports.CONFIRMED_RESULT, reports.NOT_TESTED), ("confirmed", "not_tested"))
        self.assertEqual(NOT_VERIFIED, "not_verified")


if __name__ == "__main__":
    unittest.main()
