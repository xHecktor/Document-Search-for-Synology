"""Read-only acceptance actions, confirmation boundaries and failure cleanup."""
import unittest
from unittest.mock import patch
from PySide6.QtCore import QTimer
from document_search.errors import ConfigurationError
from document_search.testlauf import validate_plan
from document_search.ui.message_dialog import MessageDialog, StandardButton
from tests.test_testlauf_erweiterung import ExtendedUiTests, step


class InspectionTests(unittest.TestCase):
    setUpClass=classmethod(ExtendedUiTests.setUpClass.__func__)
    setUp=ExtendedUiTests.setUp
    _fixture_teardown=ExtendedUiTests.tearDown
    def tearDown(self):
        from PySide6.QtCore import QCoreApplication,QEvent
        self._fixture_teardown()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        import gc
        gc.collect()
    run_steps=ExtendedUiTests.run_steps
    add_hits=ExtendedUiTests.add_hits
    local_resolver=ExtendedUiTests.local_resolver
    def test_actions_measure_filters_help_and_layout_without_saving(self):
        self.add_hits()
        with patch.object(self.window.settings_store,'save') as save:
            code,report=self.run_steps([
                step('trefferfilter',abschnitt='verfuegbarkeit',werte=[]),
                step('suchhilfe',zustand='oeffnen'),step('suchhilfe',zustand='schliessen'),
                step('vorschau_layout',wert='unten',reiter='informationen')])
        self.assertEqual(code,0,[(r['aktion'],r.get('fehler',{}).get('meldung')) for r in report['schritte']]);save.assert_not_called()
        self.assertIn('zeilen',report['schritte'][0]['messwerte'])
        self.assertTrue(report['schritte'][1]['messwerte']['sichtbar'])
        self.assertFalse(report['schritte'][2]['messwerte']['sichtbar'])
        self.assertTrue(report['schritte'][3]['messwerte']['informationen_sichtbar'])

    def test_surface_actions_open_cancel_and_measure_controls(self):
        from document_search.ui.settings_pages import PAGE_KEYS
        steps=[step('oberflaeche',bereich='hauptfenster')]
        steps += [step('oberflaeche',bereich='einstellungen',seite=key) for key in PAGE_KEYS]
        steps += [step('oberflaeche',bereich='meine_suchen',reiter=tab) for tab in ('gespeichert','verlauf')]
        steps += [step('oberflaeche',bereich='suchbedingungen')]
        with patch.object(self.window.settings_store,'save') as save:
            code,report=self.run_steps(steps)
        self.assertEqual(code,0,[(r['aktion'],r.get('fehler',{}).get('meldung')) for r in report['schritte']]);save.assert_not_called()
        self.assertEqual(len(report['schritte']),len(steps))
        for record in report['schritte']:
            values=record['messwerte']
            self.assertIn('bedienelemente',values)
            self.assertEqual(values['fremde_bedienelemente'],0,[(e['klasse'],e['name'],e['text']) for e in values['bedienelemente'] if not e['baustein']])

    def test_window_inspection_never_invokes_start_or_install(self):
        names=('ocr_sprachmodelle','ocr_sprachen','ocr_ablage','abbyy','pdf_pruefung','lizenzen','nas_pruefung','aehnliche_begriffe','uebertragungen','laufwerkszuordnung')
        with patch.object(self.window.settings_store,'save') as save,patch.object(self.window.tool_updates,'request') as request:
            code,report=self.run_steps([step('oberflaeche',bereich='fenster_pruefen',name=name,
                                             **({'ablageformular': True} if name == 'ocr_ablage' else {}))
                                        for name in names])
        self.assertEqual(code,0,[(r['parameter'],r.get('fehler',{}).get('meldung')) for r in report['schritte']])
        save.assert_not_called();request.assert_not_called()
        for record in report['schritte']:
            values=record['messwerte']
            self.assertIn('bild',values)
            self.assertEqual(values['fremde_bedienelemente'],0,[(e['klasse'],e['text']) for e in values['bedienelemente'] if not e['baustein']])
        filing = report['schritte'][names.index('ocr_ablage')]['messwerte']['ablageformular']
        self.assertEqual(filing['optionen'], {mode: {'formular_vorhanden': True,
                                                   'offen': mode == 'adjacent', 'trennlinien': 0}
                                             for mode in ('replace', 'adjacent', 'subfolder', 'folder')})
        self.assertTrue(filing['ordneraktion_gleiche_zeile'])
        self.assertTrue(filing['ordnerstruktur_eigene_zeile'])

    def test_failed_surface_closes_its_windows_before_next_step(self):
        from document_search.testlauf_kit_surface import KitSurfaceSteps
        def fail_picture(*args,**kwargs):raise RuntimeError('synthetic measuring error')
        with patch.object(KitSurfaceSteps,'surface_picture',new=fail_picture):
            code,report=self.run_steps([step('oberflaeche',bereich='einstellungen',seite='search'),step('fenster')],policy='weiter')
        self.assertEqual(code,1)
        self.assertEqual(len(report['schritte']),2)
        self.assertTrue(report['schritte'][0]['messwerte']['geschlossen_nach_fehler'])
        self.assertTrue(report['schritte'][1]['ok'])
        self.assertFalse(any(w.isVisible() for w in self.runner.surface_dialogs))

    def test_message_dialog_confirmation_and_foreign_question(self):
        for title,allowed in [('Vorschauen laden',True),('Fremde Rückfrage',False)]:
            dialog=MessageDialog(self.window,title,'Synthetische Frage',StandardButton.Yes|StandardButton.No)
            # Exercise the same nested event loop used by production questions.
            from document_search.testlauf import Testlauf
            runner=Testlauf(self.window,[step('vorschau_laden')],self.root/'question')
            runner.surface_dialogs=set();runner.active=step('vorschau_laden');runner.extra={};runner.dialog_error=None
            QTimer.singleShot(0,runner.handle_dialog)
            dialog.exec()
            self.assertEqual(dialog.chosen,StandardButton.Yes if allowed else StandardButton.No)
            self.assertEqual(runner.extra['dialoge'][0]['bestaetigt'],allowed)
            self.assertEqual(isinstance(runner.dialog_error,ConfigurationError),not allowed)
            dialog.deleteLater()

    def test_pdf_authorization_can_be_inspected_without_granting_permission(self):
        with patch.object(self.window.settings_store, 'save') as save:
            code, report = self.run_steps([step('oberflaeche', bereich='fenster_pruefen', name='pdf_freigabe')])
        self.assertEqual(code, 0)
        self.assertTrue(report['schritte'][0]['ok'])
        self.assertEqual(report['schritte'][0]['messwerte']['fremde_bedienelemente'], 0)
        save.assert_not_called()

    def test_office_sequence_and_dialog_actions_are_read_only(self):
        rows=self.add_hits(2,local=True);self.local_resolver(rows)
        with patch.object(self.window.settings_store,'save') as save:
            code,report=self.run_steps([step('office_folge',namen=[hit.name for hit,_ in rows],pause_ms=0),step('dialog',name='speicherort_hinzufuegen')])
        self.assertEqual(code,0,[(r['aktion'],r.get('fehler',{}).get('meldung')) for r in report['schritte']]);save.assert_not_called()
        self.assertIn('dateien',report['schritte'][0]['messwerte'],list(report['schritte'][0]['messwerte']))
        self.assertEqual([row['name'] for row in report['schritte'][0]['messwerte']['dateien']],[hit.name for hit,_ in rows])
        self.assertIn('formular',report['schritte'][1]['messwerte'])

    def test_drag_action_and_normal_close_report(self):
        self.window.resize(1200,800)
        code,report=self.run_steps([step('vorschau_layout',wert='rechts'),step('trennleiste_ziehen',trennleiste='liste_vorschau',pixel=-40,schritte=3,pause_ms=0),step('beenden')])
        self.assertEqual(code,0,[(r['aktion'],r.get('fehler',{}).get('meldung')) for r in report['schritte']])
        self.assertIn('splitter_drag',report['schritte'][1]['messwerte'])
        self.assertTrue(report['schritte'][1]['messwerte']['bilder'])
        self.assertIn('destroy_window',[r['step'] for r in report['schritte'][2]['messwerte']['close_step']])
        self.assertTrue(report['bestanden'])

    def test_validation_rejects_unbounded_drags_and_early_close(self):
        invalid=[step('trennleiste_ziehen',trennleiste='liste_vorschau',pixel=20,schritte=0),
            step('suchhilfe',zustand='ja'),step('dialog',name='loeschen'),
            step('trefferfilter',abschnitt='quelle',werte=['unbekannt']),
            step('vorschau_layout',wert='unten',reiter='unbekannt')]
        for value in invalid:
            with self.subTest(value=value),self.assertRaises(ConfigurationError):validate_plan([value])
        with self.assertRaises(ConfigurationError):validate_plan([step('beenden'),step('fenster')])
        validate_plan([step('beenden')])


