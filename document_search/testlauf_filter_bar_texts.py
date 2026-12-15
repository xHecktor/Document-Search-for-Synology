"""Synthetic filter-bar states shared by the test suite and Testlauf.

The filter bar is the result-filter sidebar, the active result-filter chips
above the table, the search-filter chips with their field picker and the
context menus of facets and chips. Every value is invented: the main window
runs on the demo service with temporary settings and no NAS. The snapshot
shows no modal window; context menus are built and captured without exec().
"""

import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from PySide6.QtCore import QPoint, QRect, QSettings
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QMenu

from .i18n import dates_as_in
from .config.settings import Config, SettingsStore
from .search.models import SearchHit, SearchPage
from .search.service import SearchResults
from .testlauf_main_window_texts import SnapshotToolCatalog, _wait_for
from .testlauf_wait import wait_ms
from .text_snapshot import normalized as widget_texts_normalized, widget_texts
from .ui.demo import DemoService
from .ui.main_window import MainWindow
from .ui.result_paint_metrics import unmeasured_views
from .ui.theme import apply_application_style


BASELINE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "texte_de" / "filterleiste.json"
SIZE = (1400, 850)
_DIGITS = re.compile(r"\d+")


def _hit(path, extension="", *, size=1024, source="name", folder=False, owner=""):
    name = path.rsplit("/", 1)[-1]
    metadata = (("Besitzer", owner),) if owner else ()
    return SearchHit(name, path, "", folder, extension, None if folder else size,
                     "2024-01-01 12:00", match_source=source, metadata=metadata)


ROWS = (
    _hit("/synthetic/synthetic.pdf", "pdf", source="name", owner="tester"),
    _hit("/synthetic/synthetic.docx", "docx", source="content", owner="tester"),
    _hit("/synthetic/archive/synthetic.odt", "odt", source="both", owner="example"),
    _hit("/synthetic/archive/synthetic.txt", "txt", source="content"),
    _hit("/synthetic/synthetic.xlsx", "xlsx", source="name"),
    _hit("/synthetic/synthetic.csv", "csv", source="unknown"),
    _hit("/example/synthetic.pptx", "pptx", source="name"),
    _hit("/example/synthetic.jpg", "jpg", source="name"),
    _hit("/example/synthetic.png", "png", source="content"),
    _hit("/example/synthetic.mp3", "mp3", source="name"),
    _hit("/example/synthetic.mp4", "mp4", source="name"),
    *(_hit(f"/example/synthetic.{ending}", ending, source="name")
      for ending in ("xyz", "abc", "dat", "bak", "tmp", "log", "ini", "cfg", "bin")),
    _hit("/example/#recycle/synthetic.pdf", "pdf", source="name"),
    _hit("/synthetic/archive", folder=True),
)

# NAS conditions behind the search-filter chips; the second is an OR group.
CONDITIONS = (
    dict(field="SYNOMDExtension", operator="exact", value="pdf", end=""),
    dict(group=[dict(field="SYNOMDExtension", operator="exact", value="docx", end=""),
                dict(field="SYNOMDExtension", operator="exact", value="odt", end="")]),
    dict(field="SYNOMDAuthors", operator="contains", value="tester", end=""),
)
# The refuted aperture comparison carries a warning marker in the real application.
WARNING_CONDITION = dict(field="SYNOMDAperture", operator="exact", value="2", end="")
MANY_CONDITIONS = CONDITIONS + tuple(
    dict(field="SYNOMDAuthors", operator="contains", value=f"tester {number}", end="")
    for number in range(1, 31)
)
# The invented operator note of the unverified chip.
SAMPLE_NOTE = "Synthetic note"


class FilterBarService(DemoService):
    """Answer every search with the invented rows, or with none for ``absent``."""

    def search(self, keyword, mode, offset, cancelled, *, size=None, **options):
        rows = () if keyword == "absent" else ROWS
        size = self.config.page_size if size is None else size
        page = rows[offset:offset + size]
        return SearchResults(SearchPage(page, len(rows), offset, size), (None,) * len(page), keyword, mode)


def german_reference():
    return json.loads(BASELINE.read_text(encoding="utf-8"))


