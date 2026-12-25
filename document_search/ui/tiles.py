"""Explorer-style views sharing the table's exact proxy and selection model."""
from .kit import List

from .theme import set_spacing
import hashlib
import math
from .activity import timed_ui
from PySide6.QtCore import QObject, QSignalBlocker, Qt, QSize, QRect, QRectF, QTimer, QEvent, QThreadPool, QItemSelectionModel
from PySide6.QtGui import QColor, QPalette, QShortcut, QIcon
from PySide6.QtWidgets import QAbstractItemView, QStackedWidget, QStyledItemDelegate, QStyleOptionViewItem, QStyle
from .workers import Task
from .results_model import SECTION_ROLE, LABEL_COLORS_ROLE, PATH_ROLE
from ..thumbnails.cache import ThumbnailCache, cache_key
from ..thumbnails.source import load_thumbnail
from ..errors import UserCancelled, SearchError
from ..formatting import file_size
from .icons import thumbnail_badge,draw_badge,result_icon,result_icon_spec

class TileTexts(QObject):
    pass


VIEWS = ('compact','snippets','tiles_medium','tiles_large')


def tile_name_lines(name,metrics,width):
    shown=metrics.elidedText(name,Qt.TextElideMode.ElideMiddle,max(1,width*2-2*metrics.horizontalAdvance('M')))
    if metrics.horizontalAdvance(shown)<=width:
        return (shown,)
    # The split works in Unicode code points; preserve the full suffix rather
    # than slicing Qt's UTF-16 positions in a Python string.
    low,high=1,len(shown)
    while low<high:
        middle=(low+high+1)//2
        if metrics.horizontalAdvance(shown[:middle])<=width:
            low=middle
        else:
            high=middle-1
    split=low
    space=shown.rfind(' ',0,split+1)
    if space>split//2:
        split=space
    return (shown[:split].rstrip(),metrics.elidedText(shown[split:].lstrip(),Qt.TextElideMode.ElideMiddle,max(1,width)))


