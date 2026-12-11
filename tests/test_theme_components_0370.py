"""Shared action, form, state and translation behavior, with ordinary Qt widgets."""
import tempfile
import unittest
from pathlib import Path
from PySide6.QtCore import Qt,QSettings
from PySide6.QtWidgets import QApplication,QWidget,QVBoxLayout,QPushButton,QLineEdit
from PySide6.QtTest import QTest
from document_search.i18n import using_language
from document_search.ui.theme import (ButtonRow,Section,Segmented,Splitter,StatusDot,
    apply_application_style,apply_theme,set_enabled,set_property)

from document_search.ui.kit import Form

class ComponentsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([]);apply_application_style(cls.app)
    def setUp(self):
        self.window=QWidget();self.window.resize(900,500);self.layout=QVBoxLayout(self.window)
        self.addCleanup(self.window.close)
    def show(self):
        apply_theme(self.window);self.window.show();self.app.processEvents();QTest.qWait(5)
    def test_action_buttons_keep_their_natural_width_and_one_primary(self):
        primary=QPushButton('Übernehmen');secondary=QPushButton('Prüfen')
        row=ButtonRow(primary,secondary=(secondary,));self.layout.addWidget(row);self.show()
        self.assertLess(primary.width(),self.window.width()*.6)
        self.assertLess(secondary.width(),self.window.width()*.6)
        self.assertTrue(primary.property('primary'));self.assertFalse(secondary.property('primary'))
    def test_one_reason_is_shown_and_changes_with_the_first_disabled_button(self):
        first=QPushButton('Prüfen');second=QPushButton('Übernehmen')
        row=ButtonRow(second,secondary=(first,));self.layout.addWidget(row)
        set_enabled(first,False,'Zuerst Dateien wählen.');set_enabled(second,False,'Zuerst prüfen.')
        self.show();self.assertEqual(row.reason.text(),'Zuerst Dateien wählen.')
        self.assertNotIn(' · ',row.reason.text());self.assertIn('Zuerst Dateien',first.toolTip())
        set_enabled(first,True);self.app.processEvents();self.assertEqual(row.reason.text(),'Zuerst prüfen.')
        set_enabled(second,True);self.assertTrue(row.reason.isHidden())
    def test_hiding_a_field_also_hides_its_label(self):
        form=Form();field=QLineEdit();entry=form.add_row('Zwei-Faktor-Anmeldung',field)
        self.layout.addWidget(form);self.show()
        entry.set_visible(False);self.app.processEvents();self.assertTrue(entry.label.isHidden());self.assertTrue(field.isHidden())
        entry.set_visible(True);self.app.processEvents();self.assertFalse(entry.label.isHidden())
    def test_segments_emit_only_a_real_change_and_remain_exclusive(self):
        segmented=Segmented((('In dieser App','internal'),('Extern','external')))
        changes=[];segmented.currentIndexChanged.connect(changes.append)
        segmented.setCurrentIndex(1);segmented.setCurrentIndex(1)
        self.assertEqual(changes,[1]);self.assertEqual(segmented.currentData(),'external')
        self.assertEqual(sum(button.isChecked() for button in segmented.buttons),1)
    def test_splitter_restores_its_own_key(self):
        with tempfile.TemporaryDirectory() as folder:
            settings=QSettings(str(Path(folder)/'layout.ini'),QSettings.Format.IniFormat)
            split=Splitter('synthetic/preview',settings=settings)
            split.addWidget(QWidget());split.addWidget(QWidget());self.layout.addWidget(split);self.show()
            split.setSizes([250,600]);split.splitterMoved.emit(250,1)
            saved=settings.value('splitters/synthetic/preview');self.assertTrue(saved)
            other=Splitter('synthetic/preview',settings=settings)
            other.addWidget(QWidget());other.addWidget(QWidget());self.layout.addWidget(other);other.show()
            self.app.processEvents();self.assertTrue(other._restored)
            self.assertEqual(other.sizes()[0]*sum(split.sizes())//max(1,sum(other.sizes())),split.sizes()[0])
    def test_status_always_has_a_word_and_dynamic_state_is_repolished(self):
        dot=StatusDot('neutral','Vorhanden');self.layout.addWidget(dot);self.show()
        self.assertEqual(dot.text(),'Vorhanden');self.assertEqual(dot.accessibleName(),'Vorhanden')
        set_property(dot,'uiRole','ready');self.assertEqual(dot.property('uiRole'),'ready')
    def test_standard_input_context_menu_is_german(self):
        with using_language(self.app, 'de'):
            edit=QLineEdit(self.window);edit.setText('Synthetisch');edit.selectAll()
            menu=edit.createStandardContextMenu();self.addCleanup(menu.deleteLater)
            self.assertTrue(any('Kopieren' in action.text() for action in menu.actions()))
    def test_section_has_an_action_header_and_an_independent_body(self):
        action=QPushButton('CSV exportieren');section=Section('Prüfergebnisse',actions=(action,),collapsible=True)
        section.content.addWidget(QLineEdit());self.layout.addWidget(section);self.show()
        self.assertTrue(any(section.heading_actions.itemAt(i).widget() is action for i in range(section.heading_actions.count())))
        section.set_expanded(False);self.assertTrue(section.body.isHidden())
    def test_saved_sizes_do_not_override_the_chosen_orientation(self):
        with tempfile.TemporaryDirectory() as folder:
            settings=QSettings(str(Path(folder)/'layout.ini'),QSettings.Format.IniFormat)
            old=Splitter('synthetic/orientation',orientation=Qt.Orientation.Vertical,settings=settings)
            old.addWidget(QWidget());old.addWidget(QWidget());old.setSizes([200,300])
            settings.setValue(old.key,old.saveState())
            new=Splitter('synthetic/orientation',orientation=Qt.Orientation.Horizontal,settings=settings)
            new.addWidget(QWidget());new.addWidget(QWidget());self.layout.addWidget(new);self.show()
            self.assertEqual(new.orientation(),Qt.Orientation.Horizontal)
