"""Only local metadata filters; no authentication or NAS query controls."""
from ..i18n import date_placeholder
from .kit import Button, Choice, TextField
from .photo_filters import PHOTO_TERMS, add_local_photos_section
from .result_filter_labels import SOURCE_KEYS, category_labels, extension_label, fill, filter_labels, source_labels
from .kit import Form, PaneHeader, Section, tokens
from .theme import LinkButton
from .theme import set_margins, set_spacing
from .theme import set_enabled

from dataclasses import replace
from PySide6.QtCore import QObject, Qt, Signal, QDate,QSize
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QStackedWidget
from ..search.result_filters import ResultFilters
from .result_facet_view import ResultFacetView
from ..search.filters import Filters
from ..search.facets import CATEGORIES
from .facet_choices import FacetChoices, ExtensionSelection, reserve_count_size
from .scrolling import scroll_parent
from PySide6.QtCore import QTimer
from .date_input import DateField
from .kit import DateTimeField,DecimalField
from .kit import NumberField, CheckBox, Hint


class ResultFilterTexts(QObject):
    pass


class Collapsible(Section):
    def __init__(self,title,parent=None,expanded=False,summary_wrap=False):
        super().__init__(title,parent=parent,collapsible=True,expanded=expanded,summary_wrap=summary_wrap,flat=True)
        self.form=Form(label_width=110);self.content.addWidget(self.form)


def facet_equivalent(dimension, key):
    if dimension == "category":
        if key == "directories":
            return {"kind": "directories"}
        extensions = CATEGORIES.get(key, ("", set()))[1]
        if not extensions:
            return None
        return {
            "condition": dict(
                field="SYNOMDExtension",
                operator="exact",
                value=", ".join(sorted(extensions)),
                end="",
            )
        }
    return {
        "condition": dict(field="SYNOMDExtension", operator="exact", value=key, end="")
    }


#: Attributes of ``ResultFilterPanel`` that exist after its filter sections are built.
SECTION_PARTS = frozenset('''
    account_choice account_section availability availability_section captured_enabled captured_enabled_row
    captured_from captured_to categories created_enabled created_enabled_row created_from created_to
    date_from date_to dates_enabled dates_enabled_row drive_label_choices drive_label_row extension_choices
    extension_groups extensions extra include_recycle kind match_source max_bytes min_bytes more_types
    name_all name_any name_none original_only original_only_row owner_choices owner_row photo_capture
    photo_facets photo_groups photo_settings photos_only photos_section recycle_count recycle_row
    share_prefix shares source_section spelling_filters spelling_section storage_section types_section
'''.split())