def _menu(actions):
    menu = QMenu()
    for label, enabled, _ in actions:
        menu.addAction(label).setEnabled(enabled)
    return menu


def filter_bar_texts(*, inspect=None):
    """Capture the filter bar in its main states using the demo service and no NAS."""
    app = QApplication.instance() or QApplication([])
    apply_application_style(app)
    states = {}
    # Count labels reserve their size when they are created, so the snapshot font
    # must be the application font before the window exists (Windows defaults differ).
    previous_font = app.font()
    app.setFont(QFont("Sans Serif", 10))
    try:
        # Dates follow the region; the references were recorded with German dates.
        with dates_as_in("de_DE"):
            _capture_filter_bar(app, states, inspect)
    finally:
        app.setFont(previous_font)
    return states


def _capture_filter_bar(app, states, inspect):
    from .ui.main.search_name_spellings import running_caption

    with TemporaryDirectory() as directory:
        folder = Path(directory)
        config = Config(dsm_url="https://nas.example.invalid", username="tester",
                        history_enabled=False, spelling_enabled=False, page_size=50)
        layout = QSettings(str(folder / "layout.ini"), QSettings.Format.IniFormat)
        layout.setValue("preview_visible", False)
        service = FilterBarService(config)
        with unmeasured_views():
            window = MainWindow(config, SettingsStore(folder / "settings.json"), service=service,
                                demo=True, layout_settings=layout, tool_catalog=SnapshotToolCatalog(),
                                initial_screen_area=QRect(0, 0, 800, 800))
        window.setFont(QFont("Sans Serif", 10))
        panel = window.filters
        chip_bar = window.chip_bar
        pane = panel.pane_header.parentWidget()
        replacements = ((directory, "[path]"),)

        def texts(name, part, root):
            if inspect is not None:
                inspect(f"{name}/{part}", root)
            return {f"{part}/{key}": value
                    for key, value in widget_texts(root, replacements=replacements).items()}

        facet_timer = window.filters_part.facet_timer

        def settle():
            # Filter changes commit after 120 ms, typed endings after 400 ms and facet
            # counts refresh at most every 500 ms; wait until none of them is pending.
            timers = (window.filter_timer, panel.extension_timer, facet_timer)
            _wait_for(lambda: not any(timer.isActive() for timer in timers) and not window.jobs, "facets")
            wait_ms(0)

        roots = dict(pane=pane, active=panel.active_bar, search_filters=chip_bar, picker=chip_bar.field_menu)

        def capture(name, parts=("pane", "active"), *, menu=None, only=None):
            """Record the named parts of the filter bar; hidden parts contribute nothing.

            ``only`` keeps the keys it accepts and makes their digits platform-neutral.
            """
            settle()
            # Collapsible sections and the chip rows settle in queued layout passes.
            wait_ms(25)
            result = {}
            for part in parts:
                if roots[part].isVisible():
                    result.update(texts(name, part, roots[part]))
            if menu is not None:
                menu.popup(window.mapToGlobal(QPoint(40, 40)))
                try:
                    result.update(texts(name, "menu", menu))
                finally:
                    menu.hide()
                    menu.deleteLater()
            if only is not None:
                result = {key: _DIGITS.sub("[n]", value) for key, value in result.items() if only(key)}
            if not result:
                raise AssertionError(f"No visible text captured: {name}")
            states[name] = result

        def search(word):
            window.search_input.setText(word)
            window.start_search()
            # The spelling searches run in their own lane after the first page; until they end the
            # filter bar shows the section "spelling" for a time that depends on the platform.
            _wait_for(lambda: not window.jobs and not window.search_running()
                      and not window.search_flow_part.related.spellings_pending(), word)
            wait_ms(0)

        def sections(expanded):
            for section in (panel.types_section, panel.storage_section, panel.source_section,
                            panel.availability_section, panel.extra):
                section.set_expanded(expanded)

        def conditions(items):
            window.nas_filters.set_conditions(items)
            window.prepare_query()
            wait_ms(0)

        try:
            window.setFixedSize(*SIZE)
            window.show()
            window.filter_button.setChecked(True)
            capture("before_search", ("pane", "active", "search_filters"))

            search("absent")
            capture("no_results", ("pane", "active", "search_filters"))

            search("synthetic")
            if window.model.rowCount() != len(ROWS):
                raise AssertionError("The demo search did not load every invented result")
            capture("results", ("pane", "active", "search_filters"))

            sections(False)
            capture("facets_collapsed")

            sections(True)
            for key in ("documents", "images", "other"):
                panel.categories.toggles[key].click()
            panel.categories.more.click()
            settle()
            # The demo results contain no photos; present the count the search summary reports.
            panel.set_photos_present(True, 2)
            capture("facets_expanded")
            panel.extension_groups["other"].search.setText("abc")
            capture("facet_search")
            panel.extension_groups["other"].search.clear()
            panel.set_search_accounts(("first", "second"))
            capture("accounts")
            panel.set_search_accounts(())

            panel.extension_choices.checkboxes["pdf"].click()
            panel.categories.checkboxes["tables"].click()
            panel.shares.checkboxes["synthetic"].click()
            panel.match_source.checkboxes["content"].click()
            panel.owner_choices.checkboxes["tester"].click()
            capture("selection")

            menu = QMenu()
            panel.categories.adopt_action("documents", menu)
            panel.extension_groups["documents"].adopt_action("pdf", menu)
            capture("facet_menu", (), menu=menu)

            panel.restore(panel.current.__class__(
                text="absent", name_any="synthetic", min_bytes=1024, max_bytes=1048576,
                date_from="2020-01-01", original_only=True, exclude_recycle=False,
                availability=("local",)))
            capture("filter_without_matches")

            panel.reset_button.click()
            capture("reset")

            conditions(CONDITIONS)
            capture("search_chips", ("search_filters",))
            chip_bar.toggle_selection(chip_bar.chips[0])
            capture("search_chips_marked_one", ("search_filters",))
            capture("chip_menu_one", (), menu=_menu(chip_bar.menu_actions(chip_bar.chips[0])))
            chip_bar.toggle_selection(chip_bar.chips[2])
            capture("search_chips_marked", ("search_filters",))
            capture("chip_menu", (), menu=_menu(chip_bar.menu_actions(chip_bar.chips[0])))
            capture("group_menu", (), menu=_menu(chip_bar.menu_actions(chip_bar.chips[1])))
            chip_bar.clear_selection()

            conditions((WARNING_CONDITION,))
            capture("search_chip_warning", ("search_filters",))
            # No operator is unconfirmed in the shipped status table; mark one as the summary would.
            chip_bar.set_items(list(chip_bar.chips[0].item for _ in (0,)),
                               {("criterion", 0): ("open", SAMPLE_NOTE)})
            capture("search_chip_unchecked", ("search_filters",))

            conditions(MANY_CONDITIONS)
            if not chip_bar.expand_button.isVisible():
                raise AssertionError("The search-filter chips did not overflow")
            # How many chips fit before the overflow button depends on the font metrics of the
            # platform; the overflow state records the button with a neutral count only.
            capture("search_chips_overflow", ("search_filters",), only=lambda key: "/ButtonRow/" in key)
            chip_bar.expand_button.click()
            for chip in chip_bar.chips[:10]:
                chip_bar.toggle_selection(chip)
            capture("search_chips_expanded", ("search_filters",))
            chip_bar.clear_selection()
            chip_bar.expand_button.click()
            conditions(())

            chip_bar.open_picker()
            capture("filter_picker", ("picker",))
            chip_bar.field_menu.search.setText("ordner")
            capture("filter_picker_synonym", ("picker",))
            chip_bar.field_menu.search.setText("zzz")
            capture("filter_picker_empty", ("picker",))
            chip_bar.field_menu.hide()

            panel.restore(panel.current.__class__(text="synthetic"))
            search("absent")
            capture("no_results_with_filter", ("pane", "active", "search_filters"))

            # Section "spelling" of the filter bar, as the spelling searches show it.
            panel.restore(panel.current.__class__())
            search("synthetic")
            panel.show_spellings(running_caption(), {})
            capture("spellings_running", ("pane",))
            panel.show_spellings("", spelling_counts())
            capture("spellings_found", ("pane",))
            panel.show_spellings(None, {})
        finally:
            chip_bar.field_menu.hide()
            window.close()
            _wait_for(lambda: getattr(window, "_close_ready", False), "close")
            window.deleteLater()
            wait_ms(0)
    return states


