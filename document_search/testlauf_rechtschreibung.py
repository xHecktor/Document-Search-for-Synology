"""Teil S10: Testlauf-Aktionen ``rechtschreibung_aufbau`` und ``rechtschreibung_faelle`` (Plan 0470).

``rechtschreibung_aufbau`` wartet, bis die Wortlisten der gewählten Sprachen aufgebaut sind, und
meldet Zustand, Dauer und Dateigröße je Sprache sowie die Wartezeit.
``rechtschreibung_faelle`` tippt die festen Fälle aus dem Labor (``FIXED``, ``DOCUMENT_COMPOUNDS``,
``RIGHT`` im Laborskript ``vorschlag_probe.py``) wie ein Anwender ins Suchfeld (Wort, Leerzeichen); geprüft
wird über den echten Weg der App (``SearchField.word_finished`` → Prüfung im Hintergrund). Im
Bericht: Treffer unter den ersten drei, von selbst ersetzt (Regel C), markierte richtige Wörter,
Zeit je Wort (Median, Maximum) und ``ui_stall`` beim Tippen. Nur lesend; die Hauptsprache gilt
nur für die Dauer des Schritts (im Speicher).
"""
from time import monotonic

from .testlauf_echter_weg import _Events, _wait
from .testlauf_wait import wait_ms

# Feste Fälle wie im Labor (Stand 65e373e); Daten, kein Laborcode.
FIXED = [('rechung', 'rechnung'), ('reifn', 'reifen'), ('urlab', 'urlaub'), ('abrechnug', 'abrechnung'),
         ('steuererklärng', 'steuererklärung'), ('nebenkostenabrechnug', 'nebenkostenabrechnung'),
         ('addresse', 'adresse'), ('standart', 'standard'), ('reperatur', 'reparatur'), ('maschiene', 'maschine'),
         ('thermin', 'termin'), ('vertag', 'vertrag'), ('versicherrung', 'versicherung'), ('quitung', 'quittung'),
         ('kündigumg', 'kündigung'), ('überweissung', 'überweisung'), ('kontoauzug', 'kontoauszug'),
         ('lieferschien', 'lieferschein'), ('bescheinigng', 'bescheinigung'), ('zeugniss', 'zeugnis'),
         ('bewerbumg', 'bewerbung'), ('mitvertrag', 'mietvertrag'), ('garantiee', 'garantie'),
         ('rytmus', 'rhythmus'),
         ('invioce', 'invoice'), ('recieve', 'receive'), ('adress', 'address'), ('seperate', 'separate'),
         ('definately', 'definitely'), ('occured', 'occurred'), ('calender', 'calendar'),
         ('insurence', 'insurance'), ('contarct', 'contract'), ('warrenty', 'warranty')]
DOCUMENT_COMPOUNDS = [
    ('kontoauzug', 'kontoauszug'), ('nebenkostenabrechnug', 'nebenkostenabrechnung'), ('lieferschien', 'lieferschein'),
    ('handwerkerrechung', 'handwerkerrechnung'), ('stromrechung', 'stromrechnung'), ('reifenwechesl', 'reifenwechsel'),
    ('winterrifen', 'winterreifen'), ('versicherugsvertrag', 'versicherungsvertrag'), ('steuererklärng', 'steuererklärung'),
    ('zahnarztrechnug', 'zahnarztrechnung'), ('hausratversicherng', 'hausratversicherung'),
    ('lohnsteuerbescheinigng', 'lohnsteuerbescheinigung'), ('mietvetrag', 'mietvertrag'),
    ('garagenmietvetrag', 'garagenmietvertrag'), ('stromrechnugsnachzahlung', 'stromrechnungsnachzahlung'),
    ('heizkostenabrechung', 'heizkostenabrechnung'), ('arbeitsvetrag', 'arbeitsvertrag'), ('kaufvetrag', 'kaufvertrag'),
    ('gehaltsabrechung', 'gehaltsabrechnung'), ('rentenbeschied', 'rentenbescheid')]
