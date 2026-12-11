"""21i: field removal, debounce, byte migration and related-section visibility."""
import unittest
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from document_search.ui.result_filter_panel import ResultFilterPanel
from document_search.search.result_filters import ResultFilters


class Filters0399Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_removal_unchecks_previously_typed_ending_and_debounces(self):
        panel=ResultFilterPanel(None);events=[];panel.changed.connect(events.append)
        panel.extensions.setText('pdf, doc');self.assertEqual(events,[])
        QTest.qWait(450);self.assertEqual(panel.values().extensions,'doc, pdf')
        panel.extension_counts={'pdf':1,'doc':1}
        panel.sync_list(panel.extension_choices,panel.extension_counts,('pdf','doc'),'extension')
        panel.extensions.setText('doc');QTest.qWait(450)
        self.assertEqual(panel.values().extensions,'doc')
        panel.extensions.clear();QTest.qWait(450);self.assertEqual(panel.values().extensions,'')
    def test_legacy_kib_loads_and_new_saves_bytes(self):
        old=ResultFilters.from_dict({'min_kb':1536,'max_kb':2048})
        self.assertEqual(old.min_bytes,1572864);self.assertEqual(old.max_bytes,2097152)
        self.assertNotIn('min_kb',old.to_dict())
        panel=ResultFilterPanel(None);panel.restore(old)
        self.assertEqual(panel.values().min_bytes,old.min_bytes)
        panel.min_bytes.amount.setValue(1.5);self.assertEqual(panel.values().min_bytes,1_500_000)
        from types import SimpleNamespace
        self.assertFalse(panel.values().matches(SimpleNamespace(size=1_499_999),None))
    def test_related_terms_section_is_gone_from_the_sidebar(self):
        # Teil M2 (Entwurf suchwoerter-0452): die Begriffe stehen im Menü je Wort.
        panel=ResultFilterPanel(None);panel.show();panel.related_panel.present_disabled()
        self.assertFalse(panel.related_section.isVisibleTo(panel))
        panel.related_panel.present([],{});self.assertFalse(panel.related_section.isVisibleTo(panel));panel.close()
