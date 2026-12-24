"""Sections of the result filters, built in steps after the window has appeared."""
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QWidget

from ..search.facets import CATEGORIES
from .facet_choices import FacetChoices
from .kit import Form, Section
from .scrolling import scroll_parent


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


class StepwiseSections:
    """Part of ``ResultFilterPanel``: builds ``body_widget``, which is hidden until the first search."""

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
            if self._spellings_later is not None:
                self.show_spellings(*self._spellings_later)
        finally:
            self.blockSignals(blocked)
        self.sidebar_stack.updateGeometry()  # the hidden page does not announce its size
        self.order_focus()

    def show_spellings(self, summary, counts):
        """``summary`` ``None``: no section; text: collapsed with this text; empty: a number per line
        (``counts`` as for ``SpellingFilters.show``)."""
        if self.built:
            self.spelling_filters.show(summary, counts)
        else:
            self._spellings_later = summary, counts

    def reset_stale_counts(self):
        if self.built:
            self.availability.set_stale_counts({})

    def focus_order(self):
        """Fields of the sections from top to bottom; lists inside a row of another list follow that list.

        Not read with ``nextInFocusChain``: PySide then takes each widget for a child of the previous one and
        invalidates it together with an unrelated window."""
        order, inner = [], {}

        def add_inner(owner):
            for choices, widgets in list(inner.items()):
                if owner is None or not owner.isAncestorOf(choices):
                    order.extend(widgets)
                    del inner[choices]

        outer = None
        for widget in self.body_widget.findChildren(QWidget):
            if widget.focusPolicy() == Qt.FocusPolicy.NoFocus or widget.window() is not self.window():
                continue
            lists, parent = [], widget.parentWidget()
            while parent is not self.body_widget:
                if isinstance(parent, FacetChoices):
                    lists.append(parent)
                parent = parent.parentWidget()
            if not lists or lists[-1] is not outer:
                add_inner(lists[-1] if lists else None)
                outer = lists[-1] if lists else None
            (inner.setdefault(lists[0], []) if len(lists) > 1 else order).append(widget)
        add_inner(None)
        return order

    def order_focus(self):
        """Tab reaches the sections after the text field, also if other widgets were created before them."""
        sections = self.focus_order()
        before = self.text
        for widget in sections:
            QWidget.setTabOrder(before, widget)
            before = widget

    def schedule_build(self):
        """Build the rest in the event loop, one part per turn, and wait while the user types."""
        activity = getattr(self.window(), 'activity', None)
        if self._building is None:
            return
        if activity is not None and time.monotonic() - activity.last_input_at < .35:
            QTimer.singleShot(100, self, self.schedule_build)
        elif self.build_next():
            QTimer.singleShot(0, self, self.schedule_build)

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
