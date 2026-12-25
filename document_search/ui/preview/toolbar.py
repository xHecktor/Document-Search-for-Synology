"""Toolbar of the preview; its groups depend on the kind of file."""
from PySide6.QtCore import QObject,Qt,Signal,Slot,QSignalBlocker
from PySide6.QtGui import QAction,QActionGroup
from PySide6.QtWidgets import QHBoxLayout,QLabel,QFrame,QMenu,QToolButton
from ..theme import set_enabled
from ..kit import (SegmentedGroup,IconButton,NumberField,Choice,TextField,CheckBox,Button,DragFrame,SplitButton,icons)
from ..field_dialog import FieldDialog



class ToolbarTexts(QObject):
    pass


class PdfDisplay(SegmentedGroup):
    pass

class PreviewToolbar(QObject):
    layout_requested=Signal(str,bool)
    rotation_requested=Signal()
    tool_requested=Signal(str)
    zoom_delta=Signal(float)
    zoom_requested=Signal(float)
    page_delta=Signal(int)
    page_requested=Signal(int)
    query_requested=Signal(str)
    match_requested=Signal(int)
    image_requested=Signal(str)
    wrap_requested=Signal(bool)
    font_requested=Signal(int)
    display_requested=Signal(int)
    detach_requested=Signal()
    open_requested=Signal()
    focus_content=Signal()

    def __init__(self,host,*,settings,display_key,inspector=True, deferred=False):
        super().__init__(host)
        self._build_steps=self._build(host,settings,display_key,inspector)
        if not deferred:
            for _ in self.build_steps():pass

    def build_steps(self):
        return self._build_steps

    def _add_action(self,widget,title,callback=None):
        if not widget.toolTip():widget.setToolTip(title)
        for child in widget.findChildren(QToolButton):
            if not child.toolTip():child.setToolTip(title)
        item=self.toolbar.addWidget(widget);item.setText(title)
        if callback:item.triggered.connect(callback)
        return item
    def _add_group(self,name,widgets):
        self.groups[name]=self.toolbar.group(widgets,connected=name in ('layout','page','search','more') and len(widgets)>1,plain_labels=(2,) if name=='page' else ());widgets=getattr(self.groups[name],'items',widgets);self.group_actions[name]=[item for item in self.toolbar.actions() if self.toolbar.widgetForAction(item) in widgets]
    def _build_open_and_view(self):
        """Open file or folder; image, text or both."""
        host=self.host
        settings,display_key=self.display_settings,self.display_key
        self.open_menu=QMenu(host);self.folder_menu=QMenu(host)
        yield
        self.open_button=SplitButton(icon='open-external', text=ToolbarTexts.tr("Open"), menu=self.open_menu)
        yield
        self.folder_button=SplitButton(icon='folder', text=ToolbarTexts.tr("Folder"), menu=self.folder_menu)
        yield
        self.open_button.triggered.connect(lambda:self.action_owner().activate_selected() if self.action_owner() is not None else None)
        yield
        self.folder_button.triggered.connect(self.open_folder)
        yield
        self.open_menu.aboutToShow.connect(lambda:self.populate_open_menu(self.open_menu,False))
        yield
        self.folder_menu.aboutToShow.connect(lambda:self.populate_open_menu(self.folder_menu,True))
        yield
        self._add_action(self.open_button,ToolbarTexts.tr("Open"));self._add_action(self.folder_button,ToolbarTexts.tr("Folder"));self._add_group('open',[self.open_button,self.folder_button])
        yield
        self.pdf_display=PdfDisplay((ToolbarTexts.tr("Image"),ToolbarTexts.tr("Text"),ToolbarTexts.tr("Both")),compact=True);self.pdf_display.setCurrentIndex(settings.value(display_key,2 if self.compact else 0,type=int));self.pdf_display.currentIndexChanged.connect(self.display_requested.emit)
        yield
        for button,caption in zip(self.pdf_display.buttons,(ToolbarTexts.tr("Show PDF as an image"),ToolbarTexts.tr("Show PDF as text"),ToolbarTexts.tr("Show PDF as image and text"))):
            button.setToolTip(caption);button.setAccessibleName(caption)
        yield
        self.csv_display=SegmentedGroup((ToolbarTexts.tr("Table"),ToolbarTexts.tr("Text")),compact=True);self.csv_display.hide()
        yield
        self.pdf_display_action=self._add_action(self.pdf_display,ToolbarTexts.tr("Image | Text | Both"),lambda:self.pdf_display.setCurrentIndex((self.pdf_display.currentIndex()+1)%3));self._add_group('view',[self.pdf_display,self.csv_display])
        yield
    def _build_zoom(self):
        """Zoom steps, percentage and zoom mode."""
        self.zoom_out=IconButton('minus',ToolbarTexts.tr("Zoom out (Ctrl+Minus)"));self.zoom_in=IconButton('plus',ToolbarTexts.tr("Zoom in (Ctrl+Plus)"));self.zoom_percent=NumberField(5,1600,100,suffix=' %');self.zoom_percent.setFixedWidth(56);self.zoom_percent.setAccessibleName(ToolbarTexts.tr("Current PDF zoom level"))
        yield
        self.zoom_out.clicked.connect(lambda:self.zoom_delta.emit(1/1.1));self.zoom_in.clicked.connect(lambda:self.zoom_delta.emit(1.1));self.zoom_percent.valueChanged.connect(lambda value:self.zoom_requested.emit(value/100))
        yield
        for widget,title,callback in ((self.zoom_out,ToolbarTexts.tr("Zoom out"),self.zoom_out.click),(self.zoom_percent,ToolbarTexts.tr("Enter zoom level …"),self.ask_zoom),(self.zoom_in,ToolbarTexts.tr("Zoom in"),self.zoom_in.click)):self._add_action(widget,title,callback)
        yield
        self.zoom = Choice()
        self.zoom_preferred_width = max(190, self.zoom.fontMetrics().horizontalAdvance(ToolbarTexts.tr("Actual size (100%)")) + 32)
        self.zoom.setFixedWidth(self.zoom_preferred_width)
        yield
        for label,value in ((ToolbarTexts.tr("Whole page"),'page'),(ToolbarTexts.tr("Page width"),'width'),(ToolbarTexts.tr("Actual size (100%)"),'actual'),(ToolbarTexts.tr("Custom"),'custom')):self.zoom.addItem(label,value)
        yield
        self.zoom.setCurrentIndex(self.zoom.findData('width'));self.zoom.currentIndexChanged.connect(self.zoom_mode_requested);self._add_action(self.zoom,ToolbarTexts.tr("Select zoom mode …"),self.ask_zoom_mode)
        yield
        self.zoom_numeric_group=self.toolbar.group([self.zoom_out,self.zoom_percent,self.zoom_in],connected=True)
        yield
        self._add_group('zoom',[self.zoom_numeric_group,self.zoom])
        yield
        self.group_actions['zoom']=[item for item in self.toolbar.actions() if self.toolbar.widgetForAction(item) in (self.zoom_out,self.zoom_percent,self.zoom_in,self.zoom)]
        yield
    def _build_layout_and_tool(self):
        """Page layout, rotation and the mouse tool."""
        layout_widgets=[];self.layout_buttons={}
        yield
        for key,icon,label in (('continuous','page-continuous',ToolbarTexts.tr("Continuous")),('double','page-double',ToolbarTexts.tr("Two pages")),('cover','page-cover',ToolbarTexts.tr("Single cover page"))):
            button=IconButton(icon,label,checkable=True);button.setChecked(False);self.layout_buttons[key]=button
            yield
            button.toggled.connect(lambda checked,key=key:self.layout_requested.emit(key,checked));self._add_action(button,label,button.click);layout_widgets.append(button)
        yield
        self.layout_buttons['double'].toggled.connect(self.layout_buttons['cover'].setEnabled);self.layout_buttons['cover'].setEnabled(False)
        yield
        self.rotate=IconButton('rotate',ToolbarTexts.tr("Rotate PDF pages"));self.rotate.clicked.connect(self.rotation_requested.emit);self._add_action(self.rotate,ToolbarTexts.tr("Rotate PDF pages"),self.rotate.click);layout_widgets.append(self.rotate);self._add_group('layout',layout_widgets)
        yield
        tools = (('', 'hand'), ('', 'text'))
        self.tool_group=SegmentedGroup(tools,icons={'hand':('hand',ToolbarTexts.tr("Hand tool: drag the document")),'text':('text-cursor',ToolbarTexts.tr("Text selection: select and copy"))},compact=True);self.hand_button,self.text_button=self.tool_group.buttons
        yield
        self.hand_action=QAction(ToolbarTexts.tr("Hand tool"),self);self.text_action=QAction(ToolbarTexts.tr("Text selection"),self);exclusive=QActionGroup(self)
        yield
        for index,(item,button,name,label) in enumerate(((self.hand_action,self.hand_button,'hand',ToolbarTexts.tr("Hand tool: drag the document")),(self.text_action,self.text_button,'text-cursor',ToolbarTexts.tr("Text selection: select and copy")))):
            item.setCheckable(True);exclusive.addAction(item);item.triggered.connect(lambda checked=False,index=index:self.tool_group.setCurrentIndex(index))
            yield
            item.toggled.connect(lambda checked,index=index:self.tool_group.setCurrentIndex(index) if checked else None)
        yield
        self.tool_group.currentIndexChanged.connect(lambda index:(self.hand_action.setChecked(index==0),self.text_action.setChecked(index==1),self.tool_requested.emit('hand' if index==0 else 'text')));self.hand_action.setChecked(True)
        yield
        self._add_action(self.tool_group,ToolbarTexts.tr("Hand | Text selection"));self._add_group('tool',[self.tool_group])
        yield
    def _build_pages_and_search(self):
        """Page number and search in the document."""
        self.previous=IconButton('chevron-left',ToolbarTexts.tr("Previous PDF page"));self.next=IconButton('chevron-right',ToolbarTexts.tr("Next PDF page"));self.page_input=NumberField(1,1,1);self.page_input.setFixedWidth(54);self.page_input.setAccessibleName(ToolbarTexts.tr("Current PDF page"));self.page_indicator=QLabel(ToolbarTexts.tr("of 0"));self.page_indicator.setFixedHeight(28)
        yield
        self.previous.clicked.connect(lambda:self.page_delta.emit(-1));self.next.clicked.connect(lambda:self.page_delta.emit(1));self.page_input.valueChanged.connect(lambda value:self.page_requested.emit(value-1))
        yield
        for widget,title,callback in ((self.previous,ToolbarTexts.tr("Previous PDF page"),self.previous.click),(self.page_input,ToolbarTexts.tr("Choose PDF page …"),self.ask_page),(self.page_indicator,ToolbarTexts.tr("PDF page count"),None),(self.next,ToolbarTexts.tr("Next PDF page"),self.next.click)):self._add_action(widget,title,callback)
        yield
        self._add_group('page',[self.previous,self.page_input,self.page_indicator,self.next]);self.page_indicator=self.groups['page'].items[2]
        yield
        from ..kit import tokens
        self.page_indicator.setContentsMargins(tokens.SPACE_S,0,tokens.SPACE_S,0)
        yield
        self.local_search=TextField(placeholder=ToolbarTexts.tr("Find in document"),width=150);self.local_search.setAccessibleName(ToolbarTexts.tr("Find in the open document"));self.local_search.addAction(icons.icon('search',self.local_search),self.local_search.ActionPosition.LeadingPosition);self.local_search.textEdited.connect(self.query_requested.emit)
        yield
        self.match_previous=IconButton('chevron-up',ToolbarTexts.tr("Previous match (Shift+F3)"));self.match_next=IconButton('chevron-down',ToolbarTexts.tr("Next match (F3)"));self.match_counter=QLabel('0 / 0');self.match_counter.setFixedHeight(28)
        yield
        self.match_previous.clicked.connect(lambda:self.match_requested.emit(-1));self.match_next.clicked.connect(lambda:self.match_requested.emit(1))
        yield
        for widget,title,callback in ((self.local_search,ToolbarTexts.tr("Find in document …"),self.focus_document_search),(self.match_previous,ToolbarTexts.tr("Previous match"),self.match_previous.click),(self.match_counter,ToolbarTexts.tr("Match count"),None),(self.match_next,ToolbarTexts.tr("Next match"),self.match_next.click)):self._add_action(widget,title,callback)
        yield
        self._add_group('search',[self.local_search,self.match_previous,self.match_counter,self.match_next]);self.find_action=QAction(ToolbarTexts.tr("Find in document …"),self);self.find_action.triggered.connect(self.focus_document_search)
        yield
    def _build_image_and_text(self):
        """Controls that only images or texts show."""
        host=self.host
        self.image_controls=[];self.text_controls=[]
        yield
        for label,name,operation in ((ToolbarTexts.tr("Fit"),'fit-page','fit'),(ToolbarTexts.tr("100%"),'fit-width','actual'),(ToolbarTexts.tr("Rotate"),'rotate','rotate')):
            button=IconButton(name,label);button.clicked.connect(lambda checked=False,operation=operation:self.image_requested.emit(operation));self.image_controls.append(self._add_action(button,label,button.click))
        yield
        self.text_wrap=CheckBox(ToolbarTexts.tr("Word wrap"));self.text_wrap.setChecked(True);self.text_wrap.toggled.connect(self.wrap_requested.emit);self.text_controls.append(self._add_action(self.text_wrap,ToolbarTexts.tr("Word wrap"),self.text_wrap.toggle))
        yield
        self.font_size=NumberField(8,32,max(8,host.font().pointSize()));self.font_size.setFixedWidth(50);self.font_size.valueChanged.connect(self.font_requested.emit);self.text_controls.append(self._add_action(self.font_size,ToolbarTexts.tr("Font size …"),self.ask_font_size))
        yield
    def _build_more_menu(self):
        """File information, separate window and the entries of hidden groups."""
        host=self.host
        self.details_button=IconButton('info',ToolbarTexts.tr("Show file information"),checkable=True);self.details_button.setChecked(True);self.details_button.hide()
        yield
        self.detach_action=QAction(ToolbarTexts.tr("Preview in a separate window"),self);self.detach_action.triggered.connect(self.detach_requested.emit)
        yield
        self.open_action=QAction(ToolbarTexts.tr("Open"),self);self.open_action.setVisible(False)
        yield
        self.tool_menu_button=IconButton('more',ToolbarTexts.tr("More preview actions"));self.tool_menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup);menu=QMenu(self.tool_menu_button);self.tool_menu_button.setMenu(menu)
        yield
        self.details_action = QAction(ToolbarTexts.tr("Show file information"), self)
        menu.addAction(self.details_action)
        self.details_action.setCheckable(True)
        self.details_action.setChecked(True)
        self.details_action.toggled.connect(self.details_button.setChecked)
        self.details_button.toggled.connect(self.details_action.setChecked)
        menu.addAction(self.detach_action)
        yield
        from .information import information_options
        self.information_menu = QMenu(ToolbarTexts.tr("Preview information"), host)
        menu.addMenu(self.information_menu)
        exclusive_information = QActionGroup(self)
        self.information_actions={}
        for caption,value in information_options():
            item = QAction(caption, self)
            item.setData(value)
            item.setCheckable(True)
            exclusive_information.addAction(item)
            self.information_menu.addAction(item)
            item.setChecked(getattr(host,'information_mode','beside')==value)
            item.triggered.connect(self.change_information_mode)
            self.information_actions[value]=item
        yield
        self.fallback_actions={};self.fallback_menus={};menu.addSeparator()
        yield
        for name,title,callbacks in (('view',ToolbarTexts.tr("View"),[(ToolbarTexts.tr("Change display mode"),lambda:self.pdf_display.setCurrentIndex((self.pdf_display.currentIndex()+1)%3))]),('zoom',ToolbarTexts.tr("Zoom"),[(ToolbarTexts.tr("Zoom out"),self.zoom_out.click),(ToolbarTexts.tr("Zoom in"),self.zoom_in.click),(ToolbarTexts.tr("Zoom level …"),self.ask_zoom),(ToolbarTexts.tr("Zoom mode …"),self.ask_zoom_mode)]),('tool',ToolbarTexts.tr("Tool"),[(ToolbarTexts.tr("Hand tool"),lambda:self.hand_action.trigger()),(ToolbarTexts.tr("Text selection"),lambda:self.text_action.trigger())]),('page',ToolbarTexts.tr("Page"),[(ToolbarTexts.tr("Previous page"),self.previous.click),(ToolbarTexts.tr("Choose page …"),self.ask_page),(ToolbarTexts.tr("Next page"),self.next.click)]),('search',ToolbarTexts.tr("Document search"),[(ToolbarTexts.tr("Find in document …"),self.focus_document_search),(ToolbarTexts.tr("Previous match"),self.match_previous.click),(ToolbarTexts.tr("Next match"),self.match_next.click)])):
            sub = QMenu(title, host)
            menu.addMenu(sub)
            self.fallback_menus[name] = sub
            yield
            for label,callback in callbacks:sub.addAction(label,callback)
            yield
            self.fallback_actions[name]=sub.menuAction()
        yield
    def _build_groups_menu(self):
        """Choice, order and customizing of the groups."""
        host=self.host
        settings=self.display_settings
        self.groups_menu = QMenu(ToolbarTexts.tr("Toolbar"), host)
        self.groups_menu.setObjectName("previewToolbarMenu")
        self.visibility_actions = {}
        yield
        self.group_labels=dict(open=ToolbarTexts.tr("Open"),view=ToolbarTexts.tr("View"),zoom=ToolbarTexts.tr("Zoom"),layout=ToolbarTexts.tr("Page layout"),tool=ToolbarTexts.tr("Tool"),page=ToolbarTexts.tr("Page"),search=ToolbarTexts.tr("Search"),more=ToolbarTexts.tr("More"))
        yield
        if self.compact:self.group_labels.pop('open')
        yield
        self.default_order=list(self.group_labels);saved=settings.value(self.preference_key+'order',self.default_order)
        yield
        self.order=list(dict.fromkeys([name for name in saved if name in self.group_labels]+self.default_order)) if isinstance(saved,(tuple,list)) else self.default_order[:]
        yield
        for name in self.order:
            item = QAction(self.group_labels[name], self)
            item.setData(name)
            item.setCheckable(True)
            self.groups_menu.addAction(item)
            yield
            item.setChecked(settings.value(self.preference_key+name,self.default_visible(name),type=bool));item.toggled.connect(self.group_toggled);self.visibility_actions[name]=item
        yield
        self.groups_anchor = QAction(self)
        self.groups_anchor.setSeparator(True)
        self.groups_menu.addAction(self.groups_anchor)
        self.customize_action = QAction(ToolbarTexts.tr("Customize toolbar"), self)
        self.groups_menu.addAction(self.customize_action)
        self.customize_action.setCheckable(True)
        self.customize_action.toggled.connect(self.toolbar.set_customizing)
        self.toolbar.customizing_changed.connect(self.sync_customizing)
        self.groups_menu.addAction(ToolbarTexts.tr("Restore defaults"), self.reset_groups)
        self.tool_menu_button.menu().addMenu(self.groups_menu)
        yield
    def _build(self, host,settings,display_key,inspector):
        self.host=host;self.display_settings=settings;self.display_key=display_key;self.inspector=inspector
        yield
        self.compact=display_key.startswith('audit-preview');self.search_popup=None;self.current_match=-1;self.groups={};self.group_actions={};self.available={}
        yield
        self.preference_key=display_key.rsplit('/',1)[0]+'/toolbar/'
        yield
        from .wrap_toolbar import WrapToolbar
        self.toolbar=WrapToolbar(host);self.row=QHBoxLayout();self.row.setContentsMargins(0,0,0,0);self.row.setSpacing(6);self.row.addWidget(self.toolbar,1)
        yield
        self.finish_button=Button(ToolbarTexts.tr("Done"),primary=True);self.finish_button.hide();self.finish_button.clicked.connect(lambda:self.toolbar.set_customizing(False));self.row.addWidget(self.finish_button)
        yield
        yield from self._build_open_and_view()
        yield from self._build_zoom()
        yield from self._build_layout_and_tool()
        yield from self._build_pages_and_search()
        yield from self._build_image_and_text()
        yield from self._build_more_menu()
        yield from self._build_groups_menu()
        self.toolbar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu);self.toolbar.customContextMenuRequested.connect(lambda point:self.groups_menu.exec(self.toolbar.mapToGlobal(point)))
        yield
        self._add_action(self.tool_menu_button,ToolbarTexts.tr("More preview actions"));self._add_group('more',[self.tool_menu_button]);self.populate_tools=lambda:None
        yield
        for name,widget in list(self.groups.items()):
            self.groups[name]=DragFrame(widget,self.toolbar)
        yield
        self.navigation_menu=IconButton('more',ToolbarTexts.tr("Page navigation and matches"));self.navigation_menu.hide()
        yield
        self.toolbar.resized.connect(self.resize_navigation)
        yield
        self.toolbar.order_changed.connect(self.drag_order_changed)
        yield
        self.reorder_groups();self.configure('pdf',pdf=False)
        yield

    def action_owner(self):
        if self.compact:return None
        owner=self.host
        while owner is not None:
            if hasattr(owner,'result_context_menu') and callable(getattr(owner,'activate_selected',None)):return owner
            owner=owner.parentWidget()
        return None

    def refresh_open_buttons(self):
        owner=self.action_owner();hit=getattr(getattr(self.host,'info',None),'storage_hit',None)
        self.open_button.set_main_enabled(bool(owner and hit and hit.readable),ToolbarTexts.tr("Select a readable file first."))
        path=owner.selected()[1] if owner is not None and hit is not None else None
        folder_ready=bool(owner and hit and (hit.source!='drive' or path is not None and (path.is_local or path.smb_verified)))
        self.folder_button.set_main_enabled(folder_ready,ToolbarTexts.tr("No confirmed Windows or File Station folder; see the arrow menu for more options."))
        compact=self.compact or self.host.width()<480
        for button in (self.open_button,self.folder_button):
            if button.is_compact()!=compact:button.set_compact(compact)

    def open_folder(self):
        owner=self.action_owner()
        if owner is None:return
        hit,path=owner.selected()
        if hit is None:return
        if path is not None and (path.is_local or path.smb_verified):owner.open_selected(True)
        elif hit.source!='drive':owner.drive.file_station(hit)

    def populate_open_menu(self,menu,folder):
        owner=self.action_owner();menu.clear()
        if owner is None:return
        hit,path=owner.selected()
        if hit is None:return
        canonical=owner.result_context_menu(hit,path)
        previous=getattr(menu,'canonical',None)
        if previous is not None:previous.deleteLater()
        menu.canonical=canonical
        labels = {
            'open': ToolbarTexts.tr("Open"),
            'folder': ToolbarTexts.tr("Show in folder"),
            'local_browser': ToolbarTexts.tr("Show in browser"),
            'file_station': ToolbarTexts.tr("Show in File Station"),
            'drive_browser': ToolbarTexts.tr("Open in Synology Drive"),
            'download': ToolbarTexts.tr("Download"),
        }
        allowed = {'folder', 'file_station', 'drive_browser'} if folder else labels.keys() - {'folder'}
        for item in canonical.actions():
            key = item.objectName()
            if key in allowed:
                item.setText(labels[key])
                menu.addAction(item)
        menu.addSeparator();menu.addAction(ToolbarTexts.tr("Change default …"),lambda:owner.edit_settings('files'))

    def sync_layout(self,continuous,double,cover):
        for key,value in (('continuous',continuous),('double',double),('cover',cover)):
            with QSignalBlocker(self.layout_buttons[key]):self.layout_buttons[key].setChecked(value)
        set_enabled(self.layout_buttons['cover'],double,ToolbarTexts.tr("Single cover page requires two-page view."))

    def zoom_mode_requested(self):
        self.zoom_mode_changed.emit(self.zoom.currentData(),self.zoom_percent.value())

    zoom_mode_changed=Signal(str,int)

    def present_matches(self,index,count):
        self.current_match = index
        self.update_match_counter(count)
        self.set_match_navigation(bool(count), bool(count))

    def set_match_navigation(self, previous, following):
        set_enabled(self.match_previous, previous, ToolbarTexts.tr("No further match is available."))
        set_enabled(self.match_next, following, ToolbarTexts.tr("No further match is available."))

    @Slot()
    def change_information_mode(self):
        self.host.set_information_mode(self.sender().data())

    @Slot(bool)
    def group_toggled(self, checked):
        self.set_group_visible(self.sender().data(), checked)

    @Slot()
    def refresh_document(self):
        pane = self.host
        current = pane.stack.currentWidget()
        mode = ('table' if pane.content._table_active else 'image' if current is pane.image_view
                else 'text' if current is pane.text else 'pdf')
        self.configure(mode, pdf=pane.content._pdf_active, title=pane.title.text(),
                       image_factor=pane.image_view.factor)

    def set_group_visible(self,name,checked):
        self.display_settings.setValue(self.preference_key+name,checked);self.apply_groups()
    def default_visible(self,name):return not self.compact or name not in {'layout','page','search'}
    @Slot(bool)
    def sync_customizing(self,active):
        with QSignalBlocker(self.customize_action):self.customize_action.setChecked(active)
        self.customize_action.setText(ToolbarTexts.tr("Done") if active else ToolbarTexts.tr("Customize toolbar"))
        self.finish_button.setVisible(active);self.apply_groups()

    def drag_order_changed(self,order):
        self.order=order;self.display_settings.setValue(self.preference_key+'order',order);self.reorder_groups()

    def reorder_groups(self):
        self.toolbar.configure_groups(self.groups,self.order)
        flow=self.toolbar.flow
        remaining=[]
        while flow.count():
            item=flow.takeAt(0)
            widget=item.widget()
            if widget not in self.groups.values() and not any(frame.isAncestorOf(widget) for frame in self.groups.values()):remaining.append(widget)
        for name in self.order:flow.addWidget(self.groups[name])
        for widget in remaining:
            if widget is not None:flow.addWidget(widget)
        for name in self.order:
            action = self.visibility_actions[name]
            self.groups_menu.removeAction(action)
            self.groups_menu.insertAction(self.groups_anchor, action)
        flow.invalidate();self.toolbar.updateGeometry()
    def move_group(self,name,delta):
        index=self.order.index(name);target=max(0,min(len(self.order)-1,index+delta))
        self.order.insert(target,self.order.pop(index));self.display_settings.setValue(self.preference_key+'order',self.order);self.reorder_groups()
    def reset_groups(self):
        self.order=self.default_order[:];self.display_settings.remove(self.preference_key+'order')
        for name,item in self.visibility_actions.items():item.setChecked(self.default_visible(name))
        self.reorder_groups();self.apply_groups()
    def apply_groups(self, width=None):
        width = max(1, self.toolbar.contentsRect().width() if width is None else width)
        self.refresh_open_buttons()
        numeric_layout = self.zoom_numeric_group.layout()
        margins = numeric_layout.contentsMargins()
        numeric_width = (sum(widget.sizeHint().width() for widget in (self.zoom_out, self.zoom_percent, self.zoom_in))
                         + margins.left() + margins.right() + 2 * numeric_layout.spacing())
        numeric = (not self.compact and width >= self.zoom_preferred_width + numeric_width
                   + self.groups['zoom'].layout().spacing())
        for name,group in self.groups.items():
            enabled=self.available.get(name,False);preference=self.visibility_actions[name].isChecked() if name in self.visibility_actions else False
            customizing=getattr(self.toolbar,'customizing',False)
            visible=customizing or enabled and preference;group.setVisible(visible)
            group.setProperty("notApplicable",customizing and not enabled)
            lifted = customizing and not enabled and group.active
            # Only enter the kit effect code when the visual state changes.
            if group.lifted != lifted:
                group.set_lifted(lifted)
            for item in self.group_actions[name]:item.setVisible(visible)
            if name in self.fallback_actions:
                self.fallback_actions[name].setVisible(enabled and (not visible or name == 'zoom' and not numeric))
        set_enabled(self.layout_buttons['cover'],self.layout_buttons['double'].isChecked(),ToolbarTexts.tr("Single cover page requires two-page view."))
        self.zoom.setFixedWidth(min(self.zoom_preferred_width, width))
        self.zoom_numeric_group.setVisible(numeric)
        if not self.groups['search'].isHidden():
            search = self.groups['search']
            search.layout().activate()
            controls_width = search.sizeHint().width() - self.local_search.minimumWidth()
            self.local_search.setFixedWidth(max(1, min(150, width - controls_width)))
        self.toolbar.flow.invalidate();self.toolbar.updateGeometry()
    @Slot(int)
    def resize_navigation(self,width):
        self.navigation_menu.hide();self.apply_groups(width)

    def ask_zoom(self):
        value, ok = FieldDialog.getInt(
            self.host, ToolbarTexts.tr("PDF zoom"), ToolbarTexts.tr("Zoom percentage"), self.zoom_percent.value(), 25, 500
        )
        if ok:
            self.zoom_requested.emit(value / 100)


    def ask_zoom_mode(self):
        label, ok = FieldDialog.getItem(
            self.host,
            ToolbarTexts.tr("PDF zoom mode"),
            ToolbarTexts.tr("View"),
            [self.zoom.itemText(i) for i in range(self.zoom.count())],
            self.zoom.currentIndex(),
            False,
        )
        if ok:
            self.zoom.setCurrentIndex(self.zoom.findText(label))


    def ask_page(self):
        value, ok = FieldDialog.getInt(
            self.host,
            ToolbarTexts.tr("PDF page"),
            ToolbarTexts.tr("Page"),
            self.page_input.value(),
            1,
            max(1, self.page_input.maximum()),
        )
        if ok:
            self.page_requested.emit(value - 1)


    def ask_font_size(self):
        value,accepted=FieldDialog.getInt(self.host,ToolbarTexts.tr("Font size"),ToolbarTexts.tr("Point size"),self.font_size.value(),8,32)
        if accepted:self.font_size.setValue(value)


    def focus_document_search(self):
        if self.local_search.isVisible():
            self.local_search.setFocus()
            self.local_search.selectAll()
            return
        if self.search_popup is None:
            self.search_popup = QFrame(self.host, Qt.WindowType.Popup)
            row = QHBoxLayout(self.search_popup)
            self.popup_query = TextField()
            self.popup_query.setAccessibleName(ToolbarTexts.tr("Find in the open document"))
            self.popup_query.textEdited.connect(
                lambda text: (
                    self.local_search.setText(text),
                    self.query_requested.emit(text),
                )
            )
            row.addWidget(self.popup_query)
            previous = IconButton('chevron-up',ToolbarTexts.tr("Previous match"))
            previous.setToolTip(ToolbarTexts.tr("Previous match"))
            previous.clicked.connect(lambda: self.match_requested.emit(-1))
            row.addWidget(previous)
            self.popup_counter = QLabel()
            row.addWidget(self.popup_counter)
            following = IconButton('chevron-down',ToolbarTexts.tr("Next match"))
            following.setToolTip(ToolbarTexts.tr("Next match"))
            following.clicked.connect(lambda: self.match_requested.emit(1))
            row.addWidget(following)
        self.popup_query.setText(self.local_search.text())
        self.popup_counter.setText(self.match_counter.text())
        self.search_popup.adjustSize()
        position = self.toolbar.mapToGlobal(self.toolbar.rect().bottomLeft())
        screen = self.host.screen().availableGeometry()
        position.setX(
            max(
                screen.left(),
                min(position.x(), screen.right() - self.search_popup.width() + 1),
            )
        )
        position.setY(
            max(
                screen.top(),
                min(position.y(), screen.bottom() - self.search_popup.height() + 1),
            )
        )
        self.search_popup.move(position)
        self.search_popup.show()
        self.popup_query.setFocus()
        self.popup_query.selectAll()


    def update_match_counter(self, count):
        text = f"{self.current_match+1 if count else 0} / {count}"
        self.match_counter.setText(text)
        if self.search_popup:
            self.popup_counter.setText(text)


    def escape_document_search(self):
        popup = getattr(self, "search_popup", None)
        if popup:
            popup.hide()
        self.host.window().activateWindow()
        self.focus_content.emit()


    def sync_image_zoom(self,value):
        self.zoom_percent.blockSignals(True);self.zoom_percent.setValue(round(value*100));self.zoom_percent.blockSignals(False)


    def configure(self,kind,*,pdf=False,title='',image_factor=1):
        image=kind=='image';text=kind=='text';csv=kind=='table';supported=pdf or image or text or csv
        self.pdf_display.setVisible(pdf);self.csv_display.setVisible(csv)
        self.zoom_percent.blockSignals(True);self.zoom_percent.setRange(1,1600) if image else self.zoom_percent.setRange(1,500);self.zoom_percent.blockSignals(False)
        if image:self.sync_image_zoom(image_factor)
        has_hit=bool(getattr(getattr(self.host,'info',None),'storage_hit',None))
        loading = has_hit and getattr(self.host, 'preview_state', '') == 'loading' and kind == 'pdf'
        self.available={'open':supported or has_hit,'view':pdf or csv,'zoom':pdf or image,'layout':pdf,'tool':pdf,'page':pdf,'search':pdf or text or csv or loading,'more':supported}
        for item in self.image_controls:item.setVisible(image)
        for item in self.text_controls:item.setVisible(text)
        for widget in (self.zoom_out,self.zoom_percent,self.zoom_in):
            if self.compact:widget.hide()
        self.details_action.setVisible(self.inspector);self.detach_action.setVisible(self.inspector);self.toolbar.setVisible(supported or has_hit);self.tool_menu_button.setVisible(supported);self.apply_groups()
