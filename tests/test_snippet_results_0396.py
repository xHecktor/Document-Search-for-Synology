"""N1: test the exact marked parts painted by the existing result delegate."""
import unittest
from PySide6.QtGui import QFont,QFontMetrics
from PySide6.QtWidgets import QApplication
from document_search.search.highlights import START,END,plain_snippet
from document_search.ui.result_delegate import snippet_lines


class ResultSnippetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_both_server_markers_are_plain_and_highlighted(self):
        for raw in (f'Synthetic {START}marked word{END} end','Synthetic <em>marked word</em> end'):
            with self.subTest(raw=raw):
                lines=snippet_lines(raw,QFont('DejaVu Sans',9),800)
                self.assertEqual(''.join(part for line in lines for part,_ in line),plain_snippet(raw))
                self.assertEqual([part for line in lines for part,marked in line if marked],['marked word'])
                self.assertNotIn(START,str(lines));self.assertNotIn(END,str(lines));self.assertNotIn('<em>',str(lines))
    def test_two_line_wrap_and_ellipsis_measure_bold_text(self):
        font=QFont('DejaVu Sans',14);bold=QFont(font);bold.setWeight(QFont.Weight.DemiBold)
        raw='... Synthetic <em>WWW marked words WWW</em> '+('synthetic context '*25)
        for width in (100,160,240):
            lines=snippet_lines(raw,font,width)
            self.assertEqual(len(lines),2)
            self.assertTrue(lines[0][0][0].startswith('…'));self.assertTrue(lines[-1][-1][0].endswith('…'))
            self.assertTrue(any(marked for line in lines for _,marked in line))
            for line in lines:self.assertLessEqual(sum(QFontMetrics(bold if marked else font).horizontalAdvance(part) for part,marked in line),width)
    def test_cut_prefix_is_marked_and_distant_match_remains_visible(self):
        lines=snippet_lines('Synthetic context '*40+START+'Synthetic match'+END+' tail',QFont('DejaVu Sans',9),240)
        self.assertLessEqual(len(lines),2);self.assertTrue(lines[0][0][0].startswith('…'))
        self.assertIn('Synthetic match',''.join(part for line in lines for part,marked in line if marked))
    def test_untrusted_markup_never_becomes_painted_markup(self):
        lines=snippet_lines('<a href="file:///synthetic">Synthetic</a> <em>&lt;safe&gt;</em>',QFont('DejaVu Sans',9),800)
        self.assertEqual(lines,((('Synthetic ',False),('<safe>',True)),))
    def test_astral_unicode_keeps_native_layout_offsets_and_mark_boundaries(self):
        font = QFont('DejaVu Sans', 9)
        lines = snippet_lines('Synthetic 😀 <em>marked 😀 word</em> tail', font, 800)
        self.assertEqual(lines, ((('Synthetic 😀 ', False), ('marked 😀 word', True), (' tail', False)),))
        prefix = '😀 ' * 6
        marked = 'marked😀'
        raw = prefix + f'<em>{marked}</em>'
        # Keep the prefix eligible for display while forcing a line break
        # regardless of the platform's fallback emoji font.
        bold = QFont(font)
        bold.setWeight(QFont.Weight.DemiBold)
        width = max(QFontMetrics(font).horizontalAdvance(prefix),
                    QFontMetrics(bold).horizontalAdvance(marked)) + 2
        lines = snippet_lines(raw, font, width, max_lines=4)
        self.assertGreater(len(lines),1)
        self.assertEqual(''.join(part for line in lines for part,_ in line).replace(' ',''),plain_snippet(raw).replace(' ',''))
        self.assertEqual(''.join(part for line in lines for part,marked in line if marked),'marked😀')
    def test_live_result_view_has_space_for_name_and_two_snippet_lines(self):
        from tests.main_parts_fixture import composition
        window=composition(self);window.set_result_view('snippets');self.app.processEvents()
        self.assertEqual(window.table.itemDelegateForColumn(0).max_lines,2)
        self.assertGreaterEqual(window.table.verticalHeader().defaultSectionSize(),window.table.fontMetrics().lineSpacing()*3+12)
