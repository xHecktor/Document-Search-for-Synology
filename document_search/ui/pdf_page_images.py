"""Page images of the PDF view: requesting, keeping and painting overviews and tiles."""
import math
import time

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QImage, QPainter, QPainterPath
from PySide6.QtPdf import QPdfDocumentRenderOptions

from .pdf_text_layer import text_layer
from .preview.position_text import paint_position_text
from .theme import color as theme_color


class PageImages:
    """Part of ``PdfViewer``."""

    CACHE_BYTES = 32 * 1024 * 1024
    TILE = 512
    OVERVIEW_BYTES = 8 * 1024 * 1024

    def displayed_pages(self):
        return set(range(len(self.pages))) if self.continuous else set(self.current_group())

    def overview_key(self, page):
        size = self.page_sizes[page]
        ratio = min(1, 320 / max(1, size.width()), 480 / max(1, size.height()))
        return (self.generation, page, max(1, math.ceil(size.width()*ratio)),
                max(1, math.ceil(size.height()*ratio)), -1, -1)

    def expire_requests(self):
        expired=[request for request,started in self.pending_started.items() if time.perf_counter()-started>=5]
        for request in expired:self.pending.pop(request,None);self.pending_started.pop(request,None)
        if not self.pending:self.request_watch.stop()
        if expired:self.viewport().update()

    def diagnostic_snapshot(self):
        from .render_diagnostics import snapshot
        return snapshot(self)

    def save_render_diagnostics(self,directory):
        from .render_diagnostics import save_visible
        return save_visible(self,directory)

    def request_image(self, key, clip):
        # On first opening, let the tiny overview reach the screen before a
        # whole-page target batch can overtake it in Qt's renderer queue. Any
        # completed request (including a failed overview) releases this gate;
        # later overview eviction never blocks target requests.
        if key[4]>=0 and (self._presenting_first_overview or not self._initial_image_ready and any(other[4]==-1 for other in self.pending.values())):return
        # Decode a bounded page once, then retain exact pixel tiles. Re-decoding
        # the same 300-dpi JPEG for every clip needlessly multiplies render time.
        if key[4]>=0 and key[2]*key[3]*4<=self.CACHE_BYTES:
            key=(*key[:4],-2 if self.whole_page_render else -3,-2 if self.whole_page_render else -3)
            clip=QRect(0,0,key[2],key[3])
        if key in self.cache or key in self.pending.values() or sum((other[4]==-1)==(key[4]==-1) for other in self.pending.values()) >= 8:
            return
        options = QPdfDocumentRenderOptions()
        options.setRenderFlags(QPdfDocumentRenderOptions.RenderFlag.ImageAliased|QPdfDocumentRenderOptions.RenderFlag.TextAliased|QPdfDocumentRenderOptions.RenderFlag.PathAliased if key[4]==-1 else QPdfDocumentRenderOptions.RenderFlag.ForceHalftone)
        # Full-page requests already have the exact output size. Scaled-clip
        # options introduce a different pdfium transform even for a full clip.
        if key[4] not in (-2,-3):
            options.setScaledSize(QSize(key[2], key[3]))
            options.setScaledClipRect(clip)
        request = self.renderer.requestPage(key[1], clip.size(), options)
        self.pending[request] = key;self.pending_started[request]=time.perf_counter();self.request_watch.start()

    def tile_keys(self, page, target, visible, dpr):
        size = QSize(max(1,round(target.width()*dpr)), max(1,round(target.height()*dpr)))
        near = visible.adjusted(-self.TILE/dpr, -self.TILE/dpr, self.TILE/dpr, self.TILE/dpr)
        clip = target.intersected(near).translated(-target.topLeft())
        keys = []
        for y in range(max(0, math.floor(clip.top()*dpr/self.TILE)),
                       min(math.ceil(size.height()/self.TILE), math.ceil(clip.bottom()*dpr/self.TILE))):
            for x in range(max(0, math.floor(clip.left()*dpr/self.TILE)),
                           min(math.ceil(size.width()/self.TILE), math.ceil(clip.right()*dpr/self.TILE))):
                physical = QRect(x*self.TILE, y*self.TILE,
                                 min(self.TILE, size.width()-x*self.TILE),
                                 min(self.TILE, size.height()-y*self.TILE))
                rectangle = QRectF(target.left()+physical.x()/dpr,
                                   target.top()+physical.y()/dpr,
                                   physical.width()/dpr, physical.height()/dpr)
                key = (self.generation, page, size.width(), size.height(), x, y)
                distance = (rectangle.center()-visible.center()).manhattanLength()
                keys.append((not rectangle.intersects(visible), distance, key, physical, rectangle))
        return sorted(keys, key=lambda item: item[:2])

    def paint_page_image(self, painter, page, target, visible, dpr):
        from PySide6.QtWidgets import QApplication
        drag=getattr(QApplication.instance(),'_splitter_frame',None)
        overview=self.cache.get(self.overview_key(page))
        images=[image for key,image in self.cache.items() if key[:2]==(self.generation,page) and key[4] in (-1,-2,-3)]
        smooth=max(images,key=lambda image:image.width()*image.height()) if images else overview
        if drag and drag['window'] is self.window() and not self._drag_raster_ready and smooth is not None:
            # Live geometry, one cached page image per paint; no transient tile
            # grids or renderer jobs for sizes the pointer immediately leaves.
            painter.save();painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform,True)
            painter.drawImage(target,smooth);painter.restore();return True
        full_key=(self.generation,page,round(target.width()*dpr),round(target.height()*dpr),-2,-2)
        if self.whole_page_render and full_key in self.cache:
            painter.drawImage(target.topLeft(),self.cache[full_key]);return True
        preview_key = self.overview_key(page)
        # A fallback may fill missing tiles, but never shine through a target.
        target_tiles=self.tile_keys(page,target,visible,dpr)
        holes=QPainterPath();holes.addRect(target)
        for _,_,key,clip,rectangle in target_tiles:
            if key in self.cache:
                covered=QPainterPath();covered.addRect(rectangle);holes=holes.subtracted(covered)
        painter.save();painter.setClipPath(holes,Qt.ClipOperation.IntersectClip)
        preview = self.cache.get(preview_key)
        drawn = False
        if preview is not None:
            painter.save();painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform,True);painter.drawImage(target, preview);painter.restore()
            self.cache.move_to_end(preview_key)
            drawn = True
        # Retain sharp content during zoom as well as the whole-page fallback.
        old = [(key, image) for key, image in self.cache.items()
               if key[:2] == (self.generation, page) and key[4] >= 0 and key[2:4] != (round(target.width()*dpr),round(target.height()*dpr))]
        if old:
            best = min(old, key=lambda item: abs(item[0][2]-target.width()*dpr))[0][2:4]
            for key, image in old:
                if key[2:4] == best:
                    rectangle = QRectF(target.left()+key[4]*self.TILE*target.width()/key[2],
                                       target.top()+key[5]*self.TILE*target.height()/key[3],
                                       image.width()*target.width()/key[2], image.height()*target.height()/key[3])
                    painter.save();painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform,True);painter.drawImage(rectangle, image);painter.restore()
                    drawn = drawn or rectangle.intersects(visible)
        painter.restore()
        if self.whole_page_render:
            key=(self.generation,page,round(target.width()*dpr),round(target.height()*dpr),-2,-2);image=self.cache.get(key)
            if image is not None:
                painter.save();painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform,False);painter.drawImage(target.topLeft(),image);painter.restore();return True
            self.request_image((*key[:4],0,0),QRect(0,0,key[2],key[3]));return drawn
        for _, _, key, clip, rectangle in target_tiles:
            image = self.cache.get(key)
            if image is not None:
                painter.save();painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform,False);painter.drawImage(rectangle.topLeft(),image);painter.restore()
                self.cache.move_to_end(key)
                drawn = drawn or rectangle.intersects(visible)
            elif not self.zoom_timer.isActive():
                self.request_image(key, clip)
        return drawn

    def paintEvent(self, event):
        self.finish_resize_layout()
        painter = QPainter(self.viewport())
        painter.fillRect(self.viewport().rect(), theme_color(self,"pdf_background"))
        offset = QPointF(
            self.horizontalScrollBar().value(), self.scroll_y()
        )
        visible = QRectF(self.viewport().rect())
        dpr = self.devicePixelRatioF()
        self.last_frame_pages = {}
        allowed=self.displayed_pages()
        self._visible_pages = {page for page, rect in enumerate(self.pages) if page in allowed
                               if rect.translated(-offset).intersects(visible)}
        # Whole-page previews have priority over tiles, including one grid row
        # beyond the viewport. Thus an already imaged page never becomes white.
        near = visible.adjusted(0, -self.TILE/dpr, 0, self.TILE/dpr)
        for page, rect in enumerate(self.pages):
            if page in allowed and self.display_mode!=1 and rect.translated(-offset).intersects(near):
                key = self.overview_key(page)
                self.request_image(key, QRect(0, 0, key[2], key[3]))
        for page, rect in enumerate(self.pages):
            from .render_diagnostics import aligned
            target = aligned(rect.translated(-offset),dpr)
            if page not in allowed or not target.intersects(visible):
                continue
            painter.fillRect(target, Qt.GlobalColor.white)
            if self.display_mode!=1:self.last_frame_pages[page] = self.paint_page_image(painter, page, target, visible, dpr)
            painter.save()
            painter.translate(target.topLeft())
            painter.scale(self.scale, self.scale)
            if self.display_mode==1:paint_position_text(self,painter,page)
            if self._show_text_layer and self.document is not None:
                if page not in self._text_layers:
                    if len(self._text_layers)>=128:self._text_layers.clear()
                    self._text_layers[page]=text_layer(self.document,page)
                painter.setBrush(theme_color(self,'match'));painter.setPen(Qt.PenStyle.NoPen)
                for polygon in self._text_layers[page]:painter.drawPolygon(polygon)
                from .pdf_text_layer import paint_form_values
                paint_form_values(painter,self.document,page)
            if self.search_model:
                page_links = (
                    self.search_model.links_on_page(page)
                    if hasattr(self.search_model, "links_on_page")
                    else [
                        (i, self.search_model.resultAtIndex(i))
                        for i in range(self.search_model.count())
                    ]
                )
                for i, link in page_links:
                    if link.page() == page:
                        color = (
                            theme_color(self,"active_match")
                            if i == self._current_match
                            else theme_color(self,"match")
                        )
                        for rectangle in link.rectangles():
                            rectangle = rectangle.normalized()
                            painter.fillRect(rectangle, color)
                            if i==self._current_match:
                                from PySide6.QtGui import QPen
                                pen=QPen(theme_color(self,'selection_line'),2)
                                pen.setCosmetic(True)
                                painter.setPen(pen)
                                painter.drawRect(rectangle)
            painter.setBrush(theme_color(self,"selection_area"))
            painter.setPen(Qt.PenStyle.NoPen)
            for selected_page, selection in self.selections:
                if selected_page == page:
                    for polygon in selection.bounds():
                        painter.drawPolygon(polygon)
            painter.restore()
        if self._diagnostic_probe and self.render_diagnostics:
            from .render_diagnostics import paint_overlay
            paint_overlay(self,painter)
        painter.end()
        drawn=any(self.last_frame_pages.values()) if self.display_mode!=1 else bool(self._visible_pages & self.position_words.keys())
        if drawn and not self.image_painted and not self._paint_publish_pending:
            self._paint_publish_pending=True;generation=self.generation
            QTimer.singleShot(0,self,lambda:self.publish_first_paint(generation))

    def publish_first_paint(self,generation):
        if generation==self.generation and self._paint_publish_pending:
            self._paint_publish_pending=False;self.image_painted=True;self.firstImagePainted.emit()

    def page_rendered(self, page, size, image, options, request):
        key = self.pending.pop(request, None)
        started=self.pending_started.pop(request,time.perf_counter())
        if key is None or key[0] != self.generation:return
        self._initial_image_ready=True
        if image.isNull():self.viewport().update();return
        self.render_times[str(key)]=round((time.perf_counter()-started)*1000,2)
        if len(self.render_times)>128:self.render_times.pop(next(iter(self.render_times)))
        # pdfium's transparent page background otherwise exposes blurry fallback
        # glyphs underneath sharp glyphs. Flatten before any cache or tile copy.
        opaque=QImage(image.size(),QImage.Format.Format_RGB32);opaque.fill(Qt.GlobalColor.white)
        painter=QPainter(opaque);painter.drawImage(0,0,image);painter.end();image=opaque
        dpr=self.devicePixelRatioF()
        if key[4]==-3:
            for y in range(math.ceil(key[3]/self.TILE)):
                for x in range(math.ceil(key[2]/self.TILE)):
                    tile=image.copy(x*self.TILE,y*self.TILE,min(self.TILE,key[2]-x*self.TILE),min(self.TILE,key[3]-y*self.TILE));tile.setDevicePixelRatio(dpr)
                    self.store_image((*key[:4],x,y),tile)
        else:
            if key[4]!=-1:image.setDevicePixelRatio(dpr)
            self.store_image(key,image)
        if key[4]==-1 and not any(self.last_frame_pages.values()):
            # Paint the first placeholder before queued target-image callbacks
            # copy their larger batches on the GUI thread.
            self._presenting_first_overview=True
            try:self.viewport().repaint()
            finally:self._presenting_first_overview=False
            self.viewport().update()
        else:self.viewport().update()

    def store_image(self,key,image):
        overview=key[4]==-1;limit=self.OVERVIEW_BYTES if overview else self.CACHE_BYTES;amount=image.sizeInBytes()
        if amount>limit:return
        self.remove_cached(key)
        used=sum(value.sizeInBytes() for other,value in self.cache.items() if (other[4]==-1)==overview)
        while used+amount>limit:
            candidates=[other for other in self.cache if (other[4]==-1)==overview]
            if not candidates:break
            # Keep current visible target tiles ahead of other page generations.
            victim=min(candidates,key=lambda other: (other[1] in self._visible_pages,other[2:4]==(round(self.pages[other[1]].width()*self.devicePixelRatioF()),round(self.pages[other[1]].height()*self.devicePixelRatioF()))) if other[1]<len(self.pages) else (False,False))
            used-=self.cache[victim].sizeInBytes();self.remove_cached(victim)
        self.cache[key]=image;self.cache_bytes+=amount

    def remove_cached(self, key):
        image = self.cache.pop(key, None)
        if image is not None:
            self.cache_bytes -= image.sizeInBytes()
