"""Plurals and umlaut spellings of a word for the similar terms."""
import re

from .document_languages import GERMAN
from .interpretation import word_operator

WORD=re.compile(r'[^\W\d_]+(?:-[^\W\d_]+)*',re.UNICODE)


def valid_word(value):
    return isinstance(value, str) and len(value) <= 80 and bool(WORD.fullmatch(value)) and word_operator(value) is None


def _replace_spelling(word,*,umlauts):
    replacements={'ae':'ä','oe':'ö','ue':'ü','ss':'ß'} if umlauts else {'ä':'ae','ö':'oe','ü':'ue','ß':'ss'}
    pattern='ae|oe|ue|ss' if umlauts else '[äöüß]'
    def replace(match):
        value=replacements[match[0].lower()]
        if word.isupper():return 'ẞ' if value=='ß' else value.upper()
        return value.capitalize() if match[0][0].isupper() else value
    return re.sub(pattern,replace,word,flags=re.I)


def _dictionary_loaded(dictionary):
    if dictionary is None:return False
    dictionary.ensure_loaded()
    return dictionary.installed() or bool(dictionary.lookup)


def spelling_forms(word,*,dictionary=None):
    """ASCII transliteration is safe; reverse spelling needs an exact witness."""
    forward=_replace_spelling(word,umlauts=False)
    reverse=_replace_spelling(word,umlauts=True)
    values=[forward] if forward!=word else []
    if reverse!=word and _dictionary_loaded(dictionary) and dictionary.has_word(reverse):values.append(reverse)
    return tuple(dict.fromkeys(values))


def _umlaut_stem(word):
    vowels=list(re.finditer(r'au|ei|ie|eu|[aeiouäöüy]',word,re.I))
    if not vowels:return word
    match=vowels[-1];value={'a':'ä','o':'ö','u':'ü','au':'äu'}.get(match[0].casefold())
    if value is None:return word
    if match[0].isupper():value=value.upper()
    elif match[0][0].isupper():value=value.capitalize()
    return word[:match.start()]+value+word[match.end():]


# Conservative fallback: known stem families, not a general umlaut rule.
UMLAUT_SUFFIX_PLURALS={'garten','vater','mantel','apfel'}
UMLAUT_E_PLURALS={
    'arzt','bach','ball','bart','baum','damm','flug','fuß','gast','hals','hand',
    'hof','kopf','korb','lohn','maus','nacht','platz','rat','saft','satz','schrank',
    'stadt','stuhl','topf','wand','zahn','zug',
}
REGULAR_E_PLURALS={'hund','tag'}
PERSON_SUFFIXES=('erin','istin','antin','entin','eurin','ärin','orin','ologin','atin','adin')
NON_PERSON_IN={'termin','benzin','magazin','kamin','urin','protein','vitamin','insulin','glycerin','chlorin'}
ER_PLURAL_STEMS=('kind','bild','buch','haus','feld','geld','land','mann','tuch','wald','wort')
ATTESTED_PLURALS = {'band': ('bande', 'bände', 'bänder', 'bands'), 'wagen': ('wägen',)}


