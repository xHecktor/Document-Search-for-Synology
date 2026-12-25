"""Shared component state: a four-column manager and read-only setup summary."""
from ..formatting import datetime_text
from .kit import ScrollPane
from .kit import Button, ProgressBar, TextView
from .theme import Splitter, ButtonRow, Section, StatusDot
from ..tool_states import has_source
from .kit import TableWidget, Form as KitForm, ActionDelegate, STATE_ROLE, Hint

from .theme import set_margins

from .theme import set_enabled
from datetime import datetime
from PySide6.QtCore import QObject,Qt,QTimer
from PySide6.QtWidgets import QWidget, QVBoxLayout, QTableWidgetItem, QLabel, QAbstractItemView, QHeaderView, QSizePolicy, QScrollArea
from PySide6.QtGui import QTextOption,QBrush
import html
from pathlib import Path
from .. import __version__
from ..external_tools import NAMES,PURPOSES
from ..tool_messages import message_text
from ..tool_states import action_text,check_text,source_text,status_text


class ComponentTableTexts(QObject):
    pass


from .component_texts import (  # noqa: F401 - shared names stay importable from here
    PROGRAM_LICENSES, program_license, SPELLING_KEYS,
    HUNSPELL_BUILD, hunspell_license, wordlist_note,
    DICTIONARY_STATES, _THESAURUS_STATES, dictionary_state_text, dictionary_level, wordlist_base_of,
    wordlist_state_text, spelling_row, component_status,
    download_fraction, development_branch_text, log_worthy,
)


# Rows of the program details: key and label.
DETAIL_FIELDS = (
    ('version', lambda: ComponentTableTexts.tr("Version")),
    ('state', lambda: ComponentTableTexts.tr("State")),
    ('origin', lambda: ComponentTableTexts.tr("Origin")),
    ('size', lambda: ComponentTableTexts.tr("Size")),
    ('path', lambda: ComponentTableTexts.tr("Path")),
    ('function', lambda: ComponentTableTexts.tr("Function check")),
    ('message', lambda: ComponentTableTexts.tr("Message")),
)



class ComponentDetails(TextView):
    def text(self):return self.toPlainText()
    def setText(self,value):self.setPlainText(value)


class ProgramDetails(QWidget):
    def __init__(self):
        super().__init__();layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);self.form=KitForm();layout.addWidget(self.form);self.values={};self.labels={};self.optional_rows={}
        for key,title in DETAIL_FIELDS:
            label=StatusDot() if key=='state' else QLabel();label.setWordWrap(True);label.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred);label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.values[key]=label;self.labels[key]=title();self.form.add_row(self.labels[key],label)
        self.progress=ProgressBar(text=True);self.form.add_row(ComponentTableTexts.tr("Progress"),self.progress);self.progress.hide()
    def present(self,values):
        """Values by field key; `progress` is the text of a running step, `fraction` its share when known."""
        for key,label in self.values.items():
            if isinstance(label,StatusDot):label.set_state(label.property('uiRole') or 'neutral',values.get(key) or ComponentTableTexts.tr("Unknown"))
            else:label.setText(values.get(key,''))
            if key in {'message','size'}:self.show_optional(label,bool(values.get(key)))
        progress=values.get('progress','');self.show_optional(self.progress,bool(progress))
        fields=list(self.values.values())+[self.progress]
        if progress:fields=[self.progress]+list(self.values.values())
        elif values.get('_error'):fields=[self.values['message']]+[label for key,label in self.values.items() if key!='message']+[self.progress]
        fields=[field for field in fields if self.form.row_of(field) is not None]
        for position,field in enumerate(fields):
            row=self.form.row_of(field)
            if row.index!=position:self.form.move_row(row,self.form,position)
        if progress:
            fraction=values.get('fraction')
            self.progress.setRange(0,1000 if fraction is not None else 0)
            if fraction is not None:self.progress.setValue(round(fraction*1000))
            self.progress.setFormat(progress)
    def show_optional(self,field,visible):
        row=self.form.row_of(field)
        if row is not None and not visible:
            self.optional_rows[field]=self.form.take_row(row);row.set_visible(False)
        elif row is None and visible:
            label,widget,action,help_text=self.optional_rows[field].parts()
            row=self.form.insert_row(self.form.row_count(),label,widget,action,help_text=help_text);row.set_visible(True)
    def text(self):return '\n'.join(self.labels[key]+': '+label.text() for key,label in self.values.items())
    def clear(self):self.present({})


