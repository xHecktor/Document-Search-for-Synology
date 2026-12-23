"""Synthetic search-condition windows shared by the test suite and Testlauf.

The snapshot covers the editor for all search filters and the single-filter
editor, the window "similar terms" with its term list, the related-terms
selection of the filter sidebar, the window "My searches" with its save,
rename and confirmation dialogs, and the search help. Every value is invented:
no NAS, no user dictionary and no user settings are read. Message boxes and
modal dialogs are recorded instead of shown; non-modal windows are registered
with the current Testlauf step through ``own``.
"""

from contextlib import ExitStack, contextmanager
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from PySide6.QtCore import QPoint, QSettings
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QWidget

from .i18n import dates_as_in
from .testlauf_wait import wait_ms
from .text_snapshot import isolated, normalized as widget_texts_normalized, widget_texts
from .ui.layout_store import legacy_layout
from .ui.theme import apply_application_style


BASELINE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "texte_de" / "suchbedingungen.json"
SIZE = (1100, 760)

# Invented identities of the NAS user and group lists.
DIRECTORY = dict(users=(("tester", "1026"), ("example", "1027")), groups=(("synthetic", "101"),))
LABELS = (dict(label_id="1", name="synthetic", color="#d04040"), dict(label_id="2", name="example", color="#40a040"))

# One condition of each field kind, as the editor stores them.
CONDITIONS = (
    dict(field="SYNOMDContentModificationDate", operator="range", value="2024-01-01", end="2024-12-31"),
    dict(field="SYNOMDFSCreationDate", operator="range", value="", end="", relative_days="30"),
    dict(field="SYNOMDLastUsedDate", operator="atleast", value="2024-03-01", end=""),
    dict(field="SYNOMDFSSize", operator="atleast", value="2097152", end="", display_unit="1048576"),
    dict(field="SYNOMDExtension", operator="synology", value="image", end=""),
    dict(field="SYNOMDExtension", operator="exact", value="pdf, docx", end=""),
    dict(field="SYNOMDOwnerUserID", operator="synology", value="1026", end=""),
    dict(field="SYNOMDAuthors", operator="contains", value="tester", end=""),
    dict(field="SYNOMDTitle", operator="not", value="synthetic", end=""),
    dict(field="SYNOMDRecordingYear", operator="exact", value="2020", end=""),
    dict(field="SYNOMDDurationSecond", operator="atmost", value="600", end=""),
    dict(field="SYNOMDAperture", operator="synology", value="f/2.8", end=""),
    dict(group=[dict(field="SYNOMDAuthors", operator="contains", value="example", end=""),
                dict(field="SYNOMDComposer", operator="contains", value="example", end="")]),
    dict(group=[dict(field="SYNOMDExtension", operator="exact", value="tmp", end=""),
                dict(field="SYNOMDExtension", operator="exact", value="bak", end="")], negated=True),
)
# Stored operators that the menus offer only as "Stored: …" entries.
STORED = (
    dict(field="SYNOMDFSSize", operator="synology_greater", value="1048576", end=""),
    dict(field="SYNOMDContentModificationDate", operator="synology_range",
         value="2024-01-01T08:00", end="2024-01-31T18:00"),
    dict(field="SYNOMDAuthors", operator="exact", value="tester", end=""),
    dict(field="SYNOMDOwnerGroupID", operator="exact", value="101", end=""),
)
# Values that never pass the check of a search filter, and filters that contradict each other.
INVALID = (dict(field="SYNOMDContentModificationDate", operator="range", value="2024-12-31", end="2024-01-01"),)
CONTRADICTION = (
    dict(field="SYNOMDFSSize", operator="atleast", value="10485760", end=""),
    dict(field="SYNOMDFSSize", operator="atmost", value="1048576", end=""),
)
UNFINISHED = (dict(field="SYNOMDAuthors", operator="contains", value="", end=""),)
SAVED_NAME = "synthetic"


