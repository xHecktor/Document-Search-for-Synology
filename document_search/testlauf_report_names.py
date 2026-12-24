"""German names of the test-run report for values of the spelling check and the search load.

The app uses English names; plans and ``bericht.json`` keep the German ones. ``in_report`` translates keys and the
values of ``VALUES`` in a record of the app, also in nested records. Other values (words, languages, numbers) stay.
"""

# Records of the variant searches and probes, word lists, warm-up, Enter rule and the notice "Did you mean".
KEYS = {
    'already_normal': 'schon_normal', 'already_by_name': 'schon_dateiname', 'accepted': 'angenommen',
    'accepted_a': 'angenommen_a', 'above_list': 'ueber_liste', 'account': 'konto', 'as_typed': 'getippt',
    'at': 'zeit', 'chars': 'zeichen', 'correction': 'korrektur', 'delivered': 'gelieferte', 'delivers': 'liefert',
    'dictionary': 'woerterbuch', 'done': 'fertig', 'duration_ms': 'dauer_ms', 'duration_s': 'dauer_s',
    'empty': 'leer', 'ended': 'ende', 'error': 'fehler', 'errors': 'fehler', 'fetched': 'abrufe',
    'finished_runs': 'beendete_laeufe', 'full': 'voll', 'kind': 'art', 'language': 'sprache',
    'languages': 'sprachen', 'message': 'meldung', 'ms_per_language': 'ms_je_sprache', 'new': 'neu',
    'open': 'offen', 'pauses': 'pausen', 'percent': 'prozent', 'probes': 'proben', 'reloaded': 'neu_geladen',
    'replacement': 'ersetzt', 'requests': 'anfragen', 'result': 'ergebnis', 'resume_planned': 'fortsetzen_geplant',
    'running': 'laeuft', 'size_mb': 'groesse_mb', 'started': 'beginn', 'state': 'zustand', 'taken': 'uebernommen',
    'total': 'gesamt', 'typed': 'getippt', 'waited_ms': 'gewartet_ms', 'word': 'wort', 'words': 'woerter',
}
# Results of a search for spellings or of the probes.
OUTCOMES = {
    'canceled': 'abgebrochen', 'error': 'fehler', 'found': 'treffer', 'new_search': 'neue_suche',
    'no_offer': 'kein_angebot', 'none': 'keine', 'offer': 'angebot', 'probe_error': 'probe_fehler',
    'languages_changed': 'sprachen_geaendert', 'text_changed': 'text_geaendert',
}
# States of a word list.
WORDLIST_STATES = {'waiting': 'wartet', 'loading': 'laedt', 'building': 'baut', 'ready': 'bereit', 'error': 'fehler',
                   'no_list': 'keine_liste'}
# Reasons and ways of the word check, triggers and stages.
REASONS = {'known': 'bekannt', 'unsuitable': 'ungeeignet', 'no_dictionaries': 'keine_woerterbuecher',
           'suggestion': 'vorschlag', 'no_suggestion': 'kein_vorschlag', 'canceled': 'abgebrochen',
           'own_word': 'eigenes_wort'}
CHECK_WAYS = {'parts': 'teile', 'preliminary': 'vorlaeufig'}
TRIGGERS = {'word_finished': 'wort_fertig', 'search_start': 'suchstart'}
STAGES = {'dictionaries': 'woerterbuecher', 'known': 'bekanntheit', 'hunspell_suggestions': 'hunspell_vorschlaege',
          'frequency_lists': 'haeufigkeitslisten', 'parts': 'wortteile', 'ranking': 'rangfolge',
          'casing': 'schreibweise'}
# Kinds of requests in the search load; kinds of spellings in the content.
REQUEST_KINDS = {'Page': 'Seite', 'Count': 'Zählung', 'Term': 'Begriff', 'Match': 'Fundstelle'}
SPELLING_KINDS = {'split': 'getrennt', 'umlaut stored differently': 'Umlaut anders gespeichert',
                  'ligature': 'Ligatur', 'l instead of i': 'l statt i', 'i instead of l': 'i statt l',
                  'split at line end': 'getrennt am Zeilenende'}
# Section rows of the result list.
SECTIONS = {'spellings_in_names': 'schreibweisen', 'spellings_in_content': 'schreibweisen_inhalt'}
SEARCH_LOAD_PARTS = {'page': 'seite', 'count': 'zaehlung', 'term': 'begriff', 'match': 'fundstelle'}
SEARCH_LOAD_KEYS = {'wait_ms': 'wartezeit_ms', 'max_parallel': 'gleichzeitig_hoechstens', 'canceled': 'abgebrochen',
                    'addendum': 'nachtrag', 'count_start_after_first_page_ms': 'zaehlung_start_nach_erster_seite_ms'}
VALUES = {'result': OUTCOMES, 'state': WORDLIST_STATES, 'kind': REQUEST_KINDS}


def in_report(value):
    """A record of the app with the names of the report, also in nested lists and records."""
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            values = VALUES.get(key, {})
            result[KEYS.get(key, key)] = values.get(item, item) if isinstance(item, str) else in_report(item)
        return result
    if isinstance(value, list):
        return [in_report(item) for item in value]
    return value


def stages_in_report(stages):
    return {STAGES.get(stage, stage): elapsed for stage, elapsed in stages.items()}


def load_in_report(values):
    """Values of the event ``search_load`` with the names of the report (``seite_anzahl``, ``seite_ms`` …)."""
    result = {}
    for key, item in values.items():
        short, _, part = key.partition('_')
        if key in SEARCH_LOAD_KEYS:
            key = SEARCH_LOAD_KEYS[key]
        elif part in ('requests', 'ms', 'wait_ms') or key.endswith(('_requests', '_wait_ms')):
            key = SEARCH_LOAD_PARTS.get(short, short) + key[len(short):]
            if key.endswith('_wait_ms'):
                key = key.removesuffix('_wait_ms') + '_wartezeit_ms'
            elif key.endswith('_requests'):
                key = key.removesuffix('_requests') + '_anzahl'
        result[key] = item
    return result


def spelling_kind_in_report(kind):
    """Kind of a spelling in the content, such as ``split`` or ``ue instead of ü``, as in the plans."""
    return SPELLING_KINDS.get(kind, kind.replace(' instead of ', ' statt '))


def spelling_kind_of_plan(name):
    """Kind of the app for a name from a plan (``getrennt``, ``ue statt ü``)."""
    known = {german: kind for kind, german in SPELLING_KINDS.items()}
    return known.get(name, name.replace(' statt ', ' instead of '))
