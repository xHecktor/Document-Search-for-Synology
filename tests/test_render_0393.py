"""Rendering invariants with generated PDFs and pixel-exact synthetic tiles."""
import tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QRect,QRectF,QPointF,QSize,QBuffer,QByteArray,QIODevice,Qt
from PySide6.QtGui import QImage,QPainter
from PySide6.QtPdf import QPdfDocument,QPdfDocumentRenderOptions
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from document_search.ui.pdf_viewer import PdfViewer
from document_search.ui.render_diagnostics import aligned
from tests.test_pdf_viewer import pages_pdf

class RenderTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def view(self):
  document=QPdfDocument();buffer=QBuffer();buffer.setData(QByteArray(pages_pdf([['Synthetic clipping test']*20])));buffer.open(QIODevice.OpenModeFlag.ReadOnly);document.load(buffer)
  view=PdfViewer();view._test_resources=(document,buffer);view.setDocument(document);view.document_changed();view.resize(2560,1440);view.show();view.setZoomFactor(2)
  self.addCleanup(lambda:(view.prepare_close(),view.close(),document.close()));return view
 def wait(self,predicate,limit=2):
  deadline=time.monotonic()+limit
  while not predicate() and time.monotonic()<deadline:self.app.processEvents();QTest.qWait(5)
  self.assertTrue(predicate())
 def test_target_survives_missing_overview_and_cache_pressure(self):
  view=self.view();view.CACHE_BYTES=32*1024*1024;image=QImage(512,512,QImage.Format.Format_RGB32);image.fill(Qt.GlobalColor.white)
  for page in range(32):view.store_image((view.generation,900+page,2048,2048,0,0),image.copy())
  self.wait(lambda:bool(view.diagnostic_snapshot()['tiles']) and all(tile['state']=='ziel' for tile in view.diagnostic_snapshot()['tiles']),.5)
  targets={key for key in view.cache if key[4]>=0 and key[1]==0};self.assertTrue(targets)
  for key in list(view.cache):
   if key[4]==-1:view.remove_cached(key)
  self.assertTrue(targets<=set(view.cache));self.assertTrue(all(tile['state']=='ziel' for tile in view.diagnostic_snapshot()['tiles']))
 def test_first_overview_is_visible_before_another_render_callback(self):
  view=self.view();self.app.processEvents();view.cache.clear();view.cache_bytes=0;view.pending.clear();key=view.overview_key(0)
  with patch.object(view,'request_image'):
   view.viewport().repaint();self.assertFalse(any(view.last_frame_pages.values()))
   image=QImage(key[2],key[3],QImage.Format.Format_RGB32);image.fill(Qt.GlobalColor.blue);view.pending[987654]=key;view.pending_started[987654]=time.perf_counter()
   view.page_rendered(0,image.size(),image,QPdfDocumentRenderOptions(),987654)
   self.assertTrue(view.last_frame_pages[0])
   self.assertEqual(view.viewport().grab().toImage().pixelColor(view.viewport().rect().center()),Qt.GlobalColor.blue)
 def test_failed_initial_overview_releases_the_target_request(self):
  view=self.view();key=view.overview_key(0);view.pending.clear();view._initial_image_ready=False;view.pending[98765]=key
  view.page_rendered(0,QSize(),QImage(),QPdfDocumentRenderOptions(),98765)
  with patch.object(view.renderer,'requestPage',return_value=654321):view.request_image((view.generation,0,100,100,0,0),QRect(0,0,100,100))
  self.assertIn(654321,view.pending)
 def test_scaled_clip_is_exact_pixel_region(self):
  view=self.view();doc=view.document;size=QSize(1587,2245);clip=QRect(512,512,512,512)
  options=QPdfDocumentRenderOptions();options.setRenderFlags(QPdfDocumentRenderOptions.RenderFlag.ForceHalftone);whole=doc.render(0,size,options)
  view.pending[98765]=(view.generation,0,size.width(),size.height(),-3,-3);view.pending_started[98765]=time.perf_counter()
  view.page_rendered(0,size,whole,options,98765);part=view.cache[(view.generation,0,size.width(),size.height(),1,1)].copy();part.setDevicePixelRatio(1)
  reference=QImage(whole.size(),QImage.Format.Format_RGB32);reference.fill(Qt.GlobalColor.white)
  painter=QPainter(reference);painter.drawImage(0,0,whole);painter.end()
  self.assertEqual(part.size(),clip.size());self.assertEqual(part,reference.copy(clip));self.assertFalse(part.hasAlphaChannel())
 def test_physical_grid_is_not_interpolated_at_four_dprs(self):
  view=PdfViewer();self.addCleanup(view.close);view.pages=[QRectF(0,0,32,32)];view.page_sizes=[QSize(32,32)];view._visible_pages={0}
  for dpr in (1,1.25,1.5,2):
   target=aligned(QRectF(.13,.19,32,32),dpr);size=round(32*dpr);source=QImage(size,size,QImage.Format.Format_RGB32);source.fill(Qt.GlobalColor.white)
   for x in range(0,size,2):
    for y in range(size):source.setPixelColor(x,y,Qt.GlobalColor.black)
   source.setDevicePixelRatio(dpr);view.cache.clear();view.cache[(view.generation,0,size,size,0,0)]=source
   canvas=QImage(size,size,QImage.Format.Format_RGB32);canvas.setDevicePixelRatio(dpr);canvas.fill(Qt.GlobalColor.red);painter=QPainter(canvas)
   try:view.paint_page_image(painter,0,target,QRectF(0,0,32,32),dpr)
   finally:painter.end()
   self.assertEqual(canvas,source,f'DPR {dpr}')
 def test_expired_request_is_removed_and_can_be_retried(self):
  view=self.view();key=(view.generation,0,100,100,0,0);view.pending[123456]=key;view.pending_started[123456]=time.perf_counter()-6
  view.expire_requests();self.assertNotIn(123456,view.pending);self.assertNotIn(123456,view.pending_started)
  view.request_image(key,QRect(0,0,100,100));self.assertIn((*key[:4],-3,-3),view.pending.values())
 def test_countercheck_and_png_export(self):
  view=self.view();view.whole_page_render=True;view.viewport().update();self.wait(lambda:any(key[4]==-2 for key in view.cache))
  with tempfile.TemporaryDirectory() as folder:
   paths=view.save_render_diagnostics(folder);self.assertGreater(len(paths),1);self.assertTrue(all(path.exists() for path in paths));self.assertTrue((Path(folder)/'renderdiagnose.json').exists())

if __name__=='__main__':unittest.main()