def _plural_forms(word,*,dictionary_loaded=False):
    lower=word.lower()
    if lower.endswith('frau'):return (word+'en',)
    if not dictionary_loaded and len(re.findall(r'[aeiouyäöü]+', lower)) <= 1:
        stem = _umlaut_stem(word)
        if lower == 'bank':
            return (word + 'en', stem + 'e')
        if lower in UMLAUT_E_PLURALS:
            return (stem + 'e',)
        if lower in ER_PLURAL_STEMS:
            return (stem + 'er',)
        if lower in REGULAR_E_PLURALS or lower == 'brief':
            return (word + 'e',)
        if lower in {'see', 'fee'}:
            return (word + 'n',)
        return ()
    if lower.endswith('nisse'):return (word[:-2],)
    if lower.endswith(('ung','heit','keit','schaft','ion','tät','ei')):return (word+'en',)
    if lower.endswith('in'):
        if lower.endswith(PERSON_SUFFIXES) and lower not in NON_PERSON_IN:
            return (word+'nen',)
        return (word+'e', word+'en', word+'s') if dictionary_loaded else ()
    if lower.endswith('nis'):return (word+'se',)
    if lower.endswith('e'):return (word+'n',)
    if lower.endswith(('en','er','el')):
        stem=word[:-2];umlaut=_umlaut_stem(stem)+word[-2:]
        return (umlaut,) if umlaut!=word and (dictionary_loaded or lower in UMLAUT_SUFFIX_PLURALS) else ()
    exceptions={'konto':'Konten','thema':'Themen'}
    if lower in exceptions:return (exceptions[lower] if word[0].isupper() else exceptions[lower].lower(),word+'s')
    if lower.endswith(('o','a','y','i')):return (word+'s',)
    umlaut=_umlaut_stem(word)
    if dictionary_loaded:
        # Only exact dictionary members survive. Prefer a non-umlaut candidate
        # before umlaut forms; no three-place limit until after filtering.
        return tuple(dict.fromkeys((word+'e',word+'er',word+'en',umlaut+'e',umlaut+'er',umlaut+'en')))
    if lower.endswith(ER_PLURAL_STEMS):return (umlaut+'er',)
    if lower in UMLAUT_E_PLURALS or lower.endswith('trag'):return (umlaut+'e',)
    if lower.endswith(('ief','nachweis')):return (word+'e',)
    return ()


def _plurals(word, dictionary, loaded, german_spelling):
    """Plurals of a German word; with a dictionary only those it confirms."""
    def confirmed(form):
        if not loaded:
            return True
        if form in _plural_forms(word) or form.casefold() in ATTESTED_PLURALS.get(word.casefold(), ()):
            # Hunspell decides what is known (``hunspell.known_in``), not the imitation.
            from .hunspell import known_in
            return dictionary.has_word(form) or bool(known_in(german_spelling, form))
        # ``derives_suffix`` remains a lookup in the existing index.
        return dictionary.has_word(form) and any(source.derives_suffix(word, form) for source in german_spelling)

    if loaded and word.casefold() in ATTESTED_PLURALS:
        attested = ATTESTED_PLURALS[word.casefold()]
        candidates = [form.capitalize() if word[0].isupper() else form for form in attested]
    else:
        candidates = _plural_forms(word, dictionary_loaded=loaded)
    return [form for form in candidates if confirmed(form)]


def word_forms(word,*,filename=False,dictionary=None):
    """At most three ranked forms; inflections precede whole spelling changes."""
    if not valid_word(word):return ()
    loaded=_dictionary_loaded(dictionary)
    reverse=_replace_spelling(word,umlauts=True)
    bases=[reverse,word] if loaded and reverse!=word and dictionary.has_word(reverse) else [word]
    german_spelling = tuple(source for source in dictionary.spelling
                            if source.language.split('-')[0] == GERMAN) if dictionary is not None else ()
    plurals = list(dict.fromkeys(
        form for base in bases for form in _plurals(base, dictionary, loaded, german_spelling)))
    # Every inflection keeps its place before any spelling variant. Only an
    # attested plural may supply an ASCII spelling when a dictionary is loaded.
    candidates=(*plurals,*(variant for form in plurals for variant in spelling_forms(form,dictionary=dictionary)),
                *spelling_forms(word,dictionary=dictionary))
    seen={word.lower()};result=[]
    for form in candidates:
        key=form.lower()
        if key in seen or filename and key.startswith(word.lower()):continue
        seen.add(key);result.append(form)
        if len(result)==3:break
    return tuple(result)


def english_plural(word,*,filename=False,dictionary=None):
    if not valid_word(word):
        return ()
    lower = word.casefold()
    if lower.endswith(('s', 'x', 'z', 'ch', 'sh')):
        plural = word + 'es'
    elif len(lower) > 1 and lower.endswith('y') and lower[-2] not in 'aeiou':
        plural = word[:-1] + 'ies'
    else:
        plural = word + 's'
    if filename and plural.casefold().startswith(lower):
        return ()
    return (plural,)


# Word form rules by language; other languages have no word forms.
WORD_FORM_RULES = {'de': word_forms, 'en': english_plural}
