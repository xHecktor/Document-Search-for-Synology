"""Read-only inspection of production dialogs, geometry and live splitter paints."""
from .test_run_wait import wait_ms  # instead of QTest.qWait
from .ui.latency import test_run_work
import posixpath
from PySide6.QtCore import QPoint,Qt
from PySide6.QtTest import QTest
from .test_run_widgets import rect_data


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
        rows.append(dict(section=section.title_label.text() if section else '',key=aligned.get(section,''),
            text=row.checkbox.text(),ticked=row.checkbox.isChecked(),height=row.height(),
            box_x=row.checkbox.mapTo(panel,QPoint()).x(),
            counter_right=row.count.mapTo(panel,QPoint(row.count.width(),0)).x(),
            action_x=row.arrow.mapTo(panel,QPoint()).x(),
            action_visible=row.arrow.isVisible()))
    headings=[dict(section=section.title_label.text(),key=aligned.get(section,''),x=section.title_label.mapTo(panel,QPoint()).x(),header_x=section.header.mapTo(panel,QPoint()).x())
        for section in panel.findChildren(Section) if section.isVisible() and section.flat]
    # Child folders deliberately indent their checkbox; only root rows must align.
    names=set(aligned.values())
    roots=[r for r in rows if r['key'] in names]
    left={name:min(r['box_x'] for r in roots if r['key']==name)
        for name in names if any(r['key']==name for r in roots)}
    roots=[r for r in roots if r['box_x']==left[r['key']]]
    return dict(rows=rows,headings=headings,
        box_flush=len(set(left.values()))<=1,
        columns_flush=len({(r['counter_right'],r['action_x']) for r in roots})<=1,
        sections_flush=len({h['header_x'] for h in headings if h['key'] in names})<=1)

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
    return dict(rows=[dict(name=name,rectangle=rect_data(rect),complete=complete) for name,rect,complete in rows],rows_overlap=overlaps,
        page_field=dict(field=rect_data(pane.page_input.geometry()),text=rect_data(pane.page_indicator.geometry()),distance_left=pane.page_indicator.contentsMargins().left()))

