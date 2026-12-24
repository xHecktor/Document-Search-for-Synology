"""Test-run actions ``rechtschreibung_aufbau`` and ``rechtschreibung_faelle`` (plan 0470).

``rechtschreibung_aufbau`` waits until the word lists of the chosen languages are built and reports state, duration
and file size per language and the waiting time. ``rechtschreibung_faelle`` types fixed cases (``FIXED``,
``DOCUMENT_COMPOUNDS``, ``RIGHT``) into the search field like a user (word, space); the check goes the real way of
the app (``SearchField.word_finished`` → check in the background). In the report: hits among the first three,
replaced by itself (only unambiguous suggestions), correct words that were marked, time per word (median, maximum)
and ``ui_stall`` while typing. Read-only; the main language applies only for the duration of the step (in memory).
"""
from time import monotonic

from .testlauf_echter_weg import _Events, _wait
from .testlauf_report_names import CHECK_WAYS, REASONS, in_report, stages_in_report
from .testlauf_wait import wait_ms

# Fixed cases, taken over as data.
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
WAIT_PER_WORD_S = 10  # waiting limit per word in the step (no deadline of the check)
STALL_MS = 100  # no ui_stall over 100 ms while typing
# The word check runs in the background. The plan measures stalls of the interface separately through ui_stall.
MEDIAN_MS, MAXIMUM_MS = 100, 400


def _related(runner):
    window = runner.window
    flow = window.search_flow_part
    runtime = flow.runtime
    if runtime.dictionary is None or not runtime.config.spelling_enabled:
        raise AssertionError('The spelling check is off in the test run (dictionary missing or the setting “Spelling” is off).')
    if getattr(runtime.dictionary, 'background', False):
        _wait(lambda: runtime.dictionary.sources_ready, 120, 'The dictionaries do not finish loading.')
    return flow.related


def spelling_settled(related):
    """Are the word lists built, registered and warmed up? The build ends in the background; only ``poll_wordlists``
    (every 300 ms) sets ``dictionary.spelling_engines``, then ``reset_warm_up`` warms up the dictionaries.
    Measuring earlier checks without the suggestion search or cold."""
    setup = related.wordlist_setup()
    if setup is not None and setup.running():
        return False
    related.poll_wordlists()
    return not related.warm_up_running()


def await_spelling_settled(related, seconds=120):
    _wait(lambda: spelling_settled(related), seconds,
          lambda: f'Spelling not ready after {seconds} s: {related.wordlist_report()}')


def setup_step(runner, step):
    """``rechtschreibung_aufbau``: state per language; waits up to ``warten_s`` for the end of the build."""
    related = _related(runner)
    started = monotonic()
    limit = float(step.get('warten_s', 900))
    _wait(lambda: related.wordlist_setup() is not None, 30, 'The word lists do not start to build.')
    setup = related.wordlist_setup()
    while setup.running() and monotonic() - started < limit:
        runner.extra['wortlisten'] = in_report(related.wordlist_report())
        wait_ms(500)
    related.poll_wordlists()
    report = related.wordlist_report()
    values = dict(wartezeit_s=round(monotonic() - started, 1), **in_report(report))
    if setup.running():
        raise AssertionError(f'Word lists not finished after {limit:.0f} s: {values}')
    open_languages = [f"{code} ({state['state']}{': ' + state['message'] if state['message'] else ''})"
                      for code, state in report['languages'].items() if state['state'] not in ('ready', 'no_list')]
    if open_languages or not report['total']:
        raise AssertionError(f'Word lists not ready: {", ".join(open_languages) or "no language"}: {values}')
    return values


def type_text(widget, text):
    """Type like a user: press and release a key per character. ``QTest.keyClicks`` can only handle ASCII (Qt checks
    this with an assertion); umlauts are sent as a key event with text."""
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
    """``rechtschreibung_faelle``: fixed cases through the real way (typing into the search field)."""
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
                          f'No result of the check arrives for “{typed}”.')
                    result = related.word_result(typed)
                candidates = [value.casefold() for value in (result or {}).get('candidates', ())]
                stages = stages_in_report((result or {}).get('stage_ms', {}))
                slowest = max(stages, key=stages.get) if stages else None
                reason, way = (result or {}).get('reason', 'unsuitable'), (result or {}).get('way', '')
                rows.append(dict(getippt=typed, gemeint=meant, grund=REASONS.get(reason, reason),
                                 weg=CHECK_WAYS.get(way, way), vorschlaege=candidates[:3],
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
        problems.append(f'only {hits}/{len(rows)} among the first three (at least {step["mindestens"]})')
    limit = step.get('falsch_ersetzt', step.get('falsch_ersetzt_hoechstens'))
    if limit is not None and len(wrong) > limit:
        problems.append(f'{len(wrong)} replaced wrongly without being asked (at most {limit}): {", ".join(wrong)}')
    if 'markiert_hoechstens' in step and len(marked) > step['markiert_hoechstens']:
        problems.append(f'{len(marked)} correct words marked: {", ".join(marked)}')
    if times and (_median(times) > MEDIAN_MS or max(times) > MAXIMUM_MS):
        problems.append(f'Time per word: median {_median(times):.0f} ms, maximum {max(times):.0f} ms (at most '
                        f'{MEDIAN_MS}/{MAXIMUM_MS})')
    if stalls:
        problems.append(f'ui_stall while typing: {stalls} ms')
    if problems:
        raise AssertionError('; '.join(problems) + f': {values}')
    return values
