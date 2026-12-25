"""Read-only acceptance actions, confirmation boundaries and failure cleanup."""
import unittest
from unittest.mock import patch
from PySide6.QtCore import QTimer
from document_search.errors import ConfigurationError
from document_search.test_run import validate_plan
from document_search.ui.message_dialog import MessageDialog, StandardButton
from tests.test_test_run_extension import ExtendedUiTests, step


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
                step('result_filters',section='availability',values=[]),
                step('search_help',state='open'),step('search_help',state='close'),
                step('preview_layout',value='bottom',tab='information')])
        self.assertEqual(code,0,[(r['action'],r.get('error',{}).get('message')) for r in report['steps']]);save.assert_not_called()
        self.assertIn('rows',report['steps'][0]['values'])
        self.assertTrue(report['steps'][1]['values']['visible'])
        self.assertFalse(report['steps'][2]['values']['visible'])
        self.assertTrue(report['steps'][3]['values']['information_visible'])

    def test_surface_actions_open_cancel_and_measure_controls(self):
        from document_search.ui.settings_pages import PAGE_KEYS
        steps=[step('interface',area='main_window')]
        steps += [step('interface',area='settings',page=key) for key in PAGE_KEYS]
        steps += [step('interface',area='my_searches',tab=tab) for tab in ('saved','history')]
        steps += [step('interface',area='search_conditions')]
        with patch.object(self.window.settings_store,'save') as save:
            code,report=self.run_steps(steps)
        self.assertEqual(code,0,[(r['action'],r.get('error',{}).get('message')) for r in report['steps']]);save.assert_not_called()
        self.assertEqual(len(report['steps']),len(steps))
        for record in report['steps']:
            values=record['values']
            self.assertIn('controls',values)
            self.assertEqual(values['foreign_controls'],0,[(e['class_name'],e['name'],e['text']) for e in values['controls'] if not e['component']])

    def test_window_inspection_never_invokes_start_or_install(self):
        names=('ocr_language_models','ocr_languages','ocr_downloads','abbyy','pdf_check','licenses','nas_check','similar_terms','transfers','drive_mapping')
        with patch.object(self.window.settings_store,'save') as save,patch.object(self.window.tool_updates,'request') as request:
            code,report=self.run_steps([step('interface',area='check_windows',name=name,
                                             **({'placement_form': True} if name == 'ocr_downloads' else {}))
                                        for name in names])
        self.assertEqual(code,0,[(r['parameter'],r.get('error',{}).get('message')) for r in report['steps']])
        save.assert_not_called();request.assert_not_called()
        for record in report['steps']:
            values=record['values']
            self.assertIn('picture',values)
            self.assertEqual(values['foreign_controls'],0,[(e['class_name'],e['text']) for e in values['controls'] if not e['component']])
        filing = report['steps'][names.index('ocr_downloads')]['values']['placement_form']
        self.assertEqual(filing['options'], {mode: {'form_present': True,
                                                   'is_open': mode == 'adjacent', 'divider_lines': 0}
                                             for mode in ('replace', 'adjacent', 'subfolder', 'folder')})
        self.assertTrue(filing['folder_action_same_line'])
        self.assertTrue(filing['folder_structure_own_line'])

    def test_failed_surface_closes_its_windows_before_next_step(self):
        from document_search.test_run_kit_surface import KitSurfaceSteps
        def fail_picture(*args,**kwargs):raise RuntimeError('synthetic measuring error')
        with patch.object(KitSurfaceSteps,'surface_picture',new=fail_picture):
            code,report=self.run_steps([step('interface',area='settings',page='search'),step('window')],policy='continue')
        self.assertEqual(code,1)
        self.assertEqual(len(report['steps']),2)
        self.assertTrue(report['steps'][0]['values']['closed_after_error'])
        self.assertTrue(report['steps'][1]['ok'])
        self.assertFalse(any(w.isVisible() for w in self.runner.surface_dialogs))

    def test_message_dialog_confirmation_and_foreign_question(self):
        for title,allowed in [('Vorschauen laden',True),('Fremde Rückfrage',False)]:
            dialog=MessageDialog(self.window,title,'Synthetische Frage',StandardButton.Yes|StandardButton.No)
            # Exercise the same nested event loop used by production questions.
            from document_search.test_run import TestRun
            runner=TestRun(self.window,[step('preview_loading')],self.root/'question')
            runner.surface_dialogs=set();runner.active=step('preview_loading');runner.extra={};runner.dialog_error=None
            QTimer.singleShot(0,runner.handle_dialog)
            dialog.exec()
            self.assertEqual(dialog.chosen,StandardButton.Yes if allowed else StandardButton.No)
            self.assertEqual(runner.extra['dialogs'][0]['confirmed'],allowed)
            self.assertEqual(isinstance(runner.dialog_error,ConfigurationError),not allowed)
            dialog.deleteLater()

    def test_pdf_authorization_can_be_inspected_without_granting_permission(self):
        with patch.object(self.window.settings_store, 'save') as save:
            code, report = self.run_steps([step('interface', area='check_windows', name='pdf_share')])
        self.assertEqual(code, 0)
        self.assertTrue(report['steps'][0]['ok'])
        self.assertEqual(report['steps'][0]['values']['foreign_controls'], 0)
        save.assert_not_called()

    def test_office_sequence_and_dialog_actions_are_read_only(self):
        rows=self.add_hits(2,local=True);self.local_resolver(rows)
        with patch.object(self.window.settings_store,'save') as save:
            code,report=self.run_steps([step('office_sequence',names=[hit.name for hit,_ in rows],pause_ms=0),step('dialog',name='add_storage_location')])
        self.assertEqual(code,0,[(r['action'],r.get('error',{}).get('message')) for r in report['steps']]);save.assert_not_called()
        self.assertIn('files',report['steps'][0]['values'],list(report['steps'][0]['values']))
        self.assertEqual([row['name'] for row in report['steps'][0]['values']['files']],[hit.name for hit,_ in rows])
        self.assertIn('form',report['steps'][1]['values'])

    def test_drag_action_and_normal_close_report(self):
        self.window.resize(1200,800)
        code,report=self.run_steps([step('preview_layout',value='right'),step('drag_divider',divider='list_preview',pixel=-40,steps=3,pause_ms=0),step('end')])
        self.assertEqual(code,0,[(r['action'],r.get('error',{}).get('message')) for r in report['steps']])
        self.assertIn('splitter_drag',report['steps'][1]['values'])
        self.assertTrue(report['steps'][1]['values']['pictures'])
        self.assertIn('destroy_window',[r['step'] for r in report['steps'][2]['values']['close_step']])
        self.assertTrue(report['passed'])

    def test_validation_rejects_unbounded_drags_and_early_close(self):
        invalid=[step('drag_divider',divider='list_preview',pixel=20,steps=0),
            step('search_help',state='ja'),step('dialog',name='delete'),
            step('result_filters',section='source',values=['other']),
            step('preview_layout',value='bottom',tab='unknown')]
        for value in invalid:
            with self.subTest(value=value),self.assertRaises(ConfigurationError):validate_plan([value])
        with self.assertRaises(ConfigurationError):validate_plan([step('end'),step('window')])
        validate_plan([step('end')])


