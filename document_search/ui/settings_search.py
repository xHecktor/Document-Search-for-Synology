"""The Search settings page follows the binding template literally."""
from PySide6.QtCore import QObject

from .kit import Section, Form, Button, CheckGroup, Hint, LimitField, NumberField
from ..formatting import number
from ..search.result_memory import MAX_LOAD_STEP, MAX_MEMORY_MB, default_memory_mb, hits_for_memory



SYNOLOGY_DRIVE = 'Synology Drive'


class SettingsSearchTexts(QObject):
    pass


def load_step_help():
    return SettingsSearchTexts.tr("With a number the app loads that many results and stops; continue with “Next …” or “Load all” in the footer.")


def build_load_controls(dialog):
    """Abnahme L, Punkt 1 und 6 (Entwurf laden-speicher-0530 E, Legende 5 und 6)."""
    config = dialog.config
    # N Punkt 3: Treffer sind Mengen, Tausendertrennzeichen nach der Region („1.000“).
    dialog.load_step = NumberField(0, MAX_LOAD_STEP, config.load_step, grouped=True)
    dialog.load_step.setMaximumWidth(90)
    dialog.load_step_note = Hint(SettingsSearchTexts.tr("0 = load all results in the background"), wrap=False)
    from ..ocr import capacity

    dialog.result_memory_total = capacity.specs()[1]
    standard = default_memory_mb(dialog.result_memory_total)
    dialog.result_memory_set = config.result_memory_mb is not None
    dialog.result_memory_mb = LimitField(config.result_memory_mb or standard, maximum=MAX_MEMORY_MB)
    dialog.result_memory_hits = Hint(wrap=False)
    dialog.result_memory_help = Hint()

    def typed(_value=None):
        if not getattr(dialog, '_result_memory_filling', False):
            dialog.result_memory_set = True
        refresh_memory(dialog)

    dialog.result_memory_mb.limit_changed.connect(typed)
    dialog.result_memory_mb.lineEdit().textEdited.connect(lambda _text: typed())
    refresh_memory(dialog)


def refresh_memory(dialog, total_mb=None):
    """Show "enough for about N hits" while typing; without an own choice the default follows ``specs()``."""
    if total_mb is not None:
        dialog.result_memory_total = total_mb
    field = dialog.result_memory_mb
    if not dialog.result_memory_set:
        dialog._result_memory_filling = True
        try:
            field.set_limit(default_memory_mb(dialog.result_memory_total))
        finally:
            dialog._result_memory_filling = False
    text = field.lineEdit().text()
    digits = ''.join(ch for ch in text if ch.isdigit())
    value = int(digits) if digits else field.limit() or 0
    #: %1 is a number of hits with thousands separators.
    dialog.result_memory_hits.setText(SettingsSearchTexts.tr("enough for about %1 results").replace('%1', number(hits_for_memory(value))))
    gigabytes = max(1, round(dialog.result_memory_total / 1024))
    #: %1 is the memory of this PC in GB.
    dialog.result_memory_help.setText(SettingsSearchTexts.tr("Default: a quarter of the memory (here %1 GB). Loading stops when the limit is reached.").replace('%1', str(gigabytes)))


def chosen_memory(dialog):
    """``None`` (Standard folgt dem Arbeitsspeicher), solange der Nutzer nichts selbst gesetzt hat."""
    value = dialog.result_memory_mb.limit()
    if not dialog.result_memory_set or not value or value == default_memory_mb(dialog.result_memory_total):
        return None
    return max(1, int(value))

def attach(dialog):
    for _ in attach_steps(dialog):pass


