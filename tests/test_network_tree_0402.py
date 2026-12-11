import unittest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication,QSplitter
from PySide6.QtTest import QTest
from document_search.testlauf_storage_surface import tree_geometry
from document_search.ui.mapping_dialog import MappingDialog
from document_search.ui.kit import KitDelegate,STATE_ROLE
from tests import test_network_dialog_0400 as fixtures
from document_search.drive.windows_shares import Connection,WindowsShareError
class Tree0402(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    dialog=fixtures.NetworkDialogTests.dialog
    def test_direct_and_inherited_connection_marks(self):
        settings,backend,dialog=self.dialog();dialog.tree.add_path('/music/Child')
        dialog.present([Connection(r'\\nas.invalid\music','U:','synthetic')])
        self.assertIsInstance(dialog.tree.itemDelegateForColumn(1),KitDelegate)
        root=dialog.tree.find_path('/music');child=dialog.tree.find_path('/music/Child')
        self.assertEqual(root.data(1,STATE_ROLE),'ready');self.assertTrue(root.font(0).bold())
        self.assertEqual(child.text(1),'über U:');self.assertIsNone(child.data(1,STATE_ROLE));self.assertFalse(child.font(0).bold())
        self.assertTrue(dialog.change_button.isHidden())
        dialog.tree.select_path('/music/Child');self.assertFalse(dialog.disconnect_button.isEnabled())
    def test_letterless_and_offline_and_error(self):
        settings,backend,dialog=self.dialog()
        # Teil M4: nur der Weg, kein Benutzername (Entwurf 0451d).
        dialog.present([Connection(r'\\nas.invalid\music','','synthetic')]);self.assertEqual(dialog.tree.find_path('/music').text(1),'ohne Laufwerk')
        self.assertNotIn('synthetic',dialog.tree.find_path('/music').toolTip(1))
        # Runde nach 0460g (5b): „nicht verbunden“ nach dem Neustart warnt nicht; erst ein gescheitertes Verbinden.
        from document_search.drive import share_autoconnect
        share_autoconnect.reset();self.addCleanup(share_autoconnect.reset)
        dialog.present([Connection(r'\\nas.invalid\music','U:',remembered=True,connected=False)])
        self.assertTrue(dialog.change_button.isHidden());self.assertTrue(dialog.notice.isHidden())
        self.assertEqual(dialog.status.word.text(),'In Windows: nicht verbunden (U:)')
        share_autoconnect.record_failure(r'\\nas.invalid\music','U:',WindowsShareError(53),source='start')
        dialog.present([Connection(r'\\nas.invalid\music','U:',remembered=True,connected=False)])
        self.assertFalse(dialog.change_button.isHidden());self.assertIn('Windows erreicht',dialog.notice.text.text())
        self.assertEqual(dialog.status.word.text(),'In Windows: nicht erreichbar (U:)')
        self.assertIn('fehlgeschlagen: Netzwerkpfad nicht gefunden',dialog.status.detail.text())
        dialog.present([]);dialog.show_error(WindowsShareError(53));self.assertEqual(dialog.status.word.text(),'In Windows: nicht verbunden');self.assertEqual(dialog.status.detail.text(),'Fehler 53')
        dialog.address.setCurrentText('192.0.2.9');self.assertTrue(dialog.address_note.isHidden())
    def test_both_dialogs_size_state_to_contents_and_tree_fills_splitter(self):
        settings,backend,network=self.dialog()
        mapping=MappingDialog(settings,'/music');self.addCleanup(mapping.close)
        for dialog in (mapping,network):
            with self.subTest(dialog=type(dialog).__name__):
                dialog.finish_contents();self.app.processEvents()
                dialog.tree.add_path('/music/Synthetischer langer Ordnername')
                dialog.tree.select_path('/music/Synthetischer langer Ordnername')
                # Hold the injected inventory fixed during the geometry assertions.
                for name in ('probe_timer','check_timer'):
                    timer=dialog.__dict__.get(name)
                    if timer:timer.stop()
                dialog.tree.present_connections([Connection(r'\\nas.invalid\music')])
                dialog.resize(1600,650);dialog.show();QTest.qWait(20)
                split=dialog.findChild(QSplitter);split.setSizes([800,800]);QTest.qWait(20)
                before=tree_geometry(dialog.tree)
                self.assertTrue(all(row['vollstaendig_lesbar'] for row in before['spalten']),before)
                self.assertFalse(before['waagerechte_bildlaufleiste'],before)
                self.assertGreater(before['spalten'][0]['breite'],200)
                sizes=split.sizes();split.setSizes([sizes[0]+100,sizes[1]-100]);QTest.qWait(20)
                after=tree_geometry(dialog.tree)
                self.assertGreater(after['spalten'][0]['breite'],before['spalten'][0]['breite'])
                self.assertEqual(after['spalten'][1]['breite'],before['spalten'][1]['breite'])
                dialog.tree.present_connections([]);QTest.qWait(20)
                self.assertLess(dialog.tree.columnWidth(1),before['spalten'][1]['breite'])
                dialog.hide()
