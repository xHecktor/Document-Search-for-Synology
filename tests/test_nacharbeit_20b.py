"""Regressions for the final review of 0.38.0."""
import unittest
import weakref
from PySide6.QtWidgets import QApplication


class WrapperLifetimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_language_wrappers_survive_until_the_native_model_reset_finishes(self):
        from document_search.ui.ocr_languages import OcrLanguages
        picker=OcrLanguages();self.addCleanup(picker.close)
        finalized=[];during_reset=[]
        count=picker.list.count()
        self.assertGreater(count,0)
        for index in range(count):
            weakref.finalize(picker.list.item(index),finalized.append,index)
        picker.list.model().modelReset.connect(lambda:during_reset.append(len(finalized)))
        picker.set_engine('tesseract')
        self.assertEqual(during_reset,[0], 'C++ clear must finish before Python item wrappers are released')
        self.assertEqual(len(finalized),count)

    def test_unchanged_languages_keep_items_and_restore_controls_after_abbyy(self):
        from document_search.ui.ocr_languages import OcrLanguages
        picker=OcrLanguages();self.addCleanup(picker.close)
        resets=[];picker.list.model().modelReset.connect(lambda:resets.append(True))
        first=picker.list.item(0);picker.refresh()
        self.assertFalse(resets);self.assertIs(picker.list.item(0),first)
        picker.button.setChecked(True)
        picker.set_engine('abbyy');self.assertTrue(picker.button.isHidden())
        picker.set_engine('auto')
        self.assertFalse(picker.button.isHidden());self.assertFalse(picker.manage.isHidden())
        self.assertFalse(picker.list.isHidden());self.assertIn('Nur installierte Sprachen',picker.hint.text())
        self.assertFalse(resets)

    def test_thread_cleanup_never_hashes_the_destroying_wrapper(self):
        import sys
        from unittest.mock import patch
        from PySide6.QtCore import QThread,QObject,Slot,QEvent
        from document_search.ui.workers import retire_thread,_retiring_threads
        destroying={'started':False};exceptions=[]
        class Thread(QThread):
            def run(self):pass
            def __hash__(self):
                if destroying['started']:raise RuntimeError('Destroyed wrapper accessed')
                return super().__hash__()
        class Receiver(QObject):
            @Slot()
            def finished(self):retire_thread(self.sender())
        receiver=Receiver();thread=Thread(receiver)
        thread.destroyed.connect(lambda:destroying.update(started=True))
        thread.finished.connect(receiver.finished)
        self.addCleanup(_retiring_threads.clear)
        with patch.object(sys,'excepthook',side_effect=lambda *error:exceptions.append(error)):
            thread.start();self.assertTrue(thread.wait(3000));self.app.processEvents()
            self.app.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        self.assertTrue(destroying['started'])
        self.assertEqual(exceptions,[])
        self.assertFalse(_retiring_threads)


class WordFormsFinalReviewTests(unittest.TestCase):
    def test_suffix_stems_common_er_plurals_and_both_bank_plurals(self):
        from document_search.search.related_terms import word_forms
        expected={
            'Garten':('Gärten','Gaerten'),'Kind':('Kinder',),
            'Bank':('Banken','Bänke','Baenke'),'Müller':('Mueller',),
            'Vater':('Väter','Vaeter'),'Mantel':('Mäntel','Maentel'),
            'Bild':('Bilder',),'Buch':('Bücher','Buecher'),'Feld':('Felder',),
            'Geld':('Gelder',),'Land':('Länder','Laender'),
            'Haus':('Häuser','Haeuser'),'Mueller':(),
            'Strasse':('Strassen',),'Konto':('Konten','Kontos'),
            'Datei':('Dateien',),'Vertrag':('Verträge','Vertraege'),
            'Rechnung':('Rechnungen',),'Kündigung':('Kündigungen','Kuendigungen','Kuendigung'),
            'Impfung':('Impfungen',),'Versicherung':('Versicherungen',),
            'Arbeitsvertrag':('Arbeitsverträge','Arbeitsvertraege'),
            'Brief':('Briefe',),'Lehrerin':('Lehrerinnen',),
            'Ergebnis':('Ergebnisse',),'Thema':('Themen','Themas'),
        }
        for word,forms in expected.items():
            with self.subTest(word=word):self.assertEqual(word_forms(word),forms)
        for word in ('Lehrer','Titel','Schlüssel'):
            with self.subTest(word=word):
                self.assertTrue(all(not form.endswith(('ern','eln','enen')) for form in word_forms(word)))


class ConnectionNoticeAlignmentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_text_is_above_the_button_and_both_are_centered_in_the_notice(self):
        from tests.main_parts_fixture import composition
        from PySide6.QtCore import QPoint
        window=composition(self)
        for width,height in ((900,700),(1280,800),(1600,1000)):
            with self.subTest(size=(width,height)):
                window.resize(width,height);window.set_connection_status('Nicht angemeldet')
                self.app.processEvents()
                notice=window.connection_notice;viewport=notice.empty
                label=window.empty_notice;button=window.reconnect_button
                self.assertTrue(label.isVisible());self.assertTrue(button.isVisible())
                text_center=label.mapTo(viewport,label.rect().center())
                button_center=button.mapTo(viewport,button.rect().center())
                self.assertAlmostEqual(text_center.x(),button_center.x(),delta=2)
                self.assertAlmostEqual(text_center.x(),viewport.rect().center().x(),delta=2)
                text_bottom=label.mapTo(viewport,QPoint(0,label.height())).y()
                button_top=button.mapTo(viewport,QPoint()).y()
                self.assertLess(text_bottom,button_top)
                group_top=notice.empty.symbol.mapTo(viewport,QPoint()).y()
                group_bottom=button.mapTo(viewport,QPoint(0,button.height())).y()
                self.assertAlmostEqual((group_top+group_bottom)/2,viewport.rect().center().y(),delta=3)
