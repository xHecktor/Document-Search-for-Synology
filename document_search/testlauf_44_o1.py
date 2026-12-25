"""Plan 0600 measurements for parser output and read-only Finder counts."""

from threading import Event

from .search.expression import MAX_TEXT, parse_expression
from .search.nas_query import NasQuery
from .search.native_time import native_request
from .search.query import MAX_REQUEST, compile_query, positive_terms

SYNTHETIC = 'operatoren_funktion'
LIVE = 'echt_operatoren_funktion'
KEYS = {
    SYNTHETIC: {'suchtext', 'anfrage', 'fehler', 'hinweis', 'woerter'},
    LIVE: {'suchtext', 'alte_form'},
}


def validate(step, require):
    def valid_text(key, limit, *, empty=False):
        value = step.get(key)
        return isinstance(value, str) and len(value) <= limit and (empty or bool(value.strip()))

    require(valid_text('suchtext', MAX_TEXT), 'The operator test needs a search text.')
    if step['aktion'] == LIVE:
        require(valid_text('alte_form', MAX_TEXT), 'The operator test at the NAS needs the old form.')
        return
    require(('anfrage' in step) != ('fehler' in step), 'The operator test needs either anfrage or fehler.')
    for key in ('anfrage', 'fehler', 'hinweis'):
        if key in step:
            require(valid_text(key, MAX_REQUEST, empty=key == 'anfrage'),
                    f'The operator test needs a valid value for {key}.')
    words = step.get('woerter')
    require(isinstance(words, list) and all(isinstance(word, str) and word for word in words),
            'The operator test needs the list of words searched for.')


def measure(step):
    text = step['suchtext']
    expression = parse_expression(text, dates=True)
    diagnostics = expression.diagnostics
    errors = [item.message for item in diagnostics if item.blocking]
    hints = list(dict.fromkeys(item.message for item in diagnostics if not item.blocking))
    values = {
        'anfrage': None if errors else native_request(text, compile_query)[0],
        'fehler': errors[0] if errors else None,
        'hinweis': ' · '.join(hints) if hints else None,
        'woerter': positive_terms(text, limit=None),
        'meldungsbereiche': [[item.span.start, item.span.end] for item in diagnostics],
        'datumsfilter': [date.value for date in expression.dates],
    }
    return values


def action(runner, step):
    if step['aktion'] == SYNTHETIC:
        values = measure(step)
        runner.extra.update(values)
        for key in ('anfrage', 'fehler', 'hinweis', 'woerter'):
            if values[key] != step.get(key):
                raise AssertionError(f'Operator test: {key} differs from the test plan.')
        return

    text, old = step['suchtext'], step['alte_form']
    runner.report.remember_private_inputs(text, old)
    service = runner.window._runtime.service
    cancel = Event()
    current_count = service.indicate(NasQuery(text=text), cancel)
    old_count = service.indicate(NasQuery(text=old), cancel)
    runner.extra.update(treffer_funktionsform=current_count.file, treffer_alte_form=old_count.file)
    if current_count.file != old_count.file:
        raise AssertionError('The NAS reports different numbers of results for the function form and the old form.')
