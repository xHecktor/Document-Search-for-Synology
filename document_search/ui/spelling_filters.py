"""Trefferfilter „Schreibweise“ für S-d und S-e (Abnahme S-e, Punkt 7; Entwurf schreibweisen-inhalt-0520 A, B).

„wie gesucht“, darunter die Gruppenzeilen „im Dateinamen“ (Schreibweisen von S-d) und „im Inhalt“
(gefundene Arten von S-e) wie im Abschnitt Photos (``FacetChoices(group_rows=True, tristate=True)``):
ein Haken an der Gruppe wählt alle Einträge darunter. Alle Haken des Abschnitts gelten als „oder“.
Gruppe nur mit Funden, Abschnitt nur, wenn S-d oder S-e etwas findet; während der Suche eingeklappt
mit „wird gesucht …“.
"""
from PySide6.QtCore import QObject, Qt, Signal

from .facet_choices import FacetChoices
from .kit import Section

AS_SEARCHED = 'wie gesucht'
NAME, CONTENT = 'name', 'inhalt'
GROUP_LABELS = {NAME: 'im Dateinamen', CONTENT: 'im Inhalt'}
TITLE = 'Schreibweise'


def group_row(choices, key):
    return choices.entries[key].layout().itemAt(0).widget()


class SpellingFilters(QObject):
    """Abschnitt „Schreibweise“: ``section`` gehört in die Seitenleiste; ``changed`` meldet die Haken
    (Schlüssel: ``wie gesucht``, Schreibweise aus S-d, ``inhalt:<Art>``)."""
    changed = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.section = Section(TITLE, flat=True, collapsible=True, expanded=True, summary_wrap=True)
        self.plain = FacetChoices(search_label='Schreibweisen')
        self.groups = FacetChoices(expandable=True, tristate=True, group_rows=True)
        self.members = {NAME: FacetChoices(search_label='Schreibweisen im Dateinamen'),
                        CONTENT: FacetChoices(search_label='Schreibweisen im Inhalt')}
        self.section.add(self.plain)
        self.section.add(self.groups)
        self.groups.sync({}, order=(NAME, CONTENT), labels=GROUP_LABELS)
        for key, choices in self.members.items():
            self.groups.bodies[key].layout().addWidget(choices)
            row = group_row(self.groups, key)
            row.set_expanded(True)
            row.checkbox.clicked.connect(lambda _checked=False, key=key: self.choose_group(key))
            choices.changed.connect(self.emit_changed)
        self.plain.changed.connect(self.emit_changed)
        self.labels = {}
        self.section.hide()

    # Anzeige ------------------------------------------------------------------------
    def show(self, summary, counts):
        """``summary`` ``None``: kein Abschnitt; Text: eingeklappt mit Text; leer: Zahlen je Zeile.
        ``counts``: ``dict(plain=…, name=…, inhalt=…, labels=…)`` mit ``{Schlüssel: Zahl}``."""
        section = self.section
        if summary is None or summary:
            self.sync({})
            if summary is None:
                section.hide()
                return
            section.show()
            section.set_summary(summary)
            section.set_expanded(False)
            return
        section.show()
        section.set_summary('')
        self.sync(counts)
        section.set_expanded(True)

    def sync(self, counts):
        selected = set(self.checked_values())
        self.labels = dict(counts.get('labels', {}))
        plain = counts.get('plain', {})
        self.plain.sync(plain, tuple(key for key in selected if key in plain), order=tuple(plain))
        totals = {}
        for key, choices in self.members.items():
            values = counts.get(key, {})
            order = counts.get('order', {}).get(key) or sorted(values, key=lambda item: (-values[item], item))
            choices.sync(values, tuple(item for item in selected if item in values), labels=self.labels,
                         order=tuple(order))
            if values:
                totals[key] = sum(values.values())
        blocked = self.groups.blockSignals(True)
        self.groups.sync(totals, (), labels=GROUP_LABELS, order=(NAME, CONTENT), update_selection=False)
        self.groups.blockSignals(blocked)
        self.update_group_states()

    def update_group_states(self):
        for key, choices in self.members.items():
            if key not in self.groups.entries:
                continue
            box = group_row(self.groups, key).checkbox
            available = set(choices.available)
            checked = set(choices.checked_values()) & available
            state = (Qt.CheckState.Checked if available and checked == available
                     else Qt.CheckState.PartiallyChecked if checked else Qt.CheckState.Unchecked)
            if box.checkState() != state:
                blocked = box.blockSignals(True)
                box.setTristate(True)
                box.setCheckState(state)
                box.blockSignals(blocked)

    # Haken ------------------------------------------------------------------------------
    def choose_group(self, key):
        """Klick auf „im Dateinamen“ oder „im Inhalt“: alle Einträge wählen, bei voller Auswahl leeren."""
        choices = self.members[key]
        available = [item for item in choices.checkboxes if item in choices.available]
        clear = bool(available) and all(choices.checkboxes[item].isChecked() for item in available)
        for item in available:
            box = choices.checkboxes[item]
            if box.isChecked() == clear:
                blocked = box.blockSignals(True)
                box.setChecked(not clear)
                box.blockSignals(blocked)
        self.emit_changed()

    def emit_changed(self):
        self.update_group_states()
        self.changed.emit(self.checked_values())

    def all_choices(self):
        return (self.plain, *self.members.values())

    def checked_values(self):
        return tuple(key for choices in self.all_choices() for key in choices.checked_values()
                     if key in choices.available)

    def clear(self):
        for choices in self.all_choices():
            choices.sync({}, ())
        self.update_group_states()

    # Testlauf -----------------------------------------------------------------------------------
    def label(self, key):
        return self.labels.get(key, key)

    def counts_by_label(self):
        """``{Zeile: Zahl}`` aller sichtbaren Einträge (ohne Gruppenzeilen)."""
        return {self.label(key): int(choices.numbers[key].text()) for choices in self.all_choices()
                for key in choices.checkboxes if key in choices.available}

    def group_labels(self):
        """Sichtbare Gruppenzeilen („im Dateinamen“, „im Inhalt“)."""
        return [GROUP_LABELS[key] for key in (NAME, CONTENT) if key in self.groups.available]

    def set_checked_labels(self, labels):
        """Haken genau bei den Zeilen mit diesen Namen (wie ein Klick je Zeile)."""
        labels = set(labels)
        for choices in self.all_choices():
            for key, box in choices.checkboxes.items():
                wanted = key in choices.available and self.label(key) in labels
                if box.isChecked() != wanted:
                    box.setChecked(wanted)
