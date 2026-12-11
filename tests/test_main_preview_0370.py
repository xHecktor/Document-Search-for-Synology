import unittest
from types import SimpleNamespace
from tests.main_parts_fixture import part,composition
from document_search.ui.main.preview_control import PreviewController,PreviewControls

class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.part,self.parent=part(PreviewController,PreviewControls);self.addCleanup(self.parent.close)
    def test_stale_preview_is_not_shown(self):
        self.part.preview_state.preview_id=2
        self.assertTrue(self.part.completed(1,'preview',object()))
        self.part.controls.preview.show_preview.assert_not_called()
    def test_matching_preview_requires_the_same_file_identity(self):
        self.part.preview_state.preview_id=2;self.part.preview_state.preview_target=('universal','/synthetic/document.pdf','synthetic')
        self.part.services.activity=SimpleNamespace(record=lambda *a,**k:None)
        self.part.selected_requested.connect(lambda request:request.resolve((None,None)))
        self.part.completed(2,'preview',object())
        self.part.controls.preview.show_preview.assert_not_called()
        self.assertIsNone(self.part.preview_state.preview_id)
    def test_failed_document_is_shown_as_error(self):
        self.part.preview_state.preview_id=2
        self.assertTrue(self.part.failed(2,'preview','Synthetischer Fehler',False))
        self.part.controls.preview.show_message.assert_called_once_with('Synthetischer Fehler',state='fehler')
    def test_composition_connects_selection(self):
        window=composition(self)
        self.assertEqual(window.preview_control_part.selected(),window.selected())