def german_reference():
    reference = json.loads(BASELINE.read_text(encoding="utf-8"))
    # Task 43 C adds one help note to the existing German reference.
    reference["search_help"]["searchHelp/HelpList/kitScrollViewport/kitScrollBody/operatorLanguages.text"] = (
        "Die Funktionsnamen beider Sprachen werden verstanden (ODER, UND, NICHT / OR, AND, NOT)."
    )
    return reference


@contextmanager
def _swap(target, name, value):
    previous = getattr(target, name)
    setattr(target, name, value)
    try:
        yield
    finally:
        setattr(target, name, previous)


@contextmanager
def _owned(own, window):
    """Register a window as a window of the current Testlauf step while it is shown."""
    release = own(window) if own is not None else None
    try:
        yield window
    finally:
        if release is not None:
            release()


class _Recorder:
    """Collect message boxes instead of showing them; every question is answered with No."""

    def __init__(self):
        self.calls = []

    def ask(self, parent, title, text, *args, **kwargs):
        from .ui.message_dialog import MessageBox

        self.calls.append((title, text))
        return MessageBox.StandardButton.No

    def take(self):
        calls, self.calls = self.calls, []
        return calls


def _segment(value):
    return re.sub(r"[/%.~\[\]]", lambda match: f"%{ord(match[0]):03d}", str(value))


