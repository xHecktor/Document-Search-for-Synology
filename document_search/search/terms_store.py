"""Own similar terms, exclusions and choices of the user, kept in one file."""
import hashlib
import json
import os
from pathlib import Path
import tempfile

from PySide6.QtCore import QObject, Signal

from ..errors import ConfigurationError
from .word_forms import valid_word


class DictionaryTexts(QObject):
    pass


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
