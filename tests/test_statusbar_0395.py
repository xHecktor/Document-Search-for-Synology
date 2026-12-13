import unittest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication
from document_search.ui.kit import AccountButton,Button,StatusButton,tokens
class StatusbarTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_controls_are_28_px_centred_in_32_px_bar_in_both_themes(self):
  from tests.test_ui import UiTests
  from document_search.ui.theme import apply_theme
  from document_search.ui.kit import set_theme
  f=UiTests();f.app=self.app;f.setUp();self.addCleanup(f.tearDown);w=f.window;w.resize(1680,1000)
  for theme in ('light','dark'):
   set_theme(w,theme);apply_theme(w);w.set_connection_status('connected')
   for _ in range(5):self.app.processEvents()
   bar=w.statusBar();self.assertEqual(bar.height(),32)
   account=w.account_controls.button
   self.assertIsInstance(account,AccountButton);self.assertTrue(w.connection_button.isHidden())
   marker=account.grab().toImage();color=tokens.account_color(account,account.account).rgb()
   self.assertGreater(sum(marker.pixelColor(x,y).rgb()==color for x in range(marker.width()) for y in range(marker.height())),4)
   w.search_bar.sync_control_sizes();self.assertTrue(w.chip_bar.title.isHidden())
   for control in (w.result_status.details_button,w.transfers.button,account):
    self.assertIsInstance(control,(Button,StatusButton));self.assertEqual(control.height(),28)
    top=control.mapTo(bar,QPoint()).y();bottom=bar.height()-top-control.height();self.assertLessEqual(abs(top-bottom),1,(theme,control.text(),top,bottom))
