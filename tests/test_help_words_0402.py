import unittest
from document_search.ui.search_help import ROWS,SLOW_ROWS
class HelpWords0402(unittest.TestCase):
    def test_reference_words(self):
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
        self.assertEqual({r[0]:(r[1],r[2]) for r in ROWS},expected)
        self.assertTrue(all(note=='sehr langsam, meist ohne Antwort' for pattern,meaning,note in SLOW_ROWS))
