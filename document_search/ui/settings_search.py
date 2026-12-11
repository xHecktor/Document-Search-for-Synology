"""The Search settings page follows the binding template literally."""
from .kit import Section, Form, Button, CheckGroup, Hint, LimitField, NumberField
from ..search.result_memory import (MAX_LOAD_STEP, MAX_MEMORY_MB, default_memory_mb, hits_for_memory,
                                    number)

LOAD_STEP_HELP = ('Bei einer Zahl lädt die App so viele Treffer und hält an; weiter mit „Nächste …“ '
                  'oder „Alle laden“ in der Fußzeile.')


def build_load_controls(dialog):
    """Abnahme L, Punkt 1 und 6 (Entwurf laden-speicher-0530 E, Legende 5 und 6)."""
    config = dialog.config
    # N Punkt 3: Treffer sind Mengen, Tausendertrennzeichen nach der Region („1.000“).
    dialog.load_step = NumberField(0, MAX_LOAD_STEP, config.load_step, grouped=True)
    dialog.load_step.setMaximumWidth(90)
    dialog.load_step_note = Hint('0 = alle Treffer im Hintergrund laden', wrap=False)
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
    """Anzeige „reicht für etwa N Treffer“ beim Tippen; ohne eigene Wahl folgt der Standard ``specs()``."""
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
    dialog.result_memory_hits.setText(f'reicht für etwa {number(hits_for_memory(value))} Treffer')
    gigabytes = max(1, round(dialog.result_memory_total / 1024))
    dialog.result_memory_help.setText(f'Voreingestellt: ein Viertel des Arbeitsspeichers (hier {gigabytes} GB). '
                                      'Ist die Grenze erreicht, hört das Laden auf.')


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
        'Für mich freigegebene Dateien (Synology Drive) einbeziehen', config.include_drive_shared)
    dialog.drive_status = Hint('Verfügbarkeit wird bei der ersten Suche geprüft.')
    yield
    dialog.history_enabled = dialog.make_check('Lokalen Suchverlauf verwenden', config.history_enabled)
    dialog.history_limit = dialog.number(config.history_limit, 1, 2000)
    dialog.history_days = dialog.number(config.history_days, 1, 3650)
    yield
    dialog.remembered_count = Hint()
    dialog.remembered_reset = Button('Verwalten …')
    if owner is not None and hasattr(owner, 'manage_related_terms'):
        dialog.remembered_reset.clicked.connect(lambda: owner.manage_related_terms(parent=dialog))
    if flow is not None:
        flow.related.remembered_changed.connect(dialog.refresh_remembered_count)
    yield
    drive = Section('Synology Drive')
    yield
    layout.addWidget(drive)
    form = Form()
    drive.add(form)
    yield
    form.add_row('Für mich freigegeben', dialog.include_drive_shared, help_text=dialog.drive_status)
    yield
    history = Section('Verlauf')
    layout.addWidget(history)
    form = Form()
    yield
    history.add(form)
    open_history = Button('Meine Suchen öffnen …')
    open_history.clicked.connect(dialog.open_history)
    yield
    form.add_row('Suchverlauf', dialog.history_enabled, open_history)
    form.add_row('Höchstens Einträge', dialog.history_limit)
    form.add_row('Aufbewahren (Tage)', dialog.history_days)
    yield
    for spin in (dialog.history_limit, dialog.history_days):
        spin.setFixedWidth(90)
        yield
    dialog.remembered_count.setWordWrap(True)
    related = Section('Rechtschreibung und ähnliche Begriffe')
    yield
    layout.addWidget(related)
    form = Form()
    related.add(form)
    yield
    dialog.spelling_enabled = dialog.make_check('Mögliche Tippfehler markieren', config.spelling_enabled)
    form.add_row('Rechtschreibung', dialog.spelling_enabled,
                 help_text='Wörter, die du mit „nie mehr markieren“ ausnimmst, stehen in den eigenen Suchwörtern.')
    # Abnahme S-d, Punkt 11 (Entwurf suchwoerter-0452f F, Legende 10): direkt unter „Rechtschreibung“.
    dialog.name_spellings = dialog.make_check('Schreibweisen im Dateinamen mitsuchen', config.name_spellings)
    # Abnahme S-e, Punkt 12 (Entwurf schreibweisen-inhalt-0520 D, Legende 7): zweites Kästchen der Zeile;
    # N Punkt 4: beide Kästchen untereinander in einer Zeile (CheckGroup), Hilfetexte darunter.
    dialog.content_spellings = dialog.make_check('Getrennte Wörter und Umlaute im Inhalt mitsuchen',
                                                 config.content_spellings)
    dialog.spellings_group = CheckGroup([dialog.name_spellings, dialog.content_spellings], vertical=True)
    form.add_row('Schreibweisen', dialog.spellings_group,
                 help_text='Sucht zusätzlich Dateinamen mit Tippfehlern oder umgeschriebenen Umlauten '
                           '(z. B. „kuendigung“ zu „kündigung“). Findet auch „Rech-nung“ am Zeilenende oder '
                           '„Ueberweisung“ im Kontoauszug, wenn du „Rechnung“ oder „Überweisung“ suchst. Die '
                           'Treffer kommen etwas später dazu und lassen sich im Trefferfilter ausblenden.')
    from .settings_dictionaries import search_options
    dictionary = getattr(getattr(owner, '_runtime', None), 'dictionary', None)
    dialog.remember_related_choices = dialog.make_check(
        'Ausgewählte Begriffe merken', dialog.config.remember_related_choices)
    form.add_row('Auswahl', dialog.remember_related_choices,
                 help_text='Begriffe, die du anhakst, sind bei der nächsten Suche nach demselben Wort wieder angehakt.')
    yield from search_options(form, dialog, dictionary, flow, staged=True)
    form.add_row('Bearbeitete Begriffe', dialog.remembered_count, dialog.remembered_reset, help_text='Zurücksetzen einzelner oder aller Begriffe im Fenster „Ähnliche Begriffe verwalten“. Eigene Wörter, auch aus „nie mehr markieren“, bearbeitest du im selben Fenster.')
    dialog.refresh_remembered_count()
    yield
    # Abnahme L (Entwurf laden-speicher-0530 E): zwei Zeilen statt vier; Drive-Treffergrenze,
    # Max. Treffer im RAM, Erste Treffergruppe und Nachladen entfallen (Legende 7).
    performance = Section('Leistung', collapsible=True, expanded=False, summary='Ladeschritt, Speicher für Treffer')
    layout.addWidget(performance)
    form = Form()
    yield
    performance.add(form)
    form.add_row('Treffer je Ladeschritt', dialog.load_step, dialog.load_step_note, help_text=LOAD_STEP_HELP)
    yield
    form.add_row('Speicher für Treffer', dialog.result_memory_mb, dialog.result_memory_hits,
                 help_text=dialog.result_memory_help)
    yield
    layout.addStretch()
    yield
