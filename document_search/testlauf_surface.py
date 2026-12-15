"""Read-only inspection of production dialogs, geometry and live splitter paints."""
from .testlauf_wait import wait_ms  # Runde nach 0461b (7): statt QTest.qWait
from .ui.latency import testlauf_work
import posixpath
from PySide6.QtCore import QPoint,Qt
from PySide6.QtTest import QTest
from .testlauf_widgets import rect_data


def result_filter_geometry(panel):
    """Measure kit row columns in panel coordinates, including nested rows."""
    from .ui.kit import CheckRow, Section
    # Root rows of these sections must align; sections are matched by object, not by caption.
    aligned={getattr(panel,name,None):name for name in ('related_section','types_section','storage_section','availability_section')}
    aligned.pop(None,None)
    rows=[]
    for row in panel.findChildren(CheckRow):
        if not row.isVisible():continue
        section=row.parentWidget()
        while section is not None and not isinstance(section,Section):section=section.parentWidget()
        rows.append(dict(abschnitt=section.title_label.text() if section else '',schluessel=aligned.get(section,''),
            text=row.checkbox.text(),angekreuzt=row.checkbox.isChecked(),hoehe=row.height(),
            kaestchen_x=row.checkbox.mapTo(panel,QPoint()).x(),
            zaehler_rechts=row.count.mapTo(panel,QPoint(row.count.width(),0)).x(),
            aktion_x=row.arrow.mapTo(panel,QPoint()).x(),
            aktion_sichtbar=row.arrow.isVisible()))
    headings=[dict(abschnitt=section.title_label.text(),schluessel=aligned.get(section,''),x=section.title_label.mapTo(panel,QPoint()).x(),kopf_x=section.header.mapTo(panel,QPoint()).x())
        for section in panel.findChildren(Section) if section.isVisible() and section.flat]
    # Child folders deliberately indent their checkbox; only root rows must align.
    names=set(aligned.values())
    roots=[r for r in rows if r['schluessel'] in names]
    left={name:min(r['kaestchen_x'] for r in roots if r['schluessel']==name)
        for name in names if any(r['schluessel']==name for r in roots)}
    roots=[r for r in roots if r['kaestchen_x']==left[r['schluessel']]]
    return dict(zeilen=rows,ueberschriften=headings,
        kaestchen_buendig=len(set(left.values()))<=1,
        spalten_buendig=len({(r['zaehler_rechts'],r['aktion_x']) for r in roots})<=1,
        abschnitte_buendig=len({h['kopf_x'] for h in headings if h['schluessel'] in names})<=1)

def metadata_geometry(pane):
    metadata=pane.metadata;rows=[]
    for form in metadata.forms:
        for entry in form.rows:
            if not entry.field.isVisible():continue
            field=entry.field;label=entry.label
            rectangle=field.rect().translated(field.mapTo(metadata,QPoint()))
            rectangle=rectangle.united(label.rect().translated(label.mapTo(metadata,QPoint())))
            rows.append((label.text(),rectangle,field.height()>=max(0,field.heightForWidth(field.width())) if field.hasHeightForWidth() else True))
    overlaps=[(a,b) for i,(a,r,_) in enumerate(rows) for b,s,_ in rows[i+1:] if r.intersects(s)]
    return dict(zeilen=[dict(name=name,rechteck=rect_data(rect),vollstaendig=complete) for name,rect,complete in rows],zeilen_ueberlappung=overlaps,
        seitenfeld=dict(feld=rect_data(pane.page_input.geometry()),text=rect_data(pane.page_indicator.geometry()),abstand_links=pane.page_indicator.contentsMargins().left()))

