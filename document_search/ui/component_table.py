"""Shared component state: a four-column manager and read-only setup summary."""
from .kit import ScrollPane
from .kit import Button, ProgressBar, TextArea, TextView
from .kit import Form
from .theme import Splitter, ButtonRow, Section, StatusDot
from .kit import TableWidget, PathLabel, Form as KitForm, ActionDelegate, STATE_ROLE, Hint

from .theme import set_margins

from .theme import set_enabled
from datetime import datetime
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QWidget, QVBoxLayout, QTableWidgetItem, QLabel, QAbstractItemView, QHeaderView, QSizePolicy, QScrollArea
from PySide6.QtGui import QTextOption,QBrush
import html
from pathlib import Path
from .. import __version__
from ..external_tools import NAMES,PURPOSES


PROGRAM_LICENSES = {
    'libreoffice': 'MPL 2.0',
    'tesseract': 'Apache 2.0',
    'ocrmypdf': 'MPL 2.0',
    'paddleocr': 'Apache 2.0',
    'ghostscript': 'AGPL oder kommerzielle Lizenz',
    'abbyy': 'proprietäre Lizenz',
}


SPELLING_KEYS = ('hunspell', 'wordlists')
HUNSPELL_ORIGIN = 'MSYS2 mingw-w64-x86_64-hunspell 1.7.2 (mitgeliefert)'
HUNSPELL_LICENSE = 'MPL 1.1, GPL 2 oder LGPL 2.1'
WORDLIST_NOTE = ('Aufbau im Hintergrund, einmalig und nach einem Wörterbuchwechsel; Suchen geht weiter. '
                 'Nur Sprachen, die unter Suche › Rechtschreibung gewählt sind. '
                 'Lizenz CC BY-SA 4.0 (Hermit Dave, FrequencyWords).')


def wordlist_base_of(dictionary):
    from .main.spelling_setup import wordlist_base
    return wordlist_base(dictionary)


def wordlist_state_text(state):
    """Zustand einer Sprache wie im Entwurf 0452e L („Bereit · 94 MB“, „Wird aufgebaut … 60 %“)."""
    from .settings_dictionaries import size_label
    kind = state['zustand']
    if kind == 'bereit':
        return 'Bereit · ' + size_label(state.get('groesse', 0))
    if kind == 'baut':
        return f"Wird aufgebaut … {state.get('prozent', 0):.0f} %"
    if kind == 'laedt':
        return 'Wird geladen …'
    if kind == 'fehler':
        return 'Fehler'
    if kind == 'keine_liste':
        return 'Keine Liste verfügbar'
    return 'Wartet'


def spelling_row(key, dictionary, flow):
    """Zeilen „Rechtschreibung (Hunspell …)“ und „Wortlisten (FrequencyWords)“ (Entwurf 0452e L)."""
    import os
    from ..search import hunspell

    if key == 'hunspell':
        ready, version, _ = hunspell.library_state()
        name = 'Rechtschreibung (Hunspell, ' + ('mitgeliefert' if os.name == 'nt' else 'System') + ')'
        return [name, version or '–', '–', 'Bereit' if ready else 'Nicht gefunden']
    states = getattr(dictionary, 'wordlist_states', {}) or {}
    counted = [state for state in states.values() if state['zustand'] != 'keine_liste']
    done = sum(state['zustand'] == 'bereit' for state in counted)
    total = len(counted)
    running = flow is not None and flow.wordlist_setup() is not None and flow.wordlist_setup().running()
    installed = (f'{done} von {total} Sprachen' if total != 1 else f'{done} von 1 Sprache') if total else '–'
    if any(state['zustand'] == 'fehler' for state in counted) and not running:
        status = 'Fehler'
    elif total and done == total:
        status = 'Bereit'
    elif running or any(state['zustand'] in ('baut', 'laedt', 'wartet') for state in counted):
        status = 'Wird eingerichtet'
    else:
        status = 'Nicht geladen'
    return ['Wortlisten (FrequencyWords)', installed, 'Stand 2018', status]


def component_status(info):
    from .theme import component_state
    return component_state(info)[1]


from .kit import Choice, CheckBox, TextField

class ComponentDetails(TextView):
    def text(self):return self.toPlainText()
    def setText(self,value):self.setPlainText(value)


