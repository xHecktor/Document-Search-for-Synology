"""German texts of the UI kit stay unchanged when the kit moves to English source texts (task 43 B1).

``kit_texts()`` builds each kit element offscreen and collects its user-visible texts: window titles,
labels, tooltips, accessible names and menu entries. ``GERMAN`` was recorded on ``main`` before the
conversion. In German the texts must stay identical; in the pseudo language each one must come from
the catalog (in brackets); without a catalog they are English.
"""

import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication, QMenu, QTableView, QWidget

from document_search import i18n
from document_search.ui import kit
from document_search.ui.kit import decision, file_icons, layout, table, tokens, views, widgets


def menu_entries(module, open_menu):
    """Texts of a context menu without showing it."""
    seen = []

    class Recording(QMenu):
        def exec(self, *args, **kwargs):
            seen.extend(action.text() for action in self.actions() if action.text())

    with patch.object(module, "QMenu", Recording):
        open_menu()
    return seen


def kit_texts():
    texts = {}
    holder = QWidget()

    dialog = decision.DecisionDialog("Titel", "Text", holder)
    texts["decision.accept"] = dialog.accept_button.text()
    texts["decision.reject"] = dialog.reject_button.text()
    section = dialog.section("Abschnitt")
    details = section.details("Dateien", ["a", "b"])
    texts["decision.details"] = details.title_label.text()

    part = layout.Section("Filter", holder, collapsible=True, checkable=True)
    texts["section.toggle"] = part.toggle.accessibleName()
    texts["section.check"] = part.head_check.accessibleName()
    part.set_title("Orte")
    texts["section.toggle_renamed"] = part.toggle.accessibleName()

    helper = layout.HelpList(holder)
    helper.add_row("a OR b", "eines von beiden", action=lambda: None)
    texts["help.insert"] = helper.findChildren(widgets.IconButton)[-1].accessibleName()

    texts["step_badge"] = layout._StepBadge(3, holder).accessibleName()
    splitter = layout.Splitter(Qt.Orientation.Horizontal, holder)
    splitter.addWidget(QWidget())
    splitter.addWidget(QWidget())
    texts["splitter"] = splitter.handle(1).accessibleName()
    banner = layout.Banner("info", "Hinweis", holder, closable=True)
    texts["banner.close"] = banner.close_button.accessibleName()

    view = QTableView(holder)
    columns = table.ColumnLayout(view, 0)
    texts["table.menu"] = " | ".join(menu_entries(table, lambda: columns._menu(QPoint(0, 0))))

    texts["steps"] = views.StepList(["Eins", "Zwei"], holder).accessibleName()
    start = views.StartScreen("Programm", "1.0", steps=3)
    texts["start.title"] = start.windowTitle()
    start._started = start._now() - 12
    start._index = 2
    start._paint_progress()
    texts["start.counter"] = start.counter.text()
    start._index = 0
    start._paint_progress()
    texts["start.counter_no_step"] = start.counter.text()
    start._last_beat = start._now() - 20
    start._step_started = start._now() - 1
    start._expected = 1.0
    start._tick()
    texts["start.stall"] = start.stall.text()
    start.close()

    chip = widgets.Chip("PDF", holder, removable=True)
    texts["chip.remove"] = chip.remove_button.accessibleName()
    path = widgets.PathLabel(holder)
    path.set_path("/a/b")
    texts["path.menu"] = " | ".join(menu_entries(widgets, lambda: path._menu(QPoint(0, 0))))
    texts["size.unit"] = widgets.SizeField(holder).unit.accessibleName()
    row = widgets.CheckRow("Ordner", holder, expandable=True)
    texts["checkrow.expand"] = row.arrow.accessibleName()
    split = widgets.SplitButton("search", "Öffnen", parent=holder)
    texts["split.arrow"] = split.arrow.accessibleName()
    texts["split.arrow_tip"] = split.arrow.toolTip()
    tag = widgets.AccountTag("erika", "blau", "nas1", holder)
    texts["account_tag"] = tag.accessibleName()
    tag.set_account("erika", "blau")
    texts["account_tag_no_nas"] = tag.accessibleName()
    texts["account_button"] = widgets.AccountButton("erika", "blau", parent=holder).accessibleName()
    colors = widgets.ColorChoice("gruen", holder)
    texts["color_choice"] = colors.accessibleName()
    rating = widgets.Rating(3, holder)
    texts["rating.name"] = rating.accessibleName()
    texts["rating.tip"] = rating.toolTip()
    texts["rating.none"] = widgets.Rating(0, holder).toolTip()
    texts["search.changed_tip"] = widgets.SearchField.changed_tip("Rechung")
    texts["wordline.label"] = widgets.WordLine(parent=holder).label.text()

    for kind in file_icons.KINDS:
        texts[f"file_kind.{kind}"] = file_icons.kind_label(kind)
    for key in tokens.ACCOUNT_COLOR_KEYS:
        texts[f"account_color.{key}"] = tokens.account_color_name(key)
    holder.deleteLater()
    return texts


