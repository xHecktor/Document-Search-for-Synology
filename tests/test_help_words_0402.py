import unittest
from PySide6.QtWidgets import QApplication
from document_search import i18n
from document_search.ui.search_help import rows,slow_rows
class HelpWords0402(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_english_source_words(self):
        self.assertEqual(rows()[0][:3],('invoice electricity','both words','space means “and”'))
        self.assertTrue(all(row[2]=='very slow, usually without an answer' for row in slow_rows()))
    def test_reference_words(self):
        # The German help keeps its words (task 43 D1: German stays word for word the same).
        expected={
            'Rechnung Strom':('beide Wörter','Leerzeichen bedeutet „und“'),
            'ODER(Rechnung; Quittung)':('eines von beiden',''),
            'NICHT(Entwurf)':('ohne dieses Wort',''),
            'UND(Strom; Gas)':('alle davon','wie Leerzeichen'),
            '"Vertrag Miete"':('Wörter genau in dieser Reihenfolge','ein Datum darin bleibt Text'),
            'E-Mail':('Bindestrich verbindet','wirkt wie eine Phrase'),
            'Rechn*':('Wortanfang',''),
            'Mai?':('ein Zeichen am Ende',''),
        }
        with i18n.using_language(self.app,'de'):
            self.assertEqual({r[0]:(r[1],r[2]) for r in rows()},expected)
            self.assertTrue(all(row[2]=='sehr langsam, meist ohne Antwort' for row in slow_rows()))
