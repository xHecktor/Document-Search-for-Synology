"""Teil S5: Prüfung je fertigem Wort.

1. bekannt (Hunspell, S1) → „bekannt“;
2. SymSpell in allen gewählten und fertig aufgebauten Sprachen, Hauptsprache zuerst, nach
   Abstand und Häufigkeit (Anteil je Milliarde);
3. ohne Vorschlag mit einem Fehler und ab 8 Buchstaben: Teile korrigieren (bekannten Anfang
   oder Rest abtrennen, den anderen Teil mit höchstens einem Fehler korrigieren, auch mit
   Fugen-s; Ergebnis muss Hunspell annehmen); nur wenn das nichts liefert, die Vorschläge
   von Hunspell selbst (klein und groß) in Deutsch und der Hauptsprache;
4. höchstens drei Vorschläge.

Von selbst ersetzt wird nur nach Regel C: Hauptsprache, genau ein Vorschlag mit einem
Fehler, das getippte Wort steht in keiner ungefilterten Liste, nie aus Schritt 3.
Bis eine Sprache aufgebaut ist (S4), gibt es für sie nur „bekannt/unbekannt“.
Geprüft wird nur im Hintergrund (``spelling_flow``), nie im Hauptthread.
"""
from time import perf_counter

from .. import diagnostics
from .interpretation import word_operator

PREFERRED_VARIANTS = {'de': 'de-de', 'en': 'en-us', 'es': 'es-es', 'it': 'it-it', 'fr': 'fr-fr'}
MAX_CANDIDATES = 3
PARTS_FROM = 8  # Schritt 3: Teile erst ab 8 Buchstaben
HUNSPELL_FIRST_FROM = 10  # lange Wörter: Hunspell vor SymSpell mit zwei Fehlern


def language_selected(language, disabled=()):
    """Teil Q12: Sprache gewählt? Deutsch bleibt immer an; ``disabled`` aus den Sprachkästchen."""
    variant = str(language).replace('_', '-').casefold()
    base = variant.split('-')[0]
    off = {str(code).replace('_', '-').casefold() for code in disabled or ()}
    return base == 'de' or (base not in off and variant not in off)


def selected_dictionaries(dictionaries, disabled=()):
    return tuple(item for item in dictionaries if language_selected(item.language, disabled))


def user_region():
    """Sprache und Region des Nutzers (unter Windows aus der Benutzer-LCID), z. B. ``de-de``."""
    from locale import getlocale, windows_locale
    from os import name

    region = getlocale()[0] or ''
    if name == 'nt':
        try:
            from ctypes import windll

            region = windows_locale.get(windll.kernel32.GetUserDefaultLCID(), region)
        except (AttributeError, OSError):
            pass
    return (region or '').replace('_', '-').casefold()


MAIN_OVERRIDE = None  # Teil S10: Testlauf setzt die Hauptsprache für die Dauer eines Schritts


def main_language(region=None):
    """Teil R7: Hauptsprache = Sprache der Oberfläche; bis zur Mehrsprachigkeit die
    Windows-Sprache, Ersatz ``de``."""
    if MAIN_OVERRIDE and region is None:
        return MAIN_OVERRIDE
    region = user_region() if region is None else region.replace('_', '-').casefold()
    code = region.split('-')[0]
    return code if code.isalpha() and len(code) in (2, 3) else 'de'