# Recorded on main (249909e1) before the conversion.
GERMAN = {
    "decision.accept": "OK",
    "decision.reject": "Abbrechen",
    "decision.details": "Dateien (2)",
    "section.toggle": "Filter ein- oder ausklappen",
    "section.check": "Filter: alle wählen",
    "section.toggle_renamed": "Orte ein- oder ausklappen",
    "help.insert": "Einfügen: a OR b",
    "step_badge": "Schritt 3",
    "splitter": "Bereichsgröße ändern; Pfeiltasten verwenden",
    "banner.close": "Hinweis schließen",
    "table.menu": "Spaltenbreiten zurücksetzen",
    "steps": "Schritte",
    "start.title": "Programm wird gestartet",
    "start.counter": "Schritt 2 von 3 · 12 s",
    "start.counter_no_step": "12 s",
    "start.stall": "Keine Rückmeldung seit 20 s; das Programm hängt möglicherweise.",
    "chip.remove": "PDF entfernen",
    "path.menu": "Pfad kopieren",
    "size.unit": "Einheit",
    "checkrow.expand": "Ordner aufklappen",
    "split.arrow": "Weitere Wege: Öffnen",
    "split.arrow_tip": "Weitere Wege: Öffnen",
    "account_tag": "Konto erika auf nas1",
    "account_tag_no_nas": "Konto erika",
    "account_button": "Konto erika",
    "color_choice": "Kontofarbe",
    "rating.name": "Bewertung: 3 von 5",
    "rating.tip": "3 von 5 Sternen",
    "rating.none": "Keine Bewertung",
    "search.changed_tip": "getippt: „Rechung“ · Strg+Z oder Klick: zurück",
    "wordline.label": "Gesucht wird:",
    "file_kind.pdf": "PDF",
    "file_kind.word": "Textdokument",
    "file_kind.sheet": "Tabelle",
    "file_kind.slides": "Präsentation",
    "file_kind.text": "Text",
    "file_kind.image": "Bild",
    "file_kind.video": "Video",
    "file_kind.audio": "Audio",
    "file_kind.archive": "Archiv",
    "file_kind.code": "Quelltext",
    "file_kind.web": "Webseite",
    "file_kind.mail": "E-Mail",
    "file_kind.book": "E-Book",
    "file_kind.program": "Programm",
    "file_kind.file": "Datei",
    "file_kind.folder": "Ordner",
    "account_color.blau": "Blau",
    "account_color.gruen": "Grün",
    "account_color.orange": "Orange",
    "account_color.violett": "Violett",
    "account_color.rot": "Rot",
    "account_color.tuerkis": "Türkis",
    "account_color.braun": "Braun",
    "account_color.grau": "Grau",
}


GERMAN_LETTERS = ("\u00e4", "\u00f6", "\u00fc", "\u00c4", "\u00d6", "\u00dc", "\u00df", "\u201e")


class KitTextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def tearDown(self):
        i18n.install_translations(self.app, None)

    def test_german_texts_are_unchanged(self):
        with i18n.using_language(self.app, "de"):
            self.assertEqual(kit_texts(), GERMAN)

    def test_every_text_comes_from_the_catalog(self):
        with i18n.using_language(self.app, "pseudo"):
            texts = kit_texts()
        untranslated = {key: text for key, text in texts.items()
                        if not (text.startswith("[") and text.endswith("]"))}
        self.assertEqual(untranslated, {})

    def test_english_source_texts_have_no_german_left(self):
        i18n.install_translations(self.app, None)
        texts = kit_texts()
        # "Öffnen" is input data of the split button, not a kit text.
        german = {key: text for key, text in texts.items()
                  if any(letter in text.replace("Öffnen", "") for letter in GERMAN_LETTERS)}
        self.assertEqual(german, {})
        self.assertEqual(texts["decision.reject"], "Cancel")
        self.assertEqual(texts["start.counter"], "Step 2 of 3 · 12 s")


if __name__ == "__main__":
    unittest.main()
