"""Runde A, Punkt 7a (0500b Schritt 1): Gruppen im Abschnitt „Photos“ entstehen erst beim Aufklappen."""
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication


class LazyPhotoGroupsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def panel(self, settings=None):
        from document_search.ui.result_filter_panel import ResultFilterPanel

        panel = ResultFilterPanel(None, layout_settings=settings)
        self.addCleanup(panel.deleteLater)
        return panel

    def hits(self):
        from document_search.search.facets import counts
        from document_search.search.models import SearchHit

        hits = [SearchHit(f'Foto {index}.jpg', f'/photo/Foto {index}.jpg', '', False, 'jpg', from_photos=True,
                          photo_people=(person,), photo_tags=('Urlaub',))
                for index, person in enumerate(('Mara', 'Tom', 'Mara'))]
        return tuple((hit, None) for hit in hits), counts

    def test_groups_are_built_on_first_expand(self):
        panel = self.panel()
        self.assertIsNone(panel.photo_groups)
        self.assertEqual(panel.photo_facets, {})
        rows, counts = self.hits()
        panel.set_facets(counts(rows, panel.current))
        panel.set_photos_present(True, len(rows))
        self.assertIsNone(panel.photo_groups, 'Treffer allein bauen die Gruppen nicht.')
        panel.photos_section.set_expanded(True)
        QApplication.processEvents()
        self.assertIsNotNone(panel.photo_groups)
        group, choices = panel.photo_facets['photo_people']
        self.assertEqual(group.count.text(), '2')
        self.assertEqual(sorted(choices.checkboxes), ['Mara', 'Tom'])

    def test_photo_filters_survive_until_the_groups_exist(self):
        panel = self.panel()
        panel.restore(replace(panel.current, photo_people=('Mara',), photo_tags=('Urlaub',)))
        self.assertIsNone(panel.photo_groups)
        values = panel.values()
        self.assertEqual(values.photo_people, ('Mara',))
        self.assertEqual(values.photo_tags, ('Urlaub',))
        rows, counts = self.hits()
        panel.set_facets(counts(rows, panel.current))
        panel.photos_section.set_expanded(True)
        group, choices = panel.photo_facets['photo_people']
        self.assertTrue(choices.checkboxes['Mara'].isChecked())
        self.assertFalse(choices.checkboxes['Tom'].isChecked())
        self.assertEqual(group.checkbox.checkState(), Qt.CheckState.PartiallyChecked)
        self.assertEqual(panel.values().photo_people, ('Mara',))

    def test_photos_sync_only_changed_widgets_and_keeps_staged_selection(self):
        from unittest.mock import patch
        from document_search.testlauf_echter_weg import _wait

        panel = self.panel()
        rows, counts = self.hits()
        values = counts(rows, panel.current)
        panel.set_facets(values)
        panel.photos_section.set_expanded(True)
        _, people = panel.photo_facets['photo_people']
        with patch.object(people, 'sync', wraps=people.sync) as sync:
            panel.set_facets({**values, 'recycle': 1})
            sync.assert_not_called()

        _, places = panel.photo_facets['photo_places']
        choices = {f'Ort {index:02}': 1 for index in range(24)}
        places.sync(choices, ('Ort 23',))
        self.assertLess(len(places.rows), len(choices))
        self.assertEqual(places.checked_values(), ('Ort 23',))
        places.sync({**choices, 'Ort 23': 2}, ('Ort 23',))
        _wait(lambda: len(places.rows) == len(choices), 2, 'Ortsliste unvollständig')
        self.assertEqual(places.rows['Ort 23'].count.text(), '2')
        self.assertTrue(places.rows['Ort 23'].checkbox.isChecked())

    def test_saved_expanded_section_builds_at_once(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = QSettings(str(Path(folder) / 'layout.ini'), QSettings.Format.IniFormat)
            settings.setValue('result_filters/photos/root/expanded', True)
            panel = self.panel(settings)
            self.assertIsNotNone(panel.photo_groups)
            self.assertIn('photo_places', panel.photo_facets)


if __name__ == '__main__':
    unittest.main()
