"""Baukasten für Entwurf 0452g: EmptyState mit Folgeangebot (Frage, Knopf, Anmerkung)."""
import unittest

from PySide6.QtWidgets import QApplication

from document_search.ui import kit


def setUpModule():
    global app
    app = QApplication.instance() or QApplication([])


class FollowupTests(unittest.TestCase):
    def test_order_and_visibility(self):
        state = kit.EmptyState('Keine Treffer', 'Keine Dokumente gefunden.')
        state.resize(600, 400)
        state.show()
        self.assertFalse(state.question.isVisible())
        self.assertFalse(state.note.isVisible())
        button = kit.Button('Nach „Reifen Lager“ suchen', primary=True)
        state.set_followup('Meinten Sie „Reifen Lager“?', button, 'Oder einzeln über die Wörter in der Zeile.')
        app.processEvents()
        layout = state.layout()
        order = [layout.itemAt(i).widget() for i in range(layout.count()) if layout.itemAt(i).widget() is not None]
        self.assertLess(order.index(state.title), order.index(state.question))
        self.assertLess(order.index(state.question), order.index(button))
        self.assertLess(order.index(button), order.index(state.note))
        self.assertTrue(state.question.isVisible() and button.isVisible() and state.note.isVisible())
        self.assertGreater(state.question.font().pointSizeF(), state.note.font().pointSizeF() - 0.01)

    def test_order_after_foreign_insert(self):
        """Die Anwendung fügt eigene Knöpfe in die Spalte ein (workspace_view.py); Reihenfolge bleibt."""
        state = kit.EmptyState('Keine Treffer', 'Keine Dokumente gefunden.')
        foreign = kit.Button('Erneut verbinden')
        state.layout().insertWidget(4, foreign)
        button = kit.Button('dingue', primary=True)
        state.set_followup('Meinten Sie', button, 'Oder einzeln über die Wörter in der Zeile.')
        layout = state.layout()
        order = [layout.itemAt(i).widget() for i in range(layout.count()) if layout.itemAt(i).widget() is not None]
        self.assertLess(order.index(state.question), order.index(button))
        self.assertLess(order.index(button), order.index(state.note))

    def test_replace_and_clear(self):
        state = kit.EmptyState('Keine Treffer')
        first = kit.Button('A')
        second = kit.Button('B')
        state.set_followup('Frage?', first)
        state.set_followup('Frage?', second)
        layout = state.layout()
        widgets = [layout.itemAt(i).widget() for i in range(layout.count())]
        self.assertNotIn(first, widgets)
        self.assertIn(second, widgets)
        state.set_followup()
        widgets = [layout.itemAt(i).widget() for i in range(layout.count())]
        self.assertNotIn(second, widgets)
        self.assertFalse(state.question.isVisibleTo(state))
        self.assertFalse(state.note.isVisibleTo(state))


if __name__ == '__main__':
    unittest.main()