def spelling_counts():
    """Invented counts as ``spelling_counts`` of the main window reports them after both spelling searches."""
    from .search.content_spellings import SPLIT, spelled_art
    from .ui.results_filter_proxy import CONTENT_PREFIX
    from .ui.spelling_filters import AS_SEARCHED

    content = {CONTENT_PREFIX + SPLIT: 2, CONTENT_PREFIX + spelled_art("ä"): 1}
    return dict(plain={AS_SEARCHED: 3}, name={"synthetik": 2, "sinthetic": 1}, inhalt=content,
                order=dict(inhalt=list(content)))


def measured_filter_bar():
    from .testlauf_44_43_a import measure_snapshot

    return measure_snapshot(filter_bar_texts, pseudo_defects)


# Invented values the snapshot types or receives, and internal keys that the
# facet rows show as tooltips; none of them is interface text.
SAMPLE_VALUES = frozenset({
    "synthetic", "example", "tester", "synthetik", "sinthetic", "first", "second", "abc", "ordner", "zzz", "absent",
    "2020-01-01", "KB", "MB", "GB",
})
_NUMBER = re.compile(r"[\d.,/]+(?: (?:Bytes|KB|MB|GB))?")
_BRACKETED = re.compile(r"\[[^\[\]]*\]")


def foreign_texts():
    """Texts the filter bar shows from modules outside this part, in the current language.

    "Photos" is the title of the photo filters; the folder tree names its toggles itself.
    They stay German until their own part converts them. Field names and condition texts
    come from the catalog since task 43 D1.
    """
    texts = {"Photos", SAMPLE_NOTE}
    texts |= {f"Unterordner von {share} aufklappen; setzt keinen Filter" for share in ("synthetic", "example")}
    # The filter picker also finds fields by their German words and shows the hit after " · ".
    from .ui.filter_picker import GROUPS, german_words

    fields = {field for _, members in GROUPS for field in members}
    texts |= {f" · {word}" for groups in german_words(fields).values()
              for words in groups.values() for word in words if word}
    # Spelling kinds such as "ae instead of ä" name the letters of the document.
    from .search import content_spellings as spellings
    from .ui.spelling_filters import art_label

    texts |= {art_label(f"{written} statt {umlaut}") for umlaut in spellings.SPELLED
              for written in (spellings.SPELLED[umlaut], spellings.BASE_LETTER[umlaut])}
    # The snapshot writes dates and versions as placeholders; so must the fragments.
    texts = {widget_texts_normalized(text) for text in texts if text}
    return sorted(texts, key=len, reverse=True)


def pseudo_defects(states):
    """Texts that did not pass through the catalog: anything left outside pseudo brackets."""
    from .search.facets import CATEGORIES
    from .ui.result_filter_labels import extension_label, source_labels

    data = SAMPLE_VALUES | set(CATEGORIES) | set(source_labels()) | {
        extension_label(ending) for _, endings in CATEGORIES.values() for ending in endings
    } | {extension_label(hit.extension) for hit in ROWS if hit.extension}
    foreign = foreign_texts()
    missing = {}
    for state, texts in states.items():
        for key, text in texts.items():
            if text in data or _NUMBER.fullmatch(text):
                continue
            remaining = text
            for fragment in foreign:
                remaining = remaining.replace(fragment, "")
            while _BRACKETED.search(remaining):
                remaining = _BRACKETED.sub("", remaining)
            if remaining.strip(" :.;,·()\n"):
                missing[f"{state}/{key}"] = text
    return missing


def write_reference():
    """Record the German reference; only before a deliberate change of German texts."""
    from . import i18n

    app = QApplication.instance() or QApplication([])
    with i18n.using_language(app, "de"):
        states = filter_bar_texts()
    BASELINE.write_text(json.dumps(states, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    write_reference()