class TileDelegate(QStyledItemDelegate):
    def __init__(self,controller):
        super().__init__(controller.view)
        self.controller = controller

    def dimensions(self):
        view = self.controller.view
        fm = view.fontMetrics()
        side = fm.height() * (7 if self.controller.tile_mode == 'tiles_medium' else 14)
        margin = max(4,fm.height()//3)
        text = fm.lineSpacing()*2
        folder = fm.lineSpacing()
        return side+margin*4,side+margin*4+text+folder+fm.height(),side,margin

    def sizeHint(self,option,index):
        if index.data(SECTION_ROLE):
            return QSize(max(1,self.controller.view.viewport().width()),self.controller.view.fontMetrics().lineSpacing()*3)
        width,height,_,_ = self.dimensions()
        return QSize(width,height)

    def paint(self,painter,option,index):
        view = self.controller.view
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt,index)
        opt.text = ''
        opt.icon = QIcon()
        view.style().drawControl(QStyle.ControlElement.CE_ItemViewItem,opt,painter,view)
        painter.save()
        painter.setClipRect(option.rect)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        text_color = option.palette.color(QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text)
        painter.setPen(text_color)
        painter.setFont(option.font)
        _,_,side,margin = self.dimensions()
        rect = option.rect.adjusted(margin,margin,-margin,-margin)
        if index.data(SECTION_ROLE):
            font = option.font
            font.setBold(True)
            painter.setFont(font)
            painter.drawText(rect,Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft,
                option.fontMetrics.elidedText(index.data() or '',Qt.TextElideMode.ElideRight,rect.width()))
            painter.restore()
            return
        hit = index.data(Qt.ItemDataRole.UserRole)
        if hit is None:
            painter.restore()
            return
        image = self.controller.image(hit) if not hit.is_dir else None
        from .. import observations
        if observations.active() and not hit.is_dir:
            key = self.controller.key(hit)
            previous = self.controller.painted.get(key)
            if previous is True and image is None:
                observations.count('image_cleared_before_replacement', key.rsplit('/', 1)[-1])
            self.controller.painted[key] = image is not None
        image_rect = QRect(rect.center().x()-side//2,rect.top(),side,side)
        if image is not None:
            scaled = image.size().scaled(image_rect.size(),Qt.AspectRatioMode.KeepAspectRatio)
            target = QRect(0,0,scaled.width(),scaled.height())
            target.moveCenter(image_rect.center())
            painter.drawImage(target,image)
        else:
            target=image_rect
            self.controller.plain_icon(hit).paint(painter,image_rect)
        badge=thumbnail_badge(hit,index.data(PATH_ROLE))
        if badge:
            badge_side=16
            draw_badge(painter,QRectF(target.right()-badge_side,target.bottom()-badge_side,badge_side,badge_side),badge)
        if hit.photo_place_inferred:
            from .kit import tokens

            palette = tokens.palette(self.controller.view)
            caption = TileTexts.tr("Place estimated")
            width = option.fontMetrics.horizontalAdvance(caption) + 2 * tokens.SPACE_XS
            badge = QRectF(image_rect.right() - width + 1, image_rect.top(), width, tokens.HEIGHT_CHIP)
            painter.setPen(QColor(palette.warning))
            painter.setBrush(QColor(palette.banner_warning))
            painter.drawRoundedRect(badge, tokens.RADIUS, tokens.RADIUS)
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, caption)
            painter.setPen(text_color)
        y=image_rect.bottom()+margin
        name = index.data(Qt.ItemDataRole.DisplayRole) if hit.from_photos else hit.name
        lines=tile_name_lines(name,option.fontMetrics,rect.width())
        for text in lines:
            painter.drawText(QRect(rect.left(),y,rect.width(),option.fontMetrics.lineSpacing()),Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter,text)
            y+=option.fontMetrics.lineSpacing()
        y=image_rect.bottom()+margin+2*option.fontMetrics.lineSpacing()
        colors=index.data(LABEL_COLORS_ROLE) or ()
        dot=max(5,option.fontMetrics.height()//2)
        for n,color in enumerate(colors):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color))
            painter.drawEllipse(rect.left()+n*(dot+margin),y,dot,dot)
        y+=option.fontMetrics.height()
        painter.setPen(text_color if selected else option.palette.color(QPalette.ColorRole.PlaceholderText))
        size=file_size(hit.size) if not hit.is_dir else TileTexts.tr("Folder")
        reserved=option.fontMetrics.horizontalAdvance(' · '+size)
        folder=option.fontMetrics.elidedText(hit.share_path.rsplit('/',1)[0],Qt.TextElideMode.ElideMiddle,max(1,rect.width()-reserved))
        painter.drawText(QRect(rect.left(),y,rect.width(),option.fontMetrics.lineSpacing()),Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter,folder+' · '+size)
        painter.restore()