RIGHT = ['stromrechnungsnachzahlung', 'nebenkostenabrechnung', 'kfz-versicherung', 'reifenwechsel', 'winterreifen',
         'urlaubsfotos', 'steuerbescheid', 'mietvertragskündigung', 'photovoltaikanlage', 'kontoauszüge',
         'handwerkerrechnung', 'lohnsteuerbescheinigung', 'garagenmietvertrag', 'hausratversicherung',
         'zahnarztrechnung', 'gaszählerstand', 'rechnungen', 'reifen', 'urlaub', 'quittung', 'garantie',
         'invoice', 'receipt', 'warranty']
SETS = {'fest': FIXED, 'dokumentwoerter': DOCUMENT_COMPOUNDS, 'richtig': [(word, word) for word in RIGHT]}
WAIT_PER_WORD_S = 10  # Wartegrenze je Wort im Schritt (keine Frist der Prüfung)
STALL_MS = 100  # Abnahme S-a, Punkt 3: kein ui_stall über 100 ms beim Tippen
# Die Wortprüfung läuft im Hintergrund. Hänger der Oberfläche misst der Plan separat über ui_stall.
MEDIAN_MS, MAXIMUM_MS = 100, 400


def _related(runner):
    window = runner.window
    flow = window.search_flow_part
    runtime = flow.runtime
    if runtime.dictionary is None or not runtime.config.spelling_enabled:
        raise AssertionError('Rechtschreibprüfung ist im Testlauf aus (Wörterbuch fehlt oder Einstellung „Rechtschreibung“ aus).')
    if getattr(runtime.dictionary, 'background', False):
        _wait(lambda: runtime.dictionary.sources_ready, 120, 'Die Wörterbücher werden nicht fertig geladen.')
    return flow.related


def spelling_settled(related):
    """Runde A (6): Wortlisten fertig, eingetragen und vorgewärmt? Der Aufbau endet im Hintergrund;
    ``dictionary.spelling_engines`` setzt erst ``poll_wordlists`` (alle 300 ms), danach wärmt
    ``reset_warm_up`` die Wörterbücher vor. Wer vorher misst, prüft ohne Vorschlagssuche oder kalt."""
    setup = related.wordlist_setup()
    if setup is not None and setup.running():
        return False
    related.poll_wordlists()
    return not related.warm_up_running()


def await_spelling_settled(related, seconds=120):
    _wait(lambda: spelling_settled(related), seconds,
          lambda: f'Rechtschreibung nach {seconds} s nicht bereit: {related.wordlist_report()}')


def setup_step(runner, step):
    """``rechtschreibung_aufbau``: Zustand je Sprache; wartet bis ``warten_s`` auf das Ende des Aufbaus."""
    related = _related(runner)
    started = monotonic()
    limit = float(step.get('warten_s', 900))
    _wait(lambda: related.wordlist_setup() is not None, 30, 'Der Aufbau der Wortlisten startet nicht.')
    setup = related.wordlist_setup()
    while setup.running() and monotonic() - started < limit:
        runner.extra['wortlisten'] = related.wordlist_report()
        wait_ms(500)
    related.poll_wordlists()
    report = related.wordlist_report()
    values = dict(wartezeit_s=round(monotonic() - started, 1), **report)
    if setup.running():
        raise AssertionError(f'Wortlisten nach {limit:.0f} s nicht fertig: {values}')
    open_languages = [f"{code} ({state['zustand']}{': ' + state['meldung'] if state['meldung'] else ''})"
                      for code, state in report['sprachen'].items() if state['zustand'] not in ('bereit', 'keine_liste')]
    if open_languages or not report['gesamt']:
        raise AssertionError(f'Wortlisten nicht bereit: {", ".join(open_languages) or "keine Sprache"}: {values}')
    return values


def type_text(widget, text):
    """Wie ein Anwender tippen: je Zeichen Taste drücken und loslassen. ``QTest.keyClicks`` kann nur
    ASCII (Qt prüft das mit einer Zusicherung); Umlaute gehen als Tastenereignis mit Text."""
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    for char in text:
        if char.isascii():
            QTest.keyClick(widget, char)
            continue
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QApplication.sendEvent(widget, QKeyEvent(kind, 0, Qt.KeyboardModifier.NoModifier, char))
        QApplication.processEvents()