class SurfaceSteps:
    @test_run_work()
    def surface_picture(self,widget,area,suffix=''):
        name=f'{self.report.step_number:02d}-{area}{suffix}.png'
        if not widget.grab().save(str(self.directory/name)):raise OSError('The picture could not be saved.')
        return name
    def surface_step(self,step):
        w=self.window;area=step['area']
        if area=='result_filters':
            def measure():
                if w.filter_timer.isActive():return False
                self.extra.update(result_filter_geometry(w.filters),picture=self.surface_picture(w.filters,area))
                if not all(self.extra[key] for key in ('box_flush','columns_flush','sections_flush')):
                    raise AssertionError('Result filters: headings or counter and action columns are not aligned.')
                return True
            self.wait_for(measure)
        elif area=='setup_guide':
            from .test_run_setup import setup_data
            import time
            started=time.perf_counter()
            dialog=w.open_setup_assistant(step=step['step']-1,inspect_only=True)
            self.surface_dialogs.add(dialog)
            def measure():
                if dialog.storage_page.storage_controller.owned:
                    return False
                self.extra.update(setup_data(dialog));self.extra['picture']=self.surface_picture(dialog,area,f'-{step["step"]}')
                self.extra['duration_ms']=round((time.perf_counter()-started)*1000,2)
                dialog.close();self.surface_dialogs.discard(dialog);return True
            self.wait_for(measure)
        elif area=='search_help':
            if w._help_popup is not None: w._help_popup.hide()
            w.search_input.help_action.trigger()
            stable={}
            def measure():
                popup=w._help_popup
                # Measure only after the later placement has run (same geometry twice).
                geometry=popup.geometry().getRect()
                if stable.get('geometry')!=geometry:stable['geometry']=geometry;return False
                self.extra.update(popup=rect_data(popup.geometry()),content_height=popup.content_height(),header_footer=popup.chrome_height(popup.width()),scroll_bar=popup.scroll.verticalScrollBar().isVisible(),picture=self.surface_picture(popup,area))
                if popup.height()>popup.content_height()+popup.chrome_height(popup.width()):raise AssertionError('The search help is higher than its content with header and footer.')
                popup.hide();return True
            self.wait_for(measure)
        elif area=='availability':
            values=step.get('values',[]);w.filters.availability.set_values(tuple(values) if values else 'all');w.filters.notify()
            def measure():
                if w.filter_timer.isActive():return False
                from .ui.result_filter_chips import CHIP_KEY
                chips=[w.filters.chips.itemAt(i).widget() for i in range(w.filters.chips.count())]
                chips=[chip for chip in chips if chip.property(CHIP_KEY)=='availability']
                self.extra.update(chips=[chip.label.text() for chip in chips],search_field_active=w.search_input.isEnabled(),search_help_active=w.search_input.help_action.isEnabled(),progress_visible=w.progress.isVisible())
                if values and len(chips)!=1:raise AssertionError('Availability must have exactly one chip.')
                if chips:
                    chips[0].clicked.emit();self.extra['section_open']=w.filters.availability_section.expanded
                    if step.get('remove'):chips[0].removed.emit();self.extra['after_remove']=w.filters.current.availability
                self.extra['picture']=self.surface_picture(w.filters,area);return True
            self.wait_for(measure)
        elif area=='file_information':
            pane=w.preview;previous=pane.tabs.currentWidget();was_enabled=pane.details_button.isChecked()
            pane.details_button.setChecked(True)
            if pane.tabs.isVisible():pane.tabs.setCurrentWidget(pane.details)
            stable={}
            def measure():
                geometry=metadata_geometry(w.preview)
                stable['ticks']=stable.get('ticks',0)+1
                if stable.get('geometry')!=geometry:
                    stable['geometry']=geometry;return False
                self.extra.update(geometry,layout_stable=True,layout_ticks=stable['ticks']);self.extra['picture']=self.surface_picture(w.preview,area)
                if not self.extra['rows']:raise AssertionError('Mark a file with information first.')
                if self.extra['rows_overlap'] or any(not row['complete'] for row in self.extra['rows']):raise AssertionError('The file information overlaps or is cut off.')
                if self.extra['page_field']['distance_left']<=0:
                    raise AssertionError('The margin in the side panel is missing.')
                if previous is not None:pane.tabs.setCurrentWidget(previous)
                pane.details_button.setChecked(was_enabled)
                return True
            self.wait_for(measure)
        elif area=='divider':
            pane=w.preview;previous=pane.tabs.currentWidget();was_enabled=pane.details_button.isChecked();pane.details_button.setChecked(True)
            handle=w.right_splitter.handle(1);origin=handle.mapToGlobal(handle.rect().center());frames=[]
            QTest.mousePress(handle,Qt.MouseButton.LeftButton,pos=handle.rect().center())
            try:
                for index,delta in enumerate((-80,-30,60,0)):
                    QTest.mouseMove(handle,handle.mapFromGlobal(origin+QPoint(delta,0)));wait_ms(180)
                    if pane.tabs.isVisible():pane.tabs.setCurrentWidget(pane.details);wait_ms(20)
                    frame=metadata_geometry(w.preview);frame['picture']=self.surface_picture(w.preview,area,f'-{index}')
                    frame['widgets_paint']=all(widget.updatesEnabled() for widget in (w.preview,w.preview.toolbar,w.preview.details,w.preview.pdf.viewport()));frames.append(frame)
            finally:
                QTest.mouseRelease(handle,Qt.MouseButton.LeftButton,pos=handle.rect().center())
                if previous is not None:pane.tabs.setCurrentWidget(previous)
                pane.details_button.setChecked(was_enabled)
            self.extra['pictures']=frames
            if any(frame['rows_overlap'] or not frame['widgets_paint'] for frame in frames):raise AssertionError('Drawing error while dragging the splitter.')
        else:
            from .ui.mapping_dialog import MappingDialog
            from .ui.network_shares_dialog import NetworkSharesDialog
            settings=w.prepare_settings('diagnosis' if area=='diagnosis' else 'storage');self.surface_dialogs.add(settings);settings.show()
            hit,_=w.selected();prefix=step.get('nas_folder') or (posixpath.dirname(hit.share_path) if hit else '')
            dialog=MappingDialog(settings,prefix) if area=='storage_location' else NetworkSharesDialog(settings,prefix=prefix) if area=='network_shares' else settings
            self.surface_dialogs.add(dialog)
            if dialog is not settings:dialog.show()
            if area=='diagnosis':settings.logs_button.click()
            def measure():
                from .test_run_geometry import opening_data, assert_opening
                opening=opening_data(dialog,step)
                if opening is None:return False
                self.extra.update(opening)
                assert_opening(self.extra,area,step)
                kinds={'storage_windows','nas_tree','mapping_connections','mapping_sessions','windows_shares_fast','windows_shares','share_access','logs'}
                if any(task.kind in kinds for task in w.jobs.values()):return False
                from PySide6.QtWidgets import QLabel
                self.extra.update(texts=[label.text() for label in dialog.findChildren(QLabel) if label.isVisible()],geometry=rect_data(dialog.geometry()),picture=self.surface_picture(dialog,area))
                if area=='storage_location':self.extra.update(access_kind=dialog.kind.currentText(),windows_path=dialog.root.text(),tree_height=dialog.tree.height(),existing_line=dialog.existing_row)
                if area == 'network_shares':
                    access_text = dialog.nas_state.word.text()
                    self.extra['nas_access'] = access_text
                    from .ui.network_shares_dialog import NetworkSharesTexts
                    if step.get('check_write_permission') and access_text not in {
                        NetworkSharesTexts.tr("Access on the NAS: read and write"), NetworkSharesTexts.tr("Access on the NAS: read only")
                    }:
                        raise AssertionError(f'{access_text}. {dialog.nas_state.toolTip()}')
                if area=='network_shares':self.extra.update(drives=[dialog.letter.itemText(i) for i in range(dialog.letter.count())],tree=[dict(folder=item.text(0),state=item.text(1)) for item in dialog.tree.items()])
                if area=='diagnosis':self.extra['logs_requested']='logs' in self._task_kinds.values()
                if dialog is not settings:dialog.reject()
                settings.reject();w.finish_settings(settings,settings.result());self.surface_dialogs.discard(settings);self.surface_dialogs.discard(dialog);return True
            self.wait_for(measure,step.get('timeout_s',30))
