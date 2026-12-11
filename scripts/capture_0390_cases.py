"""Additional assignment-21 captures using real widgets and synthetic documents."""
from dataclasses import replace
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QTableWidgetItem,QTableWidgetSelectionRange

EXTRA_CASES=('hauptfenster-positionstext','hauptfenster-doppelseite','dateiinformationen-auswahl','pdf-pruefung-seitenliste','programm-abbyy-prueffelder','pdf-extern-abbyy-prueffelder','pdf-ersetzen-mit-bak','hauptfenster-ausschluss')
def windows(window,settings,audit):
    return [(name,settings if name.startswith('programm-') else audit if name.startswith('pdf-') else window) for name in EXTRA_CASES]

def synthetic_task():
    from document_search.ocr.abbyy_tasks import read_task
    task=read_task(Path(__file__).resolve().parents[1]/'tests/fixtures/abbyy/Universal_Search.hft')
    values=dict(task.fields);values.update(folderPath='C:/Synthetisch/Hotfolder',savePath='C:/Synthetisch/Hotfolder_ausgabe')
    return replace(task,name='Universal_Search',incoming=values['folderPath'],outgoing=values['savePath'],fields=tuple(values.items()))

def prepare(name,window,settings,audit,root,settle):
    if name not in EXTRA_CASES:return
    from document_search.preview.reader import Preview
    from tests.test_preview_position_0390 import positioned_pdf
    if name in {'hauptfenster-positionstext','hauptfenster-doppelseite','dateiinformationen-auswahl'}:
        window.filter_button.setChecked(False);window.right_splitter.setSizes([320,960])
        window.preview_button.setChecked(True);window.preview_timer.stop();window.preview.show_preview(Preview('pdf',positioned_pdf()),'synthetic-two-columns-table-form.pdf')
        window.preview.pdf_display.setCurrentIndex(1 if name=='hauptfenster-positionstext' else 2)
        window.preview.restore_zoom('spread' if name=='hauptfenster-doppelseite' else 'page',100)
        if name=='hauptfenster-doppelseite':window.preview.pdf.go_to(1)
        window.preview.grab();settle(lambda:window.preview.content_ready())
        if name=='dateiinformationen-auswahl':
            table=window.preview.metadata;table.setRowCount(4)
            for row,(label,value) in enumerate((('Name','synthetic-two-columns-table-form.pdf'),('NAS-Pfad','/Synthetisch/'+('Dokumente/Archiv/SehrLangerPfad/'*7)+'synthetic.pdf'),('Windows-Pfad','C:/Synthetisch/'+('Archiv/LangerOrdnername/'*8)+'synthetic.pdf'),('Speichernachweis','Synthetisch geprüft; '+('Original unverändert, Zugriff bestätigt. '*10)))):
                table.setItem(row,0,QTableWidgetItem(label));table.setItem(row,1,QTableWidgetItem(value))
            window.preview.details_button.setChecked(True);window.preview.toggle_details(True);window.preview.splitter.setSizes([180,650])
            table.toggle_group(table.item(table.group_row,0));table.setRangeSelected(QTableWidgetSelectionRange(0,0,2,1),True)
        else:window.preview.details_button.setChecked(False)
    if name=='pdf-pruefung-seitenliste':
        from document_search.pdf_audit.analyzer import analyze
        path=root/'synthetic-five-pages.pdf';path.write_bytes(positioned_pdf());result=analyze(path)
        audit.filters.choose('status','all');audit.model.add(result)
        for row in range(audit.proxy.rowCount()):
            if audit.proxy.index(row,0).data(Qt.ItemDataRole.UserRole).path==str(path):audit.table.selectRow(row);break
        audit.sections[1].set_expanded(True);audit.sections[2].set_expanded(False)
        settle(lambda:audit.page_preview.pages.count()==5)
        audit.page_preview.viewer.go_to(2);audit.model.set_pages(result,(1,3,5));audit.page_preview.preview.pdf_display.setCurrentIndex(2)
    if name in {'programm-abbyy-prueffelder','pdf-extern-abbyy-prueffelder'}:
        task=synthetic_task();fields=dict(task.fields);fields['exportName']='Synthetischer_falscher_Name'
        task=replace(task,fields=tuple(fields.items()),problems=('Ausgabename entspricht nicht dem Quellnamen',))
        window.config=replace(window.config,abbyy_task_name=task.name);window.tool_updates.abbyy_tasks=(task,)
        info=window.tool_updates.states['abbyy'];window.tool_updates.states['abbyy']=replace(info,status='Fehler',message=task.problems[0],checks=(*info.checks,('App-Verbrauch 30 Tage','4600 von 5000 Seiten')))
        window.tool_updates.changed.emit()
        if name.startswith('programm-'):
            settings.tabs.set_page('programs');settings.components.table.setCurrentCell(settings.components.keys.index('abbyy'),0);settings.components.abbyy_tasks.refresh()
            settings.components.splitter.setSizes([180,620]);settle()
            settings.components.information_scroll.ensureWidgetVisible(settings.components.abbyy_tasks.details)
        else:
            audit.ocr_route.setCurrentIndex(1);audit.sections[1].set_expanded(False);audit.sections[2].set_expanded(True)
            audit.exchange.tasks={task.name:task};audit.exchange.method.clear();audit.exchange.method.addItem('Anderes Programm','other');audit.exchange.method.addItem('ABBYY Hot Folder: '+task.name,task.name);audit.exchange.method.setCurrentIndex(1)
    if name=='pdf-ersetzen-mit-bak':
        audit.sections[1].set_expanded(False);audit.sections[2].set_expanded(True);audit.ocr_route.setCurrentIndex(0);audit.ocr_destination.setCurrentIndex(audit.ocr_destination.findData(True))
        audit.recycle_original.setText('Sicherung: synthetic-scan.pdf.pre-ocr-….bak neben dem Original (kein Papierkorb gefunden)')
    if name=='hauptfenster-ausschluss':
        window._runtime.related.add('Rechnung','Quittung');window._runtime.related.exclude('Rechnung','Beleg',True)
        window.expand_check.setChecked(True);window.search_input.setText('Rechnung');window.start_search();settle(lambda:not window.jobs and not window.prefetch_pending)
        window.filter_button.setChecked(True);window.splitter.setSizes([420,900]);window.search_flow_part.refresh_related_panel()

def finalize(name,window,settings,audit):
    if name=='pdf-pruefung-seitenliste':
        audit.result_splitter.setSizes([440,800]);audit.page_preview.splitter.setSizes([250,550])
    if name=='programm-abbyy-prueffelder':
        from PySide6.QtWidgets import QApplication
        settings.components.splitter.setSizes([160,700]);QApplication.processEvents()
        settings.components.table.scrollToItem(settings.components.table.item(settings.components.keys.index('abbyy'),0))
        settings.components.information_scroll.ensureWidgetVisible(settings.components.abbyy_tasks.details)
        settings.components.information_scroll.verticalScrollBar().setValue(settings.components.information_scroll.verticalScrollBar().maximum())