del ExtendedUiTests


class MeasurementTests(unittest.TestCase):
    def test_measurement_detects_overlapping_label_text(self):
        from PySide6.QtWidgets import QApplication, QWidget, QLabel
        from document_search.testlauf_widgets import control_data
        app=QApplication.instance() or QApplication([])
        root=QWidget();root.resize(300,100)
        a=QLabel('Beschreibung des Speicherorts',root);a.setGeometry(0,0,260,28)
        b=QLabel('Zuerst einen Eintrag auswählen',root);b.setGeometry(0,0,260,28)
        root.show();app.processEvents()
        rows=control_data(root)['bedienelemente']
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[0]['ueberlappung'],[1])
        self.assertEqual(rows[1]['ueberlappung'],[0])
        b.move(0,40)
        self.assertTrue(all(not row['ueberlappung'] for row in control_data(root)['bedienelemente']))
        root.close();root.deleteLater()

    def test_clipping_hides_offscreen_controls_and_redacts_secret_fields(self):
        from PySide6.QtWidgets import QApplication,QWidget,QPushButton,QLineEdit
        from document_search.ui.kit import TextField
        from document_search.testlauf_widgets import control_data
        app=QApplication.instance() or QApplication([])
        root=QWidget();root.resize(120,80)
        field=TextField('synthetisch gesetzt',root);field.setEchoMode(QLineEdit.EchoMode.Password);field.setGeometry(40,0,140,28)
        outside=TextField('außerhalb',root);outside.setGeometry(200,40,120,28)
        foreign=QPushButton('Fremd',root);foreign.setGeometry(0,40,90,28)
        root.show();app.processEvents()
        values=control_data(root)
        self.assertEqual(len(values['bedienelemente']),2)
        secret=next(row for row in values['bedienelemente'] if row['klasse']=='TextField')
        self.assertTrue(secret['abgeschnitten']);self.assertEqual(secret['text'],'gesetzt ja')
        self.assertEqual(values['fremde_bedienelemente'],1)
        root.close();root.deleteLater()

    def test_composite_controls_are_measured_once_with_their_kit_identity(self):
        from PySide6.QtWidgets import QApplication,QWidget
        from document_search.ui.kit import SegmentedGroup,SplitButton
        from document_search.testlauf_widgets import control_data
        app=QApplication.instance() or QApplication([])
        root=QWidget();root.resize(320,100)
        segments=SegmentedGroup([('A','a'),('B','b')],root)
        opening=SplitButton('file','Öffnen',parent=root);opening.move(0,40)
        root.show();app.processEvents()
        values=control_data(root)
        self.assertEqual(values['fremde_bedienelemente'],0)
        self.assertEqual({row['klasse'] for row in values['bedienelemente']},{'SegmentedGroup','SplitButton'})
        root.close();root.deleteLater()