def attach_steps(dialog):
    owner = dialog.parentWidget()
    flow = getattr(owner, 'search_flow_part', None)
    config = dialog.config
    body = dialog._page_hosts['search'].widget()
    layout = body.layout()
    dialog.include_drive_shared = dialog.make_check(
        SettingsSearchTexts.tr("Include files shared with me (Synology Drive)"), config.include_drive_shared)
    dialog.drive_status = Hint(SettingsSearchTexts.tr("Availability is checked at the first search."))
    yield
    dialog.history_enabled = dialog.make_check(SettingsSearchTexts.tr("Use local search history"), config.history_enabled)
    dialog.history_limit = dialog.number(config.history_limit, 1, 2000)
    dialog.history_days = dialog.number(config.history_days, 1, 3650)
    yield
    dialog.remembered_count = Hint()
    dialog.remembered_reset = Button(SettingsSearchTexts.tr("Manage …"))
    if owner is not None and hasattr(owner, 'manage_related_terms'):
        dialog.remembered_reset.clicked.connect(lambda: owner.manage_related_terms(parent=dialog))
    if flow is not None:
        flow.related.remembered_changed.connect(dialog.refresh_remembered_count)
    yield
    drive = Section(SYNOLOGY_DRIVE)
    yield
    layout.addWidget(drive)
    form = Form()
    drive.add(form)
    yield
    form.add_row(SettingsSearchTexts.tr("Shared with me"), dialog.include_drive_shared, help_text=dialog.drive_status)
    yield
    history = Section(SettingsSearchTexts.tr("History"))
    layout.addWidget(history)
    form = Form()
    yield
    history.add(form)
    open_history = Button(SettingsSearchTexts.tr("Open my searches …"))
    open_history.clicked.connect(dialog.open_history)
    yield
    form.add_row(SettingsSearchTexts.tr("Search history"), dialog.history_enabled, open_history)
    form.add_row(SettingsSearchTexts.tr("At most entries"), dialog.history_limit)
    form.add_row(SettingsSearchTexts.tr("Keep (days)"), dialog.history_days)
    yield
    for spin in (dialog.history_limit, dialog.history_days):
        spin.setFixedWidth(90)
        yield
    dialog.remembered_count.setWordWrap(True)
    related = Section(SettingsSearchTexts.tr("Spelling and similar terms"))
    yield
    layout.addWidget(related)
    form = Form()
    related.add(form)
    yield
    dialog.spelling_enabled = dialog.make_check(SettingsSearchTexts.tr("Mark possible typos"), config.spelling_enabled)
    form.add_row(SettingsSearchTexts.tr("Spelling"), dialog.spelling_enabled,
                 help_text=SettingsSearchTexts.tr("Words you exclude with “never mark again” are listed in your own search words."))
    # Abnahme S-d, Punkt 11 (Entwurf suchwoerter-0452f F, Legende 10): direkt unter „Rechtschreibung“.
    dialog.name_spellings = dialog.make_check(SettingsSearchTexts.tr("Also search spellings in the filename"), config.name_spellings)
    # Abnahme S-e, Punkt 12 (Entwurf schreibweisen-inhalt-0520 D, Legende 7): zweites Kästchen der Zeile;
    # N Punkt 4: beide Kästchen untereinander in einer Zeile (CheckGroup), Hilfetexte darunter.
    dialog.content_spellings = dialog.make_check(SettingsSearchTexts.tr("Also search split words and umlauts in the content"),
                                                 config.content_spellings)
    dialog.spellings_group = CheckGroup([dialog.name_spellings, dialog.content_spellings], vertical=True)
    #: The examples are German words with a typo, an umlaut written out and a word split at the line end.
    form.add_row(SettingsSearchTexts.tr("Spellings"), dialog.spellings_group,
                 help_text=SettingsSearchTexts.tr("Also searches filenames with typos or umlauts written out (for example “kuendigung” for “kündigung”). Also finds “Rech-nung” at the end of a line or “Ueberweisung” in a bank statement when you search for “Rechnung” or “Überweisung”. These results come a little later and can be hidden in the result filter."))
    from .settings_dictionaries import search_options
    dictionary = getattr(getattr(owner, '_runtime', None), 'dictionary', None)
    dialog.remember_related_choices = dialog.make_check(
        SettingsSearchTexts.tr("Remember chosen terms"), dialog.config.remember_related_choices)
    form.add_row(SettingsSearchTexts.tr("Choice"), dialog.remember_related_choices,
                 help_text=SettingsSearchTexts.tr("Terms you tick are ticked again the next time you search for the same word."))
    yield from search_options(form, dialog, dictionary, flow, staged=True)
    form.add_row(SettingsSearchTexts.tr("Edited terms"), dialog.remembered_count, dialog.remembered_reset, help_text=SettingsSearchTexts.tr("Reset single or all terms in the window “Manage similar terms”. You edit your own words, also those from “never mark again”, in the same window."))
    dialog.refresh_remembered_count()
    yield
    # Abnahme L (Entwurf laden-speicher-0530 E): zwei Zeilen statt vier; Drive-Treffergrenze,
    # Max. Treffer im RAM, Erste Treffergruppe und Nachladen entfallen (Legende 7).
    performance = Section(SettingsSearchTexts.tr("Performance"), collapsible=True, expanded=False, summary=SettingsSearchTexts.tr("Load step, memory for results"))
    layout.addWidget(performance)
    form = Form()
    yield
    performance.add(form)
    form.add_row(SettingsSearchTexts.tr("Results per load step"), dialog.load_step, dialog.load_step_note, help_text=load_step_help())
    yield
    form.add_row(SettingsSearchTexts.tr("Memory for results"), dialog.result_memory_mb, dialog.result_memory_hits,
                 help_text=dialog.result_memory_help)
    yield
    layout.addStretch()
    yield
