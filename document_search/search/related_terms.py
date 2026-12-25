"""Local remembered words and optional, bounded OpenThesaurus text dictionary."""
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import datetime,timezone
from pathlib import Path
import hashlib
import io
import json
import os
import re
import tempfile
import sqlite3
from threading import Lock
import urllib.request
import zipfile
from PySide6.QtCore import QObject, Signal

from ..config.legacy_names import DICTIONARY_DATE
from ..formatting import date_text
from ..errors import ConfigurationError
from .document_languages import GERMAN, DocumentLanguages, base_code
from .interpretation import word_operator


class DictionaryTexts(QObject):
    pass


def iso_date(value):
    """A source date as ISO date (YYYY-MM-DD), or '' when it is missing or unreadable."""
    try:
        return datetime.fromisoformat(value).date().isoformat() if value else ''
    except (ValueError, TypeError):
        return ''


def date_label(value):
    """A dictionary date as shown in the window; called when shown.

    Dates saved by earlier versions as text (``legacy_names.DICTIONARY_DATE``) are read as well."""
    if isinstance(value, str) and value.startswith(DICTIONARY_DATE.partition('%')[0]):
        try:
            value = datetime.strptime(value, DICTIONARY_DATE).date().isoformat()
        except ValueError:
            return value
    value = iso_date(value)
    if not value:
        return '–'
    #: Date of a dictionary; %1 is the date.
    return DictionaryTexts.tr("As of %1").replace('%1', date_text(datetime.fromisoformat(value)))

DOWNLOAD_PAGE='https://www.openthesaurus.de/about/download'
DOWNLOAD_URL='https://www.openthesaurus.de/export/OpenThesaurus-Textversion.zip'
MAX_DOWNLOAD=12*1024*1024
MAX_TEXT=40*1024*1024
OPEN_THESAURUS_LANGUAGE=GERMAN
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
# Thesaurus packages of a language in order of preference; without an entry the first one that has the word.
THESAURUS_REGIONS = {'de': ('de-de', 'de-ch')}


def atomic_json(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(dir=path.parent,prefix=path.name,suffix='.tmp')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as output:json.dump(value,output,ensure_ascii=False)
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)


def _pairs(group):
    """Every word of a group with each of the others."""
    return [(word, term) for word in group for term in group if term.casefold() != word.casefold()]


