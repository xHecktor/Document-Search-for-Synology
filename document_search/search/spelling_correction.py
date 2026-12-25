"""Check of each finished word.

1. known (Hunspell) → "known";
2. SymSpell in all chosen languages that are fully built, main language first, by
   distance and frequency (share per billion);
3. without a suggestion with one error and from 8 letters: correct parts (split off a known
   beginning or rest, correct the other part with at most one error, also with a
   linking s; Hunspell must accept the result); only if that gives nothing, the suggestions
   of Hunspell itself (lower case and capitalized) in German (if chosen) and the main language;
4. at most three suggestions.

A word is replaced automatically only under rule C: main language, exactly one suggestion with one
error, the typed word is in no unfiltered list, never from step 3.
Until a language is built, there is only "known/unknown" for it.
Checking runs only in the background (``spelling_flow``), never in the main thread.
"""
from time import perf_counter

from .. import diagnostics
from . import document_languages
from .document_languages import GERMAN, DocumentLanguages
from .interpretation import word_operator

PREFERRED_VARIANTS = {'de': 'de-de', 'en': 'en-us', 'es': 'es-es', 'it': 'it-it', 'fr': 'fr-fr'}
MAX_CANDIDATES = 3
PARTS_FROM = 8  # step 3: parts only from 8 letters
HUNSPELL_FIRST_FROM = 10  # long words: Hunspell before SymSpell with two errors


def correction_dictionaries(dictionaries, region=None, main=None):
    """One dictionary per language (the user's region, otherwise the usual variant); the
    main language first."""
    region = document_languages.user_region() if region is None else document_languages.normalized(region)
    main = main or DocumentLanguages(region=region).main
    chosen = {}
    for dictionary in dictionaries:
        variant = dictionary.language.replace('_', '-').casefold()
        parts = variant.split('-')
        language = parts[0]
        region_variant = '-'.join(parts[:2])
        preference = (region_variant != region, region_variant != PREFERRED_VARIANTS.get(language), variant)
        previous = chosen.get(language)
        if previous is None or preference < previous[0]:
            chosen[language] = preference, dictionary
    return tuple(chosen[code][1] for code in sorted(chosen, key=lambda code: (code != main, code)))


def eligible(text):
    return 4 <= len(text) <= 80 and text.isalpha() and word_operator(text) is None


