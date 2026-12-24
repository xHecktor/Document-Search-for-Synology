"""The two pilot dialogs share the runtime catalog used by the app launcher."""

from collections import Counter
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import PySide6
from PySide6.QtCore import QCoreApplication, QLocale
from PySide6.QtWidgets import QApplication

from document_search import i18n
from document_search.config.settings import Config, SettingsStore
from document_search.ui.message_dialog import StandardButton
from document_search.ui.navigation import about_dialog
from document_search.ui.testlauf_consent import consent_dialog


ROOT = Path(__file__).resolve().parents[1]
PLACEHOLDER = re.compile(r"%L?(?:[1-9]\d*|n)")
ENDING = re.compile(r"[.?!…:;]+$")


def catalog_messages(path):
    return {
        (context.findtext("name"), message.findtext("source"), message.findtext("comment", "")): message
        for context in ET.parse(path).findall("context")
        for message in context.findall("message")
    }


class TranslationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.catalogs = Path(folder.name)
        (self.catalogs / "de.ts").write_bytes((i18n.TRANSLATIONS / "de.ts").read_bytes())
        patcher = patch.object(i18n, "TRANSLATIONS", self.catalogs)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(i18n.install_translations, self.app, "en")

    def test_automatic_language_follows_ui_locale_and_falls_back_to_english(self):
        for preference, region, expected in (
            ("auto", "de_CH", "de"), ("auto", "en_GB", "en"), ("auto", "fr_FR", "en"),
            ("en", "de_DE", "en"), ("de", "en_US", "de"),
        ):
            with self.subTest(preference=preference, region=region):
                self.assertEqual(i18n.resolve_language(preference, locale=QLocale(region)), expected)

    def test_settings_default_to_automatic_and_keep_the_selected_language(self):
        path = self.catalogs / "settings.json"
        path.write_text("{}", encoding="utf-8")
        store = SettingsStore(path)
        self.assertEqual(store.load().ui_language, "auto")
        store.save(Config(ui_language="de"))
        self.assertEqual(store.load().ui_language, "de")

    def test_language_setting_is_visible_and_follows_windows_by_default(self):
        self.assertTrue(i18n.LANGUAGE_SETTING_VISIBLE)
        for locale, language in (("en_US", "en"), ("de_DE", "de"), ("de_AT", "de"), ("fr_FR", "en")):
            with self.subTest(locale=locale):
                self.assertEqual(i18n.application_language("auto", locale=QLocale(locale)), language)
        self.assertEqual(i18n.application_language("de", locale=QLocale("en_US")), "de")
        self.assertEqual(i18n.application_language("en", locale=QLocale("de_DE")), "en")
        with patch.object(i18n, "LANGUAGE_SETTING_VISIBLE", False):
            self.assertEqual(i18n.application_language("en", locale=QLocale("en_US")), "de")

    def test_missing_and_stale_catalogs_are_compiled_but_warm_start_reuses_the_file(self):
        source = self.catalogs / "de.ts"
        target = self.catalogs / "de.qm"
        with patch.object(i18n.console_process, "run", wraps=i18n.console_process.run) as invoke:
            i18n.compile_catalog(source, target)
            self.assertTrue(target.is_file())
            i18n.compile_catalog(source, target)
            invoke.assert_called_once()
            os.utime(target, (0, 0))
            i18n.compile_catalog(source, target)
            self.assertEqual(invoke.call_count, 2)

    def test_german_catalog_matches_extracted_messages_and_preserves_their_forms(self):
        source_list = self.catalogs / "sources.txt"
        files = [ROOT / "main.py"]
        for pattern in ("*.py", "*.qml"):
            files.extend(sorted((ROOT / "document_search").rglob(pattern)))
        source_list.write_text("\n".join(path.as_posix() for path in files), encoding="utf-8")
        extracted = self.catalogs / "extracted.ts"
        executable = Path(PySide6.__file__).resolve().with_name("lupdate.exe" if os.name == "nt" else "lupdate")
        result = subprocess.run(
            [str(executable), f"@{source_list}", "-locations", "none", "-ts", str(extracted)],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        expected = catalog_messages(extracted)
        actual = catalog_messages(self.catalogs / "de.ts")
        self.assertEqual(actual.keys(), expected.keys())
        for key, message in actual.items():
            with self.subTest(message=key):
                _, source, _ = key
                self.assertEqual(message.get("numerus"), expected[key].get("numerus"))
                translation = message.find("translation")
                self.assertIsNotNone(translation)
                self.assertIsNone(translation.get("type"))
                forms = translation.findall("numerusform")
                self.assertEqual(len(forms), 2 if message.get("numerus") == "yes" else 0)
                for form in forms or [translation]:
                    text = form.text or ""
                    self.assertTrue(text.strip())
                    self.assertEqual(Counter(PLACEHOLDER.findall(source)), Counter(PLACEHOLDER.findall(text)))
                    self.assertEqual(ENDING.findall(source.rstrip()), ENDING.findall(text.rstrip()))

    def test_dialog_ids_and_german_catalog_round_trip_with_english_fallback(self):
        region = QLocale.system().name()
        i18n.install_translations(self.app, "de")
        self.assertEqual(QLocale.system().name(), region)
        consent = consent_dialog()
        about = about_dialog()
        self.assertEqual(consent.objectName(), "testRunConsentDialog")
        self.assertEqual(set(consent.buttons), {StandardButton.Yes, StandardButton.No})
        self.assertEqual(consent.chosen, StandardButton.No)
        self.assertEqual(about.objectName(), "aboutDialog")
        self.assertEqual(set(about.buttons), {StandardButton.Ok})
        self.assertEqual(consent.windowTitle(), "Testlauf zulassen?")
        self.assertEqual(about.windowTitle(), "Über Document Search for Synology")
        self.assertEqual(QCoreApplication.translate("QPlatformTheme", "Cancel"), "Abbrechen")
        self.assertEqual(QCoreApplication.translate("Unknown", "English source"), "English source")
        i18n.install_translations(self.app, "en")
        self.assertEqual(consent_dialog().windowTitle(), "Allow test run?")
        self.assertEqual(about_dialog().windowTitle(), "About Document Search for Synology")

    def test_pseudolanguage_preserves_qt_placeholders_and_plural_substitution(self):
        path = self.catalogs / "de.ts"
        tree = ET.parse(path)
        context = ET.SubElement(tree.getroot(), "context")
        ET.SubElement(context, "name").text = "ProbeTexts"
        message = ET.SubElement(context, "message", numerus="yes")
        ET.SubElement(message, "source").text = "%n file(s) in %1"
        translation = ET.SubElement(message, "translation")
        ET.SubElement(translation, "numerusform").text = "%n Datei in %1"
        ET.SubElement(translation, "numerusform").text = "%n Dateien in %1"
        tree.write(path, encoding="utf-8")
        i18n.install_translations(self.app, "de")
        with i18n.using_language(self.app, "pseudo"):
            for count in (1, 21):
                text = QCoreApplication.translate("ProbeTexts", "%n file(s) in %1", "", count)
                self.assertTrue(text.startswith(f"[{count} ") and text.endswith("%1]"), text)
            self.assertEqual(QCoreApplication.translate("Unknown", "English source"), "English source")
        self.assertEqual(QCoreApplication.translate("ProbeTexts", "%n file(s) in %1", "", 1), "1 Datei in %1")

    def test_acceptance_actions_match_german_and_find_no_pseudo_layout_defects(self):
        from document_search.testlauf_44_43_a import WINDOWS, window_step

        for name in WINDOWS:
            for action in ("sprachpruefung", "textvergleich"):
                with self.subTest(window=name, action=action):
                    runner = SimpleNamespace(extra={}, window=None, surface_dialogs=set())
                    window_step(runner, {"aktion": action, "fenster": name})
                    self.assertEqual(runner.extra["fenster"], name)

    def test_probe_actions_and_language_override_can_be_used_in_a_plan(self):
        from document_search.errors import ConfigurationError
        from document_search.testlauf import validate_plan

        steps = [{"aktion": "sprachpruefung", "fenster": "ueber"}, {"aktion": "sprachneustart", "sprache": "en"}]
        self.assertEqual(validate_plan({"sprache": "pseudo", "schritte": steps})["sprache"], "pseudo")
        with self.assertRaises(ConfigurationError):
            validate_plan([{"aktion": "textvergleich", "fenster": "unknown"}])