class TermsStore(QObject):
    changed=Signal()
    def __init__(self,path,config=None):
        super().__init__();self.path=Path(path);self.entries={};self.offered=False;self.scores={};self.choices={};self.own_words={}
        if self.path.exists():
            self._load()
        elif config is not None:
            self._take_over_groups(config)
            self.save()

    def _load(self):
        if self.path.stat().st_size>2*1024*1024:raise ConfigurationError(lambda: DictionaryTexts.tr("The remembered terms are too extensive."))
        raw=json.loads(self.path.read_text(encoding='utf-8'))
        self.own_words=raw.get('own_words',{});self.entries=raw.get('entries',{});self.offered=bool(raw.get('offered'));self.scores=raw.get('scores',{});self.choices=raw.get('choices',{})
        if not isinstance(self.own_words,dict) or len(self.own_words)>10000 or any(not valid_word(value) or key!=value.casefold() for key,value in self.own_words.items()):raise ConfigurationError(lambda: DictionaryTexts.tr("Invalid own search words."))
        if not isinstance(self.entries, dict) or len(self.entries) > 10000 or any(
                not isinstance(word, str) or not self._is_entry(entry) for word, entry in self.entries.items()):
            raise ConfigurationError(lambda: DictionaryTexts.tr("Invalid remembered terms."))

    @staticmethod
    def _is_entry(entry):
        return isinstance(entry, dict) and all(
            isinstance(terms, list) and all(isinstance(term, str) and len(term) <= 80 for term in terms)
            for terms in (entry.get(key, []) for key in ('added', 'excluded', 'order', 'manual_added')))

    def _take_over_groups(self, config):
        """Migration only: old groups become ordinary editable additions."""
        from .expansion import DEFAULT_ADDITIONS, DEFAULT_GROUPS, builtin_key

        for word, terms in DEFAULT_ADDITIONS.items():
            for term in terms:
                self.add(word.capitalize(), term, save=False, builtin=True)
        for group in config.synonym_groups:
            for word, term in _pairs(group):
                self.add(word, term, save=False)
        for group in DEFAULT_GROUPS:
            if builtin_key(group) in config.disabled_synonym_groups:
                for word, term in _pairs(group):
                    self.exclude(word, term, True, save=False)

    def save(self, *, notify=True):
        atomic_json(self.path,{'schema':2,'entries':self.entries,'own_words':self.own_words,'offered':self.offered,'scores':self.scores,'choices':self.choices})
        if notify:self.changed.emit()
    def edited(self, languages):
        """Entries the user sees as edited; the supplied German terms alone count only with German chosen."""
        if languages.german:
            return self.entries
        from .expansion import without_builtin
        return {word: entry for word, entry in self.entries.items()
                if entry.get('excluded') or entry.get('order')
                or without_builtin(word, entry.get('added', ()), entry.get('manual_added', ()), languages)}
    def add_word(self,word):
        if not valid_word(word):raise ConfigurationError(lambda: DictionaryTexts.tr("Please enter a single search word."))
        self.own_words.setdefault(word.casefold(),word);self.save()
    def remove_word(self,word):
        self.own_words.pop(word.casefold(),None);self.entries.pop(word.casefold(),None);self.reset_choices(word);self.save()
    def remove_term(self,word,term):
        entry = self.entry(word)
        for field in ('added', 'manual_added'):
            if field in entry:
                entry[field] = [value for value in entry[field] if value.casefold() != term.casefold()]
        self.save()
    def reset(self,word=None):
        if word is None:self.entries.clear();self.own_words.clear()
        else:self.entries.pop(word.casefold(),None)
        self.reset_choices(word)
        self.save()
    def entry(self,word):return self.entries.get(word.casefold(),{'word':word,'added':[],'excluded':[]})
    def add(self,word,term,*,save=True,builtin=False):
        # Legacy groups may contain phrases; new additions are single words.
        if not isinstance(term,str) or not term.strip() or len(term)>80:raise ConfigurationError(lambda: DictionaryTexts.tr("Please enter a term with at most 80 characters."))
        entry=self.entries.setdefault(word.casefold(),{'word':word,'added':[],'excluded':[]})
        if term.casefold() not in {t.casefold() for t in entry['added']}:entry['added'].insert(0,term)
        if not builtin:
            from .expansion import DEFAULT_ADDITIONS
            if any(value.casefold() == term.casefold() for value in DEFAULT_ADDITIONS.get(word.casefold(), ())):
                manual = entry.setdefault('manual_added', [])
                if term.casefold() not in {value.casefold() for value in manual}:
                    manual.append(term)
        entry['excluded']=[t for t in entry['excluded'] if t.casefold()!=term.casefold()]
        if save:self.save()
    def exclude(self,word,term,excluded,*,save=True):
        entry=self.entries.setdefault(word.casefold(),{'word':word,'added':[],'excluded':[]})
        entry['excluded']=[t for t in entry['excluded'] if t.casefold()!=term.casefold()]
        if excluded:entry['excluded'].append(term)
        if save:self.save()
    def ordered(self,word,terms):
        order={term.casefold():index for index,term in enumerate(self.entry(word).get('order',()))}
        return sorted(terms,key=lambda term:order.get(term.casefold(),len(order)))
    def reorder(self,word,terms):
        if any(not isinstance(term,str) or len(term)>80 for term in terms):raise ConfigurationError(lambda: DictionaryTexts.tr("Invalid term order."))
        entry=self.entries.setdefault(word.casefold(),{'word':word,'added':[],'excluded':[]})
        entry['order']=list(dict.fromkeys(terms));self.save()
    @staticmethod
    def term_key(word, term):
        return TermsStore.word_key(word) + hashlib.sha256(term.casefold().encode()).hexdigest()

    @staticmethod
    def word_key(word):
        return hashlib.sha256(word.casefold().encode()).hexdigest()

    def reset_choices(self, word=None):
        if word is None:
            self.choices.clear()
        else:
            key = self.word_key(word)
            self.choices = {name: value for name, value in self.choices.items() if not name.startswith(key)}

    def choice(self, word, term):
        return self.choices.get(self.term_key(word, term))

    def choose(self, word, term, selected, *, notify=True, save=True):
        key = self.term_key(word, term)
        self.choices[key] = bool(selected)
        if len(self.choices) > 10000:
            self.choices.pop(next(iter(self.choices)))
        if save:
            self.save(notify=notify)

    def score(self,word,term):return self.scores.get(hashlib.sha256((word.casefold()+'\0'+term.casefold()).encode()).hexdigest(),0)
    def has_score(self,word,term):return hashlib.sha256((word.casefold()+'\0'+term.casefold()).encode()).hexdigest() in self.scores
    def record(self,word,term,count):
        if count>=0:
            # Hash keys contain no search text, including with history disabled.
            key=hashlib.sha256((word.casefold()+'\0'+term.casefold()).encode()).hexdigest()
            self.scores[key]=min(1000000,self.scores.get(key,0)+count)
            if len(self.scores)>10000:self.scores.pop(next(iter(self.scores)))
            self.save()


