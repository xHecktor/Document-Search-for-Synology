import unittest
from unittest.mock import Mock
from tests.main_parts_fixture import part,composition
from document_search.ui.main.results import ResultsController,ResultsControls

class ResultsTests(unittest.TestCase):
    def setUp(self):
        self.part,self.parent=part(ResultsController,ResultsControls);self.addCleanup(self.parent.close)
    def test_empty_selection_does_not_open_a_file(self):
        self.part.controls.table.selectionModel.return_value.selectedRows.return_value=[]
        self.part.services.files=Mock()
        self.part.open_selected()
        self.part.services.files.act.assert_not_called()
    def test_information_uses_an_explicit_signal_instead_of_parent_attributes(self):
        self.part.controls.table.selectionModel.return_value.selectedRows.return_value=[]
        calls=[];self.part.show_details_requested.connect(lambda request:(calls.append(True),request.resolve(None)))
        self.part.file_commands.information()
        self.assertEqual(calls,[True])
        self.part.controls.preview_button.setChecked.assert_called_once_with(True)
    def test_composition_opens_the_shared_details_view(self):
        window=composition(self);window.file_commands.information()
        self.assertTrue(window.preview.details_button.isChecked())

    def test_active_audit_is_not_interrupted_or_replaced(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from document_search.search.models import SearchHit
        from document_search.drive.paths import ResolvedPath
        active=object();dialog=SimpleNamespace(worker=active,accept_files=Mock())
        self.part.dialogs.pdf_audit_dialog=dialog
        hit=SearchHit('Synthetisch.pdf','/Synthetisch/Synthetisch.pdf','',False,extension='pdf')
        with patch.object(self.part,'selected_rows',return_value=((hit,ResolvedPath('C:/Synthetisch/a.pdf',True)),)):
            self.part.ocr_selected()
        dialog.accept_files.assert_not_called()
        self.assertIs(dialog.worker,active)
        self.assertIn('already running',self.part.controls.status.text())