class ProgramDetails(QWidget):
    def __init__(self):
        super().__init__();layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);self.form=KitForm();layout.addWidget(self.form);self.values={};self.optional_rows={}
        for key in ('Version','Zustand','Herkunft','Größe','Pfad','Funktionsprüfung','Meldung'):
            label=StatusDot() if key=='Zustand' else QLabel();label.setWordWrap(True);label.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred);label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.values[key]=label;self.form.add_row(key,label)
        self.progress=ProgressBar(text=True);self.form.add_row('Fortschritt',self.progress);self.progress.hide()
    def present(self,values):
        for key,label in self.values.items():
            if isinstance(label,StatusDot):label.set_state(label.property('uiRole') or 'neutral',values.get(key) or 'Unbekannt')
            else:label.setText(values.get(key,''))
            if key in {'Meldung','Größe'}:self.show_optional(label,bool(values.get(key)))
        progress=values.get('Fortschritt','');self.show_optional(self.progress,bool(progress))
        fields=list(self.values.values())+[self.progress]
        if progress:fields=[self.progress]+list(self.values.values())
        elif values.get('_error'):fields=[self.values['Meldung']]+[label for key,label in self.values.items() if key!='Meldung']+[self.progress]
        fields=[field for field in fields if self.form.row_of(field) is not None]
        for position,field in enumerate(fields):
            row=self.form.row_of(field)
            if row.index!=position:self.form.move_row(row,self.form,position)
        if progress:
            import re
            match=re.search(r'([0-9.]+) MB von ([0-9.]+) MB',progress)
            self.progress.setRange(0,1000 if match else 0)
            if match:self.progress.setValue(round(float(match[1])/max(.1,float(match[2]))*1000))
            self.progress.setFormat(progress)
    def show_optional(self,field,visible):
        row=self.form.row_of(field)
        if row is not None and not visible:
            self.optional_rows[field]=self.form.take_row(row);row.set_visible(False)
        elif row is None and visible:
            label,widget,action,help_text=self.optional_rows[field].parts()
            row=self.form.insert_row(self.form.row_count(),label,widget,action,help_text=help_text);row.set_visible(True)
    def text(self):return '\n'.join(key+': '+label.text() for key,label in self.values.items())
    def clear(self):self.present({})


def application_state(state,checking=False):
    if checking:return 'checking','Wird geprüft'
    return 'ready','Bereit'