class Spelling:
    """State of the check for one call: Hunspell per language and finished suggestion searches.

    ``dictionaries``: chosen ``SpellingDictionary`` objects; ``engines``: ``{language: wordlists.Engine}``
    of the languages that are fully built. Hunspell loads on first access (warming up).
    ``languages``: languages of the documents (``DocumentLanguages``)."""

    def __init__(self, dictionaries, engines=None, *, main=None, region=None, languages=None):
        self.languages = languages or DocumentLanguages(region=region)
        self.main = main or self.languages.main
        self.first = self.languages.first if self.languages.german else self.main
        self.dictionaries = correction_dictionaries(dictionaries, region=region, main=self.main)
        codes = {self.code(item) for item in self.dictionaries}  # deselected languages give no suggestions
        self.engines = dict(sorted(((code, engine) for code, engine in (engines or {}).items() if code in codes),
                                   key=lambda item: (item[0] != self.main, item[0])))

    @staticmethod
    def code(item):
        from .wordlists import code_for
        return code_for(item.language)

    def spellers(self):
        """``[(dictionary, Hunspell)]`` of the loaded languages; once per state (in the background)."""
        from .hunspell import speller_for

        loaded = self.__dict__.get('_spellers')
        if loaded is None:
            loaded = self._spellers = [(item, speller) for item in self.dictionaries
                                       if (speller := speller_for(item)) is not None]
        return loaded

    def speller(self, code):
        return next((speller for item, speller in self.spellers() if self.code(item) == code), None)

    def known(self, word, timings=None):
        for item, speller in self.spellers():
            begin = perf_counter()
            try:
                if speller.known(word):
                    return True
            finally:
                if timings is not None:
                    timings[item.language] = timings.get(item.language, 0) + (perf_counter() - begin) * 1000
        return False

    def spelled(self, term, code):
        """Spelling of a suggestion according to Hunspell ("rechnung" → "Rechnung")."""
        order = [code] + [self.code(item) for item in self.dictionaries if self.code(item) != code]
        for language in dict.fromkeys(order):
            speller = self.speller(language)
            spelling = speller.spelling(term) if speller is not None else None
            if spelling:
                return spelling
        return term

    def parts(self, word, cancelled, lookups):
        """Step 3, first part: compound word with a typo. Only a suggestion, only German."""
        if not self.languages.german:
            return []
        engine = self.engines.get(GERMAN)
        german = self.speller(GERMAN)
        if engine is None or german is None:
            return []
        counts = {}

        def count(part):
            if part not in counts:
                counts[part] = engine.count(part)
            return counts[part]

        def fixes(part):
            if part not in lookups:
                lookups[part] = sorted(engine.lookup(part, 1), key=lambda hit: (hit.distance, -hit.count))[:5]
            return lookups[part]

        checked = {}

        def valid(candidate):
            if candidate not in checked:
                checked[candidate] = german.known(candidate)
            return checked[candidate]

        found = []
        for cut in range(3, len(word) - 2):
            if cancelled.is_set():
                return []
            head, tail = word[:cut], word[cut:]
            if len(tail) >= 3 and count(head) > 1:
                for hit in fixes(tail):
                    candidate = head + hit.term
                    if candidate != word and valid(candidate):
                        found.append((hit.distance, -hit.count * count(head), candidate))
            if len(head) >= 3 and count(tail) > 1:
                for stem, joint in [(head, '')] + ([(head[:-1], 's')] if head.endswith('s') and len(head) > 4 else []):
                    for hit in fixes(stem):
                        candidate = hit.term + joint + tail
                        if candidate != word and valid(candidate):
                            found.append((hit.distance, -hit.count * count(tail), candidate))
        found.sort()
        return list(dict.fromkeys(candidate for *_, candidate in found))[:MAX_CANDIDATES]

    def provisional(self):
        """Word lists of the main language not built yet (or none at all):
        until then provisional suggestions from Hunspell, nothing is replaced automatically."""
        main_present = any(self.code(item) == self.main for item in self.dictionaries)
        return not self.engines or (main_present and self.main not in self.engines)

    def hunspell_proposals(self, word, *, provisional=False):
        """Step 3, second part: suggestions of Hunspell itself, lower case and capitalized, German (if chosen)
        and main language (provisionally also without a finished word list)."""
        proposals = []
        for code in dict.fromkeys((self.first, self.main)):
            speller = self.speller(code) if provisional or code in self.engines else None
            if speller is None:
                continue
            for variant in dict.fromkeys((word, word[:1].upper() + word[1:])):
                for term in speller.suggest(variant):
                    term = term.casefold()
                    if term.isalpha() and term != word and term not in proposals:
                        proposals.append(term)
        return proposals

    def check(self, text, cancelled):
        """Result without timing: ``reason``, ``way``, ``candidates`` (lower case, with language),
        ``unique`` (rule C), ``timings`` per language in ms."""
        word = text.casefold()
        timings, stages = {}, {}
        result = dict(reason='unsuitable', way='', candidates=(), unique=False, timings=timings, stage_ms=stages)
        if not eligible(text):
            return result
        started = perf_counter()
        spellers = self.spellers()
        stages['dictionaries'] = (perf_counter() - started) * 1000
        if not spellers:
            result['reason'] = 'no_dictionaries'
            return result
        started = perf_counter()
        known = self.known(text.lower(), timings)
        stages['known'] = (perf_counter() - started) * 1000
        if known:
            result['reason'] = 'known'
            return result
        if self.provisional():
            # Provisional suggestions from Hunspell, never replaced automatically.
            started = perf_counter()
            proposals = self.hunspell_proposals(word, provisional=True)[:MAX_CANDIDATES]
            stages['hunspell_suggestions'] = (perf_counter() - started) * 1000
            result.update(reason='suggestion' if proposals else 'no_suggestion', way='preliminary',
                          candidates=tuple((term, self.main) for term in proposals))
            return result
        started = perf_counter()
        found = self._listed_suggestions(word, cancelled, timings)
        if found is None:
            result['reason'] = 'canceled'
            return result
        stages['frequency_lists'] = (perf_counter() - started) * 1000
        if not found or found[0][0] > 1:
            pieces, fallback = self._suggestions_without_list(word, cancelled, stages)
            if cancelled.is_set():
                result['reason'] = 'canceled'
                return result
            if pieces or fallback:
                result.update(reason='suggestion', way='parts' if pieces else 'hunspell',
                              candidates=self._ordered(word, pieces, fallback, found))
                return result
        if not found:
            result['reason'] = 'no_suggestion'
            return result
        started = perf_counter()
        best = found[0][0]
        chosen = {}
        for distance, _, _, term, code in found:
            if distance == best:
                chosen.setdefault(term, code)
        unique = self._is_unique(word, found)
        stages['ranking'] = (perf_counter() - started) * 1000
        result.update(reason='suggestion', way='symspell', unique=unique,
                      candidates=tuple(list(chosen.items())[:MAX_CANDIDATES]))
        return result

    def _listed_suggestions(self, word, cancelled, timings):
        """Step 2: sorted ``(distance, -frequency, not the main language, term, language)``; ``None`` if canceled."""
        found = []
        for code, engine in self.engines.items():
            if cancelled.is_set():
                return None
            begin = perf_counter()
            for hit in engine.lookup(word, 2):
                if hit.term != word:
                    found.append((hit.distance, -hit.count, code != self.main, hit.term, code))
            language = next((item.language for item in self.dictionaries if self.code(item) == code), code)
            timings[language] = timings.get(language, 0) + (perf_counter() - begin) * 1000
        found.sort()
        return found

    def _suggestions_without_list(self, word, cancelled, stages):
        """Step 3: ``(parts, suggestions of Hunspell)``; Hunspell only if the parts give nothing."""
        pieces, fallback = [], []
        if len(word) >= PARTS_FROM:
            started = perf_counter()
            pieces = self.parts(word, cancelled, {})
            stages['parts'] = (perf_counter() - started) * 1000
        if not pieces and not cancelled.is_set():
            started = perf_counter()
            fallback = self.hunspell_proposals(word)
            stages['hunspell_suggestions'] = (perf_counter() - started) * 1000
        return pieces, fallback

    def _ordered(self, word, pieces, fallback, found):
        """Suggestions of step 3 together with those with two errors from step 2, with their language."""
        second = [row[3] for row in found if row[0] == 2]
        ordered = pieces + fallback + second if len(word) >= HUNSPELL_FIRST_FROM else pieces + second + fallback
        languages = {row[3]: row[4] for row in found}
        return tuple((term, languages.get(term, self.first))
                     for term in list(dict.fromkeys(ordered))[:MAX_CANDIDATES])

    def _is_unique(self, word, found):
        """Rule C: exactly one suggestion with one error, from the main language; the word is in no list."""
        near = [row for row in found if row[0] == 1]
        if found[0][0] != 1 or near[0][2] or len({row[3] for row in near}) != 1:
            return False
        return not any(engine.listed(word) for engine in self.engines.values())


