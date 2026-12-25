"""Shared lazy NAS folder tree for storage mapping and Windows connections."""
from PySide6.QtCore import QObject,Qt,Signal,QTimer
from PySide6.QtWidgets import QTreeWidgetItem,QHeaderView,QAbstractItemView
from .kit import TreeWidget,KitDelegate,STATE_ROLE,tokens
from PySide6.QtGui import QBrush

class NasFolderTreeTexts(QObject):
    pass


class NasFolderTree(TreeWidget):
    path_changed=Signal(str)
    error=Signal(str)
    def __init__(self,settings,controller,prefix='',parent=None):
        super().__init__(parent);self.controller=controller;self.pending={};self.closed=False;self.connection_rows=();self.windows_loading=False;self.foreign={}
        # Paths from the NAS or the settings page (they stay) and paths that come only from a Windows
        # connection (dropped as soon as the connection is known to belong to another account).
        self.known_paths=set();self.connection_paths=set()
        self.setItemDelegateForColumn(1,KitDelegate(self))
        self.setHeaderLabels([NasFolderTreeTexts.tr("NAS folder"),NasFolderTreeTexts.tr("In Windows")])
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch)
        self.header().setSectionResizeMode(1,QHeaderView.ResizeMode.ResizeToContents)
        self.header().setResizeContentsPrecision(-1)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        # ResizeToContents may run inside the view's geometry update. Recheck
        # the scrollbar in the next event cycle, using the final header widths.
        self.geometry_timer=QTimer(self);self.geometry_timer.setSingleShot(True)
        self.geometry_timer.timeout.connect(self.updateGeometries)
        self.header().sectionResized.connect(lambda *_:self.geometry_timer.start(0))
        self.itemExpanded.connect(self.expand)
        self.currentItemChanged.connect(lambda item,old:self.path_changed.emit(self.path()))
        self.settings=settings
        self.reload(prefix,load=False)
        if controller:QTimer.singleShot(0,self,self.load_roots)
    def reload(self,prefix='',*,load=True):
        """Rebuild the tree for the currently chosen account."""
        settings,controller=self.settings,self.controller
        if load and controller:
            for identifier in self.pending:controller.cancel_task(identifier)
            self.pending.clear()
        self.clear();self.known_paths=set();self.connection_paths=set()
        paths=[]
        if self.settings_account_matches():
            # Inventory and assignment table of the settings page belong to its
            # account; do not show them for another account ("Sign in as").
            snapshot=settings.__dict__.get('inventory_snapshot')
            paths=[row['path'] for row in snapshot.shares] if snapshot and isinstance(snapshot.shares,tuple) else []
            table=settings.__dict__.get('mappings')
            if table is not None:paths.extend(table.item(i,0).text() for i in range(table.rowCount()))
        config=controller.config if controller is not None and hasattr(controller, 'config') else settings.__dict__.get('config')
        if config:paths.extend(mapping.share_prefix for mapping in (*config.local_mappings,*config.smb_mappings))
        if prefix:paths.append(prefix)
        for path in sorted(set(paths)):self.add_path(path)
        self.select_path(prefix)
        if load and controller:self.load_roots()
    def settings_account_matches(self):
        """Does the tree belong to the account whose list the settings page shows?"""
        account=getattr(self.controller,'account_id',None) if self.controller is not None else None
        if not account:return True
        settings=self.settings
        accounts=settings.__dict__.get('storage_accounts')
        shown=getattr(accounts,'identifier','') or getattr(settings.__dict__.get('config'),'account_id','')
        return not shown or shown==account
    def updateGeometries(self):
        super().updateGeometries()
        # Qt may leave the bar visible after Stretch has reduced the range to
        # zero inside its geometry pass. Synchronize both directions so a
        # later resize still exposes real overflow.
        bar=self.horizontalScrollBar()
        bar.setVisible(bar.maximum()>0 or self.header().length()>self.viewport().width())

    def path(self):
        item=self.currentItem();return item.data(0,Qt.ItemDataRole.UserRole) if item else ''
    def add_path(self,path,*,connection=False):
        parent=None;accum=''
        for part in path.strip('/').split('/'):
            if not part:continue
            accum+='/'+part;item=self.find_path(accum)
            (self.connection_paths if connection else self.known_paths).add(accum.casefold())
            if item is None:
                item=QTreeWidgetItem([part,NasFolderTreeTexts.tr("Not connected")]);item.setData(0,Qt.ItemDataRole.UserRole,accum)
                item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
                parent.addChild(item) if parent else self.addTopLevelItem(item)
            parent=item
        return parent
    def items(self):
        from PySide6.QtWidgets import QTreeWidgetItemIterator
        it=QTreeWidgetItemIterator(self)
        while it.value():
            yield it.value();it+=1
    def find_path(self,path):return next((item for item in self.items() if item.data(0,Qt.ItemDataRole.UserRole)==path),None)
    def select_path(self,path):
        item=self.find_path(path)
        if item:
            parent=item.parent()
            while parent:parent.setExpanded(True);parent=parent.parent()
            self.setCurrentItem(item)
    def load_roots(self):
        if self.closed or not self.controller:return
        service = self.controller.service
        identifier=self.controller.run('nas_tree', service.locations, self)
        self.pending[identifier]=('',None)
    def expand(self,item):
        path=item.data(0,Qt.ItemDataRole.UserRole)
        if not self.controller or item.data(0,Qt.ItemDataRole.UserRole+1) or any(p==path for p,o in self.pending.values()):return
        self.load_page(path,0)
    def load_page(self,path,offset):
        service = self.controller.service
        identifier=self.controller.run('nas_tree',lambda event:service.folders(path,event,offset=offset),self)
        self.pending[identifier]=(path,offset)
    def completed(self,identifier,kind,value):
        if self.closed or identifier not in self.pending:return
        path,offset=self.pending.pop(identifier);selected=self.path()
        for row in value['folders'] if path else value:self.add_path(row['path'])
        if path:
            item=self.find_path(path)
            if item:item.setData(0,Qt.ItemDataRole.UserRole+1,True)
            if value.get('next_offset') is not None:self.load_page(path,value['next_offset'])
        self.select_path(selected);self.present_connections(self.connection_rows,loading=self.windows_loading)
    def failed(self,identifier,kind,text,expired):
        if not self.closed and identifier in self.pending:self.pending.pop(identifier);self.error.emit(text)
    @staticmethod
    def connection_text(connection,direct,loading):
        """Only the route ("Z:", "through Z:", "–"), no user name; with the state of the connection."""
        from ..drive.windows_shares import share_root
        if loading:return NasFolderTreeTexts.tr("checking …"),None
        if connection is None:return '–',None
        #: %1 drive letter or network path of the connection that contains the folder.
        if not direct:return NasFolderTreeTexts.tr("through %1").replace('%1',connection.local or share_root(connection.remote)),None
        if connection.connected:return connection.local or NasFolderTreeTexts.tr("without drive"),'ready'
        # "W: not connected"; without a drive letter, no path.
        if not connection.local:return NasFolderTreeTexts.tr("not connected"),'error'
        #: %1 drive letter.
        return NasFolderTreeTexts.tr("%1 not connected").replace('%1',connection.local),'error'
    def present_connections(self,rows,*,loading=False,foreign=None):
        """``foreign``: server name → user of another account; such
        connections do not count as "Connected" for this account."""
        from ..drive.windows_shares import matching_connection,server_of
        self.connection_rows=tuple(rows);self.windows_loading=loading
        if foreign is not None:self.foreign={key.casefold():value for key,value in foreign.items()}
        # Connections of another account do not count for "In Windows" either.
        own=[row for row in rows if server_of(row.remote) not in self.foreign]
        # Add folders only from this account's own connections, and only once the owners are known (not
        # during "checking …"); folders of other accounts that were added earlier are dropped.
        if not loading:
            for row in own:self.add_path('/'+'/'.join(row.remote.strip('\\').split('\\')[1:]),connection=True)
            self.drop_foreign_paths(own)
        for item in self.items():
            path=item.data(0,Qt.ItemDataRole.UserRole)
            connection,target=matching_connection(path,own)
            direct=bool(connection and ('/'+'/'.join(connection.remote.strip('\\').split('\\')[1:])).casefold()==path.casefold())
            text,state=self.connection_text(connection,direct,loading)
            item.setText(1,text);item.setData(1,STATE_ROLE,state)
            item.setData(1,Qt.ItemDataRole.ForegroundRole,QBrush(tokens.palette(self).color('muted')) if connection and not direct else None)
            item.setToolTip(1,connection.remote if connection else NasFolderTreeTexts.tr("Not connected"))
            font=item.font(0);font.setBold(bool(direct and connection.connected));item.setFont(0,font)

    def drop_foreign_paths(self,own):
        wanted=set()
        for row in own:
            accum=''
            for part in row.remote.strip('\\').split('\\')[1:]:
                if part:accum+='/'+part;wanted.add(accum.casefold())
        stale=self.connection_paths-wanted-self.known_paths
        for item in sorted((item for item in list(self.items()) if str(item.data(0,Qt.ItemDataRole.UserRole) or '').casefold() in stale),
                           key=lambda item:-str(item.data(0,Qt.ItemDataRole.UserRole)).count('/')):
            if item.childCount():continue
            parent=item.parent()
            (parent.removeChild(item) if parent else self.takeTopLevelItem(self.indexOfTopLevelItem(item)))
        self.connection_paths-=stale

    def stop(self):
        self.closed=True
        if self.controller:
            for identifier in self.pending:self.controller.cancel_task(identifier)
        self.pending.clear()
