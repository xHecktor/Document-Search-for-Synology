"""Dictionary and user edits share one live TermsStore; list rows are virtual.

Auftrag 44 B (Entwurf 0510b, Ansicht A): links Wörter aller Sprachen mit Sprache je Zeile und Filter
„Sprache“; rechts die Gruppen des Menüs am Wort (``search/term_groups.py``) in fester Folge, die
Reihenfolge in der Gruppe ist der Rang; unten alle Quellen mit „Wörterbücher verwalten …“."""
from PySide6.QtCore import QObject,Qt,QAbstractListModel,QModelIndex,QSortFilterProxyModel,Signal,QSize,QRectF
from PySide6.QtGui import QFont,QPen
from PySide6.QtWidgets import QDialog, QWidget, QVBoxLayout, QHBoxLayout, QStyledItemDelegate, QStyleOptionViewItem, QStyle, QTableWidgetItem, QMenu, QSizePolicy
from document_search.ui.message_dialog import MessageBox
from .theme import color
from .kit import (List,SegmentedGroup,Choice,Splitter,ButtonRow,Button,TextField,Section,Heading,Hint,Link,StatusLine,TableWidget,EmptyState,STATE_ROLE)
from ..search.interpretation import word_operator
from ..search.document_languages import GERMAN, DocumentLanguages
from ..search.related_terms import OPEN_THESAURUS_LANGUAGE, valid_word
from ..search.term_groups import moved, source_summary, term_groups, word_languages, flat_order

TERM_ROLE = int(Qt.ItemDataRole.UserRole) + 1
KIND_ROLE = int(Qt.ItemDataRole.UserRole) + 2
# Role of the state cell with the state id (``STATES``), independent of the interface language.
STATE_ID_ROLE = int(Qt.ItemDataRole.UserRole) + 3


class TermsDialogTexts(QObject):
 pass


# State of a term: id -> kit state of the cell.
STATES = {'searched': 'ready', 'reserve': 'warning', 'excluded': 'neutral'}
# Labels of the states; called when shown.
STATE_LABELS = {
 'searched': lambda: TermsDialogTexts.tr('searched'),
 #: State of a term that is allowed but not searched, because enough other terms are searched.
 'reserve': lambda: TermsDialogTexts.tr('in reserve'),
 'excluded': lambda: TermsDialogTexts.tr('excluded'),
}


def description():
 return TermsDialogTexts.tr('Checked: allowed for the search. The order of the groups and within each group decides which terms are searched; the others stay in reserve. Move with a right click.')


def own_badge():
 """Badge of a word the user added."""
 return TermsDialogTexts.tr('own word')


def edited_badge():
 """Badge of a dictionary word the user changed."""
 return TermsDialogTexts.tr('edited')


def language_label(code):
 """Name der Sprache; je Code einmal ermittelt (Nacharbeit 7: ``QLocale`` je Wort hielt beim Öffnen die GIL)."""
 from PySide6.QtCore import QCoreApplication
 key=(code,getattr(QCoreApplication.instance(),'_sds_language',None))  # one entry per interface language
 label=_LANGUAGE_LABELS.get(key)
 if label is None:
  from ..search.term_groups import _language_name
  label=_LANGUAGE_LABELS[key]=_language_name(code)
 return label

_LANGUAGE_LABELS={}
_NO_WORDS={}


def open_words(dictionary):
 """Words of OpenThesaurus; none while German is not a language of the documents."""
 return dictionary.lookup if DocumentLanguages.of(dictionary).german else _NO_WORDS


FILTER_DELAY_MS=150
# Auftrag 44 Runde 2 (6): die Liste zeigt Zeilen schubweise (``fetchMore``); nach jedem Filterlauf legt die
# Ansicht nur so viele Zeilen aus statt aller (bei 90.000 Zeilen 180.000 Aufrufe von ``rowCount``).
ROW_BATCH=500


def ranked(rows,needle,words,folded):
 """Nacharbeit 7: genau gleiches Wort, Wortanfang, im Wort enthalten, zuletzt nur über Begriffe gefunden;
 in jeder Stufe in der Reihenfolge der Liste. ``words``/``folded`` sind die ganze Liste und ihre klein
 geschriebene Form; alle Schleifen laufen in C (``compress``/``map``), auch bei 150.000 Zeilen."""
 from itertools import chain,compress,filterfalse,repeat
 from operator import contains,not_
 if not needle or len(rows)<2:return rows
 hits=list(map(contains,folded,repeat(needle)))
 named=list(compress(words,hits));named_folded=list(compress(folded,hits))
 if len(rows)!=len(words):
  keep=list(map(set(rows).__contains__,named))
  named=list(compress(named,keep));named_folded=list(compress(named_folded,keep))
 front=list(map(str.startswith,named_folded,repeat(needle)))
 starts=list(compress(named,front))
 try:exact=named[named_folded.index(needle)];starts.remove(exact);starts.insert(0,exact)
 except ValueError:pass
 return tuple(chain(starts,compress(named,map(not_,front)),filterfalse(set(named).__contains__,rows)))