class ResultFilterPanel(QWidget, ResultFacetView):
    changed = Signal(object)
    nas_requested = Signal(object)
    spelling_choice_changed = Signal(object)  # Abnahme S-d/S-e, Punkt 7: Haken unter „Schreibweise“

    def __init__(self, store, parent=None, *, layout_settings=None, stepwise=False):
        """``stepwise``: the caller builds the filter sections with ``build_next`` or ``schedule_build`` later.

        They are hidden until the first search. Every access to one of their widgets builds the rest at once."""
        super().__init__(parent)
        self._building = None
        self.store = store
        self.restoring = True
        self.current = ResultFilters()
        self.known = {}
        self.category_counts = {}
        self.extension_counts = {}
        self.share_counts = {}
        outer=QVBoxLayout(self);set_margins(outer,'flat');outer.setSpacing(0)
        from .related_terms_panel import RelatedTermsPanel
        content = QWidget()
        content_layout = QVBoxLayout(content)
        set_margins(content_layout, 'content')
        set_spacing(content_layout, compact=False)
        self.search_divider = Section(flat=True)
        self.search_divider.add(content)
        outer.addWidget(self.search_divider)
        # Teil M2 (Entwurf suchwoerter-0452): Der Abschnitt „Ähnliche Begriffe“ entfällt;
        # seine Begriffe stehen im Menü des Wortes in der Zeile „Suchwörter“.
        # hidden-adapter: Verwaltung (eigene Begriffe, Wörterbuch-Hinweise) bleibt erreichbar.
        self.related_holder = QWidget(self)
        self.related_holder.hide()
        related = Section(ResultFilterTexts.tr('Related terms'), flat=True, parent=self.related_holder)
        self.related_panel = related.add(RelatedTermsPanel(related.body))
        self.related_section = related
        self.sidebar_stack = QStackedWidget()
        content_layout.addWidget(self.sidebar_stack)
        self.empty_body = QWidget()
        empty_layout = QVBoxLayout(self.empty_body)
        set_margins(empty_layout, 'flat')
        set_spacing(empty_layout, compact=False)
        self.empty_hint = Hint(ResultFilterTexts.tr('Filters appear after the first search.'))
        empty_layout.addWidget(self.empty_hint)
        self.empty_reset_button = Button(ResultFilterTexts.tr('Reset result filters'))
        self.empty_reset_button.clicked.connect(lambda: self.restore(ResultFilters()))
        empty_layout.addWidget(self.empty_reset_button)
        self.empty_reset_button.hide()
        empty_layout.addStretch(1)
        self.body_widget = QWidget()
        self.sidebar_stack.addWidget(self.empty_body)
        self.sidebar_stack.addWidget(self.body_widget)
        outer.addStretch(1)
        self.has_results = False
        self.photos_present = False
        self.accounts = {}
        self.search_accounts = ()
        self.account_counts = {}
        self.subtitle = QLabel(ResultFilterTexts.tr("Applies only to results already loaded."))
        self.subtitle.setWordWrap(True)
        self.subtitle.hide()
        self.text = TextField()
        self.text.setPlaceholderText(ResultFilterTexts.tr("Search loaded results"))
        self.text.setToolTip(self.subtitle.text())
        outer.insertSpacing(0, tokens.SPACE_M)
        outer.insertWidget(1, self.text)
        self.source_counts = dict.fromkeys(SOURCE_KEYS, 0)
        self.owner_counts = {}
        self.owner_names = {}
        self.drive_label_counts = {}
        self.drive_label_catalog = {}
        self._typed_endings=set()
        self.extension_timer=QTimer(self);self.extension_timer.setSingleShot(True);self.extension_timer.setInterval(400)
        self.extension_timer.timeout.connect(self.notify)
        self.reset_button = Button(ResultFilterTexts.tr('Reset'))
        self.reset_button.clicked.connect(lambda: self.restore(ResultFilters()))
        self.reset_button.hide()
        self.pane_header = PaneHeader(ResultFilterTexts.tr('Result filters'), self, actions=[self.reset_button])
        outer.insertWidget(0, self.pane_header)
        # Owned separately so the main window can place active filters above the table.
        self.active_bar = QWidget(self)
        from .flow_layout import FlowLayout
        self.chips = FlowLayout(self.active_bar,spacing=self.fontMetrics().horizontalAdvance(" "))
        set_margins(self.chips, 'flat')
        self.text.textChanged.connect(self.notify)
        self.scope = QLabel(ResultFilterTexts.tr("No NAS search run yet."), self.body_widget)
        self.scope.setWordWrap(True)
        self._photos_later = None
        self.photo_terms = {name: getattr(self.current, name) for name, _ in PHOTO_TERMS}
        self._layout_settings = layout_settings
        self._building = self._body_steps()
        self.restoring = False
        if stepwise:
            self.set_chips_hidden()
        else:
            self.complete()

    def set_chips_hidden(self):
        """Without a filter there is neither a chip nor "Reset"."""
        from .result_filter_chips import show_chip_count
        show_chip_count(self, 0)

    def __getattr__(self, name):
        """A widget of the filter sections is needed before its step: build the rest now."""
        building = self.__dict__.get('_building')
        if building is None or name not in SECTION_PARTS or building.gi_running:
            raise AttributeError(name)
        self.complete()
        return object.__getattribute__(self, name)

    @property
    def built(self):
        return self._building is None

    def complete(self):
        while self.build_next():
            pass

    def build_next(self):
        """Build one part of the hidden filter sections; ``False`` when nothing is left."""
        building = self._building
        if building is None or building.gi_running:
            return False
        restoring, self.restoring = self.restoring, True
        try:
            next(building)
            return True
        except StopIteration:
            self._building = None
            self.finish_body()
            return False
        finally:
            self.restoring = restoring

    def finish_body(self):
        """Show the current values in the new widgets; nobody is told, because no value changes."""
        from .theme import adopt_later_part
        adopt_later_part(self.body_widget)
        blocked = self.blockSignals(True)
        try:
            self.restore(self.current)
            self.set_search_accounts(self.search_accounts)
            if self._photos_later is not None:
                self.set_photos_present(*self._photos_later)
        finally:
            self.blockSignals(blocked)
        self.sidebar_stack.updateGeometry()  # the hidden page does not announce its size
        self.order_focus()

    def order_focus(self):
        """Tab reaches the sections after the text field, also if other widgets were created before them."""
        sections = []
        widget = self.nextInFocusChain()
        while widget is not self:
            if widget.focusPolicy() != Qt.FocusPolicy.NoFocus and self.body_widget.isAncestorOf(widget):
                sections.append(widget)
            widget = widget.nextInFocusChain()
        before = self.text
        for widget in sections:
            QWidget.setTabOrder(before, widget)
            before = widget

    def schedule_build(self):
        """Build the rest in the event loop, one part per turn, and wait while the user types."""
        import time
        activity = getattr(self.window(), 'activity', None)
        if self._building is None:
            return
        if activity is not None and time.monotonic() - activity.last_input_at < .35:
            QTimer.singleShot(100, self, self.schedule_build)
        elif self.build_next():
            QTimer.singleShot(0, self, self.schedule_build)

    def _body_steps(self):
        layout_settings = self._layout_settings
        layout = QVBoxLayout(self.body_widget)
        set_margins(layout, 'flat')
        set_spacing(layout, compact=False)
        self.account_section = Section(ResultFilterTexts.tr('Accounts'), flat=True)
        self.account_choice = FacetChoices(search_label=ResultFilterTexts.tr('Accounts'))
        self.account_choice.changed.connect(self.notify)
        self.account_section.content.addWidget(self.account_choice)
        self.account_section.hide()
        types_section = Section(ResultFilterTexts.tr("File types"), flat=True, collapsible=True)
        layout.addWidget(types_section)
        self.types_section = types_section
        # Gruppenzeilen halbfett wie unter „Photos“ (Entwurf 0450); Untertypen normal.
        self.categories = FacetChoices(
            expandable=True, show_toggles=True, append_rows=True,
            adoptable=lambda key: facet_equivalent("category", key), group_rows=True
        )
        self.categories.adopt_requested.connect(
            lambda key: self.adopt_facet("category", "categories", key)
        )
        yield
        self.categories.sync({}, labels=category_labels(), order=list(CATEGORIES))
        from .kit.file_icons import file_icon
        for key,kind in dict(documents='word',tables='sheet',presentations='slides',images='image',audio='audio',video='video',other='file',directories='folder').items():
            self.categories.checkboxes[key].setIcon(file_icon(kind,self))
        yield
        self.extension_groups = {}
        categories = category_labels()
        for key in CATEGORIES:
            group = FacetChoices(adoptable=lambda key: True, staged=True, search_label=categories[key])
            group.adopt_requested.connect(
                lambda key: self.adopt_facet("extension", "extensions", key)
            )
            self.categories.bodies[key].layout().addWidget(group)
            group.changed.connect(self.extension_changed)
            self.extension_groups[key] = group
        self.extension_choices = ExtensionSelection(self.extension_groups)
        self.categories.changed.connect(self.category_changed)
        types_section.content.addWidget(self.categories)
        yield
        storage_section = Section(ResultFilterTexts.tr("NAS folders"), flat=True, collapsible=True)
        layout.addWidget(storage_section)
        self.storage_section = storage_section
        from .folder_choices import FolderChoices

        self.shares = FolderChoices()
        self.shares.set_search_label(ResultFilterTexts.tr('NAS folders'))
        folder_note = QLabel(
            ResultFilterTexts.tr("Subfolders from loaded results; not the complete NAS structure.")
        )
        folder_note.setWordWrap(True)
        self.shares.setToolTip(folder_note.text())
        folder_note.hide()
        self.shares.changed.connect(self.choose_locations)
        storage_section.content.addWidget(self.shares)
        from .kit import CheckRow
        self.recycle_row=CheckRow(ResultFilterTexts.tr("Show recycle bin"),count=0);self.include_recycle=self.recycle_row.checkbox
        self.include_recycle.setChecked(False)
        from PySide6.QtWidgets import QSizePolicy
        self.include_recycle.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.recycle_count=self.recycle_row.count;storage_section.content.addWidget(self.recycle_row)
        reserve_count_size(self.recycle_count)
        self.update_recycle_tooltip()
        # Logical share keys remain unchanged; each row can later gain a folder subtree.
        yield
        self.more_types = self.shares.more
        self.extensions = TextField()
        #: The examples are file extensions and stay as they are.
        self.extensions.setPlaceholderText(ResultFilterTexts.tr("more extensions: pdf, docx"))
        self.dates_enabled_row=CheckRow(ResultFilterTexts.tr("Modification date"));self.dates_enabled=self.dates_enabled_row.checkbox
        self.date_from = DateField();self.date_from.setDate(QDate.currentDate().addYears(-1))
        self.date_to = DateField();self.date_to.setDate(QDate.currentDate())
        self.extra = Collapsible(ResultFilterTexts.tr("More result filters"),summary_wrap=True)
        
        self.kind = Choice()
        for label, key in (
            (ResultFilterTexts.tr("All results"), "all"),
            (ResultFilterTexts.tr("Files"), "files"),
            (ResultFilterTexts.tr("Folders"), "directories"),
        ):
            self.kind.addItem(label, key)
        # hidden-adapter: Saved legacy filters remain readable; Dateitypen is the visible type selector.
        self.kind.setParent(self);self.kind.hide()
        self.share_prefix = TextField()
        self.share_prefix.setPlaceholderText(ResultFilterTexts.tr("Folder not in the list"))
        self.share_prefix.setToolTip(ResultFilterTexts.tr("Replaces the selection in the tree. Folders already loaded are marked in the tree once the entry is complete."))
        yield
        from .availability_choices import AvailabilityChoices
        self.availability=AvailabilityChoices()
        #: Summary of a filter section without any restriction.
        everything=ResultFilterTexts.tr("all")
        availability_section=Section(ResultFilterTexts.tr("Availability"),flat=True,collapsible=True,expanded=False,summary=everything,summary_wrap=True);self.availability_section=availability_section;availability_section.content.addWidget(self.availability)
        yield
        self.match_source = FacetChoices()
        self.set_match_sources(())
        self.match_source.changed.connect(self.notify)
        source_section = Section(ResultFilterTexts.tr("Result source"), flat=True, collapsible=True, expanded=False,
                                 summary=everything, summary_wrap=True)
        source_section.add(self.match_source)
        self.source_section = source_section
        layout.addWidget(source_section)
        yield
        # Abnahme S-d, Punkt 7 und S-e, Punkt 7 (Entwurf 0520 A, B): ein Abschnitt „Schreibweise“ mit
        # „wie gesucht“ und den Gruppen „im Dateinamen“ und „im Inhalt“; während der Suche eingeklappt
        # mit „wird gesucht …“; sonst kein Abschnitt.
        from .spelling_filters import SpellingFilters
        self.spelling_filters = SpellingFilters(self)
        self.spelling_filters.changed.connect(self.spelling_choice_changed.emit)
        self.spelling_section = self.spelling_filters.section
        layout.addWidget(self.spelling_section)
        if layout_settings is not None:
            for key, section, default in (('types', types_section, True), ('storage', storage_section, True),
                                          ('sources', source_section, False)):
                path = f'result_filters/{key}/expanded'
                section.set_expanded(layout_settings.value(path, default, type=bool))
                section.toggled.connect(lambda expanded, path=path: layout_settings.setValue(path, expanded))
        yield
        layout.addWidget(self.account_section)
        add_local_photos_section(self, layout, layout_settings)
        layout.addWidget(availability_section)
        layout.addWidget(self.extra)
        yield
        self.name_all = TextField()
        self.name_any = TextField()
        self.name_none = TextField()
        from .kit import SizeField
        self.min_bytes=SizeField();self.max_bytes=SizeField()
        self.created_enabled_row=CheckRow(ResultFilterTexts.tr("Creation date"));self.created_enabled=self.created_enabled_row.checkbox
        self.created_from = DateField();self.created_from.setDate(QDate.currentDate().addYears(-1))
        self.created_to = DateField();self.created_to.setDate(QDate.currentDate())

        self.captured_enabled_row=CheckRow(ResultFilterTexts.tr("Date taken"));self.captured_enabled=self.captured_enabled_row.checkbox
        self.captured_from=DateField();self.captured_from.setDate(QDate.currentDate().addYears(-1))
        self.captured_to=DateField();self.captured_to.setDate(QDate.currentDate())
        yield
        self.extra.form.add_row('',self.captured_enabled_row)
        self.extra.form.add_row(ResultFilterTexts.tr('Taken from'),self.captured_from)
        self.extra.form.add_row(ResultFilterTexts.tr('Taken until'),self.captured_to)
        self.captured_enabled.toggled.connect(self.notify)
        self.captured_from.dateChanged.connect(self.notify);self.captured_to.dateChanged.connect(self.notify)
        self.original_only_row=CheckRow(ResultFilterTexts.tr("Original search only"));self.original_only=self.original_only_row.checkbox
        for label, widget in (
            (ResultFilterTexts.tr("Folder (path)"), self.share_prefix),
            ("", self.original_only_row),
        ):
            self.extra.form.add_row(label, widget)
        for label, widget in (
            (ResultFilterTexts.tr("Extensions"), self.extensions),
            (ResultFilterTexts.tr("Name contains all"), self.name_all), (ResultFilterTexts.tr("Name contains any"), self.name_any),
            (ResultFilterTexts.tr("Name without"), self.name_none), (ResultFilterTexts.tr("Size from"), self.min_bytes),
            (ResultFilterTexts.tr("Size up to"), self.max_bytes),
            ("", self.dates_enabled_row), (ResultFilterTexts.tr("Modified from"), self.date_from),
            (ResultFilterTexts.tr("Modified until"), self.date_to),
            ("", self.created_enabled_row), (ResultFilterTexts.tr("Created from"), self.created_from),
            (ResultFilterTexts.tr("Created until"), self.created_to)):
            self.extra.form.add_row(label, widget)
        yield
        for widget in (self.date_from,self.date_to,self.created_from,self.created_to,self.captured_from,self.captured_to):
            empty=date_placeholder()
            yield
            widget.setMinimumDate(QDate(100,1,1));widget.setSpecialValueText(empty);widget.setDate(widget.minimumDate());widget.lineEdit().setPlaceholderText(empty)
            widget.setCalendarPopup(True)
            widget.calendarWidget().setCurrentPage(QDate.currentDate().year(),QDate.currentDate().month())
            widget.dateChanged.connect(self.notify)
        yield
        self.owner_choices = FacetChoices(staged=True, decorate=self.decorate_owner, search_label=ResultFilterTexts.tr('Owner'))
        self.owner_choices.changed.connect(self.notify)
        self.owner_row = self.extra.form.add_row(ResultFilterTexts.tr('Owner'), self.owner_choices)
        self.drive_label_choices = FacetChoices(staged=True, decorate=self.decorate_drive_label,
                                                search_label=ResultFilterTexts.tr('Labels'))
        self.drive_label_choices.changed.connect(self.notify)
        self.drive_label_row = self.extra.form.add_row(ResultFilterTexts.tr('Labels'), self.drive_label_choices)
        layout.addWidget(self.scope)
        layout.addStretch()
        for widget in (
            self.name_all,
            self.name_any,
            self.name_none,
        ):
            widget.textChanged.connect(self.notify)
        self.extensions.textChanged.connect(self.extension_text_changed)
        self.share_prefix.textChanged.connect(self.prefix_changed)
        self.share_prefix.editingFinished.connect(self.commit_prefix)
        for widget in (self.kind, self.availability):
            widget.currentIndexChanged.connect(self.notify)
        for widget in (self.min_bytes, self.max_bytes):
            widget.changed.connect(lambda widget=widget: self.size_changed(widget))
        for widget in (
            self.dates_enabled,
            self.created_enabled,
            self.original_only,
            self.include_recycle,
        ):
            widget.toggled.connect(self.notify)

    def size_changed(self,widget):
        if self.restoring:return
        self.notify()

    def choose_locations(self):
        if self.restoring:return
        # A tree choice replaces the additional, unlisted path restriction.
        self.share_prefix.blockSignals(True);self.share_prefix.clear();self.share_prefix.blockSignals(False)
        self.notify()

    def prefix_changed(self,*args):
        if self.restoring:return
        if self.share_prefix.text():
            self.shares.selected_shares.clear();self.shares.selected_folders.clear();self.shares.excluded_folders.clear();self.shares.update_states()
        self.notify()

    def commit_prefix(self):
        if self.restoring:return
        prefix=self.share_prefix.text().rstrip('/')
        share=prefix[1:] if prefix.startswith('/') and '/' not in prefix[1:] else None
        if share in self.share_counts:
            self.shares.selected_shares={share};self.shares.selected_folders=set()
        elif prefix in self.known.get('folders',{}):
            self.shares.selected_shares=set();self.shares.selected_folders={prefix}
        else:return
        # Commit after editing, so /home is never consumed halfway through a longer path.
        self.shares.excluded_folders.clear();self.shares.update_states()
        self.share_prefix.blockSignals(True);self.share_prefix.clear();self.share_prefix.blockSignals(False)
        self.notify()

    def extension_text_changed(self,*args):
        if self.restoring:return
        self.clear_legacy_kind()
        now={v.strip().casefold().lstrip('.') for v in self.extensions.text().split(',') if v.strip().lstrip('.')}
        for ending in self._typed_endings-now:
            checkbox=self.extension_choices.checkboxes.get(ending)
            if checkbox:
                checkbox.blockSignals(True);checkbox.setChecked(False);checkbox.blockSignals(False)
        self._typed_endings=now
        self.extension_timer.start()

    def clear_legacy_kind(self):
        self.kind.blockSignals(True);self.kind.setCurrentIndex(self.kind.findData('all'));self.kind.blockSignals(False)

    def selected(self, widget):
        return widget.checked_values()

    def selected_endings(self):
        return {v.strip().casefold().lstrip('.') for v in self.extensions.text().split(',') if v.strip().lstrip('.')} | set(self.extension_choices.checked_values())

    def group_members(self,key):
        members=CATEGORIES[key][1]
        if key=='other':
            known=set().union(*(value[1] for value in CATEGORIES.values()))
            return (set(self.extension_counts)|self.selected_endings())-known
        return members

    def category_changed(self):
        if self.restoring:return
        self.clear_legacy_kind()
        endings=self.selected_endings()
        for key,checkbox in self.categories.checkboxes.items():
            previous=checkbox.property('selectionState')
            if previous is None or checkbox.checkState().value==previous:continue
            members=self.group_members(key)
            # From partial, a click selects the whole group.
            if checkbox.checkState()!=Qt.CheckState.Unchecked:
                endings.update(members)
                for ending in members:self.extension_counts.setdefault(ending,0)
            else:endings.difference_update(members)
        self.extensions.blockSignals(True);self.extensions.setText(', '.join(sorted(endings)));self.extensions.blockSignals(False)
        self.sync_list(self.extension_choices,self.extension_counts,tuple(endings),'extension',update_entry=True)
        self.notify()

    def extension_changed(self):
        if self.restoring:return
        self.clear_legacy_kind()
        known=set(self.extension_choices.checkboxes)
        endings=(self.selected_endings()-known)|set(self.extension_choices.checked_values())
        self.extensions.blockSignals(True);self.extensions.setText(', '.join(sorted(endings)));self.extensions.blockSignals(False)
        self.update_group_states(endings)
        shown=set(self.extension_choices.checkboxes)
        self.extensions.blockSignals(True);self.extensions.setText(', '.join(sorted(endings-shown)));self.extensions.blockSignals(False)
        self.notify()

    def update_group_states(self,endings):
        for key,checkbox in self.categories.checkboxes.items():
            members=self.group_members(key)
            if not members:
                checkbox.blockSignals(True);checkbox.setTristate(False)
                if key!='directories':checkbox.setChecked(False)
                checkbox.setProperty('selectionState',checkbox.checkState().value);checkbox.blockSignals(False);continue
            state=Qt.CheckState.Checked if members and members<=endings else Qt.CheckState.PartiallyChecked if members&endings else Qt.CheckState.Unchecked
            if checkbox.checkState() != state or checkbox.property('selectionState') != state.value:
                blocked = checkbox.blockSignals(True)
                checkbox.setTristate(True)
                checkbox.setCheckState(state)
                checkbox.setProperty('selectionState', state.value)
                checkbox.blockSignals(blocked)

    def set_accounts(self, accounts):
        self.accounts = {account.id: account for account in accounts}
        if self.built:
            self.set_account_selection(self.current.account_id)

    def set_search_accounts(self, identifiers):
        identifiers = tuple(identifiers)
        if not self.built:
            self.search_accounts = identifiers
            return
        if self.search_accounts != identifiers:
            self.search_accounts = identifiers
            self.set_account_selection(self.current.account_id)
        self.account_section.setVisible(len(identifiers) > 1)

    def set_account_selection(self, selection):
        from .kit.icons import account_dot

        if isinstance(selection, str):
            selection = (selection,) if selection else ()
        keys = tuple(dict.fromkeys((*self.search_accounts, *selection)))
        labels = {key: self.accounts[key].name if key in self.accounts else ResultFilterTexts.tr('Unknown account')
                  for key in keys}
        counts = {key: self.account_counts.get(key, 0) for key in keys}
        self.account_choice.sync(counts, selection, labels, keys)
        for key in keys:
            if key in self.accounts:
                box = self.account_choice.checkboxes[key]
                box.setIcon(account_dot(self.accounts[key].color, box))

    def show_spellings(self, summary, counts):
        """``summary`` ``None``: kein Abschnitt; Text: eingeklappt mit Text; leer: Zahlen je Zeile
        (``counts`` wie ``SpellingFilters.show``)."""
        self.spelling_filters.show(summary, counts)

    def set_match_sources(self, selection):
        if isinstance(selection, str):
            selection = () if selection == 'all' else (selection,)
        counts = {key: self.source_counts.get(key, 0) for key in SOURCE_KEYS
                  if key != 'both' or 'both' in selection}
        self.match_source.sync(counts, selection, source_labels(), SOURCE_KEYS)

    def values(self):
        date = lambda key, enabled: (
            getattr(self, key).date().toString("yyyy-MM-dd") if enabled and getattr(self,key).date()!=getattr(self,key).minimumDate() else ""
        )
        if not self.built:
            return self.current
        return ResultFilters(
            kind=self.kind.currentData(),
            extensions=", ".join(sorted(self.selected_endings())),
            share_prefix=self.share_prefix.text(),
            folders=tuple(sorted(self.shares.selected_folders)),
            excluded_folders=tuple(sorted(self.shares.excluded_folders)),
            name_all=self.name_all.text(),
            name_any=self.name_any.text(),
            name_none=self.name_none.text(),
            min_bytes=self.min_bytes.bytes(),
            max_bytes=self.max_bytes.bytes(),
            date_from=date("date_from", self.dates_enabled.isChecked()),
            date_to=date("date_to", self.dates_enabled.isChecked()),
            created_from=date("created_from", self.created_enabled.isChecked()),
            created_to=date("created_to", self.created_enabled.isChecked()),
            captured_from=date("captured_from",self.captured_enabled.isChecked()),
            captured_to=date("captured_to",self.captured_enabled.isChecked()),
            match_source=self.match_source.checked_values(),
            categories=tuple(key for key in self.selected(self.categories) if not self.group_members(key)),
            availability=self.availability.currentData(),
            shares=self.selected(self.shares),
            text=self.text.text(),
            original_only=self.original_only.isChecked(),
            exclude_recycle=not self.include_recycle.isChecked(),
            account_id=self.account_choice.checked_values(),
            photos_only=self.photos_only.isChecked(),
            **self.photo_terms,
            map_bounds=self.current.map_bounds,
            map_group=self.current.map_group,
            photo_without_location=self.current.photo_without_location,
            owners=self.owner_choices.checked_values(),
            drive_labels=self.drive_label_choices.checked_values(),
            **self.photo_facet_values(),
        )

    def photo_facet_values(self):
        """Runde A (7a): Vor dem ersten Aufklappen von „Photos“ gibt es keine Kästchen; dann gilt ``current``."""
        if self.photo_groups is None:
            from .photo_filters import photo_fields
            return {key: getattr(self.current, key) for key in photo_fields()}
        return {key: choices.checked_values() for key, (_, choices) in self.photo_facets.items()}

    def notify(self, *args):
        if self.restoring:
            return
        self.extension_timer.stop()
        self.update_group_states(self.selected_endings())
        self.current = self.values()
        self.update_photo_states()
        self.update_recycle_tooltip()
        fields=('min_bytes','max_bytes','extensions','share_prefix','name_all','name_any','name_none','date_from','date_to','created_from','created_to','original_only')
        defaults=ResultFilters()
        names = filter_labels()
        parts = [names[key] + ('' if key == 'original_only' else
                 ' ' + (getattr(self, key).text() if key in ('min_bytes', 'max_bytes') else str(getattr(self.current, key))))
                 for key in fields if getattr(self.current, key) != getattr(defaults, key)]
        if self.current.owners:
            parts.append(fill(ResultFilterTexts.tr('Owner (%1)'), str(len(self.current.owners))))
        if self.current.drive_labels:
            parts.append(fill(ResultFilterTexts.tr('Labels (%1)'), str(len(self.current.drive_labels))))
        #: Summary of "More result filters" when none of them is set.
        self.extra.set_summary(' · '.join(parts) or ResultFilterTexts.tr('none'))
        values=self.current.availability
        from ..storage_status import availability_labels
        labels = availability_labels()
        #: Summary of a filter section without any restriction.
        everything = ResultFilterTexts.tr('all')
        self.availability_section.set_summary(' · '.join(labels.get(key,key) for key in (values if isinstance(values,(tuple,list)) else (values,))) if values != 'all' else everything)
        sources = source_labels()
        self.source_section.set_summary(' · '.join(sources[key] for key in self.match_source.checked_values()) or everything)
        self.changed.emit(self.current)
        try:
            self.update_chips()
        except Exception:
            from .exceptions import report
            import sys
            report(sys.exc_info()[1])
        reason = ResultFilterTexts.tr('Turn on the matching filter first.')
        for widget in (self.date_from, self.date_to):
            set_enabled(widget, self.dates_enabled.isChecked(), reason)
        for widget in (self.captured_from, self.captured_to):
            set_enabled(widget, self.captured_enabled.isChecked(), reason)
        for widget in (self.created_from, self.created_to):
            set_enabled(widget, self.created_enabled.isChecked(), reason)

    def restore(self, filters):
        if isinstance(filters, Filters):
            filters = ResultFilters.from_dict(
                {
                    k: v
                    for k, v in filters.to_dict().items()
                    if k in ResultFilters.__dataclass_fields__
                }
            )
        if not self.built and filters == self.current == ResultFilters():
            self.changed.emit(self.current)
            self.set_chips_hidden()
            return
        self.complete()
        filters=self.translate_photo_terms(filters)
        self.photo_terms={name:getattr(filters,name) for name,_ in PHOTO_TERMS}
        endings={v.strip().casefold().lstrip('.') for v in filters.extensions.split(',') if v.strip()}
        for key in filters.categories:endings.update(self.group_members(key))
        filters=replace(filters,extensions=', '.join(sorted(endings)),categories=tuple(key for key in filters.categories if not self.group_members(key)))
        self.extension_timer.stop()
        self._typed_endings=set()
        self.restoring = True
        self.current = filters
        try:
            for key in (
                "text",
                "extensions",
                "share_prefix",
                "name_all",
                "name_any",
                "name_none",
            ):
                getattr(self, key).setText(getattr(filters, key))
            self.availability.set_values(filters.availability)
            self.set_account_selection(filters.account_id)
            self.photos_only.setChecked(filters.photos_only)
            self.sync_owners()
            self.sync_drive_labels()
            self.sync_photo_facets()
            self.kind.setCurrentIndex(self.kind.findData(filters.kind))
            self.set_match_sources(filters.match_source)
            for key in ("min_bytes", "max_bytes"):
                getattr(self, key).set_bytes(getattr(filters, key))
            self.original_only.setChecked(filters.original_only)
            self.include_recycle.setChecked(not filters.exclude_recycle)
            self.captured_enabled.setChecked(bool(filters.captured_from or filters.captured_to))
            self.dates_enabled.setChecked(bool(filters.date_from or filters.date_to))
            self.created_enabled.setChecked(
                bool(filters.created_from or filters.created_to)
            )
            for key in ("date_from", "date_to", "created_from", "created_to", "captured_from", "captured_to"):
                getattr(self,key).setDate(getattr(self,key).minimumDate())
                if getattr(filters, key):
                    getattr(self, key).setDate(
                        QDate.fromString(getattr(filters, key), "yyyy-MM-dd")
                    )
            self.sync_list(
                self.categories, self.category_counts, filters.categories, "category"
            )
            self.shares.set_folders(self.known.get("folders", {}), filters.folders,filters.excluded_folders)
            self.sync_list(
                self.shares,
                self.share_counts,
                filters.shares or ((filters.share,) if filters.share else ()),
                "share",
            )
            self.sync_list(
                self.extension_choices,
                self.extension_counts,
                tuple(v.strip() for v in filters.extensions.split(",") if v.strip()),
                "extension",update_entry=True,
            )
        finally:
            self.restoring = False
        self.notify()

    def sync_list(self, widget, counts, selected, dimension, *, update_entry=False):
        if dimension == "extension":
            selected = tuple(key.strip().lstrip(".").casefold() for key in selected)
            for category, group in self.extension_groups.items():
                accepts = (
                    lambda key: next(
                        (c for c, (_, exts) in CATEGORIES.items() if key in exts),
                        "other",
                    )
                    == category
                )
                subset = {key: value for key, value in counts.items() if accepts(key)}
                chosen = tuple(key for key in selected if accepts(key))
                labels = {key: extension_label(key) for key in set(subset) | set(chosen)}
                group.sync(subset, chosen, labels)
                if any(not subset.get(key) for key in chosen):
                    self.types_section.set_expanded(True)
                    self.categories.entries[category].layout().itemAt(0).widget().set_expanded(True)
            self.update_group_states(set(selected))
            # The free entry only contains endings absent from the visible list.
            shown=set(self.extension_choices.checkboxes)
            free=set(selected)-shown
            typed={v.strip().lstrip('.').casefold() for v in self.extensions.text().split(',') if v.strip().lstrip('.')}
            if update_entry and free!=typed:
                self.extensions.blockSignals(True);self.extensions.setText(', '.join(sorted(free)));self.extensions.blockSignals(False)
        else:
            if dimension=="category":
                endings={v.strip() for v in self.current.extensions.split(",") if v.strip()}
                selected=tuple(set(selected)|{key for key in CATEGORIES if self.group_members(key) & endings})
            labels = category_labels() if dimension == "category" else None
            widget.sync(
                counts,
                selected,
                labels,
                list(CATEGORIES) if dimension == "category" else None,
            )

    def show_more(self, *args):
        self.shares.refresh_visibility()
        for group in self.extension_groups.values():
            group.refresh_visibility()

    def update_recycle_tooltip(self):
        count = int(self.recycle_count.text() or 0)
        text = (ResultFilterTexts.tr('%Ln result(s) from the recycle bin shown', '', count) if self.include_recycle.isChecked()
                else ResultFilterTexts.tr('%Ln result(s) from the recycle bin hidden', '', count))
        self.recycle_row.setToolTip(text)
        self.include_recycle.setToolTip(text)

    def reveal_body(self, visible=True):
        if visible:
            self.complete()
        body = self.body_widget if visible else self.empty_body
        if self.sidebar_stack.currentWidget() is not body:
            self.sidebar_stack.setCurrentWidget(body)

    def set_photos_present(self, available, matches=None):
        self.photos_present |= bool(available or matches)
        if not self.built:
            self._photos_later = available, matches
            return
        if self.photos_section.isHidden() == self.photos_present:
            self.photos_section.setVisible(self.photos_present)
        if matches is not None:
            self.photos_section.set_summary(ResultFilterTexts.tr('%Ln photo(s)', '', matches) if matches
                                            else ResultFilterTexts.tr('no photos in the results'))
            available = bool(matches)
            header = self.photos_section.header
            if header.isEnabledTo(header.parentWidget()) != available:
                header.setEnabled(available)
            expanded = available and self.photos_section.expanded
            if self.photos_section.body.isHidden() == expanded:
                self.photos_section.body.setVisible(expanded)

    def present_empty(self, loaded, *, searched=False):
        self.has_results |= bool(loaded)
        active = self.current.to_dict(save=False) != ResultFilters().to_dict()
        text = (ResultFilterTexts.tr('No results to filter.') if searched
                else ResultFilterTexts.tr('Filters appear after the first search.'))
        if self.empty_hint.text() != text:
            self.empty_hint.setText(text)
        self.reveal_body(self.has_results or bool(self.current.extensions))
        self.empty_reset_button.setVisible(not self.has_results and active)

    def reset_facets(self):
        self.has_results = False
        self.photos_present = False
        self.photos_section.hide()
        self.categories.reset_row_order()
        self.category_counts = {}
        self.extension_counts = {}
        self.share_counts = {}
        self.photo_counts = {}
        self._presented_facets = None
        self.known.clear()
        self.set_facets({"categories": {}, "extensions": {}, "shares": {}})

    def set_scope(self, count, total):
        self.subtitle.setText(ResultFilterTexts.tr("Applies only to results already loaded."))
        self.scope.setText(
            ResultFilterTexts.tr("The result filter currently covers only the loaded results.")
            if count < total
            else (
                ResultFilterTexts.tr("All delivered results loaded.")
                if count
                else ResultFilterTexts.tr("No results loaded yet.")
            )
        )

    def adopt_facet(self, dimension, key, value):
        equivalent = facet_equivalent(dimension, value)
        if not equivalent:
            return
        # The NAS chip replaces the local selection; one place per setting.
        current = getattr(self.current, key)
        if isinstance(current, tuple):
            remaining = tuple(item for item in current if item != value)
        else:
            remaining = ", ".join(
                item.strip() for item in current.split(",") if item.strip() != value
            )
        self.restore(replace(self.current, **{key: remaining}))
        self.nas_requested.emit(equivalent)

    def remove_filter(self, key):
        if key == 'map_bounds':
            view = getattr(getattr(self.window(), 'tiles', None), 'photo_map', None)
            if view is not None and view.only_bounds:
                view.couple(False)
                return
        changes = {key: getattr(ResultFilters(), key)}
        if key in {"categories","extensions"}:changes.update(categories=(),extensions="")
        if key in {"date_from", "date_to"}:
            changes.update(date_from="", date_to="")
        if key in {"created_from", "created_to"}:
            changes.update(created_from="", created_to="")
        self.restore(replace(self.current, **changes))

    def update_chips(self):
        from .result_filter_chips import update_chips

        update_chips(self)

    def focus_availability(self):
        self.show_sidebar();self.reveal_body()
        self.availability_section.set_expanded(True)
        area=scroll_parent(self)
        if area:area.ensureWidgetVisible(self.availability_section)

    def focus_storage(self):
        self.show_sidebar()
        self.reveal_body()
        area=scroll_parent(self)
        if area:area.ensureWidgetVisible(self.shares)

    def show_sidebar(self):
        button=getattr(self.window(),'filter_button',None)
        if button is not None:button.setChecked(True)

    def focus_types(self):
        self.show_sidebar()
        self.reveal_body()
        area=scroll_parent(self)
        if area:area.ensureWidgetVisible(self.types_section)
        self.types_section.setFocus()

    def remove_member(self, key, member):
        value = getattr(self.current, key)
        if isinstance(value, tuple):
            self.restore(
                replace(
                    self.current,
                    **{key: tuple(item for item in value if item != member)},
                )
            )
        elif key == "extensions":
            self.restore(
                replace(
                    self.current,
                    extensions=", ".join(
                        item.strip()
                        for item in value.split(",")
                        if item.strip() != member
                    ),
                )
            )
        else:
            self.remove_filter(key)