def word_check(word, spelling, cancelled, *, own_words=(), main=None):
    """Check of a single, completely typed word (runs in the background).

    Result: ``reason`` (as in ``spelling_result``), ``candidates`` (at most 3, in the
    spelling of the dictionary), ``unique`` (rule C), ``way`` (symspell, parts, hunspell),
    ``elapsed_ms`` and ``route_details``."""
    started = perf_counter()
    main = main or getattr(spelling, 'main', None) or DocumentLanguages().main
    result = dict(word=word, reason='own_word', candidates=(), unique=False, elapsed_ms=0.0, route_details='',
                  main=main, way='')
    if word.casefold() in {item.casefold() for item in own_words}:
        return result
    if spelling is None:
        result['reason'] = 'no_dictionaries'
        return result
    checked = spelling.check(word, cancelled)
    casing_started = perf_counter()
    candidates = tuple(spelling.spelled(term, code) for term, code in checked['candidates'])
    if word[:1].isupper():
        candidates = tuple(value[:1].upper() + value[1:] for value in candidates)
    candidates = tuple(dict.fromkeys(candidates))
    stages = checked.get('stage_ms', {})
    if candidates:
        stages['casing'] = (perf_counter() - casing_started) * 1000
    route = ', '.join(f'{language}={elapsed:.2f} ms' for language, elapsed in checked['timings'].items()
                      if language != 'parts')
    result.update(reason=checked['reason'], candidates=candidates, unique=bool(checked['unique'] and candidates),
                  way=checked['way'], elapsed_ms=round((perf_counter() - started) * 1000, 2), route_details=route,
                  stage_ms={stage: round(elapsed, 2) for stage, elapsed in stages.items()})
    diagnostics.event('spelling_result', reason=result['reason'], count=len(spelling.dictionaries),
                      elapsed_ms=result['elapsed_ms'], route_details=route)
    return result


WARM_WORD = 'Wortprobee'  # fixed, misspelled on purpose, not from user data


def warm_up(spelling, cancelled, *, word=WARM_WORD):
    """Load the Hunspell dictionaries and open the SQLite files.

    Returns ``{language: ms}`` of the languages that are warmed up; stops as soon as
    ``cancelled`` is set."""
    from .hunspell import speller_for

    times = {}
    for item in spelling.dictionaries:
        if cancelled.is_set():
            break
        begin = perf_counter()
        speller = speller_for(item)
        if speller is None:
            continue
        speller.known(word)
        engine = spelling.engines.get(spelling.code(item))
        if engine is not None:
            try:
                engine.open()
            except Exception:  # noqa: BLE001 - broken file: the language stays without suggestions
                pass
        if not cancelled.is_set():
            times[item.language] = round((perf_counter() - begin) * 1000, 1)
    return times