def ranked_hits(words,names,needle):
 """Runde 2 (6): Rangfolge wie ``ranked`` für Treffer samt kleiner Form: genau gleich, Wortanfang, im Wort,
 zuletzt nur über Begriffe gefunden; je Stufe in der Reihenfolge der Liste."""
 from itertools import chain,compress,repeat
 from operator import contains,not_
 inside=list(map(contains,names,repeat(needle)))
 named=list(compress(words,inside));named_folded=list(compress(names,inside))
 front=list(map(str.startswith,named_folded,repeat(needle)))
 starts=list(compress(named,front))
 try:exact=named[named_folded.index(needle)];starts.remove(exact);starts.insert(0,exact)
 except ValueError:pass
 return tuple(chain(starts,compress(named,map(not_,front)),compress(words,map(not_,inside))))

def word_summary(entry,dictionary,word):
 labels={'added':lambda count:TermsDialogTexts.tr('%n added','',count),'excluded':lambda count:TermsDialogTexts.tr('%n excluded','',count)}
 changes=[labels[key](len(entry[key])) for key in ('added','excluded') if entry[key]]
 return ' · '.join(changes) if changes else ', '.join(open_words(dictionary).get(word,())[:4])

class DictionaryModel(QAbstractListModel):
 def __init__(self,dictionary,store,parent=None, *, deferred=False):
  super().__init__(parent);self.dictionary=dictionary;self.store=store
  if not deferred:
   dictionary.ensure_loaded()
  self.language=''
  self.set_index(self.build_index({} if deferred else open_words(dictionary), () if deferred else (*store.own_words,*self.edited()),
                                  {} if deferred else word_languages(dictionary)))
  self.rows=self.words;self.shown=min(len(self.rows),ROW_BATCH)
 def edited(self):return self.store.edited(DocumentLanguages.of(self.dictionary))
 @staticmethod
 def build_index(lookup, edited, foreign=None, known=None):
  """Wortliste: OpenThesaurus (Deutsch), bearbeitete und eigene Wörter, Wörter fremder Sprachen (``foreign``)."""
  foreign = foreign or {}
  german = frozenset(lookup)
  words = tuple(sorted(german.union(edited, foreign)))
  joined = '\0'.join(words)
  folded = joined.casefold()
  labels = {code: language_label(code) for codes in foreign.values() for code in codes} if foreign else {}
  languages = {word: tuple(codes) if len(codes) == 1 else tuple(sorted(codes, key=labels.__getitem__))
               for word, codes in foreign.items()}
  word_text = words if folded == joined else tuple(folded.split('\0'))
  # Runde 2 (6): Suchtext des Verzeichnisses (Wort und Begriffe, klein) einmal im Hintergrund lesen.
  # Runde 3 (2): bei gleichem Verzeichnis die Suchtexte des vorigen Aufbaus (``known``) statt erneut lesen.
  texts = dict(zip(*known)) if known is not None else lookup.search_texts() if hasattr(lookup, 'search_texts') else None
  haystacks = None if texts is None else tuple(map(texts.get, words, word_text))
  return words, folded, word_text, languages, german, haystacks, lookup if haystacks is not None else None

 def set_index(self, index):
  self.words, self.word_haystack, self.word_text, *rest = index
  self.languages = rest[0] if rest else {}
  self.german = rest[1] if len(rest) > 1 else frozenset(self.words)
  self._summaries = {}
  self.haystacks = rest[2] if len(rest) > 2 else None
  self.index_lookup = rest[3] if len(rest) > 3 else None
  self._last = None
 def known_texts(self, lookup):
  """Wörter und Suchtexte des Verzeichnisses ``lookup`` aus dem letzten Aufbau, sonst ``None``."""
  return (self.words, self.haystacks) if self.haystacks is not None and self.index_lookup is lookup else None
 def word_languages(self, word):
  """Sprachen einer Zeile; eigene Wörter ohne Wörterbuch nach der Spracherkennung, sonst keine."""
  known = self.languages.get(word, ())
  if word in self.german:
   return tuple(dict.fromkeys((OPEN_THESAURUS_LANGUAGE, *known)))
  if known:
   return known
  try:
   language = self.dictionary.word_data(word).language
  except Exception:
   language = ''
  return (language,) if language else ()
 def language_codes(self):
  codes = {code for codes in self.languages.values() for code in codes} | ({OPEN_THESAURUS_LANGUAGE} if self.german else set())
  main=DocumentLanguages.of(self.dictionary).unmarked
  return tuple(sorted(codes, key=lambda code: (code != main, language_label(code))))
 def refilter(self,text='',mode=0,language=None,*,narrow=False):
  if language is not None:self.language=language
  self.beginResetModel()
  self.filter_rows(text, mode, narrow=narrow)
  if self.language:
   language=self.language;foreign=self.languages
   known=self.german if language==OPEN_THESAURUS_LANGUAGE else ()
   self.rows=tuple(word for word in self.rows if word in known or language in foreign.get(word,()) or word not in foreign and language in self.word_languages(word))
  self.shown=min(len(self.rows),ROW_BATCH)
  self.endResetModel()
 def filter_rows(self,text,mode,*,narrow=False):
  """Runde 2 (6): ein Durchlauf über Wort und Begriffe (``haystack``, klein, im Speicher statt SQL je Taste);
  wird der Suchtext nur länger (``narrow``), sucht er in den Treffern des vorigen Laufs weiter."""
  needle=text.casefold();edited=self.edited();own=self.store.own_words
  if not needle:
   self._last=None
   self.rows=self.words if mode==0 else tuple(word for word in self.words if mode==1 and word in edited or mode==2 and word in own)
   return
  from itertools import compress,repeat
  from operator import contains,or_
  last=self._last if narrow else None
  if last is not None and last[0] in needle and last[1] is self.words:words,names,hay=last[2:]
  else:words,names,hay=self.words,self.word_text,self.haystack()
  hits=map(contains,hay,repeat(needle))
  added={word for word in edited if needle in ' '.join(edited[word]['added']).casefold()}
  if added:hits=map(or_,hits,map(added.__contains__,words))
  hits=list(hits)
  words,names,hay=tuple(compress(words,hits)),tuple(compress(names,hits)),tuple(compress(hay,hits))
  self._last=(needle,self.words,words,names,hay)
  rows=ranked_hits(words,names,needle)
  self.rows=rows if mode==0 else tuple(word for word in rows if mode==1 and word in edited or mode==2 and word in own)
 def haystack(self):
  """Wort und Begriffe je Zeile klein in einer Zeichenkette (fehlt sie im Verzeichnis, einmal aus ``lookup``)."""
  if self.haystacks is None:
   from itertools import repeat
   lookup=open_words(self.dictionary)
   related=tuple(map(' '.join,map(lookup.get,self.words,repeat(()))))
   unique=dict.fromkeys(related)
   if len(unique)<=len(related)//4:
    # Wiederholte Begriffslisten teilen ihre kleine Form.
    for value in unique:unique[value]=value.casefold()
    related=map(unique.__getitem__,related)
   else:related='\0'.join(related).casefold().split('\0')
   self.haystacks=tuple(name+' '+terms if terms else name for name,terms in zip(self.word_text,related))
  return self.haystacks
 def summary(self,word,entry):
  """Zweite Zeile: Änderungen, sonst die ersten Begriffe; für fremde Wörter die deutschen Übersetzungen."""
  text=word_summary(entry,self.dictionary,word)
  if text or word in self.german or word not in self.languages:
   return text
  cache=self._summaries
  if word not in cache:
   terms=[]
   wikdict=getattr(self.dictionary,'wikdict',None) if DocumentLanguages.of(self.dictionary).german else None
   for code in self.languages.get(word,()):
    if code==GERMAN or wikdict is None:continue
    try:
     for sense in wikdict.meanings(word,code,GERMAN):
      terms.extend(term for term in sense if term not in terms)
    except Exception:
     continue
   cache[word]=', '.join(terms[:4])
  return cache[word]
 def rowCount(self,parent=QModelIndex()):return 0 if parent.isValid() else min(self.shown,len(self.rows))
 def canFetchMore(self,parent=QModelIndex()):return not parent.isValid() and self.shown<len(self.rows)
 def fetchMore(self,parent=QModelIndex(),until=0):
  if parent.isValid():return
  shown=min(self.shown,len(self.rows));target=min(len(self.rows),max(until+1,shown+ROW_BATCH))
  if target<=shown:return
  self.beginInsertRows(QModelIndex(),shown,target-1);self.shown=target;self.endInsertRows()
 def row_index(self,word):
  """Zeile von ``word`` (Schlüssel), auch hinter den bisher gezeigten Zeilen."""
  row=self.rows.index(word)
  if row>=self.rowCount():self.fetchMore(until=row)
  return self.index(row)
 def data(self,index,role_=Qt.ItemDataRole.DisplayRole):
  if not index.isValid():return
  word=self.rows[index.row()];entry=self.store.entry(word)
  if role_==Qt.ItemDataRole.UserRole:return word
  if role_==Qt.ItemDataRole.FontRole:
   font=QFont();font.setBold(word in self.store.entries or word in self.store.own_words);return font
  if role_==Qt.ItemDataRole.DisplayRole:
   name=self.store.own_words.get(word,entry['word'])
   return name+'\n'+self.summary(word,entry)+''.join('   '+label for label in self.badges(word))
 def badges(self,word):
  """Pillen rechts: Sprache(n), dazu „eigenes Wort“ oder „bearbeitet“ (Entwurf 0510b, Legende 1)."""
  entry=self.store.entry(word)
  badge=own_badge() if word in self.store.own_words else edited_badge() if entry['added'] or entry['excluded'] else ''
  return (*(language_label(code) for code in self.word_languages(word)),*((badge,) if badge else ()))

