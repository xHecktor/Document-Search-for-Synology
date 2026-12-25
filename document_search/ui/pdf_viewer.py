"""Public Qt PDF APIs, tiled asynchronous rendering and explicit document coordinates.

No QPdfView private layout access, temporary PDF files, QML internals or GPU requirement.
The widget never changes the source document.
"""

from .theme import set_enabled
from .pdf_page_images import PageImages
from .preview.pdf_navigation import PdfNavigator

import math
import time
from collections import OrderedDict
from PySide6.QtCore import QObject, Qt, QPointF, QRectF, Signal, QEvent, QTimer
from PySide6.QtGui import QKeySequence
from PySide6.QtPdf import QPdfPageRenderer
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import QAbstractScrollArea, QApplication, QMenu
from PySide6.QtCore import QThreadPool


import atexit,weakref


class PdfViewerTexts(QObject):
    pass


_position_views=weakref.WeakSet()
def finish_position_jobs():
    from shiboken6 import isValid
    for view in list(_position_views):
        if not isValid(view):continue
        for task,_,_ in view.position_jobs.values():task.cancelled.set()
        view.position_pool.waitForDone(5000)
_position_shutdown_installed=False


class PdfViewer(PageImages, QAbstractScrollArea):
    firstImagePainted=Signal()
    layoutChanged = Signal(bool,bool,bool)
    toolChanged = Signal(str)
    zoomFactorChanged = Signal(float)
    zoomModeChanged = Signal(object)
    selectionChanged = Signal(str)
    search_requested = Signal()
    match_requested = Signal(int)
    ZoomMode = QPdfView.ZoomMode
    PageMode = QPdfView.PageMode

    def __init__(self, parent=None, *, diagnostic_probe=False):
        super().__init__(parent)
        global _position_shutdown_installed
        if not _position_shutdown_installed:atexit.register(finish_position_jobs);_position_shutdown_installed=True
        self.document = None
        self.two_page_mode=False;self.continuous=False;self.cover_page=False;self._laying_out=False;self.display_mode=0;self.position_words={};self.position_jobs={};self.position_sequence=0
        self.hidden_text_pages = set()
        self.failed_text_pages = set()
        self.position_pool=QThreadPool(self);self.position_pool.setMaxThreadCount(2);_position_views.add(self)
        self._show_text_layer=False;self._text_layers={}
        self.search_model = None
        self._page_y = 0
        self._zoom = 1.0
        self._mode = self.ZoomMode.FitToWidth
        self._nav = PdfNavigator(self)
        self.pages = []
        self.page_sizes = []
        self.generation = 0
        self.hand = True
        self._pan = None
        self._start = None
        self.selected_text = ""
        self.selections = []
        self._current_match = -1
        self.navigation_revision = 0
        self._diagnostic_probe=bool(diagnostic_probe)
        self.render_diagnostics=False;self.whole_page_render=False;self.render_times={};self.render_started=time.perf_counter();self.sharp_ms=None;self._initial_image_ready=False;self.image_painted=False;self._paint_publish_pending=False;self._presenting_first_overview=False;self.pending_started={}
        self._drag_raster_ready=False
        self.drag_raster_timer=QTimer(self);self.drag_raster_timer.setSingleShot(True);self.drag_raster_timer.setInterval(150);self.drag_raster_timer.timeout.connect(self.finish_drag_raster)
        self.request_watch=QTimer(self);self.request_watch.setInterval(250);self.request_watch.timeout.connect(self.expire_requests)
        self.cache = OrderedDict()
        self.pending = {}
        self.cache_bytes = 0
        self.last_frame_pages = {}
        self._visible_pages = set()
        self.zoom_timer = QTimer(self)
        self.zoom_timer.setSingleShot(True)
        self.zoom_timer.setInterval(150)
        self.zoom_timer.timeout.connect(self.viewport().update)
        self.renderer = QPdfPageRenderer(self)
        self.renderer.setRenderMode(QPdfPageRenderer.RenderMode.MultiThreaded)
        self.renderer.pageRendered.connect(self.page_rendered, Qt.ConnectionType.QueuedConnection)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.viewport().setMouseTracking(True)
        self.viewport().grabGesture(Qt.GestureType.PinchGesture)
        self.setAccessibleName(PdfViewerTexts.tr("PDF document; hand tool or text selection"))
        self.horizontalScrollBar().valueChanged.connect(self.position_changed)
        self.verticalScrollBar().valueChanged.connect(self.position_changed)
        self.set_tool("hand")
        from .scrolling import ScrollMetrics
        self.scroll_metrics=ScrollMetrics(self)

    @property
    def scale(self):
        return self._zoom * self.logicalDpiX() / 72.0

    def set_display_mode(self,index):
        self.display_mode=index;self._show_text_layer=index==2;self.viewport().update()
    def set_two_page_mode(self,enabled):self.set_layout(double=enabled)
    def set_layout(self,*,continuous=None,double=None,cover=None):
        for name,value in (('continuous',continuous),('two_page_mode',double),('cover_page',cover)):
            if value is not None:setattr(self,name,bool(value))
        self.relayout(fit=True);self.go_to(self._nav.page)
        self.layoutChanged.emit(self.continuous,self.two_page_mode,self.cover_page)
    def page_groups(self):
        if not self.two_page_mode:return [(i,) for i in range(len(self.page_sizes))]
        start=1 if self.cover_page and self.page_sizes else 0
        return ([(0,)] if start else [])+[tuple(range(i,min(i+2,len(self.page_sizes)))) for i in range(start,len(self.page_sizes),2)]
    def current_group(self):return next((group for group in self.page_groups() if self._nav.page in group),())
    def text_ready(self):return self.display_mode!=1 or self._nav.page in self.position_words
    def request_position_text(self,page):
        if page in self.position_words or any(p==page and generation==self.generation for task,generation,p in self.position_jobs.values()):return
        data=getattr(self.document,'_sds_pdf_bytes',b'')
        if not data:self.position_words[page]=();return
        from .workers import Task
        from .preview.position_worker import prepare_page
        from .pdf_text_layer import form_fields
        fields=tuple((value,(rect.x(),rect.y(),rect.width(),rect.height())) for value,rect in form_fields(self.document,page))
        self.position_sequence+=1;task=Task(self.position_sequence,'pdf_position_text',lambda cancelled:prepare_page(data,page,fields,cancelled))
        self.position_jobs[task.identifier]=(task,self.generation,page)
        task.signals.completed.connect(self.position_prepared);task.signals.finished.connect(self.position_finished)
        task.signals.failed.connect(self.position_failed)
        self.position_pool.start(task)
    def position_prepared(self,identifier,kind,value):
        task,generation,page=self.position_jobs[identifier]
        if generation==self.generation:
            words, hidden = value
            self.position_words[page] = words
            if hidden:
                self.hidden_text_pages.add(page)
            self.viewport().update()
    def position_failed(self, identifier, kind, message, expired):
        _, generation, page = self.position_jobs[identifier]
        if generation == self.generation:
            self.failed_text_pages.add(page)
            self.viewport().update()

    def position_finished(self,identifier):self.position_jobs.pop(identifier,None)

    def setDocument(self, document):
        self.document = document
        self.document_status = None
        self.renderer.setDocument(document)
        document.statusChanged.connect(self.document_changed, Qt.ConnectionType.QueuedConnection)

    def document_changed(self, notified_status=None):
        from shiboken6 import isValid
        if self.document is None or not isValid(self.document):
            return
        status = self.document.status()
        if notified_status is not None and (notified_status != status or status == self.document_status):
            return
        self.document_status = status
        self.zoom_timer.stop()
        self.generation += 1
        self._text_layers.clear();self.position_words.clear();self.hidden_text_pages.clear();self.failed_text_pages.clear()
        for task,_,_ in self.position_jobs.values():task.cancelled.set()
        self.pending.clear();self.pending_started.clear();self.request_watch.stop();self.render_started=time.perf_counter();self.sharp_ms=None;self._initial_image_ready=False;self.image_painted=False;self._paint_publish_pending=False;self._presenting_first_overview=False
        self.cache.clear()
        self.cache_bytes = 0
        self.selected_text = ""
        self.selections = []
        self._current_match = -1
        self.navigation_revision = 0
        self._pan = None
        self._start = None
        self.page_sizes = [
            self.document.pagePointSize(i) for i in range(self.document.pageCount())
        ]
        self._nav.page = 0
        self.relayout(fit=True)
        self.verticalScrollBar().setValue(0)
        self.horizontalScrollBar().setValue(0)
        self.selectionChanged.emit("")

    def prepare_close(self):
        for task,_,_ in self.position_jobs.values():task.cancelled.set()
        # Position workers own immutable PDF bytes; shutdown waits off the GUI thread.
        self.zoom_timer.stop()
        self.renderer.setDocument(None)
        self.pending.clear();self.pending_started.clear();self.request_watch.stop();self.render_started=time.perf_counter();self.sharp_ms=None;self._initial_image_ready=False;self.image_painted=False;self._paint_publish_pending=False;self._presenting_first_overview=False
        self.cache.clear()
        self.cache_bytes = 0

    def resume_document(self):
        self.renderer.setDocument(self.document)

    def setPageMode(self, mode):
        pass  # Always multi-page; retained public adapter for PreviewPane.

    def pageNavigator(self):
        return self._nav

    def zoomFactor(self):
        return self._zoom

    def zoomMode(self):
        return self._mode

    def setSearchModel(self, model):
        self.search_model = model
        model.countChanged.connect(lambda *_: self.viewport().update())

    def currentSearchResultIndex(self):
        return self._current_match

    def setCurrentSearchResultIndex(self, index, *, center=True):
        self._current_match=index if self.search_model and 0<=index<self.search_model.count() else -1
        if center:self.center_current_match()
        self.viewport().update()

    def center_current_match(self):
        if self.search_model and 0<=self._current_match<self.search_model.count():
            link=self.search_model.resultAtIndex(self._current_match)
            rectangles=link.rectangles()
            if rectangles:
                bounds=rectangles[0].normalized()
                for rectangle in rectangles[1:]:
                    bounds=bounds.united(rectangle.normalized())
                self.go_to(link.page(),bounds.topLeft(),bounds)

    def schedule_match_center(self):
        token=(self.generation,self.navigation_revision)
        QTimer.singleShot(0,self,lambda:self.center_current_match() if token==(self.generation,self.navigation_revision) else None)

    def setZoomMode(self, mode):
        self.navigation_revision+=1
        if self._mode != mode:
            self._mode = mode
            self.zoomModeChanged.emit(mode)
        self.relayout(fit=True)
        self.center_current_match()
        self.schedule_match_center()

    def setZoomFactor(self, value, anchor=None):
        self.navigation_revision+=1
        center_match=anchor is None
        value = max(0.25, min(5.0, float(value)))
        anchor = (
            QPointF(anchor)
            if anchor is not None
            else QPointF(self.viewport().rect().center())
        )
        if self._mode != self.ZoomMode.Custom:
            self._mode = self.ZoomMode.Custom
            self.zoomModeChanged.emit(self._mode)
        content = anchor + QPointF(
            self.horizontalScrollBar().value(), self.scroll_y()
        )
        if not any(rect.contains(content) for rect in self.pages):
            anchor = QPointF(self.viewport().rect().center())
        old = self.document_point(anchor)
        changed = abs(value - self._zoom) > 1e-8
        self._zoom = value
        if changed:
            self.zoom_timer.start()
        self.relayout()
        if old and old[0] < len(self.pages):
            rect = self.pages[old[0]]
            target = rect.topLeft() + old[1] * self.scale - anchor
            self.horizontalScrollBar().setValue(round(target.x()))
            if self.continuous:self.verticalScrollBar().setValue(round(target.y()))
            else:self._page_y=max(0,round(target.y()))
        if changed:
            self.zoomFactorChanged.emit(value)
            if center_match:
                self.center_current_match()
                self.schedule_match_center()
        self.viewport().update()

    def scroll_y(self):
        return self.verticalScrollBar().value() if self.continuous else self._page_y

    def relayout(self, fit=False):
        self._laying_out=True
        try:
            fitting=self._mode!=self.ZoomMode.Custom
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff if fitting else Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn if len(self.page_sizes)>1 else Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            groups=self.page_groups();current=self.current_group()
            if not groups:self.pages=[];return
            # Continuous layouts fit their widest spread, including the cover's empty slot.
            visible_groups=groups if self.continuous else [current]
            cover_visible=self.two_page_mode and self.cover_page and (0,) in visible_groups
            if fit and fitting and current:
                self.fit_zoom(visible_groups,cover_visible)
            spread_width=max(self.row_width(group) for group in visible_groups)
            if cover_visible:spread_width=max(spread_width,self.page_sizes[0].width()*self.scale*2+12)
            width=max(self.viewport().width(),spread_width+24)
            bottom=self.place_pages(groups,width)
            height=bottom if self.continuous else max(self.viewport().height(),max((self.pages[i].bottom()+12 for i in current),default=0))
            self.horizontalScrollBar().setRange(0,0 if fitting else max(0,math.ceil(width)-self.viewport().width()))
            self.update_scroll_bars(groups,height)
            self.viewport().update()
        finally:self._laying_out=False

    def row_width(self, group):
        return sum(self.page_sizes[i].width()*self.scale for i in group)+12*(len(group)-1)

    def fit_zoom(self, visible_groups, cover_visible):
        """Choose the zoom at which the widest spread fits the window."""
        ratio=self.logicalDpiX()/72.0
        def group_width(group):
            return sum(self.page_sizes[i].width() for i in group)*ratio
        fit_group=max(visible_groups,key=group_width)
        w=group_width(fit_group)
        h=max(self.page_sizes[i].height() for group in visible_groups for i in group)*ratio
        columns=2 if self.two_page_mode else len(fit_group)
        if self.two_page_mode and len(fit_group)==1:w*=2
        if cover_visible:w=max(w,self.page_sizes[0].width()*ratio*2)
        width=max(1,self.viewport().width()-24-12*(columns-1))/w
        height=max(1,self.viewport().height()-24)/h
        value=max(.05,min(5.,width if self._mode==self.ZoomMode.FitToWidth else min(width,height)))
        if abs(value-self._zoom)>1e-8:self._zoom=value;self.zoomFactorChanged.emit(value)

    def place_pages(self, groups, width):
        """Set the rectangle of every page; returns the end of the last row (0 without continuous scrolling)."""
        self.pages=[QRectF() for _ in self.page_sizes];y=0.
        for group in groups:
            row_height=max(self.page_sizes[i].height()*self.scale for i in group)
            extent=row_height+24 if self.continuous else max(self.viewport().height(),row_height+24)
            x=(width-self.row_width(group))/2
            if self.two_page_mode and self.cover_page and group==(0,):x=width/2+6
            for i in group:
                size=self.page_sizes[i]
                top=y+(extent-size.height()*self.scale)/2
                self.pages[i]=QRectF(x,top,size.width()*self.scale,size.height()*self.scale);x+=size.width()*self.scale+12
            if self.continuous:y+=extent
        return y

    def update_scroll_bars(self, groups, height):
        """The vertical bar counts pixels in continuous mode, otherwise rows of pages."""
        bar=self.verticalScrollBar()
        bar.setProperty("unit", "pixel" if self.continuous else "page")
        if self.continuous:
            bar.setRange(0,max(0,math.ceil(height)-self.viewport().height()));bar.setPageStep(self.viewport().height())
        else:
            bar.setRange(0,len(groups)-1);bar.setSingleStep(1);bar.setPageStep(1)
            bar.setValue(next((i for i,g in enumerate(groups) if self._nav.page in g),0))
        self.horizontalScrollBar().setPageStep(self.viewport().width())
        from .scrolling import update_scroll_steps
        update_scroll_steps(self)
        if not self.continuous:bar.setSingleStep(1)

    def changeEvent(self,event):
        super().changeEvent(event)
        from .scrolling import update_scroll_steps
        update_scroll_steps(self)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self,"drag_raster_timer"):
            self._drag_raster_ready=False;self.drag_raster_timer.start()
        if not getattr(self,'_resize_layout_pending',False):
            self._resize_layout_pending=True
            QTimer.singleShot(0,self,self.finish_resize_layout)
        self.viewport().update()

    def finish_drag_raster(self):
        self._drag_raster_ready=True;self.viewport().update()

    def finish_resize_layout(self):
        if not getattr(self,'_resize_layout_pending',False):return
        self._resize_layout_pending=False;self.relayout(fit=True)

    def position_changed(self, *_):
        if self._laying_out:return
        if not self.continuous:
            groups=self.page_groups();value=self.verticalScrollBar().value()
            if groups and self._nav.page not in groups[value]:self.go_to(groups[value][0])
            self.viewport().update();return
        center = QPointF(self.viewport().rect().center())
        point = self.document_point(center)
        if point and self._nav.page != point[0]:
            self._nav.page = point[0]
            self._nav.currentPageChanged.emit(point[0])
        self.viewport().update()

    def document_point(self, point):
        if not self.pages:
            return None
        content = QPointF(point) + QPointF(
            self.horizontalScrollBar().value(), self.scroll_y()
        )
        index = min(
            self.displayed_pages(),
            key=lambda i: max(
                self.pages[i].top() - content.y(),
                0,
                content.y() - self.pages[i].bottom(),
                self.pages[i].left()-content.x(),content.x()-self.pages[i].right(),
            ),
        )
        rect = self.pages[index]
        local = (content - rect.topLeft()) / self.scale
        size = self.page_sizes[index]
        return index, QPointF(
            max(0, min(size.width(), local.x())), max(0, min(size.height(), local.y()))
        )

    def viewport_point(self, page, point):
        return (
            self.pages[page].topLeft()
            + QPointF(point) * self.scale
            - QPointF(
                self.horizontalScrollBar().value(), self.scroll_y()
            )
        )

    def go_to(self, page, point=QPointF(0, 0), bounds=None):
        self.navigation_revision+=1
        if not 0 <= page < len(self.pages):
            return
        old_page=self._nav.page;self._nav.page=page
        if not self.continuous:
            self.relayout(fit=True)
            self.horizontalScrollBar().setValue(0);self._page_y=0
            if old_page!=page:self._nav.currentPageChanged.emit(page)
            if bounds is None:self.viewport().update();return
        elif old_page!=page:
            self.relayout(fit=True);self._nav.currentPageChanged.emit(page)
        if bounds is None and (self._mode==self.ZoomMode.FitInView or self.two_page_mode):
            self.verticalScrollBar().setValue(round(self.pages[page].center().y()-self.viewport().height()/2))
            self.horizontalScrollBar().setValue(0)
        elif bounds is None:
            self.verticalScrollBar().setValue(
                round(self.pages[page].top() + point.y() * self.scale - 20)
            )
            self.horizontalScrollBar().setValue(
                round(self.pages[page].left() + point.x() * self.scale - 20)
            )
        else:
            center=self.pages[page].topLeft()+bounds.center()*self.scale
            self.horizontalScrollBar().setValue(round(center.x()-self.viewport().width()/2))
            if self.continuous:self.verticalScrollBar().setValue(round(center.y()-self.viewport().height()/2))
            else:self._page_y=max(0,round(center.y()-self.viewport().height()/2))
        if self._nav.page != page:
            self._nav.page = page
            self._nav.currentPageChanged.emit(page)
        self.viewport().update()

    def set_tool(self, tool):
        self.hand = tool == "hand"
        self._pan = None
        self._start = None
        self.toolChanged.emit(tool)
        self.viewport().setCursor(
            Qt.CursorShape.OpenHandCursor if self.hand else Qt.CursorShape.IBeamCursor
        )

    def mousePressEvent(self, event):
        self.setFocus()
        if event.button() == Qt.MouseButton.MiddleButton or (
            self.hand and event.button() == Qt.MouseButton.LeftButton
        ):
            self._pan = (
                event.position(),
                self.horizontalScrollBar().value(),
                self.scroll_y(),
            )
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        if not self.hand and event.button() == Qt.MouseButton.LeftButton:
            self._start = self.document_point(event.position())
            self.selected_text = ""
            self.selections = []
            self.selectionChanged.emit("")
            self.viewport().update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._pan:
            start, x, y = self._pan
            delta = event.position() - start
            self.horizontalScrollBar().setValue(x - round(delta.x()))
            if self.continuous:self.verticalScrollBar().setValue(y - round(delta.y()))
            else:
                bottom=max((self.pages[i].bottom()+12 for i in self.current_group()),default=0)
                self._page_y=max(0,min(max(0,round(bottom-self.viewport().height())),y-round(delta.y())));self.viewport().update()
            event.accept()
            return
        if self._start:
            end = self.document_point(event.position())
            if end:
                self.select_between(self._start, end)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._pan:
            self._pan = None
            self.viewport().setCursor(
                Qt.CursorShape.OpenHandCursor
                if self.hand
                else Qt.CursorShape.IBeamCursor
            )
        if self._start:
            end = self.document_point(event.position())
            if end:
                self.select_between(self._start, end)
            self._start = None
        event.accept()

    def select_between(self, start, end):
        if (start[0], start[1].y(), start[1].x()) > (end[0], end[1].y(), end[1].x()):
            start, end = end, start
        selections = []
        texts = []
        for page in range(start[0], end[0] + 1):
            first = start[1] if page == start[0] else QPointF(0, 0)
            size = self.page_sizes[page]
            last = end[1] if page == end[0] else QPointF(size.width(), size.height())
            selected = self.document.getSelection(page, first, last)
            if selected.isValid():
                selections.append((page, selected));texts.append(selected.text())
            from .pdf_text_layer import form_fields
            from .preview.position_text import FieldSelection
            selection_box=QRectF(first,last).normalized().adjusted(-.1,-.1,.1,.1)
            for value,rect in form_fields(self.document,page):
                if selection_box.intersects(rect):selections.append((page,FieldSelection(value,rect)));texts.append(value)
        self.selections = selections
        self.selected_text = "\n".join(texts)
        if self.display_mode == 1:
            from ..pdf_audit.readability import unusable_character
            self.selected_text = ''.join(character for character in self.selected_text if not unusable_character(character))
        self.selectionChanged.emit(self.selected_text)
        self.viewport().update()

    def copy_selection(self):
        if self.selected_text:
            QApplication.clipboard().setText(self.selected_text)

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        copy = menu.addAction(PdfViewerTexts.tr("Copy text"))
        set_enabled(copy, bool(self.selected_text), PdfViewerTexts.tr("Select text in the PDF first."))
        copy.triggered.connect(self.copy_selection)
        if not self.selected_text:
            set_enabled(menu.addAction(
                PdfViewerTexts.tr("No text selected. Check whether the PDF needs OCR.")
            ), False, PdfViewerTexts.tr("Select text in the PDF first."))
        page_copy=menu.addAction(PdfViewerTexts.tr("Copy page text"))
        page_copy.triggered.connect(self.copy_page_text)
        menu.exec(event.globalPos())

    def copy_page_text(self):
        if self.document and self.page_sizes:
            from .pdf_text_layer import page_text
            text = page_text(self.document, self._nav.page)
            if self.display_mode == 1:
                from ..pdf_audit.readability import unusable_character
                text = ''.join(character for character in text if not unusable_character(character))
            QApplication.clipboard().setText(text)

    def keyPressEvent(self, event):
        from .shortcut_catalog import matches
        if not self.continuous and not event.modifiers() and event.key() in (Qt.Key.Key_PageUp,Qt.Key.Key_PageDown,Qt.Key.Key_Up,Qt.Key.Key_Down,Qt.Key.Key_Left,Qt.Key.Key_Right):
            delta=-1 if event.key() in (Qt.Key.Key_PageUp,Qt.Key.Key_Up,Qt.Key.Key_Left) else 1
            self.go_to(max(0,min(len(self.pages)-1,self._nav.page+delta)));event.accept();return
        if event.matches(QKeySequence.StandardKey.Copy):
            self.copy_selection()
            event.accept()
            return
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if matches('zoom_in',event) or matches('zoom_out',event):
                self.setZoomFactor(
                    self._zoom * (1 / 1.1 if event.key() == Qt.Key.Key_Minus else 1.1)
                )
                event.accept()
                return
            if matches('fit',event):
                self.setZoomMode(self.ZoomMode.FitInView)
                event.accept()
                return
            if matches('find',event):
                self.search_requested.emit()
                event.accept()
                return
        if matches('next_match',event) or matches('previous_match',event):
            self.match_requested.emit(
                -1 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
            )
            event.accept()
            return
        super().keyPressEvent(event)

    def viewportEvent(self, event):
        if (
            event.type() == QEvent.Type.NativeGesture
            and event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture
        ):
            self.setZoomFactor(
                self._zoom * max(0.1, 1 + event.value()), event.position()
            )
            event.accept()
            return True
        if event.type() == QEvent.Type.Gesture:
            gesture = event.gesture(Qt.GestureType.PinchGesture)
            if gesture and gesture.lastScaleFactor() > 0:
                self.setZoomFactor(
                    self._zoom * gesture.scaleFactor() / gesture.lastScaleFactor(),
                    gesture.centerPoint(),
                )
                event.accept()
                return True
        return super().viewportEvent(event)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            steps = (
                event.angleDelta().y() / 120
                if event.angleDelta().y()
                else event.pixelDelta().y() / 120
            )
            self.setZoomFactor(self._zoom * 1.1**steps, event.position())
            event.accept()
            return
        delta = event.pixelDelta().y() or event.angleDelta().y()
        bar = self.verticalScrollBar()
        if not self.continuous and delta:
            groups=self.page_groups()
            current=next((i for i,g in enumerate(groups) if self._nav.page in g),0)
            target=current+(1 if delta<0 else -1)
            if 0<=target<len(groups):self.go_to(groups[target][0])
            event.accept();return
        if not event.pixelDelta().isNull():
            self.horizontalScrollBar().setValue(
                self.horizontalScrollBar().value() - event.pixelDelta().x()
            )
            bar.setValue(bar.value() - event.pixelDelta().y())
            event.accept()
            return
        from .scrolling import scroll_wheel
        scroll_wheel(self,event)