def application_state(checking):
    if checking:return 'checking',ComponentTableTexts.tr("Being checked")
    return 'ready',ComponentTableTexts.tr("Ready")


class ComponentTable(QWidget):
    def __init__(self,window,parent=None,*,application=True,identifiers=None,action_handler=None,management=False, deferred=False, reason_line=False):
        super().__init__(parent)
        # Narrow pages (settings) show the disabled reason on its own line above the buttons.
        self._reason_line=reason_line
        self._build_steps=self._build(window,parent,application,identifiers,action_handler,management)
        if not deferred:
            for _ in self.build_steps():pass

    def build_steps(self):
        return self._build_steps

    def restore_splitter(self):
        if self.splitter.settings is not None:
            from .splitter_migration import migrate_splitter
            migrate_splitter(self.splitter.settings,self._state_key,self.splitter)
            saved=self.splitter.settings.value(self.splitter.key)
            if saved:
                try:valid=len(saved)==2 and all(int(value)>0 for value in saved) and sum(map(int,saved))<=1000000
                except (TypeError,ValueError):valid=False
                if not valid:self.splitter.settings.remove(self.splitter.key)

    def _build_details(self,management,details_layout):
        if management:
            self.information=Section('');self.content_layout=self.information.content
            set_margins(self.content_layout,'flat')
            self.information_scroll=ScrollPane(surface='window');self.information_scroll.setWidgetResizable(True)
            self.information_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            self.information_scroll.setWidget(self.information)
            details_layout.addWidget(self.information_scroll,1)
            self.details=ProgramDetails();self.detail_state=self.details.values['state']
            self.change_notes=Section(ComponentTableTexts.tr("Change notes"),collapsible=True,expanded=False)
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
            # State of the word lists per language.
            self.wordlist_table=TableWidget(0,3,fill=2,key='wordlists')
            self.wordlist_table.setHorizontalHeaderLabels([ComponentTableTexts.tr("Language"),ComponentTableTexts.tr("Version", "word list column"),ComponentTableTexts.tr("State")])
            self.wordlist_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            self.wordlist_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
            self.wordlist_note=Hint(wordlist_note())
            self.content_layout.addWidget(self.wordlist_table);self.content_layout.addWidget(self.wordlist_note)
            self.wordlist_table.hide();self.wordlist_note.hide()

    def _build_actions(self,window,management,details_layout):
        self.log_error=Button(ComponentTableTexts.tr("Open log"));self.log_error.clicked.connect(window.open_logs);self.log_error.hide()
        yield
        self.manual=Button(ComponentTableTexts.tr("Open official setup"));self.manual.clicked.connect(self.open_manual)
        yield
        self.function=Button(ComponentTableTexts.tr("Check again") if management else ComponentTableTexts.tr("Check function"));self.function.clicked.connect(lambda:self.window.tool_updates.check('abbyy') if self.keys[self.table.currentRow()]=='abbyy' else self.selected_action('check_function'))
        yield
        self.function.setToolTip(ComponentTableTexts.tr("Check synthetic processing. A detected version alone is not enough."))
        yield
        self.models=Button(ComponentTableTexts.tr("Manage language models"));self.models.clicked.connect(lambda:self.selected_action('manage_languages'))
        yield
        self.remove=Button(ComponentTableTexts.tr("Uninstall"),danger=True);self.remove.clicked.connect(lambda:self.selected_action('uninstall'))
        yield
        self.abbyy_prepare=Button(ComponentTableTexts.tr("Prepare Hot Folder"));self.abbyy_prepare.clicked.connect(window.tool_updates.prepare_abbyy)
        yield
        self.abbyy_start=Button(ComponentTableTexts.tr("Open Hot Folder"));self.abbyy_start.clicked.connect(window.tool_updates.start_hotfolder)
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
        secondary=(self.function,self.models,self.remove,self.manual,self.abbyy_prepare,self.abbyy_start,self.log_error)
        self.action_area=ButtonRow(primary=self.primary_action if management else None,
            secondary=secondary,reason=not self._reason_line)
        self.action_reason=None
        if self._reason_line:
            from .theme import Reason
            self.action_reason=Reason((*secondary,*((self.primary_action,) if management else ())),self.detail_pane)
        yield
        if management:self.content_layout.addStretch(1)
        yield
        if self.action_reason is not None:details_layout.addWidget(self.action_reason)
        details_layout.addWidget(self.action_area)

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
        splitter_key='component_table/ComponentTable/__init__/splitter'
        self.splitter=Splitter(splitter_key, orientation=Qt.Orientation.Vertical);self.splitter.setChildrenCollapsible(False)
        yield
        self.splitter.setProperty('ownState',True)
        yield
        self._state_key="components/splitter/"+",".join(self.program_keys + (["dictionary"] if management else []))
        yield
        self.splitter.key='splitters/'+self._state_key
        yield
        self.splitter.settings=getattr(window,'layout_settings',None)
        yield
        self.restore_splitter()
        yield
        layout.addWidget(self.splitter,1)
        yield
        self.table=TableWidget(len(self.keys),4 if management else 5,fill=0,key='programs');self.table.setProperty('fillColumn',0)
        yield
        self.table.setProperty('managedColumns',True)
        yield
        self.table.setHorizontalHeaderLabels([ComponentTableTexts.tr("Program"),ComponentTableTexts.tr("Installed"),ComponentTableTexts.tr("Available"),ComponentTableTexts.tr("Status")]+([] if management else [ComponentTableTexts.tr("Action")]))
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
        yield from self._build_details(management,details_layout)
        yield
        from .abbyy_task_panel import AbbyyTaskPanel
        self.abbyy_tasks=AbbyyTaskPanel(window,self.detail_pane);self.abbyy_tasks.hide();self.content_layout.addWidget(self.abbyy_tasks)
        yield
        yield from self._build_actions(window,management,details_layout)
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
        return ['group:programs', *self.program_keys, 'group:dictionaries', 'dictionary', 'office-dictionaries',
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
            status = _THESAURUS_STATES.get(dictionary.state(), 'not_loaded')
            if status == 'ready' and key in dictionary.dictionary_updates:
                status = 'update'
            return ['OpenThesaurus', date_label(dictionary.status()), date_label(dictionary.available_status()), status]
        if key == 'office-dictionaries':
            _, synonyms = office_languages(dictionary)
            return [ComponentTableTexts.tr("Synonyms from LibreOffice"), ComponentTableTexts.tr("%n language(s)", '', len(synonyms)), ComponentTableTexts.tr("via LibreOffice"),
                    'ready' if synonyms else 'not_found']
        code = key.partition(':')[2]
        loaded = code in dictionary.wikdict_status
        status = ('busy' if code in dictionary.wikdict_loading else 'update'
                  if code in dictionary.dictionary_updates else 'loaded' if loaded else 'not_loaded')
        info = dictionary.wikdict_details.get(code)
        installed = max(source_versions(info[2]).values(), default='') if info else ''
        return ['WikDict ' + pair_name(code), date_label(installed),
                date_label(dictionary.wikdict_available.get(code, '')), status]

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
            if MessageBox.question(self, ComponentTableTexts.tr("Remove dictionary"), ComponentTableTexts.tr("Remove %1?").replace('%1', name),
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
                flow.start_wordlists()  # try again (finished languages stay)
            return
        if key in self.window.tool_updates.active:self.window.tool_updates.cancel(key);return
        state=self.window.tool_updates.states[key]
        if state.action:
            if self.action_handler:self.action_handler(key)
            else:self.window.tool_updates.request(key)
        else:self.window.tool_updates.check(key)

    def refresh(self):
        from .theme import fit_component_columns
        selected = self.current_key()
        keys = self.row_keys()
        if keys != self.keys:
            self.keys = keys
            self.table.clearSpans()
            self.table.setRowCount(0)
            self.table.setRowCount(len(keys))
        for row,key in enumerate(self.keys):
            if not key.startswith('group:'):
                self.refresh_row(row, key)
            elif self.table.item(row, 0) is None:
                self.table.set_group_row(row, ComponentTableTexts.tr("Programs") if key == 'group:programs' else ComponentTableTexts.tr("Dictionaries"))
        if selected in self.keys and self.current_key() != selected:
            self.table.setCurrentCell(self.keys.index(selected), 0)
        fit_component_columns(self.table)
        self.refresh_details()

    def refresh_row(self, row, key):
        """``values`` are the texts of the first four columns, ``level`` is the state colour."""
        w=self.window
        if key in {'dictionary', 'office-dictionaries', *SPELLING_KEYS} or key.startswith('wikdict:'):
            values = self.dictionary_row(key)
            level = dictionary_level(values[3])
            values[3] = dictionary_state_text(values[3])
            self.set_row_texts(row, values, values[0])
            self.table.item(row,3).setData(STATE_ROLE,level)
            return
        if key=='synology':
            level,caption_state=application_state(w.update_id is not None)
            values=['Document Search for Synology',__version__,self.available_version_text(),caption_state]
            self.set_row_texts(row, values, ComponentTableTexts.tr("Update %1").replace('%1', 'Document Search for Synology'))
            if self.management:self.set_row_state(row,level,w.update_message)
            caption=ComponentTableTexts.tr("Update")
            enabled=w.update_state=='available' and w.update_id is None and not w.tool_updates.installing and not any(t.kind=='installer_download' for t in w.jobs.values())
        else:
            state=w.tool_updates.states[key]
            level,caption_state=self.program_level(key)
            values=[NAMES[key],state.version or (ComponentTableTexts.tr("Not installed") if state.installed is False else ComponentTableTexts.tr("Unknown")),state.available or ComponentTableTexts.tr("Unknown"),caption_state]
            self.set_row_texts(row, values, PURPOSES[key]())
            self.set_row_state(row,level,message_text(state.message) or status_text(state))
            caption=self.cancel_text(key) if w.tool_updates.active.get(key) else action_text(state) or ComponentTableTexts.tr("Check")
            enabled=True
        if not self.management:
            self.set_row_action(row,caption,enabled)

    def available_version_text(self):
        w=self.window
        if w.update_state=='branch' or self.development_branch and not w.available_version:return development_branch_text()
        return w.available_version or (__version__ if w.update_state=='current' else ComponentTableTexts.tr("Unknown"))

    def program_level(self,key):
        from .theme import component_state
        updates=self.window.tool_updates;state=updates.states[key]
        if key=='abbyy' and state.installed and state.version and any(not task.valid for task in updates.abbyy_tasks):return 'warning',ComponentTableTexts.tr("Ready · task with error")
        return component_state(state,active=key in updates.active)

    def cancel_text(self,key):
        """Installing and removing only stop before the next step; a check can be cancelled."""
        updates=self.window.tool_updates;context=updates.contexts.get(updates.active.get(key))
        return ComponentTableTexts.tr("Stop further steps") if context and context[1] in {'install','remove'} else ComponentTableTexts.tr("Cancel")

    def set_row_texts(self,row,values,tooltip):
        for column,value in enumerate(values):
            item=self.table.item(row,column)
            if item is None or item.text()!=value:self.table.setItem(row,column,QTableWidgetItem(value))
        self.table.item(row,0).setToolTip(tooltip)

    def set_row_state(self,row,level,tooltip):
        from .theme import color
        item=self.table.item(row,3)
        item.setData(STATE_ROLE,level);item.setForeground(QBrush(color(self,level)));item.setToolTip(tooltip)

    def set_row_action(self,row,caption,enabled):
        item=QTableWidgetItem(caption);item.setFlags(Qt.ItemFlag.ItemIsSelectable|(Qt.ItemFlag.ItemIsEnabled if enabled and self.interactive_actions else Qt.ItemFlag.NoItemFlags));item.setToolTip(ComponentTableTexts.tr("Check program, version and installation source. No installation.") if caption==ComponentTableTexts.tr("Check") else caption);self.table.setItem(row,4,item)
        self.table.column_layout().fixed[4]=max(self.table.column_layout().fixed.get(4,0),ActionDelegate.width_for(self.table,caption))

    def refresh_details(self):
        w=self.window
        key=self.current_key()
        message=getattr(w.tool_updates.states.get(key),'message','');self.log_error.setVisible(key=='ghostscript' and log_worthy(message))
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
        self.function.setVisible(True);set_enabled(self.function, not active, ComponentTableTexts.tr("The component is being checked or changed."))
        self.models.setVisible(key in {'tesseract','ocrmypdf','paddleocr'});set_enabled(self.models, not active, ComponentTableTexts.tr("The component is being checked or changed."))
        self.remove.setVisible(state.installed is True);set_enabled(self.remove, not active, ComponentTableTexts.tr("The component is being checked or changed."))
        self.remove.setText(ComponentTableTexts.tr("Open Windows program management") if key=='abbyy' or not has_source(state,'winget_bound','isolated_runtime','uv','uv_pinned') else ComponentTableTexts.tr("Uninstall"))
        self.details.setHtml(self.abbyy_report(state) if key=='abbyy' else self.program_report(key,state))
        QTimer.singleShot(0,self.ensure_minimums)

    @staticmethod
    def report_line(label,value):return ComponentTableTexts.tr("%1: %2").replace('%1',label).replace('%2',value)

    def abbyy_report(self,state):
        line=self.report_line
        return ('<p>'+html.escape(message_text(state.message)).replace('\n','<br>')+'</p><h3>ABBYY FineReader</h3><p>'
                +html.escape(ComponentTableTexts.tr("Use an existing task explicitly or open FineReader manually."))+'</p><p>'
                +html.escape(line(ComponentTableTexts.tr("Version"),state.version or ComponentTableTexts.tr("Unknown")))+'<br>'
                +html.escape(line(ComponentTableTexts.tr("Program path"),state.path or ComponentTableTexts.tr("Not detected")))+'</p>')

    def program_report(self,key,state):
        line=self.report_line;unknown=ComponentTableTexts.tr("Unknown")
        checked=self.local_time(state.checked_at,unknown) if state.checked_at else ComponentTableTexts.tr("Not checked yet")
        function_time=self.local_time(state.function_checked_at,unknown) if state.function_checked_at else unknown
        source=source_text(state) or unknown
        general=[line(ComponentTableTexts.tr("Task"),PURPOSES[key]()),line(ComponentTableTexts.tr("Installation status"),component_status(state)),
                 line(ComponentTableTexts.tr("Installed version"),state.version or unknown),line(ComponentTableTexts.tr("Available version"),state.available or unknown),
                 line(ComponentTableTexts.tr("Origin and installation"),source)]
        function=[line(ComponentTableTexts.tr("Last function check"),ComponentTableTexts.tr("Passed") if state.functional else ComponentTableTexts.tr("Not confirmed")),
                  line(ComponentTableTexts.tr("Time of the function check"),function_time),line(ComponentTableTexts.tr("Checked at"),checked),message_text(state.message)]
        technical=[line(ComponentTableTexts.tr("Program path found"),state.path or ComponentTableTexts.tr("Not detected")),
                   line(ComponentTableTexts.tr("Installation source"),source),*self.language_lines(key),*(line(*check_text(label,value)) for label,value in state.checks)]
        groups=((ComponentTableTexts.tr("General information"),general),(ComponentTableTexts.tr("Function status"),function),(ComponentTableTexts.tr("Technical details"),technical))
        return ''.join('<h3>'+title+'</h3>'+'<p>'+ '<br>'.join(html.escape(line) for line in content)+'</p>' for title,content in groups)

    def language_lines(self,key):
        if key not in {'tesseract','ocrmypdf','paddleocr'}:return []
        from ..ocr.languages import languages
        w=self.window;line=self.report_line;engine='tesseract' if key=='ocrmypdf' else key
        entries=languages(engine,w.tool_updates.states,w.config.ocr_languages)
        return [line(ComponentTableTexts.tr("Supported languages"),', '.join(x.name for x in entries if x.supported)),
                line(ComponentTableTexts.tr("Installed language models"),', '.join(x.name for x in entries if x.installed) or ComponentTableTexts.tr("Not confirmed")),
                line(ComponentTableTexts.tr("Chosen languages with a pending function check"),', '.join(x.name for x in entries if x.code in w.config.ocr_languages.split('+') and not x.ready) or ComponentTableTexts.tr("None"))]

    @staticmethod
    def local_time(value,otherwise):
        try:return datetime_text(datetime.fromisoformat(value).astimezone())
        except (ValueError,TypeError):return otherwise

    def management_details(self,key):
        if hasattr(self, 'wordlist_table'):
            self.wordlist_table.setVisible(key == 'wordlists')
            self.wordlist_note.setVisible(key == 'wordlists')
        if key in {'dictionary','office-dictionaries'} or key.startswith('wikdict:'):
            self.dictionary_details(key)
            return
        if key in SPELLING_KEYS:
            self.spelling_details(key)
            return
        self.primary_action.show();self.details.show();self.detail_state.show();self.change_notes.show()
        if key=='synology':self.application_details()
        else:self.program_details(key)

    def application_details(self):
        from ..updates import ROOT
        state=self.window.update_state
        level,caption=application_state(self.window.update_id is not None)
        self.details.present({'version':__version__,'state':caption,'origin':'GitHub · MIT','size':'–','path':str(ROOT),'function':ComponentTableTexts.tr("Application started · version %1").replace('%1',__version__),'message':self.window.update_message or (development_branch_text() if state=='branch' or self.development_branch else '')})
        self.detail_state.set_state(level,caption)
        self.change_text.setPlainText(getattr(self.window,'update_notes','') or ComponentTableTexts.tr("Loading change notes from GitHub."))
        self.primary_action.setText(ComponentTableTexts.tr("Install update and restart"))
        set_enabled(self.primary_action,state=='available' and self.window.update_id is None,ComponentTableTexts.tr("No confirmed update available."))

    def program_details(self,key):
        from .theme import state_label,job_progress
        state=self.window.tool_updates.states[key];active=key in self.window.tool_updates.active
        level,caption=self.program_level(key)
        state_label(self.detail_state,level,caption)
        not_checked=ComponentTableTexts.tr("Not checked yet");checked=state.function_checked_at or state.checked_at
        checked=self.local_time(checked,not_checked) if checked else not_checked
        progress=active and job_progress(state)
        message=message_text(state.message)
        self.details.present({'version':state.version or ComponentTableTexts.tr("Not detected"),'state':status_text(state) if active else caption,'message':message,'_error':level=='error',
            'progress':status_text(state) if progress else '','fraction':download_fraction(state.status) if progress else None,
            'origin':(source_text(state) or ComponentTableTexts.tr("Not confirmed")) + ' · ' + program_license(key),
            'size':self.file_size_for(key, (state.path,) if state.path else ()),'path':state.path or '–',
            'function':(ComponentTableTexts.tr("Passed") if state.functional or key=='abbyy' and state.validated else ComponentTableTexts.tr("Not confirmed"))+' · '+checked})
        self.details.setToolTip(message)
        links={'libreoffice':'https://www.libreoffice.org/download/release-notes/',
            'tesseract':'https://github.com/tesseract-ocr/tesseract/releases','ocrmypdf':'https://github.com/ocrmypdf/OCRmyPDF/releases',
            'paddleocr':'https://github.com/PaddlePaddle/PaddleOCR/releases','ghostscript':'https://ghostscript.com/news.html','abbyy':'https://pdf.abbyy.com/finereader-pdf/'}
        self.change_text.setHtml('<a href="'+links[key]+'">'+html.escape(ComponentTableTexts.tr("Release notes from the vendor"))+'</a>')
        self.primary_action.setText(self.cancel_text(key) if active else action_text(state) or ComponentTableTexts.tr("Update"))
        set_enabled(self.primary_action,active or bool(state.action),ComponentTableTexts.tr("No confirmed program update available."))
        self.function.setVisible(True)
        set_enabled(self.function,not active and state.installed is True,ComponentTableTexts.tr("First assign or install the program and wait for running checks."))
        self.models.setVisible(key in {'tesseract','paddleocr'})
        self.models.setText(ComponentTableTexts.tr("Manage language packs …") if key=='paddleocr' else ComponentTableTexts.tr("Manage languages …"))
        set_enabled(self.models,not active,ComponentTableTexts.tr("A check or setup is running."))
        self.remove.setVisible(state.installed is True);self.remove.setText(ComponentTableTexts.tr("Remove …"))
        set_enabled(self.remove,not active,ComponentTableTexts.tr("A check or setup is running."))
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
        from .settings_dictionaries import LICENSE, office_languages, office_note, size_label
        from ..search.wikdict import origin_text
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
            for title, codes in ((ComponentTableTexts.tr("Synonyms"), synonyms), (ComponentTableTexts.tr("spelling only"), names.keys() - synonyms)):
                languages = sorted((f'{language_name(code)} ({", ".join(names[code])})' for code in codes))
                sections.append(title + '\n' + ('\n'.join(languages) or '–'))
            files = tuple(str(path) for item in dictionary.mythes + dictionary.spelling
                          for field in ('data', 'index', 'dictionary', 'affix') if (path := getattr(item, field, None)))
            directories = sorted({str(Path(path).parent) for path in files})
            self.details.present({'version': values[1], 'state': dictionary_state_text(values[3]),
                                  'origin': ComponentTableTexts.tr("LibreOffice · licenses per language pack"),
                                  'size': self.file_size_for(key, files), 'path': '\n'.join(directories) or '–',
                                  'message': '\n\n'.join((*sections, office_note()))})
            self.detail_state.set_state('ready' if synonyms else 'neutral', dictionary_state_text(values[3]))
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
            message = origin_text(message)
        self.primary_action.show()
        self.primary_action.setText(ComponentTableTexts.tr("Update") if loaded else ComponentTableTexts.tr("Load"))
        set_enabled(self.primary_action, not busy, ComponentTableTexts.tr("This dictionary is already being processed."))
        self.remove.setVisible(loaded)
        self.remove.setText(ComponentTableTexts.tr("Remove …"))
        set_enabled(self.remove, not busy, ComponentTableTexts.tr("This dictionary is already being processed."))
        text = dictionary_state_text(values[3])
        self.details.present({'version': values[1], 'state': text, 'origin': source,
                              'size': size_label(size), 'path': str(path), 'message': message})
        self.detail_state.set_state('checking' if busy else 'warning' if values[3] == 'update'
                                    else 'ready' if loaded else 'neutral', text)

    def wordlist_flow(self):
        part = getattr(self.window, 'search_flow_part', None)
        related = getattr(part, 'related', None)
        return related if hasattr(related, 'start_wordlists') else None

    def spelling_details(self, key):
        self.details.show()
        self.details.setToolTip('')
        self.change_notes.hide()
        for button in (self.function, self.models, self.manual, self.remove):
            button.hide()
        _, version, _, status = self.dictionary_row(key)
        level, text = dictionary_level(status), dictionary_state_text(status)
        if key == 'hunspell':
            self.hunspell_details(text)
        else:
            self.wordlist_details(version, level, text)
        self.detail_state.set_state(level, text)

    def hunspell_details(self, state_text):
        """The spelling library: bundled on Windows, from the system elsewhere."""
        import os
        from ..search import hunspell

        ready, version, message = hunspell.library_state()
        bundled = os.name == 'nt'
        folder = hunspell.bundled_folder() if bundled else ''
        files = tuple(str(folder / name) for name in hunspell.WINDOWS_DLLS) if bundled else ()
        self.primary_action.hide()
        origin = (ComponentTableTexts.tr("%1 (bundled)").replace('%1', HUNSPELL_BUILD) if bundled
                  else ComponentTableTexts.tr("System (%1)").replace('%1', 'libhunspell 1.7'))
        self.details.present({'version': version or '–', 'state': state_text,
                              'origin': origin + ' · ' + hunspell_license(),
                              'size': self.file_size_for('hunspell', files) if files else '–',
                              'path': str(folder) if bundled else '–', 'message': message, '_error': not ready})

    def wordlist_details(self, version, level, state_text):
        """One row per language with download and build state, and "Try again" after an error."""
        from .settings_dictionaries import size_label
        from ..search import wordlists
        from ..search.mythes import language_name

        dictionary = self.window._runtime.dictionary
        flow = self.wordlist_flow()
        states = getattr(dictionary, 'wordlist_states', {}) or {}
        base = wordlist_base_of(dictionary)[0]
        table = self.wordlist_table
        table.setRowCount(len(states))
        for row, (code, state) in enumerate(states.items()):
            name = (ComponentTableTexts.tr("%1 (full list)").replace('%1', language_name(state['language'])) if state.get('full')
                    else language_name(state['language']))
            loaded = wordlists.list_ready(base, code) if code in wordlists.SOURCES else False
            cells = [name, ComponentTableTexts.tr("loaded") if loaded else '–', wordlist_state_text(state)]
            for column, text in enumerate(cells):
                item = table.item(row, column)
                if item is None or item.text() != text:
                    table.setItem(row, column, QTableWidgetItem(text))
            table.item(row, 2).setData(STATE_ROLE, {'ready': 'ready', 'building': 'checking', 'loading': 'checking',
                                                    'error': 'error'}.get(state['state'], 'neutral'))
            if state.get('message'):
                table.item(row, 2).setToolTip(state['message'])
        table.setFixedHeight(table.horizontalHeader().height() + max(1, len(states)) * table.verticalHeader().defaultSectionSize() + 2 * table.frameWidth())
        errors = [f"{language_name(state['language'])}: {state['message']}" for state in states.values() if state.get('message')]
        size = sum(state.get('size', 0) for state in states.values())
        retry = any(state['state'] in ('error', 'waiting') for state in states.values()) and not (
            flow is not None and flow.wordlist_setup() is not None and flow.wordlist_setup().running())
        self.primary_action.setVisible(retry)
        self.primary_action.setText(ComponentTableTexts.tr("Try again"))
        set_enabled(self.primary_action, retry, ComponentTableTexts.tr("The build is running."))
        self.details.present({'version': version, 'state': state_text,
                              'origin': 'FrequencyWords 2018 (Hermit Dave) · ' + wordlists.LICENSE_NAME,
                              'size': size_label(size), 'path': str(base), 'message': '\n'.join(errors),
                              '_error': level == 'error'})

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