class WordDelegate(QStyledItemDelegate):
 def sizeHint(self,option,index):return QSize(280,option.fontMetrics.lineSpacing()*3+12)
 def paint(self,painter,option,index):
  opt=QStyleOptionViewItem(option);self.initStyleOption(opt,index);opt.text='';opt.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem,opt,painter,opt.widget)
  model=index.model();model=model.sourceModel() if isinstance(model,QSortFilterProxyModel) else model;word=model.rows[index.row()];entry=model.store.entry(word);own=word in model.store.own_words;changed=word in model.store.entries
  name=model.store.own_words.get(word,entry['word']);summary=model.summary(word,entry);badges=model.badges(word)
  painter.save();painter.setClipRect(option.rect);metrics=option.fontMetrics;left=option.rect.left()+10;top=option.rect.top()+8
  right=option.rect.right()-8;widths=[metrics.horizontalAdvance(badge)+16 for badge in badges]
  for badge,width in reversed(tuple(zip(badges,widths))):
   rect=QRectF(right-width,option.rect.center().y()-11,width,22);right-=width+6
   language=badge not in (own_badge(),edited_badge())
   painter.setPen(QPen(color(opt.widget,'border')));painter.setBrush(color(opt.widget,'card'));painter.drawRoundedRect(rect,10,10)
   painter.setPen(color(opt.widget,'muted' if language else 'warning' if own else 'selection_line'));painter.drawText(rect,Qt.AlignmentFlag.AlignCenter,badge)
  width=right-left-4;font=QFont(option.font);font.setBold(changed or own);painter.setFont(font);painter.setPen(color(opt.widget,'text'));painter.drawText(left,top+metrics.ascent(),metrics.elidedText(name,Qt.TextElideMode.ElideRight,width))
  font.setBold(False);painter.setFont(font);painter.setPen(color(opt.widget,'muted'));painter.drawText(left,top+metrics.lineSpacing()+metrics.ascent(),metrics.elidedText(summary,Qt.TextElideMode.ElideRight,width))
  if option.state&QStyle.StateFlag.State_Selected:painter.fillRect(option.rect.left(),option.rect.top(),3,option.rect.height(),color(opt.widget,'selection_line'))
  painter.restore()