@dataclass(frozen=True)
class VocabularyWord:
    language: str = ''
    synonyms: tuple = ()
    translations: tuple = ()
    open_thesaurus: bool = False
    # ``((language, (term, …)), …)`` from WikDict rows without an assigned meaning.
    unverified: tuple = ()


class Thesaurus:
    def __init__(self,path, *, background=False):
        self.background = background
        self._vocabulary = {}
        self.vocabulary_generation = 0
        self.sources_ready = False
        self.sources_waiting = False
        self.program_data = (False, '', '')
        self.wikdict_status = {}
        self.wikdict_details = {}
        self.wikdict_available = {}
        self.dictionary_updates = set()
        self.open_available = ''
        self.checking_updates = False
        self.open_size = 0
        self.mythes = ()
        self.spelling = ()
        self.found_spelling = ()
        self.warmed_spelling = ()
        self._spelling_engines = {}
        self._spelling_engines_lock = Lock()
        self._frequencies = {}
        self.wordlist_states = {}  # state of the build per language
        from .wikdict import WikDict
        self.wikdict = WikDict(Path(path).parent / 'wikdict')
        self.wikdict_loading = set()
        self._open_senses = {}
        self.disabled_translations = ()
        self.disabled_thesauri = ()
        self.document_languages = ()
        self.base_path=Path(path);self._active_path=self.base_path;self.lookup=None;self.downloading=False;self.last_error=''
        if background:
            self.lookup = {}
        else:
            self.read_pointer()

    def read_pointer(self):
        try:
            pointer=json.loads(self.pointer_path.read_text(encoding='utf-8'))
            generation=pointer['generation']
            if re.fullmatch(r'[0-9a-f]{32}',generation):
                candidate=self.versions_path/generation/'openthesaurus.txt'
                if candidate.is_file() and candidate.with_name('LICENSE.txt').is_file():self._active_path=candidate
        except (OSError,ValueError,KeyError,TypeError):pass
    @classmethod
    def for_installation(cls, path, config, *, background=False):
        from .mythes import discover, discover_spelling

        dictionary = cls(path, background=background)
        if not background:
            dictionary.mythes = discover(executable=config.office_executable)
            dictionary.spelling = discover_spelling(executable=config.office_executable)
        dictionary.disabled_thesauri = config.disabled_thesauri
        dictionary.document_languages = config.document_languages
        dictionary.disabled_translations = config.disabled_translations
        return dictionary

    @property
    def languages(self):
        """Languages of the documents as chosen now."""
        return DocumentLanguages.of(self)

    def invalidate_vocabulary(self):
        self.vocabulary_generation += 1
        self._vocabulary.clear()

    @property
    def spelling_engines(self):
        return self._spelling_engines

    @spelling_engines.setter
    def spelling_engines(self, paths):
        from .wordlists import release_engine_paths

        with self._spelling_engines_lock:
            previous = self._spelling_engines
            if paths != previous:
                self._spelling_engines = dict(paths)
                self._frequencies = {}
                release_engine_paths(set(previous.values()) - set(paths.values()))

    @property
    def vocabulary_directory(self):
        return self.base_path.parent / 'cache' / 'vocabulary'

    def open_thesaurus_snapshot(self, cancelled=None):
        source = Thesaurus(self.base_path)
        installed = source.installed()
        if cancelled is None:
            source.ensure_loaded()
        elif installed:
            from .vocabulary_index import OpenThesaurusWords, prepare_indexes
            key = ('open', (source.path,))
            indexes = prepare_indexes(self.vocabulary_directory, (key,), cancelled)
            source.lookup = OpenThesaurusWords(indexes[key]) if key in indexes else {}
        return source.path, source.lookup or {}, source._open_senses, (
            installed, source.status(), source.available_status(),
            source.path.stat().st_size if installed else 0)

    def load_sources(self, executable, cancelled, *, urgent=False):
        """``urgent``: build missing word indexes only for the languages of the documents; those of the others
        are left out until a second call. ``sources_waiting`` tells whether one is needed."""

        from .mythes import discover, discover_spelling
        from .vocabulary_index import missing_index, prepare_indexes
        from .wikdict import SUPPORTED

        mythes = discover(executable=executable)
        spelling = discover_spelling(executable=executable)
        codes = {item.language.split('-')[0] for item in spelling} & SUPPORTED
        codes.update(path.stem[3:] for path in self.wikdict.root.glob('de-*.sqlite3')
                     if path.stem[3:] in SUPPORTED)
        statuses = {code: info for code in codes if (info := self.wikdict.details(code))}
        mythes_sources = [('mythes', (item.data, item.index)) for item in mythes]
        languages = self.languages
        chosen = languages.select(spelling)
        spelling_sources = [('hunspell', (item.dictionary, item.affix)) for item in chosen]
        wanted = list(zip((*mythes, *chosen), (*mythes_sources, *spelling_sources)))
        # The worker builds in this order.
        wanted.sort(key=lambda pair: not languages.urgent(pair[0].language))
        now = [key for item, key in wanted if not urgent or languages.urgent(item.language)
               or not missing_index(self.vocabulary_directory, key)]
        self.sources_waiting = len(now) < len(wanted)
        indexes = prepare_indexes(self.vocabulary_directory, now, cancelled)

        # Deselected languages are neither prepared nor checked; they stay recorded as found
        # for the language checkboxes of the page "Search".
        self.found_spelling = tuple(item.language for item in spelling)
        prepared = []
        for item, key in zip(chosen, spelling_sources):
            if cancelled.is_set():
                break
            if key in indexes:
                # Checking uses Hunspell (loaded while warming up); the index only serves
                # the word forms (``derives_suffix``).
                prepared.append(replace(item, indexed_path=indexes[key]))
        return (tuple(replace(item, indexed_path=indexes[key]) for item, key in zip(mythes, mythes_sources) if key in indexes),
                tuple(prepared), statuses)

    def source_snapshot(self, executable, cancelled, *, urgent=False):
        sources = self.load_sources(executable, cancelled, urgent=urgent)
        legacy = {code: info for code, info in sources[2].items() if self.wikdict.needs_reimport(code)}
        return sources, legacy

    def needs_words(self, words):
        return self.background and self.sources_ready and bool(
            self.installed() or self.spelling or self.mythes or self.wikdict_status) and any(
            word.casefold() not in self._vocabulary for word in words)

    def read_words(self, words, cancelled):
        rows = {}
        for word in words:
            key = word.casefold()
            if cancelled.is_set():
                break
            if key not in self._vocabulary and key not in rows:
                rows[key] = self.read_word(word)
        return rows

    def publish_words(self, rows):
        self._vocabulary.update(rows)
        while len(self._vocabulary) > 4096:
            del self._vocabulary[next(iter(self._vocabulary))]

    def installed(self):
        return (self.program_data[0] or bool(self.lookup)) if self.background else self.path.exists()

    @property
    def pointer_path(self):return self.base_path.with_name(self.base_path.name+'.current.json')
    @property
    def versions_path(self):return self.base_path.with_name(self.base_path.name+'.versions')
    @property
    def path(self):return self._active_path
    @property
    def license_path(self):return self.path.with_name('LICENSE.txt')
    def state(self):
        """State key: ``checking``, ``error``, ``ready`` or ``not_loaded``; the window words it."""
        return 'checking' if self.downloading else 'error' if self.last_error else 'ready' if self.installed() else 'not_loaded'
    def parse(self, text):
        lookup, self._open_senses = self.parse_open_thesaurus(text)
        return lookup

    @staticmethod
    def parse_open_thesaurus(text):
        if len(text.encode('utf-8'))>MAX_TEXT or '\x00' in text:raise ConfigurationError(lambda: DictionaryTexts.tr("The dictionary exceeds the size limit or has an invalid format."))
        lookup=defaultdict(list);senses=defaultdict(list);groups=0
        for line in text.splitlines():
            if not line.strip() or line.startswith('#'):continue
            if ';' not in line:raise ConfigurationError(lambda: DictionaryTexts.tr("The dictionary is not an OpenThesaurus text version."))
            terms=[]
            for raw in line.split(';'):
                if re.search(r'\([^)]*(?:ugs\.|umgangssprachlich|vulgär|derb|veraltet|archaisch)',raw,re.I):continue
                term=re.sub(r'\s*\([^)]*\)','',raw).strip()
                if valid_word(term):terms.append(term)
            for word in terms:
                lookup[word.lower()]
                alternatives = tuple(term for term in terms if word.lower() != term.lower())
                if alternatives:
                    senses[word.lower()].append(alternatives)
                for term in terms:
                    if word.lower()!=term.lower() and term not in lookup[word.lower()]:lookup[word.lower()].append(term)
            groups+=1
        if not groups:raise ConfigurationError(lambda: DictionaryTexts.tr("The dictionary contains no terms."))
        return dict(lookup), dict(senses)
    def ensure_loaded(self):
        if self.lookup is None:
            self.lookup=self.parse(self.path.read_text(encoding='utf-8-sig')) if self.path.exists() else {}
    def has_word(self,word):
        self.ensure_loaded();return word.lower() in self.lookup
    def word_data(self, word):
        if not valid_word(word):
            return VocabularyWord()
        if not self.background:
            return self.read_word(word)
        key = word.casefold()
        if data := self._vocabulary.get(key):
            return data
        return self.open_word(word) if isinstance(self.lookup, dict) else VocabularyWord()

    def open_word(self, word):
        from .vocabulary_index import OpenThesaurusWords
        if not self.languages.german:
            return VocabularyWord()
        if isinstance(self.lookup, OpenThesaurusWords):
            key = word.lower()
            return VocabularyWord(OPEN_THESAURUS_LANGUAGE, self.lookup.senses(key), open_thesaurus=True) if key in self.lookup else VocabularyWord()
        if self.has_word(word):
            senses = self._open_senses.get(word.lower(), (tuple(self.lookup.get(word.lower(), ())),))
            return VocabularyWord(OPEN_THESAURUS_LANGUAGE, senses, open_thesaurus=True)
        return VocabularyWord()

    def dictionary_spelling(self, word):
        """Spelling of the dictionary: "rechnung" becomes "Rechnung".

        Hunspell decides; if a chosen language accepts the word in lower case, it stays, and if
        Hunspell accepts it only capitalized, it is capitalized. Without a match OpenThesaurus (among
        the terms of a meaning the word appears there in its spelling), otherwise the word stays as
        it is. Runs in the background while planning (``RelatedFlow.preview_related``)."""
        from .hunspell import speller_for

        if not valid_word(word):
            return word
        key = word.casefold()
        capital = None
        for item in self.spelling:
            speller = speller_for(item)
            spelling = speller.spelling(word) if speller is not None else None
            if spelling == word.lower():
                return word
            if spelling and capital is None:
                capital = spelling
        if capital:
            return word if word == capital else capital
        lookup = self.lookup if self.languages.german else None
        if not lookup:
            return word
        try:
            if key not in lookup:
                return word
            for term in tuple(lookup.get(key) or ())[:5]:
                for other in lookup.get(term.lower()) or ():
                    if other.casefold() == key:
                        return other
        except (OSError, sqlite3.Error, ValueError, TypeError):
            pass
        return word

    def read_word(self, word):
        if not valid_word(word):
            return VocabularyWord()
        open_data = self.open_word(word)
        matches = self._languages_of(word, open_data)
        language, source = self._thesaurus_for(word, matches)
        open_preferred = OPEN_THESAURUS_LANGUAGE in matches and self.languages.german and _dictionary_loaded(self)
        if open_preferred:
            synonyms = open_data.synonyms
        else:
            synonyms = source.senses(word) if source else ()
        return VocabularyWord(language, synonyms, self.read_translation_senses(word, language), open_preferred,
                              self.read_unverified_translations(word, language))

    def _languages_of(self, word, open_data):
        """Languages of a word: those whose Hunspell accepts it, otherwise what the dictionaries know."""
        from .hunspell import known_in

        languages, first, spelling = self.languages, self.languages.first, self.spelling
        matches = set(known_in([item for item in spelling if languages.recognizes(item.language)], word))
        if not matches:
            matches = self._translation_languages_of(word)
            if matches and first not in matches:
                return matches  # known only as a foreign word
        if not spelling:
            matches.update(item.language.split('-')[0] for item in self.mythes
                           if languages.recognizes(item.language) and item.contains(word))
        elif not matches and any(item.language.split('-')[0] == first and item.contains(word)
                                 for item in self.mythes):
            matches.add(first)
        if open_data.open_thesaurus:
            matches.add(open_data.language)
        return matches

    def _translation_languages_of(self, word):
        """Languages without Hunspell in which WikDict has the word as a headword."""
        covered = {item.language.split('-')[0] for item in self.spelling}
        return {found for code in tuple(self.wikdict_status)
                if code not in covered or self.languages.first not in covered
                for found in self.wikdict.headword(code, word) - covered
                if self.languages.recognizes(found, translated=True)}

    def _thesaurus_for(self, word, matches):
        """Language in which the word is looked up, and its LibreOffice thesaurus or None."""
        first = self.languages.first
        matching = [item for item in self.languages.select(self.mythes) if item.language.split('-')[0] in matches]
        if first not in matches:
            source = next((item for item in matching if item.contains(word)), matching[0] if matching else None)
            return source.language.split('-')[0] if source else min(matches, default=''), source
        own = [item for item in matching if item.language.split('-')[0] == first]
        if regions := THESAURUS_REGIONS.get(first):
            preferred = (item for region in regions for item in own
                         if item.language == region or item.language.startswith(region + '-'))
        else:
            preferred = (item for item in own if item.contains(word))
        return first, next(preferred, own[0] if own else None)

    def language(self, word, *, data=None):
        return (data if data is not None else self.word_data(word)).language

    def synonym_senses(self, word, *, data=None):
        return (data if data is not None else self.word_data(word)).synonyms

    def local_terms(self, word, *, data=None):
        data = data if data is not None else self.word_data(word)
        if data.open_thesaurus:
            return {}
        return {term: data.language for sense in data.synonyms for term in sense if valid_word(term)}

    def inflections(self, word, *, filename=False, data=None):
        rule = WORD_FORM_RULES.get(base_code(self.language(word, data=data)) or self.languages.unmarked)
        return rule(word, filename=filename, dictionary=self) if rule else ()

    def frequency(self, term, language=''):
        """Frequency of a term (share per billion) from the word list of its language;
        without a language the highest over all finished lists. 0 without a list. Cached."""
        key = (str(term).casefold(), str(language or '').split('-')[0])
        from .wordlists import code_for, engine_for
        with self._spelling_engines_lock:
            cache = self._frequencies
            if key in cache:
                return cache[key]
            paths = self._spelling_engines
            codes = [code_for(key[1])] if key[1] else paths
            engines = [engine_for(paths[code], code) for code in codes if code in paths]
        value = 0
        for engine in engines:
            try:
                value = max(value, engine.count(key[0]))
            except Exception:  # list not readable: order without frequency
                continue
        if len(cache) > 20000:
            cache.clear()
        cache[key] = value
        return value

    def warm_frequencies(self, pairs):
        """Read frequencies ahead in the background (planning) so that the menu takes them from memory."""
        for term, language in pairs:
            self.frequency(term, language)

    def terms(self,word,store=None, *, data=None, limit=4):
        senses = self.synonym_senses(word, data=data)
        language = (data.language if data is not None else '') or self.languages.unmarked
        # Groups and terms by frequency; the remembered choice and score come first.
        senses = sorted(senses, key=lambda sense: -sum(self.frequency(term, language) for term in sense))
        terms = tuple(dict.fromkeys(term for sense in senses for term in sense if valid_word(term)))
        ordered = store.ordered(word, terms) if store else terms
        ranked = sorted(ordered, key=lambda term: (store.choice(word, term) is not True, -store.score(word, term),
                                                   -self.frequency(term, language))
                        if store else (False, 0, -self.frequency(term, language)))
        return tuple(ranked[:limit])

    def translation_languages(self):
        from .wikdict import SUPPORTED
        offered = {item.language.split('-')[0] for item in self.spelling} & SUPPORTED
        return tuple(sorted(offered | self.wikdict_status.keys()))

    def translation_senses(self, word, *, data=None):
        return (data if data is not None else self.word_data(word)).translations

    def read_translation_senses(self, word, source):
        return tuple((target, senses) for origin, target in self.translation_pairs(source)
                     if (senses := self.wikdict.meanings(word, origin, target)))

    def translation_pairs(self, source):
        """``(source, target)`` of the enabled pairs for a word of the language ``source``."""
        if not source or not self.languages.german:  # WikDict has only pairs with German
            return ()
        installed = tuple(self.wikdict_status) if self.background else self.translation_languages()
        languages = tuple(code for code in installed if code not in self.disabled_translations)
        if source == GERMAN:
            return tuple((GERMAN, code) for code in languages)
        return ((source, GERMAN),) if source in languages else ()

    def read_unverified_translations(self, word, source):
        """WikDict rows without an assigned meaning, per target language."""
        reader = getattr(self.wikdict, 'unverified', None)
        if reader is None:
            return ()
        return tuple((target, terms) for origin, target in self.translation_pairs(source)
                     if (terms := reader(word, origin, target)))

    def unverified_translations(self, word, *, data=None):
        return getattr(data if data is not None else self.word_data(word), 'unverified', ())

    def translations(self, word, store=None, *, data=None):
        result = {}
        for language, senses in self.translation_senses(word, data=data):
            for index, sense in enumerate(senses):
                for term in sense:
                    if len(term) <= 80 and all(valid_word(piece) for piece in term.split()):
                        result.setdefault(term, (language, index == 0))
        # After remembered choice and score, the frequency in the target language.
        return dict(sorted(result.items(), key=lambda pair: (
            (store.choice(word, pair[0]) is not True, -store.score(word, pair[0])) if store else (False, 0))
            + (not pair[1][1], -self.frequency(pair[0], pair[1][0]))))

    def initially_checked(self, word, term, store, *, translation=False, data=None):
        choice = store.choice(word, term) if store else None
        if choice is not None:
            return choice
        if store and store.score(word, term) > 0:
            return True
        if translation:
            return self.translations(word, data=data).get(term, ('', False))[1]
        senses = self.synonym_senses(word, data=data)
        return bool(senses and term in senses[0])
    def install_zip(self,raw,*,source_date=None,cancelled=None):
        if not 100<=len(raw)<=MAX_DOWNLOAD:raise ConfigurationError(lambda: DictionaryTexts.tr("The dictionary file has an unexpected size."))
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                entries=archive.infolist()
                names=[entry.filename.lower() for entry in entries]
                if len(entries)!=2 or set(names)!={'openthesaurus.txt','license.txt'} or any(entry.is_dir() for entry in entries):raise ConfigurationError(lambda: DictionaryTexts.tr("Unexpected dictionary archive."))
                word_entry=entries[names.index('openthesaurus.txt')];license_entry=entries[names.index('license.txt')]
                if word_entry.file_size>MAX_TEXT or license_entry.file_size>256*1024:raise ConfigurationError(lambda: DictionaryTexts.tr("Unexpected dictionary archive."))
                text=archive.read(word_entry).decode('utf-8-sig');license_text=archive.read(license_entry).decode('utf-8-sig')
                if not license_text.strip() or '\x00' in license_text:raise ConfigurationError(lambda: DictionaryTexts.tr("Invalid dictionary license."))
            if not self.background:
                lookup, senses = self.parse_open_thesaurus(text)
        except (zipfile.BadZipFile,UnicodeError,RuntimeError,ValueError) as error:raise ConfigurationError(lambda: DictionaryTexts.tr("The dictionary archive is invalid.")) from error
        import uuid,shutil
        self.versions_path.mkdir(parents=True,exist_ok=True)
        generation=uuid.uuid4().hex;folder=self.versions_path/generation
        folder.mkdir();committed=False
        try:
            for name,value in (('openthesaurus.txt',text),('LICENSE.txt',license_text)):
                with (folder/name).open('x',encoding='utf-8') as output:
                    output.write(value);output.flush();os.fsync(output.fileno())
            if self.background:
                from threading import Event
                from .vocabulary_index import OpenThesaurusWords, prepare_indexes
                cancelled = cancelled if cancelled is not None else Event()
                key = ('open', (folder / 'openthesaurus.txt',))
                indexes = prepare_indexes(self.vocabulary_directory, (key,), cancelled)
                if cancelled.is_set():
                    return
                if key not in indexes:
                    raise ConfigurationError(lambda: DictionaryTexts.tr("The dictionary could not be indexed."))
                lookup, senses = OpenThesaurusWords(indexes[key]), {}
            atomic_json(folder/'openthesaurus.json',{'source':DOWNLOAD_URL,'license':'LGPL','updated':datetime.now(timezone.utc).isoformat(),'source_date':source_date})
            # Only this pointer publishes a generation. Failure leaves the old
            # dictionary and license together, including after a restart.
            atomic_json(self.pointer_path,{'generation':generation})
            committed = True
            if self.background:
                available = iso_date(source_date)
                self.program_data = (True, available, available)
                self.open_available = ''
                self.open_size = word_entry.file_size
                self.dictionary_updates.discard('dictionary')
            self.__dict__.update(_active_path=folder / 'openthesaurus.txt', lookup=lookup, _open_senses=senses)
        finally:
            if not committed:shutil.rmtree(folder)
    def download(self,event=None):
        # Only the public dictionary is requested, never the user's search.
        request=urllib.request.Request(DOWNLOAD_URL,headers={'User-Agent':'SynologyDocumentSearch/0.39.1'})
        with urllib.request.urlopen(request,timeout=30) as response:
            if not response.url.startswith('https://www.openthesaurus.de/'):raise ConfigurationError(lambda: DictionaryTexts.tr("Unexpected dictionary destination."))
            raw=response.read(MAX_DOWNLOAD+1)
            from email.utils import parsedate_to_datetime
            try:source_date=parsedate_to_datetime(response.headers.get('Last-Modified','')).date().isoformat()
            except (ValueError,TypeError,AttributeError):source_date=None
        if event is not None and event.is_set():return
        self.install_zip(raw,source_date=source_date,cancelled=event)
    def remove(self):
        import shutil
        self.pointer_path.unlink(missing_ok=True)
        self.base_path.unlink(missing_ok=True);self.base_path.with_name('LICENSE.txt').unlink(missing_ok=True);self.base_path.with_suffix('.json').unlink(missing_ok=True)
        if self.versions_path.is_dir():shutil.rmtree(self.versions_path)
        self._active_path=self.base_path;self.lookup={} if self.background else None;self._open_senses={}
        self.program_data = (False, '', '')
        self.open_size = 0
        self.dictionary_updates.discard('dictionary')
        self.invalidate_vocabulary()
    def status(self):
        """Date of the installed dictionary as ISO date, or ''; ``date_label`` words it."""
        if self.background:return self.program_data[1]
        return self.available_status()
    def available_status(self):
        """Date of the offered dictionary as ISO date, or ''."""
        if self.background:return self.open_available or self.program_data[2]
        metadata=self.path.with_suffix('.json')
        try:
            if metadata.stat().st_size>32768:return ''
            return iso_date(json.loads(metadata.read_text(encoding='utf-8')).get('source_date'))
        except (OSError,ValueError,TypeError,AttributeError):return ''