def correction_dictionaries(dictionaries, region=None, main=None):
    """Je Sprache ein Wörterbuch (Region des Nutzers, sonst die übliche Variante); zuerst die
    Hauptsprache (Teil R7)."""
    region = user_region() if region is None else region.replace('_', '-').casefold()
    main = main or main_language(region)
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
    """Stand der Prüfung für einen Aufruf: Hunspell je Sprache und fertige Vorschlagssuchen.

    ``dictionaries``: gewählte ``SpellingDictionary``; ``engines``: ``{Sprache: wordlists.Engine}``
    der fertig aufgebauten Sprachen. Hunspell lädt beim ersten Zugriff (Vorwärmen, S6)."""

    def __init__(self, dictionaries, engines=None, *, main=None, region=None):
        self.main = main or main_language(region)
        self.dictionaries = correction_dictionaries(dictionaries, region=region, main=self.main)
        codes = {self.code(item) for item in self.dictionaries}  # abgewählte Sprachen (Q12) ohne Vorschläge
        self.engines = dict(sorted(((code, engine) for code, engine in (engines or {}).items() if code in codes),
                                   key=lambda item: (item[0] != self.main, item[0])))

    @staticmethod
    def code(item):
        from .wordlists import code_for
        return code_for(item.language)

    def spellers(self):
        """``[(Wörterbuch, Hunspell)]`` der geladenen Sprachen; einmal je Stand (im Hintergrund)."""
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
        """Schreibweise eines Vorschlags nach Hunspell („rechnung“ → „Rechnung“)."""
        order = [code] + [self.code(item) for item in self.dictionaries if self.code(item) != code]
        for language in dict.fromkeys(order):
            speller = self.speller(language)
            spelling = speller.spelling(term) if speller is not None else None
            if spelling:
                return spelling
        return term

    def parts(self, word, cancelled, lookups):
        """Schritt 3a: Zusammensetzung mit Tippfehler (Labor ``Checker.parts``). Nur Vorschlag."""
        engine = self.engines.get('de')
        german = self.speller('de')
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
        """S-b, Punkt 5 (Entwurf 0452e I): Wortlisten der Hauptsprache noch nicht aufgebaut (oder gar
        keine): bis dahin vorläufige Vorschläge von Hunspell, nichts wird von selbst ersetzt."""
        main_present = any(self.code(item) == self.main for item in self.dictionaries)
        return not self.engines or (main_present and self.main not in self.engines)

    def hunspell_proposals(self, word, *, provisional=False):
        """Schritt 3b: Vorschläge von Hunspell selbst, klein und groß, Deutsch und Hauptsprache
        (vorläufig auch ohne fertige Wortliste)."""
        proposals = []
        for code in dict.fromkeys(('de', self.main)):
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
        """Ergebnis ohne Zeitmessung: ``reason``, ``way``, ``candidates`` (klein, mit Sprache),
        ``unique`` (Regel C), ``timings`` je Sprache in ms."""
        word = text.casefold()
        timings, stages = {}, {}
        result = dict(reason='ungeeignet', way='', candidates=(), unique=False, timings=timings, stage_ms=stages)
        if not eligible(text):
            return result
        started = perf_counter()
        spellers = self.spellers()
        stages['woerterbuecher'] = (perf_counter() - started) * 1000
        if not spellers:
            result['reason'] = 'keine_woerterbuecher'
            return result
        started = perf_counter()
        known = self.known(text.lower(), timings)
        stages['bekanntheit'] = (perf_counter() - started) * 1000
        if known:
            result['reason'] = 'bekannt'
            return result
        if self.provisional():
            # S-b, Punkt 5 (erweitert S4): vorläufige Vorschläge von Hunspell, nie von selbst ersetzt.
            started = perf_counter()
            proposals = self.hunspell_proposals(word, provisional=True)[:MAX_CANDIDATES]
            stages['hunspell_vorschlaege'] = (perf_counter() - started) * 1000
            result.update(reason='vorschlag' if proposals else 'kein_vorschlag', way='vorlaeufig',
                          candidates=tuple((term, self.main) for term in proposals))
            return result
        found = []
        started = perf_counter()
        for code, engine in self.engines.items():
            if cancelled.is_set():
                result['reason'] = 'abgebrochen'
                return result
            begin = perf_counter()
            for hit in engine.lookup(word, 2):
                if hit.term != word:
                    found.append((hit.distance, -hit.count, code != self.main, hit.term, code))
            language = next((item.language for item in self.dictionaries if self.code(item) == code), code)
            timings[language] = timings.get(language, 0) + (perf_counter() - begin) * 1000
        found.sort()
        stages['haeufigkeitslisten'] = (perf_counter() - started) * 1000
        if not found or found[0][0] > 1:
            if len(word) >= PARTS_FROM:
                started = perf_counter()
                pieces = self.parts(word, cancelled, {})
                stages['wortteile'] = (perf_counter() - started) * 1000
            else:
                pieces = []
            fallback = []
            if not pieces and not cancelled.is_set():
                started = perf_counter()
                fallback = self.hunspell_proposals(word)
                stages['hunspell_vorschlaege'] = (perf_counter() - started) * 1000
            if cancelled.is_set():
                result['reason'] = 'abgebrochen'
                return result
            if pieces or fallback:
                second = list(dict.fromkeys(row[3] for row in found if row[0] == 2))
                ordered = (pieces + fallback + second if len(word) >= HUNSPELL_FIRST_FROM
                           else pieces + second + fallback)
                languages = {row[3]: row[4] for row in found}
                result.update(reason='vorschlag', way='teile' if pieces else 'hunspell', candidates=tuple(
                    (term, languages.get(term, 'de')) for term in list(dict.fromkeys(ordered))[:MAX_CANDIDATES]))
                return result
        if not found:
            result['reason'] = 'kein_vorschlag'
            return result
        started = perf_counter()
        best = found[0][0]
        chosen = {}
        for distance, _, _, term, code in found:
            if distance == best and term not in chosen:
                chosen[term] = code
        near = [row for row in found if row[0] == 1]
        main_near = [row for row in near if not row[2]]
        unique = False
        if best == 1 and main_near and main_near[0] == near[0] and len({row[3] for row in near}) == 1:
            unique = not any(engine.listed(word) for engine in self.engines.values())
        stages['rangfolge'] = (perf_counter() - started) * 1000
        result.update(reason='vorschlag', way='symspell', unique=unique,
                      candidates=tuple(list(chosen.items())[:MAX_CANDIDATES]))
        return result


