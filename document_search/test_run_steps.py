"""Acceptance actions implemented through the production widgets and slots."""
from collections import Counter
from dataclasses import replace
import time
from pathlib import Path
from PySide6.QtCore import Qt, QUrl, QTimer, QItemSelectionModel, QRectF, QSignalBlocker
from PySide6.QtWidgets import QApplication, QLabel
from document_search.ui.message_dialog import MessageBox, MessageDialog
from PySide6.QtTest import QTest
from . import external, observations
from .errors import ConfigurationError
from .test_run_report import SECTION_NAMES, preview_state
from .test_run_validation import VIEWS, ACTIONS, SORT_COLUMNS
from .test_run_widgets import WindowObserver, environment, menu_data, editor_data, rect_data


from .test_run_actions import InspectionActions as SurfaceSteps

from .test_run_geometry import WindowSizeSteps

# Kinds of ``external.dispatch`` as report values.
OPENING_KINDS={'file':'file','program':'program'}


class ExtendedSteps(WindowSizeSteps,SurfaceSteps):
    def setup_extended(self):
        self.extended_installed=False
        self.extra={}
        self.surface_dialogs=set()
        self.metrics=Counter()
        self.metric_events=[]
        self.assertion_cursor=0
        self.dialog_inspector=None
        self.dialog_error=None
        self.action_events=[]
        self.effect_step=False
        from .config.settings import FILE_LIMIT_DEFAULTS
        self.original_file_rules = {key: getattr(self.window.config, key) for key in
                                    (*FILE_LIMIT_DEFAULTS, 'download_cache_mb', 'download_keep_days')}
        self.original_download_directory=self.window.config.download_directory
        self.original_download_destination=self.window.config.download_destination
        self.recorder=self.record_external
        external.install(self.recorder,lambda:(bool(self.effect_step),self.report.step_number))
        self.extended_installed=True
        self.prepare_result_list()
        self.route_details = Counter()
        self.route_summaries = 0
        self.route_max_details = 0
        from . import diagnostics
        self.diagnostic_events=[];self.diagnostic_cursor=0;self.diagnostic_counts=Counter();self.diagnostic_durations={}
        diagnostics.add_listener(self.record_diagnostic)
        observations.set_sink(self.record_metric)
        self.window_observer=WindowObserver(self)
        self.window.tiles.painted.clear()
        self.report.data.update(environment(self.window),
                                qt_widget_measurement=getattr(QApplication.instance(), 'event_timing', None) is not None)
        if not getattr(self,'use_configured_download_directory',False):
            self.window.config=replace(self.window.config,download_directory=str(self.directory/'downloads'),download_destination='folder')
        self.window.service.config=self.window.config
        self.dialog_timer=QTimer(self)
        self.dialog_timer.setInterval(10)
        self.dialog_timer.timeout.connect(self.handle_dialog)
        self.dialog_timer.start()

    def teardown_extended(self):
        if not getattr(self,'extended_installed',False): return
        self.extended_installed=False
        from . import diagnostics
        diagnostics.remove_listener(self.record_diagnostic)
        external.uninstall(self.recorder)
        observations.set_sink(None)
        if hasattr(self,'dialog_timer'): self.dialog_timer.stop()
        from shiboken6 import isValid
        for dialog in tuple(self.surface_dialogs):
            if isValid(dialog):dialog.reject()
        self.surface_dialogs.clear()
        if hasattr(self,'window_observer'):
            self.window_observer.stop()
            self.report.data['window_history']=self.window_observer.snapshot()['appeared_windows']
        self.window.tiles.painted.clear()
        self.restore_result_list()
        if not self.window.closing:
            self.reset_test_filters()
        self.window.config=replace(self.window.config,download_directory=self.original_download_directory,
                                   download_destination=self.original_download_destination,
                                   **self.original_file_rules)
        self.window.service.config=self.window.config

    def reset_test_filters(self):
        from .search.result_filters import ResultFilters

        window = self.window
        if window.filters.values() != ResultFilters():
            window.filters.restore(ResultFilters())
            window.filter_timer.stop()
            window.commit_filters()

    def record_diagnostic(self,record):
        with self.report.lock:
            if not (record['event']=='ui_stall' and record.get('source')=='test_run'):
                name = record['event']
                if name == 'result_table_paint' and getattr(self, 'result_paint_samples', None) is not None:
                    self.result_paint_samples.append({key: record[key] for key in
                                                      ('elapsed_ms', 'proxy_ms', 'cell_ms', 'delegate_ms', 'kit_ms')})
                self.diagnostic_counts[name] += 1
                if name == 'process_start' and record.get('purpose') == 'powershell_probe':
                    self.diagnostic_counts['powershell_probe'] += 1
                ocr_events = getattr(self, 'ocr_reaction_events', None)
                if ocr_events is not None and name in ('ui_stall', 'ocr_flow_step'):
                    ocr_events.append(record)
                elapsed = record.get('elapsed_ms')
                if type(elapsed) in (int, float):
                    self.diagnostic_durations.setdefault(name, Counter())[elapsed] += 1
            if record['event'] == 'storage_route':
                self.route_details[record.get('state'), record.get('reason')] += 1
            elif record['event'] == 'storage_route_summary':
                self.route_summaries += 1
                self.route_max_details = max(self.route_max_details, record.get('route_details', 0))
            if len(self.diagnostic_events)<2000:self.diagnostic_events.append(record)
            if record['event'] in ('close_step','close_timeout') and getattr(self,'active',None) and self.active['action']=='end':
                self.extra.setdefault(record['event'],[]).append(record)
                terminal = record['event'] == 'close_timeout' or record.get('step') == 'destroy_window'
                if not terminal or 'close' in self.report.data:
                    return
                if record['event']=='close_timeout':
                    self.active['error']=dict(type='TimeoutError',message='close_timeout')
                    self.pending_failure=True
                # Set ok before copying; true without close_timeout.
                self.active['ok']=record['event']=='close_step' and not self.extra.get('close_timeout')
                self.active['values']=dict(self.extra)
                self.report.data['close']=self.report.clean(self.active)
                self.report.data['passed']=not self.pending_failure and record['event']=='close_step' and record.get('step')=='destroy_window'
                self.report.write(self.directory)
    def record_metric(self,kind,identity):
        kind=kind
        with self.report.lock:
            self.metrics[kind]+=1
            if kind=='tile_request':
                self.metric_events.append((kind,identity))

    def record_external(self,kind,target):
        with self.report.lock:
            captured=external.permission.get()
            allowed,number=captured if captured is not None else (bool(self.effect_step),self.report.step_number)
            # A timed-out or cancelled action loses its permission, even if
            # another explicitly enabled action is already running.
            allowed=allowed and self.active is not None and number==self.active['number'] and bool(self.effect_step)
            record=self.report.clean(dict(kind=OPENING_KINDS.get(kind,kind),target=target,executed=bool(allowed),step=number))
            self.action_events.append(record)
            self.report.data.setdefault('external_actions',[]).append(record)
            return allowed

    def handle_dialog(self):
        dialog=QApplication.activeModalWidget()
        if dialog is None or dialog in self.surface_dialogs:return
        if isinstance(dialog,MessageDialog):
            # Never approve arbitrary writes or credentials. Only the production
            # file-loading / fixed-list confirmation is part of an action step.
            title=dialog.windowTitle()
            if dialog.objectName() == 'testRunConsentDialog':return
            if hasattr(dialog, 'open_request'):
                try:
                    self.extra.setdefault('dialogs',[]).append(dict(title=title,text=dialog.message.text(),answer='Abbrechen',confirmed=False))
                    self.extra['open_canceled']=True
                    self.extra['open_confirmation']=dialog.open_request
                    self.extra['confirmation_buttons']=[button.text() for button in dialog.buttons.values()]
                    self.extra['confirmation_picture']=self.surface_picture(dialog,'open-confirmation')
                except Exception as error:self.dialog_error=error
                finally:dialog.buttons[MessageBox.StandardButton.Cancel].click()
                if not self.active or not (self.active['action']=='action' or self.active['action']=='interface' and self.active.get('parameter',{}).get('name')=='open_confirmation'
                                           or self.active['action']=='rework_36' and self.active.get('parameter',{}).get('case')=='size_limits'
                                           or self.active['action']=='rework_37_38'):
                    self.dialog_error=ConfigurationError('An unexpected question before opening was canceled.')
                return
            if dialog.property('question')=='nas_address':
                self.extra.setdefault('address_question',[]).append(dict(address=dialog.message.text(),answer='Später'))
                dialog.buttons[MessageBox.StandardButton.Cancel].click()
                return
            allowed=self.active and self.active['action'] in ('action','preview_loading','office_sequence') and title in {
                'Datei vom NAS laden','Dateien / Ordner öffnen','Enthaltende Ordner öffnen',
                'Herunterladen','Vorschauen laden'}
            self.extra.setdefault('dialogs',[]).append(dict(title=title,confirmed=bool(allowed)))
            self.extra['confirmation']=True
            choice=MessageBox.StandardButton.Yes if allowed else MessageBox.StandardButton.No
            button=dialog.buttons.get(choice)
            if button is not None:button.click()
            else:dialog.reject()
            if not allowed:
                self.dialog_error=ConfigurationError('An unexpected dialog was not confirmed: '+title)
        elif self.dialog_inspector:
            # A registered inspector with ``waits`` stays registered and the window stays open until it returns a
            # result (not None); only then is the window closed.
            inspector=self.dialog_inspector
            done=True
            try:
                if callable(inspector):
                    result=inspector(dialog)
                    done=not (getattr(inspector,'waits',False) and result is None)
                else:self.extra['filter_dialog']=editor_data(dialog)
            except Exception as error:
                self.dialog_error=error
            finally:
                if done:
                    self.dialog_inspector=False
                    dialog.reject()
        else:
            # Unexpected modals must not leave the CLI waiting forever.
            self.dialog_error=ConfigurationError('Unexpected dialog window: '+dialog.windowTitle())
            dialog.reject()

    def select_names(self,names,step):
        self.select_references([dict(name=name,**{k:step[k] for k in ('source','folder_contains') if k in step}) for name in names])

    def select_references(self,references):
        w=self.window
        if w.filter_timer.isActive():
            w.filter_timer.stop();w.commit_filters()
        if not references:raise AssertionError('The result list is empty.')
        identities=[]
        rows=[]
        filtered=set(self.filtered_rows())
        from .ui.selection_keeper import hit_identity
        for number,reference in enumerate(references,1):
            matches=[row for row,(hit,path) in enumerate(w.model.rows) if hit.name==reference['name']
                  and ('source' not in reference or w.model.rows[row][0].source==reference['source'])
                  and ('folder_contains' not in reference or reference['folder_contains'] in w.model.rows[row][0].share_path.rsplit('/',1)[0])]
            visible=[row for row in matches if row in filtered]
            if not matches:raise AssertionError(f'Reference {number}: not loaded, or wrong source/folder condition.')
            if not visible:raise AssertionError(f'Reference {number}: excluded by the result filters.')
            if len(visible)!=1:raise AssertionError(f'Reference {number}: ambiguous ({len(visible)} matching results); add source or folder_contains.')
            row=visible[0];identity=hit_identity(w.model.rows[row][0])
            if identity in identities:raise AssertionError(f'Reference {number}: the same result was given twice.')
            rows.append(row);identities.append(identity)
        # Rebuild once before creating indexes. Rebuilding for a later source
        # invalidates indexes already collected for an earlier reference.
        collapsed=w.proxy.collapsed.intersection(w.model.rows[row][0].source for row in rows)
        if collapsed:
            self.extra['automatically_expanded_sections']=sorted(collapsed)
            w.proxy.collapsed.difference_update(collapsed);w.proxy.rebuild()
        indexes=[w.proxy.mapFromSource(w.model.index(row,0)) for row in rows]
        if any(not index.isValid() for index in indexes):raise AssertionError('The selection is no longer available after changing the filter or the view.')
        self.last_selection=(w.query_generation,identities)
        selection=w.table.selectionModel()
        with QSignalBlocker(selection):
            selection.clearSelection()
            for index in indexes:
                selection.select(index,QItemSelectionModel.SelectionFlag.Select|QItemSelectionModel.SelectionFlag.Rows)
            selection.setCurrentIndex(indexes[0],QItemSelectionModel.SelectionFlag.NoUpdate)
        if {hit_identity(hit) for hit,_ in w.selected_rows()}!=set(identities):
            raise AssertionError('The multiple selection was not taken over completely.')
        w.batch.update_controls();w.queue_preview()
        view=w.tiles.view if w.tiles.mode.startswith('tiles_') else w.table
        view.scrollTo(indexes[0])
        self.extra['selection']=[hit.name for hit,_ in w.selected_rows()]
        self.wait_for(lambda:not w.preview_timer.isActive() and w.preview_id is None and w.highlight_id is None)

    def context_menu_step(self,step):
        w=self.window
        hit,path=w.selected()
        if hit is None: raise ConfigurationError('Mark a result first.')
        menu=w.result_context_menu(hit,path)
        def ready():
            if w.jobs: return False
            try:
                entries=menu_data(menu)
                self.extra['entries']=entries
                actual=[e['text'] for e in entries if not e['divider']]
                if 'expected' in step and actual!=step['expected']:
                    raise AssertionError('The order of the context menu differs: '+repr(actual))
            finally:
                menu.close()
                menu.deleteLater()
            return True
        self.wait_for(ready)

    def action_step(self,step):
        w=self.window
        if 'results' in step:
            self.select_references([step['results']])
        elif w.selected()[0] is None and getattr(self,'last_selection',None):
            from .ui.selection_keeper import hit_identity
            generation,identities=self.last_selection
            if generation==w.query_generation:
                refs=[dict(name=h.name,source=h.source,folder_contains=h.share_path.rsplit('/',1)[0]) for h,p in w.model.rows if hit_identity(h) in identities]
                if len(refs)==len(identities):self.select_references(refs)
        hit,path=w.selected()
        if hit is None: raise ConfigurationError('Mark a result first.')
        name=step['name']
        effective=w.config.doubleclick_action if name=='double_click' else name
        if name=='double_click' and step.get('key'):effective='browser' if step['key']=='shift_key' else 'open'
        self.effect_step=step.get('run',False)
        cursor=len(self.action_events)
        existing_downloads=set((self.directory/'downloads').glob('*'))
        transfer_before=w.transfers.manager.counter
        selected_files=tuple(h for h,_ in w.selected_rows() if not h.is_dir)
        before=set(self._failed_tasks)
        self.extra.update(confirmation=False,way=None,target=None,explorer_files=[],downloaded=[])
        if name=='double_click':
            view=w.tiles.view if w.tiles.mode.startswith('tiles_') else w.table
            index=view.currentIndex()
            # Use the view's activation signal. For modifiers the production
            # activation slot accepts the explicit event flags, since offscreen
            # platforms do not reliably expose global keyboard state.
            key={'shift_key':Qt.Key.Key_Shift,'ctrl':Qt.Key.Key_Control}.get(step.get('key'))
            if key: QTest.keyPress(view,key)
            try:
                if key:
                    modifiers=Qt.KeyboardModifier.ShiftModifier if step['key']=='shift_key' else Qt.KeyboardModifier.ControlModifier
                    w.activate_selected(modifiers)
                else:
                    view.doubleClicked.emit(index)
            finally:
                if key: QTest.keyRelease(view,key)
        else:
            menu=w.result_context_menu(hit,path)
            state={'triggered':False}
            def trigger():
                if state['triggered']: return
                caption=ACTIONS[name]
                keys = {
                    "open": "open", "download": "download", "show_in_folder": "folder",
                    "in_file_station": "file_station", "in_drive": "drive",
                    "show_in_browser": "local_browser", "preview_loading": "preview",
                }
                key = keys.get(name)
                candidates = [a for a in menu.actions() if key and (a.objectName() == key or a.data() == key)]
                if len(candidates)!=1 or not candidates[0].isEnabled():
                    raise ConfigurationError('Action not available: '+caption)
                candidates[0].trigger()
                state['triggered']=True
                menu.close()
                menu.deleteLater()
            if not w.jobs: trigger()
        def completed():
            if name!='double_click' and not state['triggered']:
                if w.jobs: return False
                trigger()
                return False
            if not self.idle() or w.action_id is not None or w.preview_id is not None: return False
            events=self.action_events[cursor:]
            self.extra['openings']=events
            self.extra['status_line']=w.status.text()
            route=w.selected()[1]
            from .drive.paths import Availability
            way='downloads' if route and route.availability==Availability.CACHED else 'local' if route and route.is_local else 'smb' if route else None
            self.extra['way']='download' if name=='download' or effective=='download' else 'browser' if any(e['kind']=='browser' for e in events) else way
            self.extra['target']=events[-1]['target'] if events else route.path if route else None
            self.extra['explorer_files']=[p for e in events if e['kind']=='explorer' for p in e['target']]
            from .downloads import file_digest
            transfers=[row for row in w.transfers.manager.snapshots() if row.identifier>transfer_before]
            if name=='download' or effective=='download':
                self.extra['transfers']=[dict(state=row.state,network_bytes=row.network_bytes,
                    edited_bytes=row.transferred,size_known=row.total is not None,
                    error_present=bool(row.error)) for row in transfers]
            if getattr(self,'use_configured_download_directory',False):
                # Never enumerate the user's real Downloads folder.
                files=sorted({Path(row.result) for row in transfers if row.state=='completed' and row.result})
            else:
                files=sorted(set((self.directory/'downloads').glob('*'))-existing_downloads)
            self.extra['downloaded']=[dict(name=p.name,size=p.stat().st_size,sha256=file_digest(p)) for p in files if p.is_file()]
            self.extra['event_target']=effective
            self.extra['preview_state']=preview_state(w.preview)
            if (name=='download' or effective=='download') and self.extra['downloaded']:
                self.extra['target']=str(files[-1])
            self.effect_step=False
            failures={i for i in self._failed_tasks-before if self._task_kinds.get(i,'').startswith(('file_','batch_','browser_','drive_browser','open'))}
            transfer_failed=any(row.identifier>transfer_before and row.state in {'failed','cancelled'}
                for row in w.transfers.manager.snapshots())
            if failures or transfer_failed:
                raise AssertionError('File action failed; see the API and interface errors.')
            expected=step.get('expected_way')
            if expected=='cancel':
                if not self.extra.get('open_canceled') or events or self.extra['downloaded']:
                    raise AssertionError('The question about the size was not canceled without opening or downloading.')
                self.extra['way']='cancel';return True
            if expected=='file_station':
                from .drive.browser import file_station_url
                target=QUrl(file_station_url(w.config,hit.share_path)).toString()
                if not any(e['kind']=='browser' and e['target']==target and not e['executed'] for e in events):
                    raise AssertionError('The missing local folder was not passed read-only to File Station.')
                self.extra['way']='file_station'
            if (name=='preview_loading' or effective=='preview') and not w.preview.content_ready():
                raise AssertionError('No document preview was returned for the marked file.')
            if (name=='download' or effective=='download') and not self.extra['downloaded']:
                raise AssertionError('No download was saved in the target folder.')
            if name=='download' or effective=='download':
                transfers=[row for row in w.transfers.manager.snapshots() if row.identifier>transfer_before]
                if len(files)!=len(selected_files) or len({p.resolve() for p in files})!=len(files):
                    raise AssertionError('Not every selected file got its own target file.')
                if len(transfers)!=len(selected_files) or any(row.state!='completed' for row in transfers):
                    raise AssertionError('Not all selected transfers were confirmed.')
                if {Path(row.result).resolve() for row in transfers}!={p.resolve() for p in files}:
                    raise AssertionError('Download targets and confirmed transfers do not match.')
                if any(row.total is not None and Path(row.result).stat().st_size!=row.total for row in transfers):
                    raise AssertionError('The size of a target file does not match the confirmed transfer.')
                self.extra['data_check']=True
            if name not in ('preview_loading','download') and effective not in ('preview','download') and not events and not hit.is_dir:
                raise AssertionError('The action returned no external target.')
            return True
        self.wait_for(completed,step.get('timeout_s',120))

    def filter_picker_step(self,step):
        picker=self.window.chip_bar.field_menu
        self.window.chip_bar.add_button.click()
        picker.search.setText(step.get('search_text',''))
        def collect():
            self.extra['entries']=[dict(group=b.parentWidget().findChildren(QLabel)[0].text(),
                text=b.text(),field=b.field,synonym_notice=b.synonym,notice=b.toolTip()) for b in picker.options]
            self.extra['scroll_bar']=picker.scroll.verticalScrollBar().isVisible()
            if 'choose' in step:
                from .ui.filter_picker import field_names
                names=field_names()
                found=[i for i,b in enumerate(picker.options) if step['choose'] in (b.field,names[b.field])]
                if not found:
                    picker.hide()
                    raise AssertionError('The filter is not visible in the selection.')
                self.dialog_inspector=True
                picker.set_current(found[0])
                QTest.keyClick(picker.search,Qt.Key.Key_Return)
                labels=self.window.drive.label_dialog
                if self.dialog_inspector and labels is not None and labels.isVisible():
                    self.extra['filter_dialog']=editor_data(labels)
                    self.dialog_inspector=False
                    labels.reject()
                if self.dialog_inspector:
                    self.dialog_inspector=False
                    raise AssertionError('The dialog for a single filter was not opened.')
            picker.hide()
            return True
        self.wait_for(collect)

    def scroll_step(self,step):
        w=self.window
        view=w.tiles.view if w.tiles.mode.startswith('tiles_') else w.table
        baseline=self.metrics.copy()
        cursor=len(self.metric_events)
        state=dict(remaining=step['pages'],due=0)
        def advance():
            now=time.monotonic()
            if now<state['due']: return False
            if state['remaining']:
                bar=view.verticalScrollBar()
                bar.setValue(bar.value()+bar.pageStep()*(1 if step['direction']=='down' else -1))
                state['remaining']-=1
                state['due']=now+step.get('wait_ms',200)/1000
                return False
            keys=('nas_thumbnail','drive_get_thumbnail','windows_thumbnail','pdf_renderer',
                  'cache_memory','cache_disk','image_cleared_before_replacement',
                  'tile_first_visible','local_tile_request','tile_request','thumbnail_unavailable_404')
            self.extra['counter']={key:self.metrics[key]-baseline[key] for key in keys}
            seen={identity for kind,identity in self.metric_events[:cursor] if kind=='tile_request'}
            repeats=0
            for kind,identity in self.metric_events[cursor:]:
                if kind=='tile_request':
                    repeats+=identity in seen
                    seen.add(identity)
            self.extra['repeated_tile_requests']=repeats
            self.extra['tiles_without_picture']=sum(1 for i in w.tiles.visible_indexes() if w.tiles.image(i.data(Qt.ItemDataRole.UserRole)) is None)
            self.extra['pending_thumbnails']=len(w.tiles.jobs)
            self.extra['thumbnails_with_placeholder']=len(w.tiles.failures)
            return True
        self.wait_for(advance,step['pages']*(step.get('wait_ms',200)/1000+.1)+30)

    def pdf_search_step(self,step):
        pane=self.window.preview
        if pane.stack.currentWidget() is not pane.pdf:
            raise ConfigurationError('Load a PDF in the preview first.')
        pane.local_search.setText(step['word'])
        pane.local_search.textEdited.emit(step['word'])
        state=dict(moves=[1]*step.get('forward',0)+[-1]*step.get('back',0),initial=True,due=time.monotonic()+.15)
        self.extra['jumps']=[]
        def advance():
            if time.monotonic()<state['due']: return False
            # Text collection is asynchronous. A completed zero-result search
            # is still measured and must not masquerade as a visible match.
            if pane.search_model.searching:
                return False
            if not state['initial']:
                if not state['moves']: return True
                direction=state['moves'].pop(0)
                (pane.match_next if direction>0 else pane.match_previous).click()
            state['initial']=False
            def measure():
                pdf=pane.pdf
                index=pdf.currentSearchResultIndex()
                model=pane.search_model
                rect=None; visible=False; page=None
                if 0<=index<model.count():
                    link=model.resultAtIndex(index)
                    page=link.page()
                    boxes=link.rectangles()
                    if boxes:
                        rect=QRectF(boxes[0])
                        for box in boxes[1:]: rect=rect.united(box)
                        top=pdf.viewport_point(page,rect.topLeft())
                        screen_rect=QRectF(top,rect.size()*pdf.scale)
                        visible=QRectF(pdf.viewport().rect()).contains(screen_rect)
                self.extra['jumps'].append(dict(counter=pane.match_counter.text(),page=None if page is None else page+1,
                    rectangle=None if rect is None else rect_data(rect),visible=visible,zoom=pdf.zoomFactor()))
                return not state['moves']
            # Navigation centers synchronously, then Qt may finish a layout.
            measure()
            state['due']=time.monotonic()+.04
            return not state['moves']
        self.wait_for(advance,step.get('timeout_s',120))

    def result_list_measurements(self):
        w = self.window
        column = w.proxy.inner.sortColumn()
        return dict(
            section_headers=[SECTION_NAMES.get(w.proxy.entries[row],w.proxy.entries[row])
                              for row in w.proxy.header_positions],
            sorting=dict(column=next((name for name, index in SORT_COLUMNS.items() if index == column), column),
                            descending=w.table.horizontalHeader().sortIndicatorOrder() == Qt.SortOrder.DescendingOrder),
        )

    def prepare_result_list(self):
        w = self.window
        self.original_configured_result_view = w.config.result_view
        self.original_result_list = (w.proxy.inner.sortColumn(), w.table.horizontalHeader().sortIndicatorOrder(),
                                     w.drive.sections_override)
        self.report.data['initial_state'] = dict(
            **self.result_list_measurements(), view=w.tiles.mode, sections=w.drive.sections_enabled)
        from .test_run_0441 import SidebarPages
        self.sidebar_pages = SidebarPages(w)
        self.report.data['sidebar_first_search'] = self.sidebar_pages.pages
        self.sorted_pages = self.paging_resets = 0
        self._sorted_page = False
        w.model.rowsAboutToBeInserted.connect(self.result_page_started)
        w.model.rowsInserted.connect(self.result_page_finished)
        w.proxy.modelReset.connect(self.result_model_reset)
        w.test_run_active = True
        w.table.sortByColumn(-1, Qt.SortOrder.AscendingOrder)
        if w.tiles.mode != 'compact':
            w.set_result_view('compact', save=False)
        w.drive.set_sections_preference(None, save=False)

    def restore_result_list(self):
        w = self.window
        w.model.rowsAboutToBeInserted.disconnect(self.result_page_started)
        w.model.rowsInserted.disconnect(self.result_page_finished)
        w.proxy.modelReset.disconnect(self.result_model_reset)
        column, direction, sections = self.original_result_list
        w.test_run_active = False
        w.config = replace(w.config, result_view=self.original_configured_result_view)
        w.table.sortByColumn(column, direction)
        w.drive.set_sections_preference(sections, save=False)

    def result_page_started(self, parent, first, last):
        self._sorted_page = first > 0 and self.window.proxy.inner.sortColumn() >= 0
        if self._sorted_page:
            self.sorted_pages += 1

    def result_page_finished(self, *args):
        self._sorted_page = False
        self.sidebar_pages.appended()

    def result_model_reset(self, *args):
        if self._sorted_page:
            self.paging_resets += 1

    def check_result_order(self, grouped):
        from .ui.results_model import SECTION_ROLE
        p = self.window.proxy
        ranks = {source: rank for rank, source in enumerate(p.ordered_source_rows())}
        heads = []
        previous = -1
        for row, entry in enumerate(p.entries):
            if isinstance(entry, str):
                heads.append(p.index(row, 0).data(SECTION_ROLE))
                previous = -1
            else:
                rank = ranks.get(entry, -1)
                if rank <= previous or (grouped and (not heads or p.section_for(p.sourceModel().rows[entry][0]) != heads[-1])):
                    raise AssertionError('The result is in the wrong order or in the wrong section.')
                previous = rank
        expected = [key for key in p.section_titles if p.shows_section(key, p.filtered_counts.get(key))]
        if heads != (expected if grouped else []):
            raise AssertionError('The section headers do not match the chosen display.')
        self.extra['sorted_sections'] = grouped

    def sort_results(self, step):
        column = SORT_COLUMNS[step['column']]
        direction = Qt.SortOrder.DescendingOrder if step['descending'] else Qt.SortOrder.AscendingOrder
        self.window.table.sortByColumn(column, direction)
        if self.result_list_measurements()['sorting'] != {k: step[k] for k in ('column', 'descending')}:
            raise AssertionError('The result table did not take over the requested sorting.')
        self.check_result_order(self.window.proxy.sections)

    def check_extended(self,step):
        if step.get('start_without_search_help'):
            startup = getattr(self, 'startup_stalls', ())
            stalls = [record for before_paint, record in startup if not before_paint]
            stalls.extend(record for record in self.diagnostic_events
                          if record['event'] == 'ui_stall' and record.get('source') != 'test_run')
            count = sum(record.get('elapsed_ms', 0) >= 1000 for record in stalls)
            first_paint = getattr(self.window, 'first_paint_at', None)
            window_started = getattr(self, 'window_started_at', first_paint)
            started = getattr(self, 'started_at', window_started)
            construction = round((first_paint - window_started) * 1000) if first_paint is not None else 0
            total = round((first_paint - started) * 1000) if first_paint is not None else 0
            imports = round(getattr(self, 'imports_elapsed', 0.0) * 1000)
            before_paint_count = sum(before for before, _record in startup)
            built = getattr(self.window, '_help_popup', None) is not None
            self.extra.update(search_help_built=built, ui_stall=count, from_ms=1000,
                              window_build_ms=construction, start_imports_ms=imports,
                              start_total_ms=total, start_events=before_paint_count)
            if built or count:
                raise AssertionError('The search help was built at the start, or a UI stall of 1000 ms or more was'
                                     ' measured.')
            if construction > 3000:
                raise AssertionError(f'Building the main window took {construction} ms, at most 3000 ms.')
        if 'preview_loading_visible' in step or step.get('preview_loading_or_text_start'):
            from .preview.reader import ReaderTexts

            notice_prefix = ReaderTexts.tr("Start of the file (%1 MB of %2)").partition("%1")[0]
            w = self.window
            def ready():
                if w.preview_timer.isActive() or w.preview_id is not None:
                    return False
                button = w.preview.full_preview_button
                available = button.isVisible() and button.isEnabled()
                self.extra.update(preview_loading_visible=available, preview_button=button.text())
                prefix = w.preview.notice.isVisible() and w.preview.notice.text().startswith(notice_prefix)
                self.extra['text_start'] = prefix
                expected = (available or prefix) if step.get('preview_loading_or_text_start') else (
                    available == step['preview_loading_visible'])
                if not expected:
                    raise AssertionError('“Load preview” has the wrong state.')
                return True
            self.wait_for(ready, 30)
        if step.get('result_filters_empty'):
            from .search.result_filters import ResultFilters

            panel = self.window.filters
            empty = (not panel.extensions.text() and panel.values() == ResultFilters()
                     and self.window.proxy.filters == ResultFilters())
            self.extra['result_filters_empty'] = empty
            if not empty:
                raise AssertionError('Local result filters are still active at the start.')
        if step.get('preview_header'):
            from .test_run_review import preview_head

            self._main_preview_head = preview_head(self.window.preview)
            self.extra['preview_header'] = self._main_preview_head
            if self._main_preview_head['symbols'] != 1:
                raise AssertionError('Exactly one file type icon is expected for the filename.')
        if 'missing_extension' in step:
            ending = step['missing_extension'].casefold().lstrip('.')
            panel = self.window.filters
            self.window.filter_button.setChecked(True)
            selected = panel.selected_endings()
            checkboxes = panel.extension_choices.checkboxes
            self.extra['filter_visible'] = bool(ending in selected and all(
                key in checkboxes and checkboxes[key].isVisibleTo(panel) and checkboxes[key].isChecked()
                for key in selected))
            if (panel.extension_counts.get(ending, 0) or not self.window.model.rows
                    or ending not in self.window.proxy.filters.extensions.split(', ')
                    or not self.extra['filter_visible']):
                raise AssertionError('The missing extension that is still in effect must be visible and checked.')
        if 'sorted_sections' in step:
            self.check_result_order(step['sorted_sections'])
        if 'loaded_later_pages_min' in step:
            self.extra.update(loaded_later_pages=self.sorted_pages, model_resets_while_loading_more=self.paging_resets)
            if self.sorted_pages < step['loaded_later_pages_min'] or self.paging_resets:
                raise AssertionError('Loading more inserted too few pages or reset the result model.')
        if 'application_filter' in step:
            count = self.measurements()['application_filter']
            expected = step['application_filter']
            # 0400-manual-check counted the old WindowObserver as one filter.
            if expected == 1:
                expected = int(getattr(QApplication.instance(), 'event_timing', None) is not None)
            self.extra.update(application_filter_expected=expected, application_filter_in_plan=step['application_filter'])
            if count != expected:
                raise AssertionError(f'Application filters: {count} instead of {expected}.')
        w=self.window
        hit,path=w.selected()
        index=w.table.currentIndex()
        if any(k in step for k in ('size_text','open_via_contains')) and hit is None:
            raise AssertionError('Mark a result first.')
        for key,column in (('size_text',3),('open_via_contains',6)):
            if key in step:
                value=index.siblingAtColumn(column).data() or ''
                self.extra[key]=value
                if not (value==step[key] if key=='size_text' else step[key] in value):
                    raise AssertionError(f'{key}: {value!r} does not match the expectation.')
        calls=self.report.data['nas_calls'][self.assertion_cursor:]
        self.assertion_cursor=len(self.report.data['nas_calls'])
        if 'nas_call_count' in step:
            condition=step['nas_call_count']
            count=sum(c['api']==condition['api'] and c['method']==condition['method'] for c in calls)
            self.extra['nas_call_count']=count
            wanted=condition['value']
            ok={'equal':count==wanted,'max':count<=wanted,'min':count>=wanted}[condition['comparison']]
            if not ok: raise AssertionError(f'Number of NAS calls {count}, expected {condition["comparison"]} {wanted}.')

    def section_step(self,step):
        from .ui.results_model import SECTION_ROLE
        w=self.window;source=step['source'];expanded=step['state']=='on'
        if w.filter_timer.isActive():w.filter_timer.stop();w.commit_filters()
        index=next((w.proxy.index(row,0) for row in w.proxy.header_positions if w.proxy.index(row,0).data(SECTION_ROLE)==source),None)
        if index is None:raise AssertionError('The section header is missing; load a search with sections first.')
        count=w.proxy.visible_hits
        if (source in w.proxy.collapsed)==expanded:w.table.clicked.emit(index)
        def measure():
            notice=w.connection_notice;page=notice.body_stack.currentWidget()
            self.extra.update(visible_page='list' if page is notice.result_widget else 'empty_page' if page is notice.empty_scroll else 'start_page',
                header_lines=[dict(source=SECTION_NAMES.get(w.proxy.entries[row],w.proxy.entries[row]),
                    text=w.proxy.index(row,0).data(),collapsed=w.proxy.entries[row] in w.proxy.collapsed)
                    for row in w.proxy.header_positions],
                result_filters_header=w.filters.pane_header.detail.text(),results_after_filter=w.proxy.visible_hits,presented_results=len(w.proxy.source_rows))
            if w.proxy.visible_hits!=count:raise AssertionError('Collapsing changes the number after result filters.')
            if count and self.extra['visible_page']!='list':raise AssertionError('The result section disappeared behind the empty page.')
            if (source in w.proxy.collapsed)==expanded:raise AssertionError('The section did not reach the requested state.')
            return True
        self.wait_for(measure)

    def protocol_step(self,step):
        with self.report.lock:
            if step.get('reset'):
                for name in step['events']:
                    self.diagnostic_counts[name] = 0
                    self.diagnostic_durations.pop(name, None)
            minimum = step.get('from_ms')
            if minimum is None:
                counts = {name: self.diagnostic_counts[name] for name in step['events']}
            else:
                counts = {name: sum(count for elapsed, count in self.diagnostic_durations.get(name, {}).items()
                                    if elapsed >= minimum) for name in step['events']}
                self.extra['from_ms'] = minimum
            timed = {'qt_ui_event', 'qt_sidebar_event', 'related_rows_update', 'spelling_worker', 'result_table_paint'} & counts.keys()
            if timed:
                self.extra['time_measurements'] = [
                    dict(event=row['event'], duration_ms=row['elapsed_ms'],
                         **{key: row[key] for key in ('name', 'kind', 'widget', 'count', 'proxy_ms', 'cell_ms', 'delegate_ms', 'kit_ms') if key in row})
                    for row in self.diagnostic_events if row['event'] in timed and 'elapsed_ms' in row]
        total=sum(counts.values())
        self.extra.update(event_counts=counts,event_count=total,max=step['max'])
        if total>step['max']:raise AssertionError(f'The log contains {total} events; at most {step["max"]} expected.')
        if 'first_picture_ms' in step:
            times=[record.get('first_picture_ms',0) for record in self.diagnostic_events if record['event']=='ui_open']
            maximum=max(times,default=0)
            self.extra['first_picture_ms']=maximum
            if maximum>step['first_picture_ms']:raise AssertionError(f'First picture: {maximum} ms instead of at most {step["first_picture_ms"]}.')

    def execute_extra(self,step):
        w=self.window
        action=step['action']
        if self.inspection_action(step):return True
        if action == 'paint':
            from .test_run_painting import paint_step
            paint_step(self, step)
        elif action=='section':self.section_step(step)
        elif action=='sort':self.sort_results(step)
        elif action=='check_log':self.protocol_step(step)
        elif action=='interface':self.surface_step(step)
        elif action=='window_size':self.window_size_step(step)
        elif action=='mark_several':
            if 'results' in step:self.select_references(step['results'])
            else:self.select_names(step['names'],step)
        elif action=='context_menu': self.context_menu_step(step)
        elif action=='action': self.action_step(step)
        elif action=='filter_selection': self.filter_picker_step(step)
        elif action=='all_filters':
            self.dialog_inspector=True
            w.edit_all_filters()
            if self.dialog_inspector:
                self.dialog_inspector=False
                raise AssertionError('All search filters was not opened.')
            self.extra.update(self.extra.pop('filter_dialog',{}))
        elif action=='view':
            w.set_result_view(VIEWS[step['value']],save=False)
            self.extra['view']=w.tiles.mode
        elif action=='scroll': self.scroll_step(step)
        elif action=='pdf_search': self.pdf_search_step(step)
        elif action=='columns':
            header=w.table.horizontalHeader()
            self.extra.update(columns=[dict(index=i,text=header.model().headerData(i,Qt.Orientation.Horizontal),
                width=header.sectionSize(i),header_fully_readable=header.sectionSize(i)>=header.sectionSizeHint(i))
                for i in range(header.count()) if not header.isSectionHidden(i)],
                horizontal_scroll_bar=w.table.horizontalScrollBar().isVisible(),table_width=w.table.viewport().width())
            if any(not column['header_fully_readable'] for column in self.extra['columns']):raise AssertionError('A column header is cut off.')
        elif action=='window': self.extra.update(self.window_observer.snapshot())
        elif action=='desktop_screenshot': self.desktop_step(step)
        elif action=='downloads':
            self.history_step(step)
        elif action in ('rework_36', 'rework_37_38', 'rework_41'):
            from .test_run_rework import run_case
            run_case(self, step['case'])
        else:return False
        return True

    def desktop_step(self,step):
        if step.get('foreground'):
            from .windows_foreground import foreground_kind,focus_kind
            expected=step['foreground']
            if foreground_kind()=='unsupported':raise ConfigurationError('The foreground check needs Windows.')
            if step.get('focus'):focus_kind(expected)
            def ready():
                current=foreground_kind()
                self.extra.update(foreground=current,file_station_marking_confirmed=False)
                if current!=expected:return False
                self.capture_desktop(step);return True
            self.wait_for(ready,step.get('timeout_s',30))
        else:self.capture_desktop(step)

    def capture_desktop(self,step):
        from PySide6.QtGui import QImage, QPainter
        screens=QApplication.screens()
        area=screens[0].geometry()
        for screen in screens[1:]: area=area.united(screen.geometry())
        image=QImage(area.size(),QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.black)
        painter=QPainter(image)
        ok=True
        for screen in screens:
            shot=screen.grabWindow(0)
            if shot.isNull(): ok=False
            painter.drawPixmap(screen.geometry().translated(-area.topLeft()),shot)
        painter.end()
        name=step['name'] if step['name'].endswith('.png') else step['name']+'.png'
        if not ok or not image.save(str(self.directory/name)): raise OSError('Screenshot not available.')
        self.extra['desktop_screenshot']=name
        self.extra['screens']=len(screens)

    def history_step(self,step):
        w=self.window
        w.show_download_history()
        history=w.download_history
        started={'removed':False}
        def completed():
            if w.jobs: return False
            if step['operation']=='clear' and not started['removed']:
                self.extra['before']=len(history.rows)
                history.remove(tuple(history.rows))
                started['removed']=True
                return False
            self.extra['entries']=[dict(name=e['name'],source=e['source'],size=e['size'],loaded_at=e['loaded']) for e in history.rows]
            history.close()
            return True
        self.wait_for(completed)
