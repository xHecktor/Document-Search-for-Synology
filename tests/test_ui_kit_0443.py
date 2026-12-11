"""Baukasten: menu_row für Infozeilen in Menüs (Vorarbeit Auftrag 42 Nachtrag 4, Punkt 14)."""
import os
import unittest
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication, QMenu

from document_search.ui import kit
from document_search.ui.kit import tokens


class MenuRowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def menu(self):
        menu = QMenu()
        line = kit.StatusLine('ready', 'nas.example:5001', '· Heimnetz')
        hint = kit.Hint('Grenzen für das Heimnetz: Online-Vorschau bis 20 MB, Öffnen ohne Rückfrage bis 100 MB')
        kit.menu_row(menu, line)
        kit.menu_row(menu, hint)
        menu.addAction('Verbindung konfigurieren …')
        menu.popup(menu.pos())
        QApplication.processEvents()
        return menu, line, hint

    def test_menu_at_least_info_width(self):
        menu, _, _ = self.menu()
        self.assertGreaterEqual(menu.width(), tokens.MENU_INFO_WIDTH)
        menu.close()

    def test_status_detail_not_elided(self):
        menu, line, _ = self.menu()
        needed = line.detail.fontMetrics().horizontalAdvance(line.detail.text())
        self.assertGreaterEqual(line.detail.width(), needed)
        menu.close()

    def test_hint_wraps_at_info_width_with_full_height(self):
        menu, _, hint = self.menu()
        inner = tokens.MENU_INFO_WIDTH - 2 * tokens.SPACE_M
        self.assertEqual(hint.width(), inner)
        self.assertGreaterEqual(hint.height(), hint.heightForWidth(inner))
        self.assertLessEqual(hint.height(), 3 * hint.fontMetrics().lineSpacing() + 2 * tokens.SPACE_XS)
        menu.close()

    def test_icon_label_inside_status_line_keeps_natural_width(self):
        from PySide6.QtGui import QPixmap
        menu = QMenu()
        line = kit.StatusLine('ready', 'Erika', '· angemeldet')
        icon = kit.Hint(parent=line)
        pixmap = QPixmap(10, 10)
        icon.setPixmap(pixmap)
        line.layout().insertWidget(0, icon)
        kit.menu_row(menu, line)
        menu.popup(menu.pos())
        QApplication.processEvents()
        self.assertLess(icon.width(), 40)
        self.assertLess(line.word.x(), 60)
        menu.close()

    def test_returns_action_in_menu(self):
        menu = QMenu()
        action = kit.menu_row(menu, kit.Hint('Info'))
        self.assertIn(action, menu.actions())


def tearDownModule():
    # Eigene Fenster schließen, damit nachfolgende Module im selben Prozess
    # (Testlauf-Prüfung „Fremde Fenster“) sie nicht sehen.
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is not None:
        for widget in app.topLevelWidgets():
            widget.close()
            widget.deleteLater()
        app.processEvents()


if __name__ == '__main__':
    unittest.main()