def word_check(word, spelling, cancelled, *, own_words=(), main=None):
    """Prüfung eines einzelnen, fertig getippten Wortes (läuft im Hintergrund).

    Ergebnis: ``reason`` (wie ``spelling_result``), ``candidates`` (höchstens 3, in der
    Schreibweise des Wörterbuchs), ``unique`` (Regel C), ``way`` (symspell, teile, hunspell),
    ``elapsed_ms`` und ``route_details``."""
    started = perf_counter()
    main = main or getattr(spelling, 'main', None) or main_language()
    result = dict(word=word, reason='eigenes_wort', candidates=(), unique=False, elapsed_ms=0.0, route_details='',
                  main=main, way='')
    if word.casefold() in {item.casefold() for item in own_words}:
        return result
    if spelling is None:
        result['reason'] = 'keine_woerterbuecher'
        return result
    checked = spelling.check(word, cancelled)
    casing_started = perf_counter()
    candidates = tuple(spelling.spelled(term, code) for term, code in checked['candidates'])
    if word[:1].isupper():
        candidates = tuple(value[:1].upper() + value[1:] for value in candidates)
    candidates = tuple(dict.fromkeys(candidates))
    stages = checked.get('stage_ms', {})
    if candidates:
        stages['schreibweise'] = (perf_counter() - casing_started) * 1000
    route = ', '.join(f'{language}={elapsed:.2f} ms' for language, elapsed in checked['timings'].items()
                      if language != 'teile')
    result.update(reason=checked['reason'], candidates=candidates, unique=bool(checked['unique'] and candidates),
                  way=checked['way'], elapsed_ms=round((perf_counter() - started) * 1000, 2), route_details=route,
                  stage_ms={stage: round(elapsed, 2) for stage, elapsed in stages.items()})
    diagnostics.event('spelling_result', reason=result['reason'], count=len(spelling.dictionaries),
                      elapsed_ms=result['elapsed_ms'], route_details=route)
    return result


WARM_WORD = 'Wortprobee'  # fest, absichtlich falsch geschrieben, nicht aus Nutzerdaten


def warm_up(spelling, cancelled, *, word=WARM_WORD):
    """Teil S6 (ersetzt Q11): Hunspell-Wörterbücher laden und die SQLite-Dateien öffnen.

    Gibt ``{Sprache: ms}`` der fertig vorgewärmten Sprachen zurück; bricht ab, sobald
    ``cancelled`` gesetzt ist."""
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
            except Exception:  # noqa: BLE001 - kaputte Datei: Sprache bleibt ohne Vorschläge
                pass
        if not cancelled.is_set():
            times[item.language] = round((perf_counter() - begin) * 1000, 1)
    return times
