"""Actual Qt pixels, asset provenance, four views and destructive substitutions."""
from collections import Counter
from pathlib import Path
import hashlib
import json
import unittest
from unittest.mock import patch
from dataclasses import replace
from PySide6.QtCore import Qt, QRect, QRectF, QSize
from PySide6.QtGui import QImage, QColor, QPainter, QIcon, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QStyle, QStyleOptionViewItem
from PySide6.QtTest import QTest

from document_search.ui import storage_icons
from document_search.ui.icons import thumbnail_badge, result_icon_spec
from document_search.storage_status import STATUSES
from document_search.drive.paths import Availability, ResolvedPath
from tests import test_ui as fixture
from tests.storage_icon_fixture import storage_rows

ROOT = Path(__file__).resolve().parent / 'fixtures' / 'storage_icons'


def raster(name, side=48):
    image = QImage(side, side, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    storage_icons.status_icon(name).paint(painter, 0, 0, side, side)
    painter.end()
    return image


def colors(image):
    return Counter(image.pixelColor(x, y).getRgb() for x in range(image.width()) for y in range(image.height()))


def assert_asset_pixels(case, name):
    image = raster(name)
    c = colors(image)
    case.assertEqual(image.pixelColor(0, 0).alpha(), 0)
    if name == 'synology_pinned':
        case.assertGreater(c[(0, 134, 53, 255)], 850)
        case.assertGreaterEqual(c[(255, 255, 255, 255)], 50)
    if name == 'local_available':
        case.assertGreaterEqual(c[(0, 162, 64, 255)], 200)
        case.assertLess(c[(0, 162, 64, 255)], 500)
        case.assertEqual(image.pixelColor(24, 15).alpha(), 0)
    if name in {'app_cache', 'smb_network', 'online_cloud'}:
        case.assertTrue(all(r==g==b for (r,g,b,a) in c if a>200))
        case.assertGreater(c[(93, 93, 93, 255)], 100)
    if name == 'smb_network':
        for x in (18, 29): case.assertEqual(image.pixelColor(x, 23).getRgb()[:3], (93, 93, 93))
        for x in (17, 30): case.assertEqual(image.pixelColor(x, 29).alpha(), 0)


class StorageAssetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def tearDown(self): storage_icons.status_icon.cache_clear()

    def test_user_assets_unchanged_and_svg_has_no_external_resources(self):
        import xml.etree.ElementTree as ET
        hashes = json.loads((ROOT/'svg-sha256.json').read_text(encoding='utf-8'))
        self.assertEqual(set(hashes), {key+'.svg' for key in STATUSES})
        for name, path in storage_icons.ASSET_FILES.items():
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), hashes[name+'.svg'])
            self.assertEqual(path.read_bytes(), (ROOT/'svg'/path.name).read_bytes())
            for node in ET.parse(path).iter():
                self.assertIn(node.tag.rsplit('}',1)[-1], {'svg','circle','path'})
                self.assertFalse(any(k.rsplit('}',1)[-1] in {'href','style'} or k.lower().startswith('on') for k in node.attrib))

    def test_pixels_and_small_sizes_on_light_and_dark_backgrounds(self):
        for name in STATUSES:
            assert_asset_pixels(self, name)
            for side in (14,16,24,32,48):
                image=raster(name,side)
                expected=QImage(str(ROOT/'png'/str(side)/(name+'.png')))
                self.assertFalse(expected.isNull())
                # Independent frozen raster reference from the supplied SVG package.
                difference=sum(abs(a-b) for x in range(side) for y in range(side)
                    for a,b in zip(image.pixelColor(x,y).getRgb(),expected.pixelColor(x,y).getRgb()))
                self.assertLess(difference/(side*side*4), 1.5, (name,side))
                for background in ('#FCFCFC','#25282D'):
                    canvas=QImage(side+4,side+4,QImage.Format.Format_ARGB32);canvas.fill(QColor(background))
                    painter=QPainter(canvas)
                    storage_icons.draw_status_badge(painter,QRectF(2,2,side,side),name);painter.end()
                    self.assertNotEqual(canvas.pixelColor(side//2+2,side//2+2), QColor(background)) if name=='synology_pinned' else None

    def test_swapped_filled_and_outline_assets_fail_pixel_contract(self):
        for target, replacement in (('synology_pinned','local_available'),('local_available','synology_pinned')):
            mapping=dict(storage_icons.ASSET_FILES);mapping[target]=mapping[replacement]
            with patch.object(storage_icons,'ASSET_FILES',mapping):
                storage_icons.status_icon.cache_clear()
                with self.assertRaises(AssertionError): assert_asset_pixels(self,target)
            storage_icons.status_icon.cache_clear()

    def test_legend_renders_the_same_five_assets_and_exact_labels(self):
        dialog=storage_icons.StorageLegend()
        from PySide6.QtWidgets import QLabel
        labels=dialog.findChildren(QLabel)
        self.assertEqual({w.accessibleName() for w in labels if w.accessibleName()}, {s.text for s in STATUSES.values()}|{'Unbekannt'})
        self.assertEqual(sum(not w.pixmap().isNull() for w in labels), 5)
        dialog.close()


class StorageViewsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])
    wait=fixture.UiTests.wait
    def setUp(self):
        fixture.UiTests.setUp(self)
        self.wait(lambda: not self.window.jobs)
        w=self.window
        w.preview_button.setChecked(False)
        w.tiles.stop()
        w.filter_button.setChecked(False)
        w.resize(1800,1250)
        rows=storage_rows()
        w.model.append_rows(rows)
        from document_search.search.models import SearchPage
        from document_search.search.service import SearchResults
        w.last_results=SearchResults(SearchPage(tuple(h for h,p in rows),len(rows),0,len(rows)),tuple(p for h,p in rows),'Beispiel','all')
        w.start_panel.hide()
        self.app.processEvents()
    def tearDown(self): fixture.UiTests.tearDown(self)

    def badge_rect(self, index, mode):
        w=self.window
        if not mode.startswith('tiles_'):
            from document_search.ui.kit.table import CELL_PADDING
            rect=w.table.visualRect(index)
            return QRect(rect.left()+CELL_PADDING,rect.center().y()-8,16,16)
        _,_,side,margin=w.tiles.view.itemDelegate().dimensions()
        rect=w.tiles.view.visualRect(index).adjusted(margin,margin,-margin,-margin)
        target=QRect(rect.center().x()-side//2,rect.top(),side,side)
        badge_side=16
        return QRect(target.right()-badge_side,target.bottom()-badge_side,badge_side,badge_side)

    def fractional_reference(self, image, rect, name):
        # Frozen user SVG, independently painted through Qt's fractional-DPR
        # path. A direct integer raster omits composite-icon resampling and
        # QListView's SmoothPixmapTransform, producing false pixel failures.
        dpr=image.devicePixelRatio()
        expected=QImage(image.size(),QImage.Format.Format_ARGB32_Premultiplied)
        expected.setDevicePixelRatio(dpr);expected.fill(Qt.GlobalColor.transparent)
        icon=QIcon(str(ROOT/'svg'/(name+'.svg')))
        painter=QPainter(expected)
        if not self.window.tiles.mode.startswith('tiles_'):
            native=icon.pixmap(QSize(16,16),dpr)
            QIcon(native).paint(painter,rect)
        else:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            icon.paint(painter,rect)
        painter.end()
        return expected

    def assert_rendered_badge(self, image, rect, name, background_image=None):
        dpr=image.devicePixelRatio()
        area=image.copy(QRect(round(rect.x()*dpr),round(rect.y()*dpr),round(rect.width()*dpr),round(rect.height()*dpr)))
        reference=QImage(str(ROOT/'png'/str(rect.width())/(name+'.png')))
        if dpr!=1 or reference.isNull():
            reference=raster(name,area.width())
        fractional=dpr!=round(dpr)
        backdrop=background_image.copy(QRect(round(rect.x()*dpr),round(rect.y()*dpr),area.width(),area.height())) if background_image is not None else None
        background=(255,255,255)
        if fractional:
            full=self.fractional_reference(image,rect,name)
            reference=full.copy(QRect(round(rect.x()*dpr),round(rect.y()*dpr),area.width(),area.height()))
        # Alternate rows, dark palettes and thumbnails have different bases.
        # Read only transparent reference pixels, never the glyph under test.
        backgrounds=Counter(area.pixelColor(x,y).getRgb()[:3]
            for x in range(area.width()) for y in range(area.height())
            if reference.pixelColor(x,y).alpha()==0)
        self.assertTrue(backgrounds)
        background=backgrounds.most_common(1)[0][0]
        equal=total=0
        for x in range(area.width()):
            for y in range(area.height()):
                expected=reference.pixelColor(x,y)
                if expected.alpha()>(40 if fractional else 160):
                    total+=1
                    actual=area.pixelColor(x,y)
                    alpha=expected.alpha()/255
                    base=backdrop.pixelColor(x,y).getRgb()[:3] if backdrop is not None else background
                    composited=tuple(round(c*alpha+b*(1-alpha)) for c,b in zip(expected.getRgb()[:3],base))
                    equal+=max(abs(a-b) for a,b in zip(composited,actual.getRgb()[:3]))<30
        self.assertGreater(total,3,name)
        self.assertGreaterEqual(equal/total,.85,(name,rect,equal,total))

    def test_all_five_badges_in_four_actual_views_and_unknown_has_no_badge(self):
        w=self.window
        from document_search.ui.results_model import PATH_ROLE
        for dark in (False, True):
            if dark:
                from PySide6.QtGui import QPalette
                from document_search.ui.theme import apply_theme
                palette=w.palette()
                for role in (QPalette.ColorRole.Window,QPalette.ColorRole.Base,QPalette.ColorRole.Button):
                    palette.setColor(role,QColor('#25282D'))
                for role in (QPalette.ColorRole.WindowText,QPalette.ColorRole.Text,QPalette.ColorRole.ButtonText):
                    palette.setColor(role,QColor('#F1F1F1'))
                w.setPalette(palette);apply_theme(w)
            for mode in ('compact','snippets','tiles_medium','tiles_large'):
                w.set_result_view(mode)
                self.app.processEvents();QTest.qWait(20)
                view=w.tiles.view if mode.startswith('tiles_') else w.table
                image=view.viewport().grab().toImage()
                if mode.startswith('tiles_'):
                    side=w.tiles.view.itemDelegate().dimensions()[2]
                    self.assertEqual(w.tiles.plain_icon(storage_rows()[0][0]).actualSize(QSize(side,side)),QSize(side,side))
                for row,name in enumerate(STATUSES):
                    index=w.proxy.index(row,0)
                    self.assertEqual(thumbnail_badge(index.data(Qt.ItemDataRole.UserRole),index.data(PATH_ROLE)),name)
                    self.assert_rendered_badge(image,self.badge_rect(index,mode),name)
                hit,path=storage_rows()[-1]
                self.assertEqual(thumbnail_badge(hit,path),'')
                self.assertEqual(result_icon_spec(hit,path)[1],'')

    def test_real_thumbnail_keeps_small_status_and_visible_image(self):
        w=self.window
        thumbnail=QImage(60,60,QImage.Format.Format_RGB32)
        thumbnail.fill(QColor('#607080'))
        for mode in ('tiles_medium','tiles_large'):
            w.set_result_view(mode);self.app.processEvents()
            with patch.object(w.tiles,'image',return_value=thumbnail):
                image=w.tiles.view.viewport().grab().toImage()
            for row,name in enumerate(STATUSES):
                rect=self.badge_rect(w.proxy.index(row,0),mode)
                self.assertLessEqual(rect.width(),16)
                self.assert_rendered_badge(image,rect,name)
            counts=colors(image)
            self.assertGreater(counts[(96,112,128,255)],10000)

    def test_legacy_box_or_people_badge_fails_actual_tile_pixels(self):
        w=self.window;w.set_result_view('tiles_medium');self.app.processEvents()
        original=storage_icons.draw_status_badge
        for kind in ('box','people'):
            def legacy(painter,rect,name):
                if name!='app_cache': return original(painter,rect,name)
                from PySide6.QtGui import QPen
                painter.save();painter.translate(rect.topLeft());painter.scale(rect.width()/14,rect.height()/14)
                painter.setPen(QPen(QColor('#246444' if kind=='box' else '#246794'),1))
                painter.setBrush(QColor('#D7EFDE' if kind=='box' else '#D5E8F5'))
                if kind=='box':
                    painter.drawRoundedRect(QRectF(2,4,10,8),1,1);painter.drawLine(2,7,12,7)
                else:
                    painter.drawEllipse(QRectF(2,2,4,4));painter.drawEllipse(QRectF(8,3,4,4))
                    painter.drawRoundedRect(QRectF(1,7,6,5),2,2);painter.drawRoundedRect(QRectF(7,8,6,4),2,2)
                painter.restore()
            with self.subTest(kind=kind), patch.object(storage_icons,'draw_status_badge',side_effect=legacy):
                image=w.tiles.view.viewport().grab().toImage()
                with self.assertRaises(AssertionError):
                    self.assert_rendered_badge(image,self.badge_rect(w.proxy.index(4,0),'tiles_medium'),'app_cache')

    def test_icon_cache_rebuilds_for_changed_monitor_pixel_ratio(self):
        w=self.window
        with patch.object(w,'devicePixelRatioF',return_value=1.0):
            first=w.model.file_icon(0)
        with patch.object(w,'devicePixelRatioF',return_value=2.0):
            second=w.model.file_icon(0)
        self.assertNotEqual(first.cacheKey(),second.cacheKey())
        with patch.object(w,'devicePixelRatioF',return_value=2.0):
            self.assertEqual(w.model.file_icon(0).cacheKey(),second.cacheKey())
        with patch.object(w.tiles.view,'devicePixelRatioF',return_value=1.0):
            first=w.tiles.plain_icon(storage_rows()[0][0])
        with patch.object(w.tiles.view,'devicePixelRatioF',return_value=2.0):
            second=w.tiles.plain_icon(storage_rows()[0][0])
        self.assertNotEqual(first.cacheKey(),second.cacheKey())

    def test_live_cache_route_update_changes_info_without_resetting_document(self):
        w=self.window;hit,path=storage_rows()[4]
        w.table.setCurrentIndex(w.proxy.index(4,0))
        w.preview.show_details(hit,path,'synthetic')
        def value():
            return next(w.preview.metadata.item(r,1).text() for r in range(w.preview.metadata.rowCount()) if w.preview.metadata.item(r,0).text()=='Verfügbarkeit')
        self.assertEqual(value(),'Zwischenspeicher')
        with patch.object(w.preview,'clear_document') as clear:
            w.files.update_path(hit,None)
            clear.assert_not_called()
        self.assertEqual(value(),'Nur online · kein lokaler Ordner zugeordnet')
        self.assertEqual(thumbnail_badge(*w.model.rows[4]),'online_cloud')

    def test_history_removal_revalidates_actual_cached_badge_and_metadata(self):
        from document_search.ui.download_history import DownloadHistory
        import threading
        w=self.window
        hit=replace(storage_rows()[4][0],size=4,modified='1')
        def load(target): target.write_bytes(b'data')
        store=w.service.storage()
        path=store.fetch(hit.source,hit.share_path,hit.name,hit.size,hit.modified,load,threading.Event())
        route=w.service.route(hit)
        w.model.clear();w.model.append_rows([(hit,route)])
        w.table.setCurrentIndex(w.proxy.index(0,0))
        w.preview.show_details(hit,route,'Beispiel')
        dialog=DownloadHistory(w,runtime=w._runtime,model=w.model,files=w.files,action=w.drive.action);dialog.show()
        self.wait(lambda: not w.jobs)
        self.assertEqual(len(dialog.rows),1)
        self.assertEqual(thumbnail_badge(*w.model.rows[0]),'app_cache')
        dialog.table.selectRow(0);dialog.remove()
        self.wait(lambda: not w.jobs and not dialog.rows and w.model.rows[0][1] is None)
        self.assertEqual(thumbnail_badge(*w.model.rows[0]),'online_cloud')
        values={w.preview.metadata.item(r,0).text():w.preview.metadata.item(r,1).text() for r in range(w.preview.metadata.rowCount())}
        self.assertEqual(values['Verfügbarkeit'],'Nur online · kein lokaler Ordner zugeordnet')
        self.assertEqual(values['Windows-Ordner'],'Nicht zugeordnet')
        self.assertFalse(path.exists())
        dialog.close()