class TermsDialog(QDialog):
 search_requested=Signal(str)
 manage_dictionaries=Signal()
 def __init__(self,store,dictionary,parent=None, *, request_words=None):
  super().__init__(parent);self.store=store;self.dictionary=dictionary;self.current_word='';self.filling=False;self.request_words=request_words
  self._defer_index = dictionary.background
  self._painted = False
  self._pending_selection = ''
  self.groups=[];self.ordered_terms=[]
  self.setWindowTitle(TermsDialogTexts.tr('Manage similar terms'));self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint,True);self.setMinimumSize(1000,640);self.resize(1100,720)
  layout=QVBoxLayout(self);layout.setContentsMargins(16,16,16,16);layout.setSpacing(12);split=Splitter(key='terms-manager');self.splitter=split;layout.addWidget(split,1)
  left=Section(TermsDialogTexts.tr('Search words'));left.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Expanding);left.setMinimumWidth(340);column=left.content;split.addWidget(left)
  # Befund 2 (09.12.): Umschalter und Filter „Sprache“ je in eigener Zeile, keine gekürzten Beschriftungen.
  self.filter=SegmentedGroup((TermsDialogTexts.tr('All'),TermsDialogTexts.tr('Edited'),TermsDialogTexts.tr('Own')));column.addWidget(self.filter)
  self.language=Choice(((TermsDialogTexts.tr('Language: All'),''),));column.addWidget(self.language)
  self.search=TextField();self.search.setPlaceholderText(TermsDialogTexts.tr('Search for a search word or term'));column.addWidget(self.search)
  self.model=DictionaryModel(dictionary,store,self,deferred=self._defer_index);self.list=List()
  # Runde 4 (1): die Liste sieht das Modell über einen Proxy (ohne Filter, ohne Sortierung, gleiche Zeilen). Er
  # hält die Zeilenzahl in C++; sonst fragte die Ansicht beim Auslegen nachgeladener Zeilen je Zeile mehrmals
  # ``rowCount`` in Python (Sprung zu Zeile 95.000: 381.000 Aufrufe, 350 ms hier, 1 bis 3,6 s beim Anwender).
  self.rows_view=QSortFilterProxyModel(self);self.rows_view.setSourceModel(self.model);self.list.setModel(self.rows_view);self.list.setItemDelegate(WordDelegate(self.list));self.list.setUniformItemSizes(True);column.addWidget(self.list,1)
  add=QHBoxLayout();self.new_word=TextField();self.new_word.setPlaceholderText(TermsDialogTexts.tr('New search word'));add.addWidget(self.new_word);button=Button(TermsDialogTexts.tr('Add'));button.clicked.connect(self.add_word);add.addWidget(button);column.addLayout(add);self.new_word.returnPressed.connect(self.add_word)
  self.word_notice=Hint('');column.addWidget(self.word_notice)
  right=Section(TermsDialogTexts.tr('Terms'));right.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Expanding);right.setMinimumWidth(620);column=right.content;split.addWidget(right);split.setStretchFactor(0,0);split.setStretchFactor(1,1);split.setSizes([340,720])
  self.heading=Heading('');column.addWidget(self.heading);self.state=StatusLine();self.state.setVisible(False);column.addWidget(self.state)
  # Auftrag 44 S, Punkt 3 (09.12.): ohne gewähltes Wort ein Hinweis statt der leeren Tabelle.
  self.no_word=EmptyState(TermsDialogTexts.tr('Choose a search word on the left'),TermsDialogTexts.tr('Its terms then appear on the right, ordered by groups.'));column.addWidget(self.no_word,1)
  self.term_area=QWidget();self.term_area.setVisible(False);terms=QVBoxLayout(self.term_area);terms.setContentsMargins(0,0,0,0);terms.setSpacing(column.spacing());column.addWidget(self.term_area,1);outer=column;column=terms
  self.description=Hint(description());column.addWidget(self.description)
  self.table=TableWidget(0,3,fill=0,fill_min=240,caps={2:140},align={1:'right'},key='related-groups');self.table.setHorizontalHeaderLabels([TermsDialogTexts.tr('Term'),TermsDialogTexts.tr('Last results'),TermsDialogTexts.tr('State')]);column.addWidget(self.table,1)
  self.table.itemChanged.connect(self.term_changed);self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu);self.table.customContextMenuRequested.connect(self.term_menu)
  add=QHBoxLayout();add.addWidget(Hint(TermsDialogTexts.tr('Add term')));self.new_term=TextField();self.new_term.setPlaceholderText(TermsDialogTexts.tr('e.g. holiday flat'));self.new_term.setFixedWidth(320);add.addWidget(self.new_term);button=Button(TermsDialogTexts.tr('Add'));button.clicked.connect(self.add_term);add.addWidget(button);add.addStretch(1);column.addLayout(add);self.new_term.returnPressed.connect(self.add_term)
  self.term_notice=Hint('');column.addWidget(self.term_notice);column=outer
  # Befund 3 (09.12.): Quellen in einer Zeile über die ganze Breite, „Wörterbücher verwalten …“ am Ende.
  sources=QHBoxLayout();self.dictionary_note=Hint(source_summary(dictionary));sources.addWidget(self.dictionary_note,1)
  self.manage_link=Link(TermsDialogTexts.tr('Manage dictionaries …'));self.manage_link.clicked.connect(self.manage_dictionaries);sources.addWidget(self.manage_link);layout.addLayout(sources)
  self.reset_word=Button('');self.reset_word.clicked.connect(self.reset_current);self.reset_word.setVisible(False)
  reset=Button(TermsDialogTexts.tr('Reset all changes …'));reset.clicked.connect(self.reset_all)
  search=Button(TermsDialogTexts.tr('Search with this search word'),primary=True);search.clicked.connect(lambda:(self.search_requested.emit(self.display_word()),self.accept()))
  close=Button(TermsDialogTexts.tr('Close'));close.clicked.connect(self.reject);bottom=ButtonRow([reset,self.reset_word,close,search]);layout.addWidget(bottom)
  # Nacharbeit 7: Tippen gebündelt, gefiltert wird nach einer kurzen Pause (``FILTER_DELAY_MS``).
  from PySide6.QtCore import QTimer
  self.filter_timer=QTimer(self);self.filter_timer.setSingleShot(True);self.filter_timer.setInterval(FILTER_DELAY_MS);self.filter_timer.timeout.connect(self.typed_filter)
  # Runde 3 (3): das gewählte Wort rechts lädt erst, wenn das Tippen ruht (gebündelt), nicht im Filterlauf.
  self.select_timer=QTimer(self);self.select_timer.setSingleShot(True);self.select_timer.setInterval(FILTER_DELAY_MS);self.select_timer.timeout.connect(self.select_shown)
  self.search.textChanged.connect(self.filter_timer.start);self.search.textChanged.connect(self.select_timer.stop);self.filter.currentIndexChanged.connect(self.refilter);self.language.currentIndexChanged.connect(self.refilter)
  self.filter_times=[];self.select_times=[]
  self._marking=False
  self.list.selectionModel().currentChanged.connect(lambda current,old:None if self._marking else self.select(current.data(Qt.ItemDataRole.UserRole) or ''))
  self.count_tabs()
  store.changed.connect(self.refresh);self.filter.setCurrentIndex(1 if self.model.edited() else 0);self.refresh()
 def display_word(self):return self.store.own_words.get(self.current_word,self.store.entry(self.current_word)['word'])
 def language_filter(self):return self.language.currentData() or ''
 def refilter(self,*args,later=False):
  from time import perf_counter
  started=perf_counter();self.filter_timer.stop();self.select_timer.stop()
  self.model.refilter(self.search.text(),self.filter.currentIndex(),self.language_filter(),narrow=True)
  if self.model.rowCount():
   if later:self.mark_row(self.model.index(0));self.select_timer.start()
   else:self.list.setCurrentIndex(self.view_index(self.model.index(0)))
  # Messwert für den Testlauf (Zeit je Filterlauf in ms; beim Tippen ohne das Laden des Wortes rechts).
  self.filter_times=[*self.filter_times[-49:],round((perf_counter()-started)*1000,1)]
 def typed_filter(self):
  """Runde 3 (3): Filterlauf nach dem Tippen; die erste Zeile ist gewählt, ihr Wort lädt ``select_timer``."""
  self.refilter(later=True)
 def select_shown(self):
  """Das links gewählte Wort rechts laden (nach der Tipp-Pause); Messwert ``select_times`` in ms."""
  from time import perf_counter
  word=self.list.currentIndex().data(Qt.ItemDataRole.UserRole) or ''
  if not word or word==self.current_word:return
  started=perf_counter();self.select(word)
  self.select_times=[*self.select_times[-49:],round((perf_counter()-started)*1000,1)]
 def paintEvent(self, event):
  super().paintEvent(event)
  if not self._painted:
   self._painted = True
   from PySide6.QtCore import QTimer
   QTimer.singleShot(0, self, self.refresh)

 def foreign_signature(self):
  """Quellen der Wörter fremder Sprachen; unabhängig von den eigenen Änderungen."""
  status=getattr(self.dictionary,'wikdict_status',{}) or {}
  return (tuple(sorted(status.items())),tuple(getattr(self.dictionary,'disabled_translations',()) or ()),
          DocumentLanguages.of(self.dictionary),id(getattr(self.dictionary,'mythes',())))
 def index_signature(self):
  return (id(open_words(self.dictionary)), (*self.store.own_words, *self.model.edited()), self.foreign_signature(),
          getattr(self, '_foreign_signature', None))
 def foreign_words(self):
  """Wörter fremder Sprachen, sobald gelesen; im Hintergrund in einem eigenen Auftrag (Befund 4, 09.12.).

  Die deutsche Liste wartet nicht darauf: Sie steht wie bisher sofort, die fremden Wörter kommen dazu.
  Eigene Spur, damit das Lesen aller Kopfwörter den Pool des Fensters nicht belegt."""
  signature=self.foreign_signature()
  if signature==getattr(self,'_foreign_signature',None):return self._foreign
  if not self._defer_index:
   self._foreign=word_languages(self.dictionary);self._foreign_signature=signature;return self._foreign
  if signature!=getattr(self,'_pending_foreign',None):
   from .deferred import lane, submit
   self._pending_foreign=signature;dictionary=self.dictionary
   def apply(foreign):
    if self._pending_foreign==signature:
     self._pending_foreign=None
     if signature==self.foreign_signature():self._foreign=foreign;self._foreign_signature=signature
     self.refresh()
   def failed(text):
    if self._pending_foreign==signature:self._pending_foreign=None;self._foreign={};self._foreign_signature=signature;self.refresh()
   submit(self,'dictionary_foreign_words',lambda event:word_languages(dictionary),apply,failed,pool=lane(self,'begriffe-sprachen'))
  return getattr(self,'_foreign',{})
 def refresh(self):
  self.count_tabs()
  if self._defer_index and not self._painted:
   return
  lookup = open_words(self.dictionary)
  edited = (*self.store.own_words, *self.model.edited())
  foreign = self.foreign_words()
  signature = self.index_signature()
  if signature != getattr(self, '_index_signature', None):
   if self._defer_index:
    if signature != getattr(self, '_pending_index', None):
     from .deferred import submit
     self._pending_index = signature
     def apply(index):
      if self._pending_index == signature:
       self._pending_index = None
       if signature == self.index_signature():
        self.model.set_index(index)
        self._index_signature = signature
       self.refresh()
     def failed(text):
      if self._pending_index == signature:self._pending_index = None
     known = self.model.known_texts(lookup)
     submit(self, 'dictionary_word_index', lambda event: DictionaryModel.build_index(lookup, edited, foreign, known),
            apply, failed)
    # Befund 1 (09.12.): rechts sofort neu zeichnen, damit Fenster und Planer dieselbe Reihenfolge zeigen;
    # die linke Liste folgt, sobald ihr Verzeichnis neu aufgebaut ist.
    # Runde 3 (2): auch wenn das gezeigte Wort noch angefordert ist (``show_word`` während eines Neuaufbaus);
    # sonst wirkte Verschieben erst nach dem Neuaufbau (0610/3), seit Runde 2 dauert er länger. Ein anderes
    # angefordertes Wort (neues Suchwort) wählt erst die neu aufgebaute Liste.
    pending=self._pending_selection
    if self.current_word and (not pending or pending.casefold()==self.current_word.casefold()):self.select(self.current_word)
    return
   self.model.set_index(DictionaryModel.build_index(lookup, edited, foreign, self.model.known_texts(lookup)))
   self._index_signature = signature
  requested=self._pending_selection;old=requested or self.current_word
  self._pending_selection=''
  self.fill_languages()
  self.dictionary_note.setText(source_summary(self.dictionary))
  self.model.refilter(self.search.text(),self.filter.currentIndex(),self.language_filter())
  # Runde S-b3 (3): das gewählte Wort halten (Liste führt Schlüssel klein, das Menü übergibt „Rechnung“);
  # steht es nicht im aktuellen Filter, auf „Alle“ schalten. Sonst sprang die Liste zur ersten Zeile.
  # Runde 3 (1): kommen Wörter im Hintergrund dazu, während getippt wird, bleibt der Suchtext stehen; nur ein
  # angefordertes Wort („Weitere Begriffe …“) leert ihn. Sonst tippte 0610/6 nach „Ba“ nur noch „d“.
  key=self.word_key(old)
  if key and key not in self.model.rows and (requested or not self.search.text()):self.show_all()
  if key in self.model.rows:self.mark_row(self.model.row_index(key));self.select(old)
  elif old:self.mark_row(None);self.select(old)
  elif self.model.rowCount():self.list.setCurrentIndex(self.view_index(self.model.index(0)))
  else:self.select('')
 def count_tabs(self):
  """Reiter immer mit Zahl, auch bevor die Wortliste geladen ist (Auftrag 44 S, Punkt 3)."""
  #: Filter tab with the number of edited words.
  self.filter.setItemText(1,TermsDialogTexts.tr('Edited (%1)').replace('%1',str(len(self.model.edited()))))
  #: Filter tab with the number of own words.
  self.filter.setItemText(2,TermsDialogTexts.tr('Own (%1)').replace('%1',str(len(self.store.own_words))))
 def fill_languages(self):
  """Filter „Sprache“: Alle und die Sprachen der Wortliste; die Wahl bleibt, solange es die Sprache gibt."""
  codes=self.model.language_codes();current=self.language_filter()
  if tuple(self.language.itemData(i) for i in range(1,self.language.count()))==codes:return
  self.language.blockSignals(True)
  try:
   while self.language.count()>1:self.language.removeItem(1)
   for code in codes:self.language.addItem(TermsDialogTexts.tr('Language: %1').replace('%1',language_label(code)),code)
   self.language.setCurrentIndex(max(0,self.language.findData(current)) if current else 0)
  finally:self.language.blockSignals(False)
 def word_key(self,word):
  """Schlüssel der linken Liste zu ``word`` ohne Rücksicht auf Groß- und Kleinschreibung, sonst ''."""
  if not word:return ''
  from bisect import bisect_left
  words=self.model.words;position=bisect_left(words,word)
  if position<len(words) and words[position]==word:return word
  try:return words[self.model.word_text.index(word.casefold())]
  except ValueError:return ''
 def show_all(self):
  """Filter „Alle“ ohne Suchtext, ohne die Auswahl über ``refilter`` auf die erste Zeile zu setzen."""
  for widget in (self.filter,self.search,self.language):widget.blockSignals(True)
  try:self.filter.setCurrentIndex(0);self.search.clear();self.language.setCurrentIndex(0)
  finally:
   for widget in (self.filter,self.search,self.language):widget.blockSignals(False)
  self.model.refilter('',0,'')
 def view_index(self,index):
  """Zeile des Modells als Zeile der Liste (``rows_view``); andere Werte unverändert."""
  return self.rows_view.mapFromSource(index) if index is not None and index.model() is self.model else index
 def mark_row(self,index):
  """Zeile links wählen (oder keine), ohne ``select`` über das Signal; das Wort bleibt wie übergeben."""
  self._marking=True
  try:
   index=self.view_index(index)
   self.list.setCurrentIndex(index if index is not None else QModelIndex())
   if index is not None:self.list.scrollTo(index)
  finally:self._marking=False
 def show_word(self,word):
  """„Weitere Begriffe und Bedeutungen …“: ``word`` rechts zeigen und links wählen (auch nach dem Laden)."""
  self.select(word);self._pending_selection=word;self.refresh()
 def select(self,word, *, vocabulary_prepared=False):
  if word and self.request_words and not vocabulary_prepared:
   def refresh_word():
    from shiboken6 import isValid
    if isValid(self) and self.current_word == word:
     self.select(word, vocabulary_prepared=True)
   self.request_words((word,), refresh_word)
  data = self.dictionary.word_data(word)
  self.current_word=word;self.filling=True;entry=self.store.entry(word);self.heading.setText(self.display_word())
  excluded={value.casefold() for value in entry['excluded']}
  self.groups=groups=term_groups(word,self.dictionary,self.store,data=data) if word else []
  self.ordered_terms=flat_order(groups)
  from ..search.expansion import SearchExpansionPlanner
  from ..search.nas_query import NasQuery
  planned=SearchExpansionPlanner(store=self.store,dictionary=self.dictionary,management=True).plan(NasQuery(text=self.display_word(),expand=True)) if word else ()
  searched={variant.related_word.casefold() for variant in planned[1:] if not variant.excluded}
  self.table.clearContents();self.table.clearSpans();self.table.setRowCount(len(groups)+len(self.ordered_terms))
  counts={state:0 for state in STATES};row=0
  for group in groups:
   #: Number of terms and number of the meaning in a group row.
   detail=(TermsDialogTexts.tr('%1 · Meaning %2').replace('%2',str(group.number)) if group.number else '%1').replace('%1',str(len(group.terms)))
   self.table.set_group_row(row,group.title,detail).setData(KIND_ROLE,group.kind);row+=1
   for term in group.terms:
    catalog=group.kind in ('meaning','translation')
    if group.kind=='unverified':
     # Entscheidung 09.12.: ohne Bedeutungsangabe nie vorab angehakt, nur die gemerkte Wahl zählt.
     selected=term.casefold() not in excluded and self.store.choice(word,term) is True
    else:
     selected=term.casefold() not in excluded and (not catalog or self.dictionary.initially_checked(
      word,term,self.store,translation=group.kind=='translation',data=data))
    state='searched' if term.casefold() in searched else 'reserve' if term.casefold() not in excluded else 'excluded'
    counts[state]+=1
    score=str(self.store.score(word,term)) if self.store.has_score(word,term) else '–'
    for column,value in enumerate((term,score,STATE_LABELS[state]())):
     cell=QTableWidgetItem(value);cell.setFlags(Qt.ItemFlag.ItemIsEnabled|Qt.ItemFlag.ItemIsSelectable)
     if column==0:
      cell.setFlags(cell.flags()|Qt.ItemFlag.ItemIsUserCheckable);cell.setCheckState(Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked)
      cell.setData(TERM_ROLE,term);cell.setData(KIND_ROLE,group.kind)
      font=cell.font();font.setBold(group.kind=='own');font.setStrikeOut(not selected);cell.setFont(font)
     if column==2:cell.setData(STATE_ROLE,STATES[state]);cell.setData(STATE_ID_ROLE,state)
     self.table.setItem(row,column,cell)
    row+=1
  self.state.set_state('ready',TermsDialogTexts.tr('%n searched','',counts['searched']),
   #: %1 terms in reserve, %2 excluded terms.
   TermsDialogTexts.tr('%1 in reserve · %2 excluded').replace('%1',str(counts['reserve'])).replace('%2',str(counts['excluded'])))
  # Befund 4: ohne Wort kein einzelner Punkt; Befund 5: Spalten sofort nach dem Inhalt, „Begriff“ füllt den Rest.
  self.state.setVisible(bool(word));self.heading.setVisible(bool(word));self.term_area.setVisible(bool(word));self.no_word.setVisible(not word)
  columns=self.table.column_layout()
  if columns.user_sized:columns.structure_changed()
  else:columns.fit()
  # Nacharbeit 7 (Entwurf 0510b): „„Wort“ zurücksetzen“ steht bei jedem gewählten Wort, ohne Änderung gesperrt.
  self.reset_word.setText(TermsDialogTexts.tr('Remove search word') if word in self.store.own_words else TermsDialogTexts.tr('Reset “%1”').replace('%1',self.display_word()));self.reset_word.setVisible(bool(word))
  from .theme import set_enabled
  set_enabled(self.reset_word,word in self.store.entries or word in self.store.own_words,TermsDialogTexts.tr('There are no changes for this search word.'))
  self.filling=False
 def term_at(self,row):
  """``(Begriff, Gruppenart)`` einer Begriffszeile, sonst ``('', '')`` (Gruppenzeile, leer)."""
  item=self.table.item(row,0)
  term=item.data(TERM_ROLE) if item is not None else None
  return (term,item.data(KIND_ROLE)) if term else ('','')
 def term_changed(self,item):
  if self.filling or item.column() != 0:
   return
  term,kind=self.term_at(item.row())
  if not term:return
  checked = item.checkState() == Qt.CheckState.Checked
  if kind in ('meaning','translation','unverified'):
   self.store.exclude(self.current_word, term, False, save=False)
   self.store.choose(self.current_word, term, checked)
  else:
   self.store.exclude(self.current_word, term, not checked)
 def term_menu(self,point):
  """Rechtsklick (Entwurf 0510b, Legende 3): nur innerhalb der Gruppe verschieben; eigene Begriffe entfernen."""
  menu=self.term_actions(self.table.rowAt(point.y()))
  if menu is not None:menu.exec(self.table.viewport().mapToGlobal(point))
 def term_actions(self,row):
  """Menü einer Begriffszeile (auch für den Testlauf), sonst ``None``."""
  term,kind=self.term_at(row)
  if not term:return None
  menu=QMenu(self)
  for label,delta,top in ((TermsDialogTexts.tr('Move up'),-1,False),(TermsDialogTexts.tr('Move down'),1,False),(TermsDialogTexts.tr('Move to the start of the group'),None,True)):
   action=menu.addAction(label);action.setEnabled(moved(self.groups,term,delta,top=top) is not None)
   action.triggered.connect(lambda checked=False,delta=delta,top=top:self.move_term(term,delta,top=top))
  if kind=='own':
   menu.addSeparator();menu.addAction(TermsDialogTexts.tr('Remove')).triggered.connect(lambda checked=False:self.store.remove_term(self.current_word,term))
  return menu
 def move_term(self,term,delta=None,*,top=False):
  order=moved(self.groups,term,delta,top=top)
  if order is not None:self.store.reorder(self.current_word,order)
 def add_word(self):
  word=self.new_word.text().strip();key=word.casefold()
  if not valid_word(word):self.word_notice.setText(TermsDialogTexts.tr('Please enter a single search word.'));return
  if key not in open_words(self.dictionary) and key not in self.model.languages and key not in self.store.own_words and key not in self.store.entries:self.store.add_word(word)
  else:self.word_notice.setText(TermsDialogTexts.tr('Search word already exists; selected.'))
  self.show_all();self.refilter()
  self._pending_selection=''
  if key in self.model.rows:self.list.setCurrentIndex(self.view_index(self.model.row_index(key)))
  else:self._pending_selection=key
 def add_term(self):
  term=self.new_term.text().strip();word=self.current_word
  existing={value.casefold() for value in self.ordered_terms}
  import re
  valid_term=len(term)<=80 and bool(re.fullmatch(r'[^\W_]+(?:[ -][^\W_]+)*',term)) and word_operator(term) is None
  if not word or not valid_term or term.casefold()==word or term.casefold() in existing:self.term_notice.setText(TermsDialogTexts.tr('Please enter a new term; no duplicates and not the search word itself.'));return
  self.store.add(word,term);self.new_term.clear();self.term_notice.clear()
 def confirmed(self,title,text):return MessageBox.question(self,title,text,MessageBox.StandardButton.Yes|MessageBox.StandardButton.No,MessageBox.StandardButton.No)==MessageBox.StandardButton.Yes
 def reset_current(self):
  if self.current_word in self.store.own_words:
   if self.confirmed(TermsDialogTexts.tr('Remove search word'),TermsDialogTexts.tr('Remove your own search word and its changes?')):self.store.remove_word(self.current_word)
  else:self.store.reset(self.current_word)
 def reset_all(self):
  if self.confirmed(TermsDialogTexts.tr('Reset changes'),TermsDialogTexts.tr('Reset all your own words and changes?')):self.store.reset()
