"""Geometry and strict plan validation using only synthetic controls."""
import unittest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication,QWidget,QVBoxLayout,QLabel
from document_search.ui.kit import Button,ScrollPane
from document_search.testlauf_geometry import geometry_data,assert_opening
from document_search.testlauf import validate_plan
from document_search.errors import ConfigurationError


class WindowSizeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_clipped_label_and_overlapping_siblings_are_reported(self):
        root=QWidget();self.addCleanup(root.close);root.resize(400,250)
        label=QLabel('A long synthetic description',root);label.setGeometry(10,10,30,25)
        button=Button('Synthetic');button.setParent(root);button.setGeometry(20,10,100,28)
        root.show();self.app.processEvents();data=geometry_data(root)
        self.assertTrue(data['text_gekuerzt']);self.assertTrue(any('ueberdeckt_von' in row for row in data['abgeschnitten']))
    def test_rich_text_is_measured_without_counting_markup(self):
        root=QWidget();self.addCleanup(root.close);root.resize(400,250)
        label=QLabel('<b>Long synthetic rich text</b>',root);label.setTextFormat(Qt.TextFormat.RichText);label.setGeometry(10,10,25,25)
        root.show();self.app.processEvents();self.assertTrue(geometry_data(root)['text_gekuerzt'])

    def test_regular_scroll_content_remains_reachable(self):
        root=QWidget();self.addCleanup(root.close);layout=QVBoxLayout(root);body=QWidget();box=QVBoxLayout(body)
        for _ in range(20):box.addWidget(Button('Synthetic'))
        layout.addWidget(ScrollPane(body,horizontal=True));root.resize(400,250);root.show();self.app.processEvents()
        data=geometry_data(root);self.assertFalse(data['abgeschnitten'])
    def test_mapping_keeps_size_through_three_folder_selections(self):
        from document_search.ui.dialogs import SettingsDialog
        from document_search.ui.mapping_dialog import MappingDialog
        from document_search.config.settings import Config
        settings=SettingsDialog(Config());self.addCleanup(settings.close)
        dialog=MappingDialog(settings);self.addCleanup(dialog.close)
        items=[dialog.tree.add_path('/Synthetisch/'+name) for name in ('Eins','Zwei','Drei')]
        dialog.show();self.app.processEvents();original=dialog.size()
        for item in items:
            dialog.tree.setCurrentItem(item);dialog.set_note('Synthetischer Hinweis '*25);self.app.processEvents()
            self.assertEqual(dialog.size(),original)
        self.assertEqual(dialog._open_measurement.sizes,[])

    def test_size_action_records_every_combination_and_restores_size(self):
        from document_search.testlauf_geometry import WindowSizeSteps
        from PySide6.QtTest import QTest
        root=QWidget();self.addCleanup(root.close);root.jobs={};root.resize(500,350)
        QVBoxLayout(root).addWidget(Button('Synthetisch'));original=root.size()
        class Runner(WindowSizeSteps):
            def __init__(self):self.window=root;self.extra={};self.surface_dialogs=set();self.pictures=[]
            def wait_for(self,callback,timeout):self.callback=callback
            def surface_picture(self,dialog,name,suffix):self.pictures.append(suffix);return name+suffix+'.png'
        runner=Runner();runner.window_size_step(dict(fenster='hauptfenster',breiten=[700,600],hoehen=[500,400],maximiert=True))
        complete=False
        for _ in range(100):
            QTest.qWait(5)
            if runner.callback():complete=True;break
        self.assertTrue(complete);self.assertEqual(len(runner.extra['groessen']),5)
        self.assertEqual(len(set(runner.pictures)),5);self.assertEqual(root.size(),original)

    def test_limits_and_size_arrays_are_strict(self):
        good=dict(aktion='fenstergroesse',fenster='einstellungen',seite='processing',breiten=[1200,640],hoehen=[800,560])
        validate_plan(dict(version=1,schritte=[good]))
        for key,value in [('breiten',[True]),('breiten',[]),('breiten',[640,640]),('hoehen',[100]),('seite','missing'),('maximiert','ja')]:
            with self.subTest(key=key,value=value),self.assertRaises(ConfigurationError):validate_plan(dict(version=1,schritte=[dict(good,**{key:value})]))
        for value in (True,0,-1,'300'):
            with self.assertRaises(ConfigurationError):validate_plan(dict(version=1,schritte=[dict(aktion='oberflaeche',bereich='einstellungen',seite='processing',hoechstens_ms=value)]))
        with self.assertRaisesRegex(AssertionError,'synthetic.*301'):
            assert_opening(dict(oeffnen_ms=301),'synthetic',dict(hoechstens_ms=300))


if __name__=='__main__':unittest.main()
