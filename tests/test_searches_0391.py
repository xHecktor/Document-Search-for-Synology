import tempfile,unittest
from pathlib import Path
from PySide6.QtWidgets import QApplication
from document_search.i18n import using_region
from document_search.search.suggestions import SearchHistory
from document_search.search.nas_query import NasQuery
from document_search.search.result_filters import ResultFilters
from document_search.config.saved_searches import SavedSearches
from document_search.ui.searches_page import SearchesPage,compact_chip

class SearchesTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_repeated_query_counts_and_matching_columns(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);history=SearchHistory(root/'history.json');saved=SavedSearches(root/'saved.json');query=NasQuery(text='Rechnung');filters=ResultFilters()
   history.add_query(query,filters);history.add_query(query,filters);saved.save_query('Steuer',query,filters)
   self.assertEqual(history.entries()[0]['used_count'],2)
   first=SearchesPage(saved,history);second=SearchesPage(saved,history,is_history=True);self.addCleanup(first.close);self.addCleanup(second.close)
   self.assertEqual([first.table.horizontalHeaderItem(c).text() for c in (0,2,3,4)],[second.table.horizontalHeaderItem(c).text() for c in (0,2,3,4)])
   self.assertEqual(second.table.item(1,2).text(),'2 ×');self.assertEqual(second.table.item(1,4).text(),'')
   self.assertEqual(first.table.columnWidth(0),44);self.assertEqual(first.table.columnWidth(3),130)
 def test_path_chip_uses_last_two_folders(self):
  self.assertEqual(compact_chip('Location: /sehr/langer/privater/Pfad/Steuer/2025'),'Location: …/Steuer/2025')

 def test_recent_dates_year_boundary_and_star_accessibility(self):
  self.enterContext(using_region("de_DE"))
  from datetime import datetime,timedelta
  from PySide6.QtCore import Qt
  from document_search.ui.history_presentation import recent_time
  from document_search.ui.searches_page import STAR_ROLE
  now=datetime.now().astimezone().replace(hour=12,minute=0,second=0,microsecond=0)
  self.assertEqual(recent_time(now.replace(hour=8,minute=28).isoformat(),now),'Today 08:28')
  self.assertEqual(recent_time((now-timedelta(days=1)).replace(hour=17,minute=10).isoformat(),now),'Yesterday 17:10')
  self.assertEqual(recent_time('2026-11-03T15:48:00+01:00',datetime.fromisoformat('2026-11-05T12:00:00+01:00')),'03.11. 14:48' if now.utcoffset()==timedelta(0) else '03.11. 15:48')
  self.assertIn('2025',recent_time('2025-01-01T12:00:00+00:00',now))
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);history=SearchHistory(root/'history.json');saved=SavedSearches(root/'saved.json');query=NasQuery(text='Rechnung');history.add_query(query,ResultFilters())
   page=SearchesPage(saved,history,is_history=True);self.addCleanup(page.close)
   self.assertEqual(page.table.item(1,0).text(),'');self.assertEqual(page.table.item(1,0).toolTip(),'Remember search');self.assertFalse(page.table.item(1,0).data(STAR_ROLE))
   self.assertTrue(page.table.item(1,4).textAlignment()&Qt.AlignmentFlag.AlignRight)
   saved.save_query('Steuer',query,ResultFilters());page.refresh();self.assertTrue(page.table.item(1,0).data(STAR_ROLE));self.assertEqual(page.table.item(1,0).toolTip(),'Stop remembering')

 def test_collapsed_group_of_0461_is_taken_over(self):
  from PySide6.QtCore import QSettings
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);history=SearchHistory(root/'history.json')
   history.add_query(NasQuery(text='Rechnung'),ResultFilters())
   page=SearchesPage(SavedSearches(root/'saved.json'),history,is_history=True);self.addCleanup(page.close)
   page.settings=QSettings(str(root/'layout.ini'),QSettings.Format.IniFormat)
   # Version 0.46.1: the key ended in the German heading.
   page.settings.setValue('my-searches/collapsed/Heute',True);page.refresh()
   self.assertTrue(page.collapsed('today'));self.assertFalse(page.collapsed('week'))
   row=next(row for row,group in page.group_rows.items() if group=='today')
   page.table.cellClicked.emit(row,1)
   page.settings.sync();stored=QSettings(str(root/'layout.ini'),QSettings.Format.IniFormat)
   self.assertEqual(stored.allKeys(),['my-searches/collapsed/today'])
   self.assertFalse(stored.value('my-searches/collapsed/today',type=bool))

 def test_multiple_full_paths_have_individual_chips_and_searchable_tooltip(self):
  from document_search.ui.searches_page import filter_chips
  entry=dict(schema=2,nas_query=NasQuery(text='ZOR').to_dict(),result_filters=ResultFilters(folders=('/Beispiel/Archiv/Garten/Vertrag','/Beispiel/Kurs/Abschluss/Notizen')).to_dict())
  chips=filter_chips(entry);self.assertEqual(len(chips),2);self.assertIn('/Beispiel/Archiv/Garten/Vertrag',chips[0]);self.assertEqual(compact_chip(chips[1]),'Location: …/Abschluss/Notizen')

 def test_task_metadata_change_is_read_without_rewriting_profile(self):
  from types import SimpleNamespace
  from unittest.mock import patch
  import os
  from document_search.ocr.abbyy_tasks import task_metadata_signature
  with tempfile.TemporaryDirectory() as folder,patch('document_search.ocr.abbyy_tasks.task_directory',return_value=None):
   path=Path(folder)/'synthetic-profile.xml';path.write_text('unchanged', encoding='utf-8');task=SimpleNamespace(file=path);before=task_metadata_signature((task,));stamp=path.stat();os.utime(path,ns=(stamp.st_atime_ns,stamp.st_mtime_ns+100000000));self.assertNotEqual(before,task_metadata_signature((task,)));self.assertEqual(path.read_text(encoding='utf-8'),'unchanged')
 def test_pdf_watch_reloads_once_and_keeps_task_override_by_name(self):
  from dataclasses import replace
  from scripts.capture_0390_cases import synthetic_task
  from tests.main_parts_fixture import composition
  import os
  window=composition(self);task=synthetic_task();checks=[];window.tool_updates.check=lambda key,**options:checks.append(key)
  with tempfile.TemporaryDirectory() as folder:
   path=Path(folder)/'synthetic-profile.xml';path.write_text('unchanged', encoding='utf-8');first=replace(task,name='A',file=path);second=replace(task,name='B',file=path);window.tool_updates.abbyy_tasks=(first,second);dialog=window.open_pdf_audit();self.addCleanup(dialog.close);panel=dialog.exchange;checks.clear();panel.stopped=False
   from tests.waiting import wait_for
   wait_for(lambda:panel.task_signature is not None)
   self.assertTrue(panel.task_watch.isActive())
   self.assertEqual(panel.task_watch.interval(),10000);panel.method.setCurrentIndex(panel.method.findData('B'))
   stamp=path.stat();os.utime(path,ns=(stamp.st_atime_ns,stamp.st_mtime_ns+100000000));panel.poll_task_changes();panel.poll_task_changes();wait_for(lambda:bool(checks));self.assertEqual(checks,['abbyy'])
   window.tool_updates.abbyy_tasks=(first,replace(first,name='C'),second);panel.refresh_tasks();self.assertEqual(panel.method.currentData(),'B')
   window.tool_updates.abbyy_tasks=(first,);panel.refresh_tasks();self.assertEqual(panel.method.currentData(),'A');panel.stop_polling();self.assertFalse(panel.task_watch.isActive());self.assertEqual(path.read_text(encoding='utf-8'),'unchanged')