del ExtendedUiTests


class MeasurementTests(unittest.TestCase):
    def test_measurement_detects_overlapping_label_text(self):
        from PySide6.QtWidgets import QApplication, QWidget, QLabel
        from document_search.test_run_widgets import control_data
        app=QApplication.instance() or QApplication([])
        root=QWidget();root.resize(300,100)
        a=QLabel('Beschreibung des Speicherorts',root);a.setGeometry(0,0,260,28)
        b=QLabel('Zuerst einen Eintrag auswählen',root);b.setGeometry(0,0,260,28)
        root.show();app.processEvents()
        rows=control_data(root)['controls']
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[0]['overlap'],[1])
        self.assertEqual(rows[1]['overlap'],[0])
        b.move(0,40)
        self.assertTrue(all(not row['overlap'] for row in control_data(root)['controls']))
        root.close();root.deleteLater()

    def test_clipping_hides_offscreen_controls_and_redacts_secret_fields(self):
        from PySide6.QtWidgets import QApplication,QWidget,QPushButton,QLineEdit
        from document_search.ui.kit import TextField
        from document_search.test_run_widgets import control_data
        app=QApplication.instance() or QApplication([])
        root=QWidget();root.resize(120,80)
        field=TextField('synthetisch gesetzt',root);field.setEchoMode(QLineEdit.EchoMode.Password);field.setGeometry(40,0,140,28)
        outside=TextField('außerhalb',root);outside.setGeometry(200,40,120,28)
        foreign=QPushButton('Fremd',root);foreign.setGeometry(0,40,90,28)
        root.show();app.processEvents()
        values=control_data(root)
        self.assertEqual(len(values['controls']),2)
        secret=next(row for row in values['controls'] if row['class_name']=='TextField')
        self.assertTrue(secret['clipped']);self.assertEqual(secret['text'],'gesetzt ja')
        self.assertEqual(values['foreign_controls'],1)
        root.close();root.deleteLater()

    def test_composite_controls_are_measured_once_with_their_kit_identity(self):
        from PySide6.QtWidgets import QApplication,QWidget
        from document_search.ui.kit import SegmentedGroup,SplitButton
        from document_search.test_run_widgets import control_data
        app=QApplication.instance() or QApplication([])
        root=QWidget();root.resize(320,100)
        segments=SegmentedGroup([('A','a'),('B','b')],root)
        opening=SplitButton('file','Öffnen',parent=root);opening.move(0,40)
        root.show();app.processEvents()
        values=control_data(root)
        self.assertEqual(values['foreign_controls'],0)
        self.assertEqual({row['class_name'] for row in values['controls']},{'SegmentedGroup','SplitButton'})
        root.close();root.deleteLater()