class SurfaceSteps:
    @testlauf_work()
    def surface_picture(self,widget,area,suffix=''):
        name=f'{self.report.step_number:02d}-{area}{suffix}.png'
        if not widget.grab().save(str(self.directory/name)):raise OSError('Bild konnte nicht gespeichert werden.')
        return name
    def surface_step(self,step):
        w=self.window;area=step['bereich']
        if area=='trefferfilter':
            def measure():
                if w.filter_timer.isActive():return False
                self.extra.update(result_filter_geometry(w.filters),bild=self.surface_picture(w.filters,area))
                if not all(self.extra[key] for key in ('kaestchen_buendig','spalten_buendig','abschnitte_buendig')):
                    raise AssertionError('Trefferfilter: Überschriften oder Zähler-/Aktionsspalten sind nicht bündig.')
                return True
            self.wait_for(measure)
        elif area=='einrichtungshilfe':
            from .testlauf_setup import setup_data
            import time
            started=time.perf_counter()
            dialog=w.open_setup_assistant(step=step['schritt']-1,inspect_only=True)
            self.surface_dialogs.add(dialog)
            def measure():
                if dialog.storage_page.storage_controller.owned:
                    return False
                self.extra.update(setup_data(dialog));self.extra['bild']=self.surface_picture(dialog,area,f'-{step["schritt"]}')
                self.extra['dauer_ms']=round((time.perf_counter()-started)*1000,2)
                dialog.close();self.surface_dialogs.discard(dialog);return True
            self.wait_for(measure)
        elif area=='suchhilfe':
            if w._help_popup is not None: w._help_popup.hide()
            w.search_input.help_action.trigger()
            stable={}
            def measure():
                popup=w._help_popup
                # Erst messen, wenn die nachgelagerte Platzierung gelaufen ist (Geometrie zweimal gleich).
                geometry=popup.geometry().getRect()
                if stable.get('geometrie')!=geometry:stable['geometrie']=geometry;return False
                self.extra.update(popup=rect_data(popup.geometry()),inhaltshoehe=popup.content_height(),kopf_fuss=popup.chrome_height(popup.width()),scrollbalken=popup.scroll.verticalScrollBar().isVisible(),bild=self.surface_picture(popup,area))
                if popup.height()>popup.content_height()+popup.chrome_height(popup.width()):raise AssertionError('Suchhilfe ist höher als ihr Inhalt mit Kopf/Fuß.')
                popup.hide();return True
            self.wait_for(measure)
        elif area=='verfuegbarkeit':
            values=step.get('werte',[]);w.filters.availability.set_values(tuple(values) if values else 'all');w.filters.notify()
            def measure():
                if w.filter_timer.isActive():return False
                from .ui.result_filter_chips import CHIP_KEY
                chips=[w.filters.chips.itemAt(i).widget() for i in range(w.filters.chips.count())]
                chips=[chip for chip in chips if chip.property(CHIP_KEY)=='availability']
                self.extra.update(chips=[chip.label.text() for chip in chips],suchfeld_aktiv=w.search_input.isEnabled(),suchhilfe_aktiv=w.search_input.help_action.isEnabled(),fortschritt_sichtbar=w.progress.isVisible())
                if values and len(chips)!=1:raise AssertionError('Verfügbarkeit muss genau einen Chip haben.')
                if chips:
                    chips[0].clicked.emit();self.extra['abschnitt_offen']=w.filters.availability_section.expanded
                    if step.get('entfernen'):chips[0].removed.emit();self.extra['nach_entfernen']=w.filters.current.availability
                self.extra['bild']=self.surface_picture(w.filters,area);return True
            self.wait_for(measure)
        elif area=='dateiinformationen':
            pane=w.preview;previous=pane.tabs.currentWidget();was_enabled=pane.details_button.isChecked()
            pane.details_button.setChecked(True)
            if pane.tabs.isVisible():pane.tabs.setCurrentWidget(pane.details)
            stable={}
            def measure():
                geometry=metadata_geometry(w.preview)
                stable['takte']=stable.get('takte',0)+1
                if stable.get('geometrie')!=geometry:
                    stable['geometrie']=geometry;return False
                self.extra.update(geometry,layout_stabil=True,layout_takte=stable['takte']);self.extra['bild']=self.surface_picture(w.preview,area)
                if not self.extra['zeilen']:raise AssertionError('Zuerst eine Datei mit Informationen markieren.')
                if self.extra['zeilen_ueberlappung'] or any(not row['vollstaendig'] for row in self.extra['zeilen']):raise AssertionError('Dateiinformationen überlappen oder sind abgeschnitten.')
                if self.extra['seitenfeld']['abstand_links']<=0:raise AssertionError('Abstand im Seitenfeld fehlt.')
                if previous is not None:pane.tabs.setCurrentWidget(previous)
                pane.details_button.setChecked(was_enabled)
                return True
            self.wait_for(measure)
        elif area=='trennleiste':
            pane=w.preview;previous=pane.tabs.currentWidget();was_enabled=pane.details_button.isChecked();pane.details_button.setChecked(True)
            handle=w.right_splitter.handle(1);origin=handle.mapToGlobal(handle.rect().center());frames=[]
            QTest.mousePress(handle,Qt.MouseButton.LeftButton,pos=handle.rect().center())
            try:
                for index,delta in enumerate((-80,-30,60,0)):
                    QTest.mouseMove(handle,handle.mapFromGlobal(origin+QPoint(delta,0)));wait_ms(180)
                    if pane.tabs.isVisible():pane.tabs.setCurrentWidget(pane.details);wait_ms(20)
                    frame=metadata_geometry(w.preview);frame['bild']=self.surface_picture(w.preview,area,f'-{index}')
                    frame['widgets_zeichnen']=all(widget.updatesEnabled() for widget in (w.preview,w.preview.toolbar,w.preview.details,w.preview.pdf.viewport()));frames.append(frame)
            finally:
                QTest.mouseRelease(handle,Qt.MouseButton.LeftButton,pos=handle.rect().center())
                if previous is not None:pane.tabs.setCurrentWidget(previous)
                pane.details_button.setChecked(was_enabled)
            self.extra['bilder']=frames
            if any(frame['zeilen_ueberlappung'] or not frame['widgets_zeichnen'] for frame in frames):raise AssertionError('Zeichenfehler beim Ziehen der Trennleiste.')
        else:
            from .ui.mapping_dialog import MappingDialog
            from .ui.network_shares_dialog import NetworkSharesDialog
            settings=w.prepare_settings('diagnosis' if area=='diagnose' else 'storage');self.surface_dialogs.add(settings);settings.show()
            hit,_=w.selected();prefix=step.get('nas_ordner') or (posixpath.dirname(hit.share_path) if hit else '')
            dialog=MappingDialog(settings,prefix) if area=='speicherort' else NetworkSharesDialog(settings,prefix=prefix) if area=='netzwerkfreigaben' else settings
            self.surface_dialogs.add(dialog)
            if dialog is not settings:dialog.show()
            if area=='diagnose':settings.logs_button.click()
            def measure():
                from .testlauf_geometry import opening_data, assert_opening
                opening=opening_data(dialog,step)
                if opening is None:return False
                self.extra.update(opening)
                assert_opening(self.extra,area,step)
                kinds={'storage_windows','nas_tree','mapping_connections','mapping_sessions','windows_shares_fast','windows_shares','share_access','logs'}
                if any(task.kind in kinds for task in w.jobs.values()):return False
                from PySide6.QtWidgets import QLabel
                self.extra.update(texte=[label.text() for label in dialog.findChildren(QLabel) if label.isVisible()],geometrie=rect_data(dialog.geometry()),bild=self.surface_picture(dialog,area))
                if area=='speicherort':self.extra.update(zugriffsart=dialog.kind.currentText(),windows_pfad=dialog.root.text(),baumhoehe=dialog.tree.height(),bestehende_zeile=dialog.existing_row)
                if area == 'netzwerkfreigaben':
                    access_text = dialog.nas_state.word.text()
                    self.extra['nas_zugriff'] = access_text
                    from .ui.network_shares_dialog import NetworkSharesTexts
                    if step.get('schreibrecht_pruefen') and access_text not in {
                        NetworkSharesTexts.tr("Access on the NAS: read and write"), NetworkSharesTexts.tr("Access on the NAS: read only")
                    }:
                        raise AssertionError(f'{access_text}. {dialog.nas_state.toolTip()}')
                if area=='netzwerkfreigaben':self.extra.update(laufwerke=[dialog.letter.itemText(i) for i in range(dialog.letter.count())],baum=[dict(ordner=item.text(0),zustand=item.text(1)) for item in dialog.tree.items()])
                if area=='diagnose':self.extra['logs_angefragt']='logs' in self._task_kinds.values()
                if dialog is not settings:dialog.reject()
                settings.reject();w.finish_settings(settings,settings.result());self.surface_dialogs.discard(settings);self.surface_dialogs.discard(dialog);return True
            self.wait_for(measure,step.get('timeout_s',30))