class ComponentTable(QWidget):
    def __init__(self,window,parent=None,*,application=True,identifiers=None,action_handler=None,management=False, deferred=False):
        super().__init__(parent)
        self._build_steps=self._build(window,parent,application,identifiers,action_handler,management)
        if not deferred:
            for _ in self.build_steps():pass

    def build_steps(self):
        return self._build_steps

    def _build(self, window, parent, application, identifiers, action_handler, management):
        self.window=window;self.action_handler=action_handler
        self.file_sizes = {}
        yield
        from ..updates import ROOT
        try:
            ref=(ROOT/'.git'/'HEAD').read_text(encoding='utf-8').strip();self.development_branch=ref.startswith('ref: refs/heads/') and ref!='ref: refs/heads/main'
        except OSError:self.development_branch=False
        yield
        self.interactive_actions=True
        yield
        self.management=management
        yield
        self.program_keys=(['synology'] if application else [])+list(NAMES if identifiers is None else identifiers)
        self.keys=self.row_keys()
        yield
        layout=QVBoxLayout(self);set_margins(layout, 'flat')
        yield
        self.splitter=Splitter('component_table/ComponentTable/__init__/splitter', orientation=Qt.Orientation.Vertical);self.splitter.setChildrenCollapsible(False)
        yield
        self.splitter.setProperty('ownState',True)
        yield
        self._state_key="components/splitter/"+",".join(self.program_keys + (["dictionary"] if management else []))
        yield
        self.splitter.key='splitters/'+self._state_key
        yield
        self.splitter.settings=getattr(window,'layout_settings',None)
        yield
        if self.splitter.settings is not None:
            from .splitter_migration import migrate_splitter
            migrate_splitter(self.splitter.settings,self._state_key,self.splitter)
            saved=self.splitter.settings.value(self.splitter.key)
            if saved:
                try:valid=len(saved)==2 and all(int(value)>0 for value in saved) and sum(map(int,saved))<=1000000
                except (TypeError,ValueError):valid=False
                if not valid:self.splitter.settings.remove(self.splitter.key)
        yield
        layout.addWidget(self.splitter,1)
        yield
        self.table=TableWidget(len(self.keys),4 if management else 5,fill=0,key='programs');self.table.setProperty('fillColumn',0)
        yield
        self.table.setProperty('managedColumns',True)
        yield
        self.table.setHorizontalHeaderLabels(['Programm','Installiert','Verfügbar','Status']+([] if management else ['Aktion']))
        yield
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        yield
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        yield
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        yield
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        yield
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        yield
        self.table.setMinimumHeight(self.fontMetrics().lineSpacing()*5)
        yield
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        yield
        self.splitter.addWidget(self.table)
        yield
        self.detail_pane=QWidget();details_layout=QVBoxLayout(self.detail_pane)
        yield
        set_margins(details_layout, 'flat')
        yield
        self.content_layout=details_layout
        yield
        if management:
            self.information=Section('');self.content_layout=self.information.content
            set_margins(self.content_layout,'flat')
            self.information_scroll=ScrollPane(surface='window');self.information_scroll.setWidgetResizable(True)
            self.information_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            self.information_scroll.setWidget(self.information)
            details_layout.addWidget(self.information_scroll,1)
            self.details=ProgramDetails();self.detail_state=self.details.values['Zustand']
            self.change_notes=Section('Änderungshinweise',collapsible=True,expanded=False)
            self.change_text=TextView();self.change_text.setOpenExternalLinks(True);self.change_notes.content.addWidget(self.change_text)
        else:
            self.details=ComponentDetails()
            self.details.setOpenExternalLinks(False)
            self.details.setLineWrapMode(TextView.LineWrapMode.WidgetWidth)
            option=self.details.document().defaultTextOption();option.setWrapMode(QTextOption.WrapMode.WrapAnywhere)
            self.details.document().setDefaultTextOption(option)
            self.details.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.details.setMinimumHeight(self.fontMetrics().lineSpacing()*4)
        yield
        self.content_layout.addWidget(self.details)
        yield
        if management:
            self.content_layout.addWidget(self.change_notes)
            # Entwurf 0452e L: Zustand der Wortlisten je Sprache.
            self.wordlist_table=TableWidget(0,3,fill=2,key='wordlists')
            self.wordlist_table.setHorizontalHeaderLabels(['Sprache','Stand','Zustand'])
            self.wordlist_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            self.wordlist_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
            self.wordlist_note=Hint(WORDLIST_NOTE)
            self.content_layout.addWidget(self.wordlist_table);self.content_layout.addWidget(self.wordlist_note)
            self.wordlist_table.hide();self.wordlist_note.hide()
        yield
        from .abbyy_task_panel import AbbyyTaskPanel
        self.abbyy_tasks=AbbyyTaskPanel(window,self.detail_pane);self.abbyy_tasks.hide();self.content_layout.addWidget(self.abbyy_tasks)
        yield
        self.log_error=Button('Protokoll öffnen');self.log_error.clicked.connect(window.open_logs);self.log_error.hide()
        yield
        self.manual=Button('Offizielle Einrichtung öffnen');self.manual.clicked.connect(self.open_manual)
        yield
        self.function=Button('Erneut prüfen' if management else 'Funktion prüfen');self.function.clicked.connect(lambda:self.window.tool_updates.check('abbyy') if self.keys[self.table.currentRow()]=='abbyy' else self.selected_action('check_function'))
        yield
        self.function.setToolTip('Synthetische Verarbeitung prüfen. Eine erkannte Version allein genügt dafür nicht.')
        yield
        self.models=Button('Sprachmodelle verwalten');self.models.clicked.connect(lambda:self.selected_action('manage_languages'))
        yield
        self.remove=Button('Deinstallieren',danger=True);self.remove.clicked.connect(lambda:self.selected_action('uninstall'))
        yield
        self.abbyy_prepare=Button('Hot Folder vorbereiten');self.abbyy_prepare.clicked.connect(window.tool_updates.prepare_abbyy)
        yield
        self.abbyy_start=Button('Hot Folder öffnen');self.abbyy_start.clicked.connect(window.tool_updates.start_hotfolder)
        yield
        self.primary_action=Button();self.primary_action.set_primary(True)
        yield
        self.primary_action.setAutoDefault(False)
        yield
        self.primary_action.clicked.connect(self.current_action)
        yield
        if not management:self.primary_action.hide()
        yield
        for button in (self.function,self.models,self.remove,self.manual,self.abbyy_prepare,self.abbyy_start):
            button.setAutoDefault(False)
        yield
        self.action_area=ButtonRow(primary=self.primary_action if management else None,
            secondary=(self.function,self.models,self.remove,self.manual,self.abbyy_prepare,self.abbyy_start,self.log_error))
        yield
        if management:self.content_layout.addStretch(1)
        yield
        details_layout.addWidget(self.action_area)
        yield
        self.detail_scroll=self.details
        yield
        self.splitter.addWidget(self.detail_pane)
        yield
        self.splitter.setStretchFactor(0,0);self.splitter.setStretchFactor(1,1)
        yield
        if not management:
            self.actions=ActionDelegate(self.table,label=lambda index:str(index.data() or ''))
            self.table.setItemDelegateForColumn(4,self.actions)
            self.actions.triggered.connect(lambda index:self.action(self.keys[index.row()]))
        yield
        self.table.itemSelectionChanged.connect(self.refresh_details)
        yield
        window.tool_updates.changed.connect(self.refresh)
        yield
        self._refresh_connected=True
        yield
        self.refresh()
        yield
        if self.program_keys:self.table.setCurrentCell(self.keys.index(self.program_keys[0]),0)
        yield
        natural=self.table.horizontalHeader().height()+sum(self.table.rowHeight(i) for i in range(self.table.rowCount()))+self.table.frameWidth()*2+self.table.horizontalScrollBar().sizeHint().height()
        yield
        self.splitter.set_default_sizes([min(natural,self.table.horizontalHeader().height()+5*self.table.verticalHeader().defaultSectionSize()),420])
        yield

    def row_keys(self):
        if not self.management:
            return self.program_keys
        dictionary = self.window._runtime.dictionary
        return ['group:Programme', *self.program_keys, 'group:Wörterbücher', 'dictionary', 'office-dictionaries',
                *(f'wikdict:{code}' for code in dictionary.translation_languages()), *SPELLING_KEYS]

    def current_key(self):
        row = self.table.currentRow()
        key = self.keys[row] if 0 <= row < len(self.keys) else ''
        return key if not key.startswith('group:') else ''

    def dictionary_row(self, key):
        from .settings_dictionaries import date_label, office_languages, pair_name
        from ..search.wikdict import source_versions

        dictionary = self.window._runtime.dictionary
        if key in SPELLING_KEYS:
            return spelling_row(key, dictionary, self.wordlist_flow())
        if key == 'dictionary':
            status = dictionary.state()
            if status == 'Bereit' and key in dictionary.dictionary_updates:
                status = 'Update verfügbar'
            return ['OpenThesaurus', dictionary.status(), dictionary.available_status(), status]
        if key == 'office-dictionaries':
            _, synonyms = office_languages(dictionary)
            count = len(synonyms)
            return ['Synonyme aus LibreOffice', '1 Sprache' if count == 1 else f'{count} Sprachen', 'über LibreOffice',
                    'Bereit' if synonyms else 'Nicht gefunden']
        code = key.partition(':')[2]
        loaded = code in dictionary.wikdict_status
        status = ('Wird bearbeitet' if code in dictionary.wikdict_loading else 'Update verfügbar'
                  if code in dictionary.dictionary_updates else 'Geladen' if loaded else 'Nicht geladen')
        info = dictionary.wikdict_details.get(code)
        installed = max(source_versions(info[2]).values(), default='') if info else ''
        return ['WikDict ' + pair_name(code), date_label(installed),
                dictionary.wikdict_available.get(code, '–'), status]

    def current_action(self):
        key = self.current_key()
        if key:
            self.action(key)

    def selected_action(self, method):
        key = self.current_key()
        if key in SPELLING_KEYS:
            return
        if key == 'dictionary' or key.startswith('wikdict:'):
            if method != 'uninstall':
                return
            from .message_dialog import MessageBox
            name = self.dictionary_row(key)[0]
            if MessageBox.question(self, 'Wörterbuch entfernen', name + ' entfernen?',
                                   MessageBox.StandardButton.Yes | MessageBox.StandardButton.No,
                                   MessageBox.StandardButton.No) != MessageBox.StandardButton.Yes:
                return
            if key == 'dictionary':
                from .deferred import submit
                dictionary = self.window._runtime.dictionary
                flow = self.window.search_flow_part.related
                dictionary.downloading = True
                dictionary.last_error = ''
                flow.dictionary_changed.emit()

                def removed(_):
                    dictionary.downloading = False
                    flow.dictionary_changed.emit()
                    flow.store_changed()

                def failed(message):
                    dictionary.downloading = False
                    dictionary.last_error = message
                    flow.dictionary_changed.emit()

                submit(self.window, 'dictionary_remove', lambda event: dictionary.remove(), removed, failed)
            else:
                from .settings_dictionaries import change_pair
                change_pair(self.window, key.partition(':')[2], remove=True)
            return
        if key and key != 'synology' and key != 'office-dictionaries':
            if method == 'manage_languages':
                self.window.tool_updates.manage_languages(key,parent=self.table.window())
            else:
                getattr(self.window.tool_updates,method)(key)

    def open_manual(self):
        from .. import external
        from PySide6.QtCore import QUrl
        links={'libreoffice':'https://www.libreoffice.org/download/download-libreoffice/',
               'tesseract':'https://tesseract-ocr.github.io/tessdoc/Installation.html',
               'ocrmypdf':'https://ocrmypdf.readthedocs.io/en/stable/installation.html#native-windows',
               'paddleocr':'https://github.com/PaddlePaddle/PaddleOCR',
               'ghostscript':'https://ghostscript.com/releases/gsdnld.html',
               'abbyy':'https://help.abbyy.com/en-us/finereader/16/user_guide/'}
        row=self.table.currentRow()
        if 0<=row<len(self.keys) and self.keys[row] in links:external.open_url(QUrl(links[self.keys[row]]))

    def action(self,key):
        self.table.setCurrentCell(self.keys.index(key),0)
        if key=='synology':self.window.install_update();return
        if key=='dictionary':self.window.search_flow_part.download_dictionary();return
        if key.startswith('wikdict:'):
            from .settings_dictionaries import change_pair
            change_pair(self.window, key.partition(':')[2])
            return
        if key == 'office-dictionaries' or key == 'hunspell':
            return
        if key == 'wordlists':
            flow = self.wordlist_flow()
            if flow is not None:
                flow.start_wordlists()  # Teil S4: erneut versuchen (fertige Sprachen bleiben)
            return
        if key in self.window.tool_updates.active:self.window.tool_updates.cancel(key);return
        state=self.window.tool_updates.states[key]
        if state.action:
            if self.action_handler:self.action_handler(key)
            else:self.window.tool_updates.request(key)
        else:self.window.tool_updates.check(key)

    def refresh(self):
        w=self.window
        from .theme import STATE_ROLE,color
        selected = self.current_key()
        keys = self.row_keys()
        if keys != self.keys:
            self.keys = keys
            self.table.clearSpans()
            self.table.setRowCount(0)
            self.table.setRowCount(len(keys))
        for row,key in enumerate(self.keys):
            if key.startswith('group:'):
                if self.table.item(row, 0) is None:
                    self.table.set_group_row(row, key.partition(':')[2])
                continue
            dictionary_item = key in {'dictionary', 'office-dictionaries', *SPELLING_KEYS} or key.startswith('wikdict:')
            if key=='synology':
                values=['Document Search for Synology',__version__,'Entwicklungszweig (Updates nur für main)' if w.update_state=='branch' or self.development_branch and not w.available_version else w.available_version or (__version__ if w.update_state=='current' else 'Unbekannt'),
                    {'available':'Update verfügbar','current':'Aktuell','private':'Zugriff fehlt','offline':'Nicht prüfbar',
                     'no_release':'Kein Release','incomplete':'Nicht prüfbar','timeout':'Zeitlimit','rate_limited':'Abfragelimit',
                     'modified':'Lokale Änderungen','branch':'Anderer Zweig','upstream':'Anderer Upstream','locked':'Gesperrt'}.get(w.update_state,'Nicht geprüft')]
                enabled=w.update_state=='available' and w.update_id is None and not w.tool_updates.installing and not any(t.kind=='installer_download' for t in w.jobs.values())
                caption='Aktualisieren'
                level,values[3]=application_state(w.update_state,w.update_id is not None)
            elif dictionary_item:
                values = self.dictionary_row(key)
                level = {'Bereit':'ready','Geladen':'ready','Update verfügbar':'warning',
                         'Wird bearbeitet':'checking','Wird geprüft':'checking','Fehler':'error',
                         'Wird eingerichtet':'checking','Nicht gefunden':'error'}.get(values[3], 'neutral')
            else:
                state=w.tool_updates.states[key]
                from .theme import component_state,color
                level,caption_state=component_state(state,active=key in w.tool_updates.active)
                if key=='abbyy' and state.installed and state.version and any(not task.valid for task in w.tool_updates.abbyy_tasks):level,caption_state='warning','Bereit · Aufgabe mit Fehler'
                values=[NAMES[key],state.version or ('Nicht installiert' if state.installed is False else 'Unbekannt'),state.available or 'Unbekannt',caption_state]
                active=w.tool_updates.active.get(key);context=w.tool_updates.contexts.get(active)
                caption=('Weitere Schritte stoppen' if context and context[1] in {'install','remove'} else 'Abbrechen') if active else state.action or 'Prüfen'
                enabled=True
            for column,value in enumerate(values):
                item=self.table.item(row,column)
                if item is None or item.text()!=value:self.table.setItem(row,column,QTableWidgetItem(value))
            self.table.item(row,0).setToolTip(PURPOSES.get(key,'Document Search for Synology aktualisieren'))
            if dictionary_item:
                self.table.item(row,3).setData(STATE_ROLE,level)
                self.table.item(row,0).setToolTip(values[0])
            elif key!='synology':
                from .theme import STATE_ROLE
                self.table.item(row,3).setData(STATE_ROLE,level)
                self.table.item(row,3).setForeground(QBrush(color(self,level)))
                self.table.item(row,3).setToolTip(state.message or state.status)
            elif self.management:
                self.table.item(row,3).setData(STATE_ROLE,level)
                self.table.item(row,3).setForeground(QBrush(color(self,level)))
                self.table.item(row,3).setToolTip(w.update_message)
            if not self.management:
                item=QTableWidgetItem(caption);item.setFlags(Qt.ItemFlag.ItemIsSelectable|(Qt.ItemFlag.ItemIsEnabled if enabled and self.interactive_actions else Qt.ItemFlag.NoItemFlags));item.setToolTip('Programm, Version und Installationsquelle prüfen. Keine Installation.' if caption=='Prüfen' else caption);self.table.setItem(row,4,item)
                self.table.column_layout().fixed[4]=max(self.table.column_layout().fixed.get(4,0),ActionDelegate.width_for(self.table,caption))
        if selected in self.keys and self.current_key() != selected:
            self.table.setCurrentCell(self.keys.index(selected), 0)
        from .theme import fit_component_columns
        fit_component_columns(self.table)
        self.refresh_details()

    def refresh_details(self):
        w=self.window
        key=self.current_key()
        message=getattr(w.tool_updates.states.get(key),'message','');self.log_error.setVisible(key=='ghostscript' and any(word in message for word in ('Signatur','Setup','Download','Ghostscript –')))
        for button in (self.function,self.models,self.remove,self.manual):button.setVisible(bool(key and key!='synology'))
        self.abbyy_prepare.hide();self.abbyy_start.setVisible(key=='abbyy');self.abbyy_tasks.setVisible(key=='abbyy')
        if not key:self.details.clear();self.primary_action.hide();return
        if self.management:
            item = self.table.item(self.table.currentRow(), 0)
            if item is not None:
                self.information.set_title(item.text())
            self.management_details(key)
            return
        if key=='synology':self.details.setText(self.window.update_message);return
        state=self.window.tool_updates.states[key]
        active=key in self.window.tool_updates.active
        self.function.setVisible(True);set_enabled(self.function, not active, 'Die Komponente wird gerade geprüft oder geändert.')
        self.models.setVisible(key in {'tesseract','ocrmypdf','paddleocr'});set_enabled(self.models, not active, 'Die Komponente wird gerade geprüft oder geändert.')
        self.remove.setVisible(state.installed is True);set_enabled(self.remove, not active, 'Die Komponente wird gerade geprüft oder geändert.')
        self.remove.setText('Windows-Programmverwaltung öffnen' if key=='abbyy' or state.source not in {'WinGet-Zuordnung','Isolierte Windows-CPU-Laufzeit'} and not state.source.startswith('Isoliertes uv-Tool') else 'Deinstallieren')
        if key=='abbyy':
            self.details.setHtml('<p>'+html.escape(state.message).replace('\n','<br>')+'</p><h3>ABBYY FineReader</h3><p>Vorhandene Aufgabe ausdrücklich verwenden oder FineReader manuell öffnen.</p><p>Version: '+html.escape(state.version or 'Unbekannt')+'<br>Programmpfad: '+html.escape(state.path or 'Nicht erkannt')+'</p>')
            QTimer.singleShot(0,self.ensure_minimums);return
        checked='Noch nicht geprüft'
        if state.checked_at:
            try:checked=datetime.fromisoformat(state.checked_at).astimezone().strftime('%d.%m.%Y %H:%M')
            except ValueError:checked='Unbekannt'
        lines=['Aufgabe: '+PURPOSES[key],'Installationsstatus: '+component_status(state),'Installierte Version: '+(state.version or 'Unbekannt'),
               'Verfügbare Version: '+(state.available or 'Unbekannt'),'Gefundener Programmpfad: '+(state.path or 'Nicht erkannt'),
               'Herkunft und Installation: '+(state.source or 'Unbekannt'),'Letzte Funktionsprüfung: '+('Bestanden' if state.functional else 'Nicht bestätigt'),
               'Prüfzeitpunkt: '+checked]
        if key in {'tesseract','ocrmypdf','paddleocr'}:
            from ..ocr.languages import languages
            engine='tesseract' if key=='ocrmypdf' else key
            entries=languages(engine,w.tool_updates.states,w.config.ocr_languages)
            lines+=['Unterstützte Sprachen: '+', '.join(x.name for x in entries if x.supported),
                    'Installierte Sprachmodelle: '+(', '.join(x.name for x in entries if x.installed) or 'Nicht bestätigt'),
                    'Gewählte Sprachen mit offener Funktionsprüfung: '+(', '.join(x.name for x in entries if x.code in w.config.ocr_languages.split('+') and not x.ready) or 'Keine')]
        lines.extend(label+': '+value for label,value in state.checks)
        if state.function_checked_at:
            try:function_time=datetime.fromisoformat(state.function_checked_at).astimezone().strftime('%d.%m.%Y %H:%M')
            except (ValueError,TypeError):function_time='Unbekannt'
        else:function_time='Unbekannt'
        lines.append(state.message)
        groups=(('Allgemeine Informationen',lines[:4]+[lines[5]]),('Funktionsstatus',[lines[6],'Zeitpunkt der Funktionsprüfung: '+function_time,lines[7],state.message]),('Technische Details',[lines[4],'Installationsquelle: '+(state.source or 'Unbekannt')]+lines[8:-1]))
        self.details.setHtml(''.join('<h3>'+title+'</h3>'+'<p>'+ '<br>'.join(html.escape(line) for line in content)+'</p>' for title,content in groups))
        QTimer.singleShot(0,self.ensure_minimums)

    def management_details(self,key):
        from .theme import state_label,component_state
        if hasattr(self, 'wordlist_table'):
            self.wordlist_table.setVisible(key == 'wordlists')
            self.wordlist_note.setVisible(key == 'wordlists')
        if key in {'dictionary','office-dictionaries'} or key.startswith('wikdict:'):
            self.dictionary_details(key)
            return
        if key in SPELLING_KEYS:
            self.spelling_details(key)
            return
        app=key=='synology';self.primary_action.show();self.details.show();self.detail_state.show();self.change_notes.show()
        if app:
            from ..updates import ROOT
            state=self.window.update_state
            level,caption=application_state(state,self.window.update_id is not None)
            self.details.present({'Version':__version__,'Zustand':caption,'Herkunft':'GitHub · MIT','Größe':'–','Pfad':str(ROOT),'Funktionsprüfung':'Anwendung gestartet · Version '+__version__,'Meldung':self.window.update_message or ('Entwicklungszweig (Updates nur für main)' if state=='branch' or self.development_branch else '')})
            self.detail_state.set_state(level,caption)
            self.change_text.setPlainText(getattr(self.window,'update_notes','') or 'Änderungshinweise werden von GitHub geladen.')
            self.primary_action.setText('Update installieren und neu starten')
            set_enabled(self.primary_action,state=='available' and self.window.update_id is None,'Kein bestätigtes Update verfügbar.')
            return
        state=self.window.tool_updates.states[key];active=key in self.window.tool_updates.active
        from ..installation_scope import application_scope,scope_text
        scope=state.scope or (application_scope() if state.installed is False else 'user' if key in {'paddleocr','ocrmypdf'} else '')
        level,caption=component_state(state,active=active)
        if key=='abbyy' and state.installed and state.version and any(not task.valid for task in self.window.tool_updates.abbyy_tasks):level,caption='warning','Bereit · Aufgabe mit Fehler'
        state_label(self.detail_state,level,caption)
        checked=state.function_checked_at or state.checked_at
        try:checked=datetime.fromisoformat(checked).astimezone().strftime('%d.%m.%Y %H:%M') if checked else 'Noch nicht geprüft'
        except ValueError:checked='Noch nicht geprüft'
        self.details.present({'Version':state.version or 'Nicht erkannt','Zustand':state.status if active else caption,'Meldung':state.message,'_error':level=='error',
            'Fortschritt':state.status if active and any(word in state.status.casefold() for word in ('herunterladen','signatur','installieren','funktionsprüfung','release prüfen')) else '',
            'Herkunft':(state.source or 'Nicht bestätigt') + ' · ' + PROGRAM_LICENSES[key],
            'Größe':self.file_size_for(key, (state.path,) if state.path else ()),'Pfad':state.path or '–',
            'Funktionsprüfung':('Bestanden' if state.functional or key=='abbyy' and state.validated else 'Nicht bestätigt')+' · '+checked})
        self.details.setToolTip(state.message or '')
        links={'libreoffice':'https://www.libreoffice.org/download/release-notes/',
            'tesseract':'https://github.com/tesseract-ocr/tesseract/releases','ocrmypdf':'https://github.com/ocrmypdf/OCRmyPDF/releases',
            'paddleocr':'https://github.com/PaddlePaddle/PaddleOCR/releases','ghostscript':'https://ghostscript.com/news.html','abbyy':'https://pdf.abbyy.com/finereader-pdf/'}
        from .theme import rich_text
        self.change_text.setHtml('<a href="'+links[key]+'">Versionshinweise beim Hersteller</a>')
        context=self.window.tool_updates.contexts.get(self.window.tool_updates.active.get(key))
        stopping=bool(context and context[1] in {'install','remove'})
        self.primary_action.setText(('Weitere Schritte stoppen' if stopping else 'Abbrechen') if active else state.action or 'Aktualisieren')
        set_enabled(self.primary_action,active or bool(state.action),'Keine bestätigte Aktualisierung verfügbar.')
        self.function.setVisible(True)
        set_enabled(self.function,not active and state.installed is True,'Zuerst das Programm zuordnen oder installieren und laufende Prüfungen abwarten.')
        self.models.setVisible(key in {'tesseract','paddleocr'})
        self.models.setText('Sprachpakete verwalten …' if key=='paddleocr' else 'Sprachen verwalten …')
        set_enabled(self.models,not active,'Eine Prüfung oder Einrichtung läuft.')
        self.remove.setVisible(state.installed is True);self.remove.setText('Entfernen …')
        set_enabled(self.remove,not active,'Eine Prüfung oder Einrichtung läuft.')
        self.manual.setVisible(key!='ghostscript')
        QTimer.singleShot(0,self.ensure_minimums)

    def file_size_for(self, key, paths):
        from .settings_dictionaries import size_label
        if not paths:
            return '–'
        if paths not in self.file_sizes:
            from .deferred import submit
            self.file_sizes[paths] = 0

            def read(cancelled):
                total = 0
                for name in paths:
                    try:
                        path = Path(name)
                        if not cancelled.is_set() and path.is_file():
                            total += path.stat().st_size
                    except OSError:
                        continue
                return total

            def present(size):
                self.file_sizes[paths] = size
                if self.current_key() == key and self.isVisible():
                    self.refresh_details()

            submit(self, 'program_file_size', read, present)
        return size_label(self.file_sizes[paths])

    def dictionary_details(self, key):
        from .settings_dictionaries import LICENSE, OFFICE_NOTE, office_languages, size_label
        from ..search.mythes import language_name

        dictionary = self.window._runtime.dictionary
        values = self.dictionary_row(key)
        self.details.show()
        self.details.setToolTip('')
        self.change_notes.hide()
        for button in (self.function, self.models, self.manual):
            button.hide()
        if key == 'office-dictionaries':
            self.primary_action.hide()
            self.remove.hide()
            names, synonyms = office_languages(dictionary)
            sections = []
            for title, codes in (('Synonyme', synonyms), ('nur Rechtschreibung', names.keys() - synonyms)):
                languages = sorted((f'{language_name(code)} ({", ".join(names[code])})' for code in codes))
                sections.append(title + '\n' + ('\n'.join(languages) or '–'))
            files = tuple(str(path) for item in dictionary.mythes + dictionary.spelling
                          for field in ('data', 'index', 'dictionary', 'affix') if (path := getattr(item, field, None)))
            directories = sorted({str(Path(path).parent) for path in files})
            self.details.present({'Version': values[1], 'Zustand': values[3],
                                  'Herkunft': 'LibreOffice · Lizenzen je Sprachpaket',
                                  'Größe': self.file_size_for(key, files), 'Pfad': '\n'.join(directories) or '–',
                                  'Meldung': '\n\n'.join((*sections, OFFICE_NOTE))})
            self.detail_state.set_state('ready' if synonyms else 'neutral', values[3])
            return
        code = key.partition(':')[2]
        if key == 'dictionary':
            loaded, busy = dictionary.installed(), dictionary.downloading
            path, size = dictionary.path, dictionary.open_size
            source = 'openthesaurus.de · LGPL'
            message = dictionary.last_error
        else:
            loaded, busy = code in dictionary.wikdict_status, code in dictionary.wikdict_loading
            path = dictionary.wikdict.path(code)
            _, source, message, size = dictionary.wikdict_details.get(code, ('', LICENSE, '', 0))
        self.primary_action.show()
        self.primary_action.setText('Aktualisieren' if loaded else 'Laden')
        set_enabled(self.primary_action, not busy, 'Dieses Wörterbuch wird bereits bearbeitet.')
        self.remove.setVisible(loaded)
        self.remove.setText('Entfernen …')
        set_enabled(self.remove, not busy, 'Dieses Wörterbuch wird bereits bearbeitet.')
        self.details.present({'Version': values[1], 'Zustand': values[3], 'Herkunft': source,
                              'Größe': size_label(size), 'Pfad': str(path), 'Meldung': message})
        self.detail_state.set_state('checking' if busy else 'warning' if values[3] == 'Update verfügbar'
                                    else 'ready' if loaded else 'neutral', values[3])

    def wordlist_flow(self):
        part = getattr(self.window, 'search_flow_part', None)
        related = getattr(part, 'related', None)
        return related if hasattr(related, 'start_wordlists') else None

    def spelling_details(self, key):
        """Teil S, Entwurf 0452e L: Hunspell (mitgeliefert) und die Wortlisten je Sprache."""
        from .settings_dictionaries import size_label
        from ..search import hunspell, wordlists
        from ..search.mythes import language_name

        dictionary = self.window._runtime.dictionary
        values = self.dictionary_row(key)
        self.details.show()
        self.details.setToolTip('')
        self.change_notes.hide()
        for button in (self.function, self.models, self.manual, self.remove):
            button.hide()
        level = {'Bereit': 'ready', 'Wird eingerichtet': 'checking', 'Fehler': 'error',
                 'Nicht gefunden': 'error'}.get(values[3], 'neutral')
        if key == 'hunspell':
            ready, version, message = hunspell.library_state()
            import os
            bundled = os.name == 'nt'
            folder = hunspell.bundled_folder() if bundled else ''
            files = tuple(str(folder / name) for name in hunspell.WINDOWS_DLLS) if bundled else ()
            self.primary_action.hide()
            self.details.present({'Version': version or '–', 'Zustand': values[3],
                                  'Herkunft': (HUNSPELL_ORIGIN if bundled else 'System (libhunspell 1.7)') + ' · ' + HUNSPELL_LICENSE,
                                  'Größe': self.file_size_for(key, files) if files else '–',
                                  'Pfad': str(folder) if bundled else '–', 'Meldung': message, '_error': not ready})
            self.detail_state.set_state(level, values[3])
            return
        flow = self.wordlist_flow()
        states = getattr(dictionary, 'wordlist_states', {}) or {}
        table = self.wordlist_table
        table.setRowCount(len(states))
        for row, (code, state) in enumerate(states.items()):
            name = language_name(state['sprache']) + (' (volle Liste)' if state.get('voll') else '')
            loaded = wordlists.list_ready(wordlist_base_of(dictionary)[0], code) if code in wordlists.SOURCES else False
            cells = [name, 'geladen' if loaded else '–', wordlist_state_text(state)]
            for column, text in enumerate(cells):
                item = table.item(row, column)
                if item is None or item.text() != text:
                    table.setItem(row, column, QTableWidgetItem(text))
            table.item(row, 2).setData(STATE_ROLE, {'bereit': 'ready', 'baut': 'checking', 'laedt': 'checking',
                                                    'fehler': 'error'}.get(state['zustand'], 'neutral'))
            if state.get('meldung'):
                table.item(row, 2).setToolTip(state['meldung'])
        table.setFixedHeight(table.horizontalHeader().height() + max(1, len(states)) * table.verticalHeader().defaultSectionSize() + 2 * table.frameWidth())
        errors = [f"{language_name(state['sprache'])}: {state['meldung']}" for state in states.values() if state.get('meldung')]
        size = sum(state.get('groesse', 0) for state in states.values())
        base = wordlist_base_of(dictionary)[0]
        retry = any(state['zustand'] in ('fehler', 'wartet') for state in states.values()) and not (
            flow is not None and flow.wordlist_setup() is not None and flow.wordlist_setup().running())
        self.primary_action.setVisible(retry)
        self.primary_action.setText('Erneut versuchen')
        set_enabled(self.primary_action, retry, 'Der Aufbau läuft.')
        self.details.present({'Version': values[1], 'Zustand': values[3],
                              'Herkunft': 'FrequencyWords 2018 (Hermit Dave) · ' + wordlists.LICENSE_NAME,
                              'Größe': size_label(size), 'Pfad': str(base), 'Meldung': '\n'.join(errors),
                              '_error': level == 'error'})
        self.detail_state.set_state(level, values[3])

    def ensure_minimums(self):
        if not self.isVisible():return
        fm=self.fontMetrics()
        self.table.setMinimumHeight(self.table.horizontalHeader().height()+min(3,self.table.rowCount())*32+2*self.table.frameWidth())
        flow=self.action_area.layout()
        height=max(flow.sizeHint().height(),flow.heightForWidth(max(1,self.detail_pane.width())))
        self.action_area.setMinimumHeight(height)
        self.detail_pane.setMinimumHeight(height+fm.lineSpacing()*4+self.detail_pane.layout().spacing())

    def showEvent(self,event):
        super().showEvent(event)
        if not self._refresh_connected:
            self.window.tool_updates.changed.connect(self.refresh)
            self._refresh_connected=True
        self.refresh()

    def hideEvent(self,event):
        if self._refresh_connected:
            self.window.tool_updates.changed.disconnect(self.refresh)
            self._refresh_connected=False
        super().hideEvent(event)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        QTimer.singleShot(0,self.ensure_minimums)

    def save_split(self,*args):
        self.splitter.save()