def _cells(root, texts, replacements):
    """Table cells, their tooltips, chips and group details: visible text the widget collector leaves out."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QTableView

    from .ui.kit import CHIPS_ROLE, GROUP_DETAIL_ROLE, TITLE_ROLE

    def clean(value):
        value = widget_texts_normalized(value)
        for original, replacement in replacements:
            value = value.replace(original, replacement)
        return value

    roles = ((Qt.ItemDataRole.DisplayRole, ""), (Qt.ItemDataRole.ToolTipRole, ".tooltip"),
             (TITLE_ROLE, ".title"), (CHIPS_ROLE, ".chips"))
    for view in root.findChildren(QTableView):
        if not view.isVisibleTo(root) or view.model() is None:
            continue
        model = view.model()
        name = _segment(view.objectName() or type(view).__name__)
        for row in range(model.rowCount()):
            if view.isRowHidden(row):
                continue
            for column in range(model.columnCount()):
                if view.isColumnHidden(column):
                    continue
                index = model.index(row, column)
                for role, suffix in roles:
                    value = index.data(role)
                    if isinstance(value, (list, tuple)):
                        value = " | ".join(str(part) for part in value)
                    if role == CHIPS_ROLE and column == 0:
                        # Column 0 shares the role number with the group detail.
                        value = index.data(GROUP_DETAIL_ROLE)
                    if isinstance(value, str) and value.strip():
                        texts[f"{name}.cell[{row}][{column}]{suffix}"] = clean(value)


def _record_messages(result, prefix, calls):
    for number, (title, text) in enumerate(calls, 1):
        result[f"{prefix}.{number}.title"] = title
        result[f"{prefix}.{number}.text"] = text


def _history(folder):
    """A history with one search of today and one older search, as the application writes it."""
    from .search.nas_query import NasQuery
    from .search.result_filters import ResultFilters
    from .search.suggestions import SearchHistory

    history = SearchHistory(folder / "search-history.json")
    history.add_query(NasQuery(text="synthetic", extra_criteria=(CONDITIONS[0], CONDITIONS[4])),
                      ResultFilters(shares=("example",)))
    history.add_query(NasQuery(text="example", mode="name", expand=True), ResultFilters())
    document = json.loads(history.path.read_text(encoding="utf-8"))
    old = datetime(2020, 1, 2, 12, 0, tzinfo=timezone.utc).isoformat()
    document["entries"][-1]["created_at"] = old
    document["entries"][-1].pop("last_used_at", None)
    document["entries"][-1]["hit_count"] = 12
    document["entries"][0]["hit_count"] = 3
    history.path.write_text(json.dumps(document), encoding="utf-8")
    return history


# The frame keeps saved layout values, installed programs and the network out of the snapshot.
@isolated()
def search_condition_texts(*, inspect=None, own=None):
    """Capture the search-condition windows in their main states without a NAS."""
    app = QApplication.instance() or QApplication([])
    apply_application_style(app)
    states = {}
    previous_font = app.font()
    app.setFont(QFont("Sans Serif", 10))
    try:
        # Dates follow the region; the references were recorded with German dates.
        with TemporaryDirectory() as directory, dates_as_in("de_DE"):
            _capture(states, Path(directory), inspect, own)
    finally:
        app.setFont(previous_font)
    # Ranges relative to today ("last 30 days") reach the request as epoch seconds that move
    # with the date; the snapshot keeps them as a placeholder, like dates in visible texts.
    return {state: {key: _without_epochs(text) for key, text in texts.items()}
            for state, texts in states.items()}


_EPOCH = re.compile(r"\b1\d{9}\b")


def _without_epochs(text):
    """Epoch seconds in a request (JSON) as a placeholder; keys are formed from this text too."""
    return _EPOCH.sub("[epoch]", text) if text.startswith("{") else text


def _capture(states, folder, inspect, own):
    from .ui import message_dialog

    recorder = _Recorder()
    replacements = ((str(folder), "[path]"),)

    def capture(name, root, *, extra=None, fields=False, keep=None):
        """Record a window; ``fields`` keeps the field lists, which every row repeats."""
        # Widget creation, font matching and wrapped rows settle in queued layout passes.
        wait_ms(25)
        if inspect is not None:
            inspect(name, root)
        texts = widget_texts(root, replacements=replacements, clean=_without_epochs)
        if not fields:
            texts = {key: value for key, value in texts.items() if "/SearchableChoice.choice[" not in key}
        _cells(root, texts, replacements)
        if keep is not None:
            texts = {key: value for key, value in texts.items() if keep(key)}
        if extra:
            texts.update(extra)
        if not texts:
            raise AssertionError(f"No visible text captured: {name}")
        states[name] = texts

    def menu_texts(actions, parent):
        menu = QMenu(parent)
        for label, _ in actions:
            menu.addAction(label)
        menu.popup(parent.mapToGlobal(QPoint(20, 20)))
        try:
            return widget_texts(menu)
        finally:
            menu.hide()
            menu.deleteLater()

    with ExitStack() as stack:
        for name in ("warning", "question", "information"):
            stack.enter_context(_swap(message_dialog.MessageBox, name, staticmethod(recorder.ask)))
        _criteria_states(capture, menu_texts, recorder, folder, own)
        _terms_states(capture, folder, own)
        _related_states(capture)
        _searches_states(capture, recorder, folder, own)
        _help_states(capture, own)


def _chrome(key):
    """Later states of the same rows record what changes around them: buttons, hints and group frames."""
    return "/conditionRow" not in key


def _nothing(key):
    return False


def _show(dialog, size=SIZE):
    dialog.resize(*size)
    dialog.show()
    wait_ms(0)


def _close(dialog):
    dialog.hide()
    dialog.done(QDialog.DialogCode.Rejected) if isinstance(dialog, QDialog) else dialog.close()
    dialog.deleteLater()
    wait_ms(0)


def _criteria_states(capture, menu_texts, recorder, folder, own):
    from .search.nas_query import NasQuery
    from .ui.criteria_dialog import CriteriaDialog
    from .ui.nas_query_dialog import NasQueryDialog

    settings = QSettings(str(folder / "layout.ini"), QSettings.Format.IniFormat)

    def editor(query, **options):
        dialog = NasQueryDialog(query, directory=DIRECTORY, settings=settings, **options)
        dialog.ready = False  # no directory request: the lists are complete
        return dialog

    dialog = editor(NasQuery())
    with _owned(own, dialog):
        _show(dialog)
        capture("criteria_empty", dialog)
        _close(dialog)

    query = NasQuery(extra_criteria=CONDITIONS, kind="files", labels=("1", "9"), label_match="all")
    dialog = editor(query)
    with _owned(own, dialog):
        _show(dialog)
        for row in dialog.rows():
            if getattr(row, "special", None) == "labels":
                row.value.set_catalog(LABELS)
        dialog.update_count()
        capture("criteria_conditions", dialog)
        rows = [entry for entry in dialog.entries() if not hasattr(entry, "special") and hasattr(entry, "selection")]
        capture("criteria_row_menu", dialog, keep=_nothing, extra={
            f"menu/{key}": value for key, value in menu_texts(rows[0].menu_actions(), dialog).items()})
        group = next(entry for entry in dialog.entries() if hasattr(entry, "rows") and entry.rows())
        capture("criteria_group_menu", dialog, keep=_nothing, extra={
            f"menu/{key}": value for key, value in menu_texts(group.structural_actions(), dialog).items()})
        rows[0].selection.setChecked(True)
        capture("criteria_marked_one", dialog, keep=_chrome)
        rows[1].selection.setChecked(True)
        capture("criteria_marked", dialog, keep=_chrome)
        dialog.interaction.group_selected()
        capture("criteria_grouped", dialog, keep=_chrome)
        dialog.interaction.undo()
        capture("criteria_undone", dialog, keep=_chrome)
        dialog.interaction.summary.toggle.setChecked(True)
        capture("criteria_summary_expanded", dialog, keep=_chrome)
        dialog.interaction.summary.toggle.setChecked(False)
        dialog.view_selector.setCurrentIndex(1)
        capture("criteria_technical", dialog)
        dialog.view_selector.setCurrentIndex(0)
        _close(dialog)

    dialog = editor(NasQuery(extra_criteria=STORED), technical=True)
    with _owned(own, dialog):
        _show(dialog)
        capture("criteria_stored_operators", dialog)
        _close(dialog)

    def plain(conditions):
        dialog = CriteriaDialog(conditions, directory=DIRECTORY, settings=settings)
        dialog.ready = False
        return dialog

    dialog = plain(INVALID)
    with _owned(own, dialog):
        _show(dialog)
        dialog.validate()
        messages = {}
        _record_messages(messages, "message", recorder.take())
        capture("criteria_invalid", dialog, extra=messages)
        dialog.view_selector.setCurrentIndex(1)
        capture("criteria_invalid_technical", dialog)
        _close(dialog)

    dialog = plain(CONTRADICTION)
    with _owned(own, dialog):
        _show(dialog)
        dialog.update_count()
        capture("criteria_contradiction", dialog)
        _close(dialog)

    dialog = plain(UNFINISHED)
    with _owned(own, dialog):
        _show(dialog)
        dialog.validate()
        messages = {}
        _record_messages(messages, "message", recorder.take())
        capture("criteria_unfinished", dialog, extra=messages)
        for _ in range(65):
            if dialog.interaction.add(dict(UNFINISHED[0], value="tester")) is None:
                break
        # The 64 rows repeat one condition; the state records the dialog around them.
        capture("criteria_limit", dialog, keep=lambda key: "/conditionRow" not in key)
        _close(dialog)

    for name, condition in (
        ("single_date", CONDITIONS[0]),
        ("single_size", CONDITIONS[3]),
        ("single_category", CONDITIONS[4]),
        ("single_owner", CONDITIONS[6]),
        ("single_owner_loading", CONDITIONS[6]),
        ("single_text", CONDITIONS[7]),
        ("single_days", CONDITIONS[1]),
    ):
        directory = {} if name == "single_owner_loading" else DIRECTORY
        dialog = CriteriaDialog((condition,), directory=directory, single=True, settings=settings)
        dialog.ready = False
        with _owned(own, dialog):
            _show(dialog, (720, 360))
            capture(name, dialog, fields=name == "single_date")
            _close(dialog)


def _terms_states(capture, folder, own):
    from .search.related_terms import TermsStore
    from .testlauf_44_b import SyntheticDictionary
    from .ui.terms_dialog import TermsDialog

    store = TermsStore(folder / "terms.json")
    store.add("Spülmaschine", "Abwasch")
    dictionary = SyntheticDictionary(folder)
    dialog = TermsDialog(store, dictionary)
    with _owned(own, dialog):
        _show(dialog, (1100, 720))
        dialog.select("spülmaschine")
        capture("terms_with_suggestions", dialog)
        dialog.select("spülicht")
        capture("terms_without_suggestions", dialog)
        dialog.search.setText("zzz")
        wait_ms(200)
        capture("terms_no_match", dialog)
        _close(dialog)


def _related_states(capture):
    from .search.expansion import SearchVariant, SuggestionMeaning
    from .search.nas_query import NasQuery
    from .ui.related_terms_panel import RelatedTermsPanel

    host = QWidget()
    host.setObjectName("relatedHost")
    host.resize(320, 600)
    panel = RelatedTermsPanel(host)
    panel.setObjectName("relatedTerms")
    panel.resize(320, 600)
    host.show()
    try:
        meaning = SuggestionMeaning("synthetic", "meaning", 1, "Haushalt", "de", "Haushalt: Gerät")
        translation = SuggestionMeaning("synthetic", "translation", 2, "Haushalt", "en", "Haushalt: Gerät")
        variants = (
            SearchVariant(NasQuery(text="synthetic"), ("synthetic",)),
            SearchVariant(NasQuery(text="example"), ("example",), 1, 1000, "synthetic", "example"),
            SearchVariant(NasQuery(text="tester"), ("tester",), 2, 1000, "synthetic", "tester", meaning=meaning),
            SearchVariant(NasQuery(text="demo"), ("demo",), 3, 1000, "synthetic", "demo", meaning=meaning),
            SearchVariant(NasQuery(text="sample"), ("sample",), 4, 1000, "synthetic", "sample",
                          meaning=translation),
            SearchVariant(NasQuery(text="probe"), ("probe",), 5, 1000, "synthetic", "probe"),
        )
        panel.present(variants, {0: 12, 1: 3, 2: 4}, excluded=(5,), running=(3,),
                      remembered=[("synthetic", {"excluded": ["absent"], "reserve": ["spare"]})])
        capture("related_terms", host)
        panel.open_editor()
        panel.editor.setText("two words")
        panel.submit()
        capture("related_terms_invalid", host)
        panel.show_unknown_words((("zzz", QWidget()),))
        capture("related_terms_unknown", host)
        panel.present((variants[0],), {0: None}, preview=True)
        capture("related_terms_without_suggestions", host)
        panel.prompt.show()
        capture("related_terms_prompt", host)
        panel.present_disabled(show=False)
        capture("related_terms_off", host)
    finally:
        host.close()
        host.deleteLater()
        wait_ms(0)


def _searches_states(capture, recorder, folder, own):
    from .config.saved_searches import SavedSearches
    from .search.nas_query import NasQuery
    from .search.result_filters import ResultFilters
    from .search.suggestions import SearchHistory
    from .ui import field_dialog
    from .ui.main.query_bar import QueryBarController as QueryBar
    from .ui.saved_search_dialog import SavedSearchDialog

    shown = []

    def record_field_dialog(dialog):
        """Show the dialog non-modally, try the prepared name and record it instead of exec()."""
        with _owned(own, dialog):
            _show(dialog, (520, 220))
            if pending:
                dialog.editor.setText(pending.pop(0))
                dialog.accept()
            shown.append(widget_texts(dialog))
            dialog.hide()
        dialog.deleteLater()
        return QDialog.DialogCode.Rejected

    pending = []
    layout = legacy_layout()
    collapsed = {key: layout.value(key) for key in layout.allKeys() if key.startswith("my-searches/")}
    empty = (SavedSearches(folder / "empty-saved.json"), SearchHistory(folder / "empty-history.json"))
    try:
        with _swap(field_dialog.FieldDialog, "exec", record_field_dialog):
            for key in collapsed:
                layout.remove(key)
            dialog = SavedSearchDialog(empty[0], NasQuery(), ResultFilters(), history=empty[1])
            with _owned(own, dialog):
                _show(dialog)
                capture("searches_empty", dialog)
                dialog.tabs.setCurrentIndex(1)
                capture("searches_history_empty", dialog)
                _close(dialog)

            saved = SavedSearches(folder / "saved-searches.json")
            saved.save_query(SAVED_NAME, NasQuery(text="synthetic", extra_criteria=(CONDITIONS[0], CONDITIONS[4])),
                             ResultFilters(shares=("example",)), include_drive_shared=True)
            saved.save_query("example", NasQuery(extra_criteria=(CONDITIONS[5],), labels=("1",)), ResultFilters(),
                             include_drive_shared=False)
            history = _history(folder)
            dialog = SavedSearchDialog(saved, NasQuery(), ResultFilters(), history=history)
            with _owned(own, dialog):
                _show(dialog)
                capture("searches_saved", dialog)
                page = dialog.saved_page
                page.table.selectRow(0)
                pending.append("example")
                page.rename()
                page.remove()
                page.star(0)
                messages = {}
                _record_messages(messages, "message", recorder.take())
                for number, texts in enumerate(shown, 1):
                    messages.update({f"dialog.{number}/{key}": value for key, value in texts.items()})
                shown.clear()
                capture("searches_saved_actions", dialog, extra=messages)
                dialog.tabs.setCurrentIndex(1)
                capture("searches_history", dialog)
                page = dialog.history_page
                group = next(iter(page.group_rows))
                page.clicked(group, 0)
                capture("searches_history_collapsed", dialog)
                page.clicked(group, 0)
                row = next(row for row in range(page.table.rowCount()) if row not in page.group_rows)
                page.star(row)
                page.clear()
                messages = {}
                _record_messages(messages, "message", recorder.take())
                for number, texts in enumerate(shown, 1):
                    messages.update({f"dialog.{number}/{key}": value for key, value in texts.items()})
                shown.clear()
                page.search.setText("zzz")
                capture("searches_history_no_match", dialog, extra=messages)
                _close(dialog)

            # "Save search" through the real query bar, with a name that is already in use.
            parent = QWidget()
            controls = SimpleNamespace(dialog_parent=parent, saved_store=saved,
                                       filters=SimpleNamespace(values=ResultFilters), status=SimpleNamespace(
                                           setText=lambda text: None, show=lambda: None))
            bar = SimpleNamespace(controls=controls, prepared_query=lambda: NasQuery(text="synthetic"),
                                  runtime=SimpleNamespace(config=SimpleNamespace(include_drive_shared=True)),
                                  query_state=SimpleNamespace(history_drive_shared=None))
            pending.append(SAVED_NAME)
            QueryBar.save_current_search(bar)
            pending.append("")
            QueryBar.save_current_search(bar)
            messages = {}
            for number, texts in enumerate(shown, 1):
                messages.update({f"dialog.{number}/{key}": value for key, value in texts.items()})
            shown.clear()
            states_root = QWidget()
            states_root.setObjectName("saveSearch")
            capture("save_name_conflict", states_root, extra=messages)
            states_root.deleteLater()
            parent.deleteLater()
    finally:
        for key in [key for key in layout.allKeys() if key.startswith("my-searches/")]:
            layout.remove(key)
        for key, value in collapsed.items():
            layout.setValue(key, value)


def _help_states(capture, own):
    from .ui.kit import TextField
    from .ui.search_help import SearchHelpPopup

    window = QWidget()
    window.setObjectName("helpHost")
    window.resize(900, 760)
    anchor = TextField(window)
    anchor.setGeometry(20, 20, 600, 28)
    popup = SearchHelpPopup(window)
    with _owned(own, window):
        window.show()
        try:
            popup.place_below(anchor)
            popup.show()
            capture("search_help", popup)
        finally:
            popup.hide()
            window.close()
            window.deleteLater()
            wait_ms(0)


def measured_search_conditions(*, own=None):
    from .testlauf_44_43_a import measure_snapshot

    return measure_snapshot(lambda inspect: search_condition_texts(inspect=inspect, own=own), pseudo_defects)


# Invented values the snapshot types or receives; none of them is interface text.
SAMPLE_VALUES = frozenset({
    "synthetic", "example", "tester", "demo", "sample", "probe", "spare", "absent", "zzz", "two words",
    "pdf, docx", "tmp", "bak", "f/2.8", "2020", "1026", "101", "Spülmaschine", "Spülmaschinen", "spülmaschine",
    "Abwasch", "Spülicht", "spülicht", "Abwaschwasser",
    # The invented dictionary of testlauf_44_b and its invented label.
    "Geschirrspüler", "Geschirrspülmaschine", "Abwaschmaschine", "Spüle", "Spülbecken", "dishwasher",
    "dishwashing machine", "washer", "Haushalt: Gerät",
    # Unit symbols are the same in every language.
    "KiB", "MiB", "GiB",
})
_NUMBER = re.compile(r"(?:f/)?[\d.,:/\s×–-]+(?: ?(?:Bytes|KiB|MiB|GiB|KB|MB|GB|min|%))?")
_BRACKETED = re.compile(r"\[[^\[\]]*\]")
# File extensions in menus and lists are data, not interface text.
_EXTENSION = re.compile(r"[a-z0-9]{1,5}")


def foreign_texts():
    """Texts these windows show that are search syntax or data, not interface text.

    The search help shows the syntax of Synology's own time words (native_time) and the
    operator words of the search line (expression); the snapshot writes times as "[time]".
    """
    from .search.expression import OPERATOR_LANGUAGES
    from .search.native_time import EXAMPLES

    texts = {"[time]", "[epoch]"} | {example for example, _ in EXAMPLES.values()}
    texts |= {f"{name}(" for language in OPERATOR_LANGUAGES.values() for name in language.names.values()}
    return sorted({widget_texts_normalized(text) for text in texts if text}, key=len, reverse=True)


# Keys of the request itself in the criteria preview; everything else there explains it.
_REQUEST_KEYS = {"criteria_list", "field", "value", "compound", "labels", "Synology Drive"}


def _json_explanations(text):
    """Explaining keys and texts in the JSON request preview; None if ``text`` is no JSON.

    Field ids, values and request keys are data; the preview's explanations are interface text.
    """
    try:
        data = json.loads(text)
    except ValueError:
        return None
    found = []

    def walk(node, key=None):
        if isinstance(node, dict):
            for name, value in node.items():
                if name not in _REQUEST_KEYS:
                    found.append(name)
                walk(value, name)
        elif isinstance(node, list):
            for value in node:
                walk(value, key)
        elif isinstance(node, str) and key not in _REQUEST_KEYS:
            found.append(node)

    walk(data)
    return found


def pseudo_defects(states):
    """Texts that did not pass through the catalog: anything left outside pseudo brackets."""
    foreign = foreign_texts()
    missing = {}
    for state, texts in states.items():
        for key, text in texts.items():
            if text in SAMPLE_VALUES or _NUMBER.fullmatch(text) or _EXTENSION.fullmatch(text):
                continue
            if text.startswith("{"):
                explanations = _json_explanations(text)
                if explanations is not None:
                    if any(not _BRACKETED.fullmatch(part) for part in explanations):
                        missing[f"{state}/{key}"] = text
                    continue
            remaining = text
            for fragment in foreign:
                remaining = remaining.replace(fragment, "")
            while _BRACKETED.search(remaining):
                remaining = _BRACKETED.sub("", remaining)
            for value in sorted(SAMPLE_VALUES, key=len, reverse=True):
                remaining = remaining.replace(value, "")
            remaining = remaining.strip(" :.;,·()\n–-→×*„“‚‘\"'/+|")
            if remaining and not _NUMBER.fullmatch(remaining):
                missing[f"{state}/{key}"] = text
    return missing


def write_reference():
    """Record the German reference; only before a deliberate change of German texts."""
    from . import i18n

    app = QApplication.instance() or QApplication([])
    with i18n.using_language(app, "de"):
        states = search_condition_texts()
    BASELINE.write_text(json.dumps(states, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    write_reference()
