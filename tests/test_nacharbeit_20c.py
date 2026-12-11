"""Safe orthography and explicit ownership at the Qt/Python boundary."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
from PySide6.QtWidgets import QApplication,QMainWindow,QWidget,QVBoxLayout,QBoxLayout,QPushButton,QLabel
from shiboken6 import createdByPython,isValid,delete


class LayoutLifetimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])

    def test_theme_and_capture_guard_never_read_qt_internal_layout_items(self):
        from document_search.ui.theme import apply_theme
        from scripts.layout_capture_guard import verify_layout
        window=QMainWindow();self.addCleanup(window.close)
        body=QWidget();window.setCentralWidget(body);layout=QVBoxLayout(body);layout.addWidget(QPushButton('Aktion'))
        window.statusBar().addPermanentWidget(QPushButton('Status'))
        window.resize(800,600)
        original=QBoxLayout.itemAt
        def item_at(owner,*args):
            self.assertTrue(createdByPython(owner),'Qt owns and may recreate this private layout')
            return original(owner,*args)
        with patch.object(QBoxLayout,'itemAt',item_at):
            apply_theme(window);window.show();self.app.processEvents();verify_layout(window)
        self.assertTrue(getattr(layout,'_button_reason',False))

    def test_destroying_flow_releases_items_and_preserves_widget_owner(self):
        from document_search.ui.flow_layout import FlowLayout
        owner=QWidget();self.addCleanup(owner.close);flow=FlowLayout(owner)
        widget=QLabel('test');flow.addWidget(widget);item=flow.itemAt(0)
        import gc,weakref
        reference=weakref.ref(flow);delete(flow)
        # The item remains Python-owned until its owning layout wrapper dies.
        del flow;gc.collect()
        self.assertIsNone(reference())
        self.assertFalse(isValid(item),'The Python item must be released with its owning wrapper')
        self.assertTrue(isValid(widget));self.assertIs(widget.parentWidget(),owner)


class ScenarioIdleTests(unittest.TestCase):
    def test_a_file_action_is_not_idle_until_its_final_release_callback(self):
        from document_search.testlauf import Testlauf
        window=SimpleNamespace(jobs={},loading=False,prefetch_pending=False,
            filter_timer=Mock(isActive=Mock(return_value=False)),drive=SimpleNamespace(running=False),
            batch=SimpleNamespace(active=False),tiles=SimpleNamespace(jobs={}),
            files=SimpleNamespace(confirming={},pending_actions={'previous action':object()}),
            transfers=SimpleNamespace(busy=False))
        runner=SimpleNamespace(window=window)
        self.assertFalse(Testlauf.idle(runner))
        window.files.pending_actions.clear();self.assertTrue(Testlauf.idle(runner))


class DetachedItemTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])

    def test_widget_item_is_deleted_while_its_widget_can_be_reused(self):
        from document_search.ui.layout_items import take_widget
        owner=QWidget();self.addCleanup(owner.close);layout=QVBoxLayout(owner);widget=QLabel('reused');layout.addWidget(widget)
        item=layout.itemAt(0)
        self.assertIs(take_widget(layout,0),widget)
        self.assertFalse(isValid(item));self.assertTrue(isValid(widget));self.assertIs(widget.parentWidget(),owner)
        layout.addWidget(widget);self.assertEqual(layout.count(),1)

    def test_taken_form_items_are_deleted_and_discarded_label_is_deferred(self):
        from PySide6.QtWidgets import QLineEdit
        from document_search.ui.kit import Form
        from PySide6.QtCore import QEvent
        from document_search.ui.layout_items import take_form_widgets
        owner=QWidget();self.addCleanup(owner.close);layout=QVBoxLayout(owner);form=Form();layout.addWidget(form);field=QLineEdit();entry=form.add_row('Discarded label',field)
        label=entry.label;items=[form.grid.itemAtPosition(0,0),form.grid.itemAtPosition(0,1)]
        self.assertEqual(take_form_widgets(form,field,discard_label=True),(None,field))
        self.assertTrue(all(not isValid(item) for item in items));self.assertTrue(isValid(label));self.assertTrue(isValid(field))
        self.app.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        self.assertFalse(isValid(label));self.assertTrue(isValid(field))

    def test_nested_layout_is_disposed_and_widgets_receive_deferred_deletion(self):
        from PySide6.QtWidgets import QHBoxLayout
        from PySide6.QtCore import QEvent
        from document_search.ui.layout_items import clear_layout
        owner=QWidget();self.addCleanup(owner.close);outer=QVBoxLayout(owner);inner=QHBoxLayout();outer.addLayout(inner)
        widget=QLabel('discarded');inner.addWidget(widget);item=inner.itemAt(0);outer.addStretch(1);spacer=outer.itemAt(1)
        clear_layout(outer)
        self.assertEqual(outer.count(),0);self.assertFalse(isValid(inner));self.assertFalse(isValid(item));self.assertFalse(isValid(spacer))
        self.assertTrue(isValid(widget));self.app.sendPostedEvents(None,QEvent.Type.DeferredDelete);self.assertFalse(isValid(widget))


class SafeSpellingTests(unittest.TestCase):
    def dictionary(self,text):
        from pathlib import Path
        from document_search.search.related_terms import Thesaurus
        dictionary=Thesaurus(Path('/not-installed/synthetic-20c.txt'))
        dictionary.lookup=dictionary.parse(text)
        return dictionary

    def test_reverse_spelling_requires_the_exact_dictionary_word(self):
        from document_search.search.related_terms import spelling_forms
        dictionary=self.dictionary('Müller;Straße;Kündigung')
        for source,target in (('Mueller','Müller'),('Strasse','Straße'),('Kuendigung','Kündigung')):
            with self.subTest(source=source):
                self.assertEqual(spelling_forms(source),())
                self.assertEqual(spelling_forms(source,dictionary=dictionary),(target,))
        ascii_only=self.dictionary('Mueller;Strasse;Kuendigung')
        for word in ('Mueller','Strasse','Kuendigung'):
            self.assertEqual(spelling_forms(word,dictionary=ascii_only),())

    def test_real_digraphs_are_not_replaced_without_dictionary_evidence(self):
        from document_search.search.related_terms import spelling_forms
        dictionary=self.dictionary('Müller;Straße;Kündigung')
        for word in ('Steuerbescheinigung','Feuer','Bauer','Mauer','Quelle','Aktuell','Israel','Michael','Poet','Neues','Abenteuer'):
            with self.subTest(word=word):
                self.assertEqual(spelling_forms(word),())
                self.assertEqual(spelling_forms(word,dictionary=dictionary),())

    def test_forward_spelling_is_always_available_and_uses_title_case(self):
        from document_search.search.related_terms import spelling_forms,word_forms
        dictionary=self.dictionary('Müller;Straße;Kündigung')
        for source,target in (('Äpfel','Aepfel'),('Ärger','Aerger'),('Öl','Oel'),('Über','Ueber'),('Straße','Strasse')):
            for loaded in (None,dictionary):
                self.assertIn(target,spelling_forms(source,dictionary=loaded))
        self.assertEqual(word_forms('Steuerbescheinigung'),('Steuerbescheinigungen',))
        self.assertEqual(word_forms('Kündigung'),('Kündigungen','Kuendigungen','Kuendigung'))
        self.assertEqual(word_forms('Kündigung',dictionary=dictionary),('Kuendigung',))


class ConservativePluralTests(unittest.TestCase):
    dictionary=SafeSpellingTests.dictionary
    def test_new_review_words_without_and_with_a_minimal_dictionary(self):
        from document_search.search.related_terms import word_forms
        dictionary=self.dictionary('Müller;Straße;Kündigung')
        expected={'Steuerbescheinigung':('Steuerbescheinigungen',),'Quelle':('Quellen',),
                  'Hund':('Hunde',),'Tag':('Tage',)}
        empty=('Feuer','Bauer','Mauer','Aktuell','Israel','Michael','Poet','Neues','Abenteuer','Wagen','Lehrer','Zimmer')
        for word in empty:expected[word]=()
        for word,forms in expected.items():
            with self.subTest(word=word):
                self.assertEqual(word_forms(word),forms)
                self.assertEqual(word_forms(word,dictionary=dictionary),())

    def test_known_umlaut_plurals_and_ascii_spellings(self):
        from document_search.search.related_terms import word_forms
        expected={'Haus':'Häuser','Buch':'Bücher','Land':'Länder','Stadt':'Städte','Nacht':'Nächte',
                  'Garten':'Gärten','Vater':'Väter','Mantel':'Mäntel','Apfel':'Äpfel','Vertrag':'Verträge',
                  'Bach':'Bäche','Baum':'Bäume','Fuß':'Füße','Hand':'Hände','Kopf':'Köpfe',
                  'Wand':'Wände','Wort':'Wörter','Zahn':'Zähne'}
        dictionary=self.dictionary(';'.join(expected.values()))
        for word,plural in expected.items():
            for loaded in (None,dictionary):
                with self.subTest(word=word,loaded=loaded is not None):
                    forms=word_forms(word,dictionary=loaded)
                    self.assertEqual(forms[0],plural);self.assertLessEqual(len(forms),3)
        self.assertEqual(word_forms('Bank'),('Banken','Bänke','Baenke'))

    def test_attested_plural_patterns_exclude_different_words(self):
        from document_search.search.related_terms import word_forms
        dictionary=self.dictionary('Bande;Bände;Bänder;Banden;Hunde;Tage;Wägen;Körbe;Straße;Straßen;Urlauber;Rechnungen')
        self.assertEqual(word_forms('Band',dictionary=dictionary),('Bande','Bände','Bänder'))
        self.assertEqual(word_forms('Urlaub', dictionary=dictionary), ())
        self.assertEqual(word_forms('Rechnung', dictionary=dictionary), ('Rechnungen',))
        self.assertEqual(word_forms('Hund',dictionary=dictionary),('Hunde',))
        self.assertEqual(word_forms('Tag',dictionary=dictionary),('Tage',))
        self.assertEqual(word_forms('Wagen',dictionary=dictionary),('Wägen','Waegen'))
        self.assertEqual(word_forms('Korb',dictionary=dictionary),('Körbe','Koerbe'))
        self.assertEqual(word_forms('Strasse',dictionary=dictionary),('Straßen','Strassen','Straße'))


class WordFormsAcceptanceTableTests(unittest.TestCase):
    def test_all_review_words_with_and_without_the_documented_dictionary(self):
        import json
        from pathlib import Path
        from document_search.search.related_terms import Thesaurus,word_forms
        fixture=json.loads((Path(__file__).parent/'fixtures/word_forms_20c.json').read_text(encoding='utf-8'))
        dictionary=Thesaurus(Path('/not-installed/synthetic-20c-full.txt'))
        dictionary.lookup=dictionary.parse(';'.join(fixture['dictionary_words']))
        for case in fixture['cases']:
            for column,loaded in (('without_dictionary',None),('with_dictionary',dictionary)):
                with self.subTest(word=case['word'],mode=column):
                    self.assertEqual(list(word_forms(case['word'],dictionary=loaded)),case[column])


class ImmediateWorkerCompletionTests(unittest.TestCase):
    def test_completion_release_is_connected_before_a_fast_pool_starts(self):
        import threading
        from document_search.ui.drive_controller import DriveController
        from document_search.ui.workers import TaskSignals
        task=SimpleNamespace(signals=TaskSignals(),cancelled=threading.Event())
        window=SimpleNamespace(closing=False,update_load_controls=Mock())
        controller=SimpleNamespace(window=window,spawn=Mock(return_value=task),action_failed=Mock())
        class ImmediatePool:
            def start(self,task):task.signals.finished.emit(17)
        released=Mock()
        self.assertIs(DriveController.action(controller,'synthetic',Mock(),Mock(),pool=ImmediatePool(),finished=released),task)
        released.assert_called_once_with()