class TileController(QObject):
    def __init__(self,window,layout):
        super().__init__(window)
        self.window = window
        self.mode = 'compact'
        self.view = List()
        self.view.setUniformItemSizes(False)  # Section headers and tiles have different sizes.
        self.view.setFont(window.font())
        window.installEventFilter(self)
        self.view.setObjectName('resultTiles')
        self.view.setViewMode(List.ViewMode.IconMode)
        self.view.setMovement(List.Movement.Static)
        self.view.setResizeMode(List.ResizeMode.Adjust)
        self.view.setWrapping(True)
        set_spacing(self.view, compact=True)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.view.setSelectionRectVisible(True)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.view.viewport().installEventFilter(window)
        self.view.setModel(window.proxy)
        self.view.setSelectionModel(window.table.selectionModel())
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(lambda point:window.context_menu(point,self.view))
        self.view.doubleClicked.connect(lambda index:window.activate_selected())
        self.view.clicked.connect(self.click)
        self.view.setItemDelegate(TileDelegate(self))
        self.stack = QStackedWidget()
        self.stack.addWidget(window.table)
        self.stack.addWidget(self.view)
        window.connection_notice.set_result_widget(self.stack)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(4)
        self.local_pool=QThreadPool(self)
        self.local_pool.setMaxThreadCount(8)
        self.last_scroll=0
        self.query_generation=window.query_generation
        self.seen_visible=set()
        self.jobs = {}
        self.sequence = 0
        self.cache = ThumbnailCache()
        self.plain_icons = {}
        self.failures = set()
        self.painted = {}
        self.routes = {}
        self.scope = hashlib.sha256((window.config.dsm_url+'\0'+window.config.username).encode()).hexdigest()
        self.failure_session = None
        self.stopped = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(10)
        self.timer.timeout.connect(self.refresh)
        for viewport in (self.view.viewport(),window.table.viewport()):
            viewport.installEventFilter(self)
        for signal in (window.proxy.modelReset,window.proxy.rowsInserted,window.proxy.dataChanged,self.view.verticalScrollBar().valueChanged):
            signal.connect(self.schedule)
        self.shortcuts = []
        from .shortcut_catalog import keys as shortcut_keys
        for name,callback in [('open',self.activate),('folder',lambda:window.open_selected(True)),('copy',window.copy_path)]:
            for sequence in shortcut_keys(name):
                shortcut=QShortcut(sequence,self.view)
                shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
                shortcut.activated.connect(callback);self.shortcuts.append(shortcut)

    @property
    def tile_mode(self):
        if self.mode != 'map':
            return self.mode
        # When the app starts in the map view, the map does not exist yet.
        photo_map = self.__dict__.get('photo_map')
        if photo_map is not None:
            return photo_map.list_mode
        mode = self.window.layout_settings.value('photo_map/list_mode', 'compact')
        return mode if mode in {'compact', 'tiles_medium'} else 'compact'

    def key(self, hit, mode=None):
        key = cache_key(hit.account_id or self.scope, hit, mode or self.tile_mode)
        return f'{hit.account_id}/{key}' if hit.account_id else key

    def plain_icon(self,hit):
        kind=result_icon_spec(hit,None)[0]
        side=self.view.fontMetrics().height() * (7 if self.tile_mode == 'tiles_medium' else 14)
        key=(kind,side,self.view.font().toString(),self.view.palette().cacheKey(),self.view.devicePixelRatioF())
        if key not in self.plain_icons:
            self.plain_icons[key]=result_icon((kind,'',False),self.view,icon_side=side)
        return self.plain_icons[key]

    def image(self,hit):
        image=self.cache.memory_get(self.key(hit))
        if image is None:
            other='tiles_large' if self.tile_mode == 'tiles_medium' else 'tiles_medium'
            image=self.cache.memory_get(self.key(hit, other))
        return image

    def fit_memory(self):
        # Keep at least three large-tile screens. Raw disk images are retained;
        # the memory LRU holds only the pixels needed by the largest view.
        fm=self.view.fontMetrics()
        edge=min(1024,max(1,math.ceil(fm.height()*14*self.view.devicePixelRatioF())))
        tile_width=fm.height()*14+max(4,fm.height()//3)*4
        tile_height=tile_width+fm.lineSpacing()*3+fm.height()
        columns=max(1,math.ceil(self.view.viewport().width()/tile_width))
        rows=max(1,math.ceil(self.view.viewport().height()/tile_height))
        self.cache.memory_edge=edge
        self.cache.memory_limit=min(256*1024*1024,max(64*1024*1024,3*columns*rows*edge*edge*4))

    def activate(self):
        index = self.view.currentIndex()
        if index.data(SECTION_ROLE):
            self.click(index)
        else:
            self.window.activate_selected()

    def click(self,index):
        if index.data(SECTION_ROLE):
            self.window.drive.toggle_section(index)

    def eventFilter(self,obj,event):
        if obj is self.window:
            if event.type() == QEvent.Type.FontChange:
                self.view.setFont(self.window.font())
                self.view.scheduleDelayedItemsLayout()
                self.schedule()
            return False
        if event.type() == QEvent.Type.Wheel and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y() or event.pixelDelta().y()
            if delta:
                self.set_mode(VIEWS[max(0,min(len(VIEWS)-1,VIEWS.index(self.tile_mode)+(1 if delta > 0 else -1)))])
            event.accept()
            return True
        if event.type() in (QEvent.Type.Resize,QEvent.Type.Show,QEvent.Type.Hide,QEvent.Type.FontChange):
            if obj is self.view.viewport():
                self.view.scheduleDelayedItemsLayout()
            self.schedule()
        return False

    def set_mode(self,mode,*,save=True):
        if isinstance(mode,bool):
            mode = 'snippets' if mode else 'compact'
        if mode not in VIEWS and mode != 'map':
            mode = 'compact'
        self.mode = mode
        tiled = mode.startswith('tiles_')
        if mode == 'map':
            if not self.show_map():
                return
        else:
            if hasattr(self, 'photo_map'):
                self.photo_map.release_table()
            self.stack.setCurrentWidget(self.view if tiled else self.window.table)
        self.window.connection_notice.refresh()
        self.view.scheduleDelayedItemsLayout()
        if hasattr(self.window,'result_view_actions'):
            for value,action in self.window.result_view_actions.items():
                action.setChecked(value == mode)
        batch = getattr(self.window, 'batch', None)
        if batch is not None:
            segment = 'tiles_medium' if tiled else 'map' if mode == 'map' else 'compact'
            with QSignalBlocker(batch.views):
                batch.views.setCurrentIndex(batch.views.findData(segment))
        if save:
            self.window.layout_settings.setValue('result_view',mode)
        current = self.view.currentIndex()
        if tiled and current.isValid() and current.column() != 0:
            current = current.siblingAtColumn(0)
            self.view.selectionModel().setCurrentIndex(current,QItemSelectionModel.SelectionFlag.NoUpdate)
        if current.isValid():
            (self.view if tiled else self.window.table).scrollTo(current)
        self.schedule()

    def schedule(self,*args):
        if not self.stopped:
            self.timer.start()

    def visible_indexes(self):
        """Binary search monotonic visual rows, then only one screen plus a row."""
        view = self.view
        count = self.window.proxy.rowCount()
        if not self.tile_mode.startswith('tiles_') or not view.isVisible() or not count:
            return []
        height = view.itemDelegate().dimensions()[1]
        bottom = view.viewport().height()+height
        low,high = 0,count
        while low < high:
            middle = (low+high)//2
            rect = view.visualRect(self.window.proxy.index(middle,0))
            if rect.bottom() < 0:
                low = middle+1
            else:
                high = middle
        indices = []
        for row in range(low,count):
            index = self.window.proxy.index(row,0)
            rect = view.visualRect(index)
            if rect.top() > bottom:
                break
            hit = index.data(Qt.ItemDataRole.UserRole)
            if hit is not None and not hit.is_dir and hit.readable:
                indices.append(index)
        return indices

    def refresh(self):
        if self.stopped or self.window.closing:
            return
        self.follow_search()
        if not self.tile_mode.startswith('tiles_') or not self.view.isVisible():
            return
        indexes = self.visible_indexes()
        if not indexes:
            return
        self.fit_memory()
        self.scope=hashlib.sha256((self.window.config.dsm_url+'\0'+self.window.config.username).encode()).hexdigest()
        self.follow_session()
        wanted = {self.key(index.data(Qt.ItemDataRole.UserRole)):index for index in indexes}
        from ..observations import count as observe
        for key in wanted:
            if key not in self.seen_visible:observe('tile_first_visible', key.rsplit('/', 1)[-1])
        self.seen_visible.update(wanted)
        self.add_local_files_ahead(wanted,indexes)
        for key,index in wanted.items():
            path=index.data(PATH_ROLE)
            signature=(path.path,path.availability) if path else None
            if key not in self.routes or self.routes[key]!=signature:
                self.failures.discard(key)
                self.routes[key]=signature
        for key,index in wanted.items():
            candidate_path=index.data(PATH_ROLE)
            local=bool(candidate_path and candidate_path.is_local and candidate_path.content_available)
            active=sum(bool(getattr(t,'local_thumbnail',False))==local for t in self.jobs.values())
            if active >= (8 if local else 4):continue
            if key in self.jobs or key in self.failures or self.cache.memory_get(key) is not None:
                continue
            self.start_thumbnail(key,index,local)

    def show_map(self):
        """``False``: the map was in its own window; closing that window shows it here."""
        if not hasattr(self, 'photo_map'):
            from .photo_map import PhotoMap
            self.photo_map = PhotoMap(self.window)
            self.stack.addWidget(self.photo_map)
        if self.photo_map.detached is not None:
            self.photo_map.detached.close()
            return False
        self.photo_map.mount_table()
        self.stack.setCurrentWidget(self.photo_map)
        self.photo_map.start()
        return True

    def follow_search(self):
        """A new search cancels the images of the old one."""
        generation=self.window.query_generation
        if generation!=self.query_generation:
            for task in self.jobs.values():task.cancelled.set()
            self.query_generation=generation
            self.failures.clear()
            self.seen_visible.clear()
            self.routes.clear()
            self.painted.clear()

    def follow_session(self):
        """After a new sign-in, failed images are tried again."""
        service = self.window.service
        try:
            session = service.vault().session() if hasattr(service,'vault') else None
        except SearchError:
            session = None
        if session != self.failure_session:
            self.failure_session = session
            self.failures.clear()

    def add_local_files_ahead(self,wanted,indexes):
        """Visible rows first, then at most 200 proven local files. Never extend
        network/SMB/placeholder prefetch. A bounded scan avoids walking all
        results on every timer tick when local files are sparse."""
        position=self.view.verticalScrollBar().value()
        backwards=position<self.last_scroll
        self.last_scroll=position
        first,last=min(i.row() for i in indexes),max(i.row() for i in indexes)
        count=self.window.proxy.rowCount()
        scan=range(first-1,max(-1,first-1001),-1) if backwards else range(last+1,min(count,last+1001))
        local_added=0
        for row in scan:
            index=self.window.proxy.index(row,0)
            hit=index.data(Qt.ItemDataRole.UserRole);path=index.data(PATH_ROLE)
            if hit is None or hit.is_dir or not hit.readable or not path or not path.content_available or not path.is_local:continue
            key=self.key(hit)
            if key not in wanted:
                wanted[key]=index;local_added+=1
            if local_added>=200:break

    def start_thumbnail(self,key,index,local):
        hit,path,stage = index.data(Qt.ItemDataRole.UserRole),index.data(PATH_ROLE),self.tile_mode
        runtime = getattr(self.window, '_runtime', None)
        service = runtime.service_for_hit(hit) if runtime is not None else self.window.service
        self.window.request_id += 1
        self.sequence = self.window.request_id
        def run(event):
            image = self.cache.get(key)
            if image is not None:
                return image
            if event.is_set():
                raise UserCancelled()
            from ..observations import count
            count('local_tile_request' if local else 'tile_request', key.rsplit('/', 1)[-1])
            image = load_thumbnail(service,hit,path,stage,event)
            if event.is_set():
                raise UserCancelled()
            if image is not None and not image.isNull():
                try:
                    self.cache.put(key,image)
                except OSError:
                    self.cache.remember(key,image)
            return self.cache.memory_get(key) if image is not None and not image.isNull() else image
        task = Task(self.sequence,'tile_thumbnail',run)
        task.account_id = hit.account_id
        task.local_thumbnail = local
        task.route_signature = self.routes.get(key)
        task.signals.completed.connect(self.completed)
        task.signals.failed.connect(self.failed)
        task.signals.finished.connect(self.finished)
        self.jobs[key] = task
        (self.local_pool if local else self.pool).start(task)

    @timed_ui
    def completed(self,identifier,kind,image):
        for key,task in self.jobs.items():
            if task.identifier == identifier:
                if image is None or image.isNull():
                    if task.route_signature==self.routes.get(key):
                        self.failures.add(key)
                else:
                    self.cache.remember(key,image)
                break
        if not self.stopped:
            self.view.viewport().update()

    def failed(self,identifier,kind,message,expired):
        for key,task in self.jobs.items():
            if task.identifier == identifier and task.route_signature==self.routes.get(key):
                self.failures.add(key)
                if expired and not self.stopped and task.account_id in ('', self.window.config.account_id):
                    self.window.set_connection_status('expired')
                break

    def finished(self,identifier):
        for key,task in tuple(self.jobs.items()):
            if task.identifier == identifier:
                del self.jobs[key]
                break
        if not self.stopped:
            self.schedule()
        elif not self.jobs:
            self.window.close()

    def stop(self):
        self.stopped = True
        self.timer.stop()
        for task in self.jobs.values():
            task.cancelled.set()

    def cancel_account(self, identifier):
        for key, task in self.jobs.items():
            if key.startswith(identifier + '/'):
                task.cancelled.set()