def _median(values):
    ordered = sorted(values)
    return ordered[len(ordered) // 2] if ordered else None


def cases_step(runner, step):
    """``rechtschreibung_faelle``: feste Fälle über den echten Weg (Tippen ins Suchfeld)."""
    from .search import document_languages
    from .search.spelling_correction import eligible

    related = _related(runner)
    await_spelling_settled(related)
    window = runner.window
    name = step['satz']
    main = step.get('hauptsprache')
    previous = document_languages.MAIN_OVERRIDE
    if main:
        document_languages.MAIN_OVERRIDE = main
    related.__dict__.pop('_spelling_snapshot', None)
    related.word_results().clear()
    rows = []
    try:
        with _Events({'ui_stall', 'spelling_result'}) as events:
            for typed, meant in SETS[name]:
                window.search_input.clear()
                window.search_input.setFocus()
                type_text(window.search_input, typed + ' ')
                result = None
                if eligible(typed):
                    _wait(lambda: related.word_result(typed) is not None, WAIT_PER_WORD_S,
                          f'Für „{typed}“ kommt kein Ergebnis der Prüfung.')
                    result = related.word_result(typed)
                candidates = [value.casefold() for value in (result or {}).get('candidates', ())]
                stages = (result or {}).get('stage_ms', {})
                slowest = max(stages, key=stages.get) if stages else None
                rows.append(dict(getippt=typed, gemeint=meant, grund=(result or {}).get('reason', 'ungeeignet'),
                                 weg=(result or {}).get('way', ''), vorschlaege=candidates[:3],
                                 unter_ersten_drei=meant in candidates[:3],
                                 von_selbst=bool(result and result.get('unique')),
                                 ms=(result or {}).get('elapsed_ms'), stufen_ms=stages,
                                 teuerste_stufe=slowest))
            window.search_input.clear()
    finally:
        document_languages.MAIN_OVERRIDE = previous
        related.__dict__.pop('_spelling_snapshot', None)
        related.word_results().clear()
    stalls = [record.get('elapsed_ms') for record in events.records if record.get('event') == 'ui_stall'
              and record.get('quelle') != 'testlauf' and (record.get('elapsed_ms') or 0) > STALL_MS]
    times = [row['ms'] for row in rows if row['ms'] is not None]
    hits = sum(row['unter_ersten_drei'] for row in rows)
    wrong = [f"{row['getippt']}→{row['vorschlaege'][0]}" for row in rows
             if row['von_selbst'] and row['vorschlaege'] and row['vorschlaege'][0] != row['gemeint']]
    marked = [row['getippt'] for row in rows if name == 'richtig' and row['grund'] == 'vorschlag']
    values = dict(satz=name, hauptsprache=main or document_languages.DocumentLanguages.of(related.runtime.dictionary).main, faelle=len(rows),
                  unter_ersten_drei=hits, von_selbst=sum(row['von_selbst'] for row in rows),
                  falsch_ersetzt=wrong, markiert=marked, zeit_median_ms=_median(times),
                  zeit_max_ms=max(times) if times else None, ui_stall_ms=stalls, woerter=rows)
    problems = []
    if name != 'richtig' and hits < step.get('mindestens', 0):
        problems.append(f'nur {hits}/{len(rows)} unter den ersten drei (mindestens {step["mindestens"]})')
    limit = step.get('falsch_ersetzt', step.get('falsch_ersetzt_hoechstens'))
    if limit is not None and len(wrong) > limit:
        problems.append(f'{len(wrong)} falsch von selbst ersetzt (höchstens {limit}): {", ".join(wrong)}')
    if 'markiert_hoechstens' in step and len(marked) > step['markiert_hoechstens']:
        problems.append(f'{len(marked)} richtige Wörter markiert: {", ".join(marked)}')
    if times and (_median(times) > MEDIAN_MS or max(times) > MAXIMUM_MS):
        problems.append(f'Zeit je Wort: Median {_median(times):.0f} ms, Maximum {max(times):.0f} ms '
                        f'(höchstens {MEDIAN_MS}/{MAXIMUM_MS})')
    if stalls:
        problems.append(f'ui_stall beim Tippen: {stalls} ms')
    if problems:
        raise AssertionError('; '.join(problems) + f': {values}')
    return values
