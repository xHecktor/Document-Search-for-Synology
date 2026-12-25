"""Reproducible, asynchronous UI scenarios. No credential or write-action steps."""
from dataclasses import replace
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
import time

from PySide6.QtCore import QObject, QTimer, Signal, Slot, Qt, QItemSelectionModel
from PySide6.QtWidgets import QLabel, QApplication
from .ui.kit import Button
from .ui.latency import run_event_loop, test_run_work

from .errors import ConfigurationError
from .config.settings import Config, FILE_LIMIT_DEFAULTS
from .test_run_report import SECTION_NAMES, RunReport, RecordedTransport, preview_state, secret_key
from .test_run_validation import EXTRA_KEYS, validate_extended
from .test_run_steps import ExtendedSteps
from .storage_status import storage_diagnosis,mapping_evidence

STEP_KEYS = {
    'search_word': {'value'}, 'mode': {'value'},
    'add_filter': {'field','operator','value','until'},
    'label': {'ids','names','link'}, 'storage_location': {'path'},
    'search': set(), 'wait_until': {'state','results_min','timeout_s','reason_contains','only_measure','comparison'},
    'check': {'sections','name_contains','status_contains','nas_call_count','open_via_contains','size_text','application_filter','sorted_sections','loaded_later_pages_min','missing_extension','preview_header','result_filters_empty','start_without_search_help','preview_loading_visible','preview_loading_or_text_start'},
    'mark_results': {'name','source','folder_contains'}, 'preview_loading': {'timeout_s'},
    'screenshot': {'name'}, 'setting': {'key','value'},
}
STEP_KEYS.update(EXTRA_KEYS)
# Actions that run with the user's spelling setting (plan 0460).
SPELLING_ACTIONS = frozenset({'real_search_words', 'spellcheck_languages', 'spellcheck_build',
                              'spellcheck_cases', 'search_words_replace', 'search_words_meant',
                              'search_words_menu', 'did_you_mean', 'spellcheck_setup', 'saved_search_text',
                              'terms_real', 'terms_window', 'as_typed_offer', 'as_typed_protection', 'real_as_typed',
                              'operator_undo', 'spellings', 'real_spellings', 'real_stall',
                              'spellings_content_variants', 'spellings_content_acceptance',
                              'spellings_content', 'real_spellings_content', 'real_match'})

# ``load_step`` and ``result_memory_mb`` replace ``preload_results``, ``cache_limit`` and ``drive_max_hits``. Plans
# 0400 and 0430 set ``load_step``; the old key is not accepted here (old user settings are still taken over in
# ``config/settings.py``).
SETTINGS = {'include_drive_shared','load_step','result_memory_mb','page_size',
            'preview_default','default_zoom','result_view','info_visible','preview_information',
            'timeout_seconds','doubleclick_action','hide_recycle','preview_visible','expand_default','remember_related_choices','sections',
            *FILE_LIMIT_DEFAULTS, 'download_cache_mb', 'download_keep_days'}


def validate_plan(value):
    from .config.legacy_names import TEST_PLAN_ACTION, TEST_PLAN_STEPS
    if isinstance(value, dict) and TEST_PLAN_STEPS in value or isinstance(value, list) and any(
            isinstance(step, dict) and TEST_PLAN_ACTION in step for step in value):
        raise ConfigurationError('This test plan uses the names of version 0.47.0 and earlier. '
                                 'Convert it with scripts/convert_test_plan.py.')
    if isinstance(value, list):
        value = {'steps':value}
    if not isinstance(value,dict) or set(value)-{'version','steps','on_error','purpose','language'}:
        raise ConfigurationError('Invalid test-run header.')
    if 'language' in value and value['language'] not in ('de', 'en', 'pseudo'):
        raise ConfigurationError('The test-run language must be de, en or pseudo.')
    # Plan 0481 states its purpose in the header (text only, not evaluated).
    if 'purpose' in value and (not isinstance(value['purpose'],str) or len(value['purpose'])>4096):
        raise ConfigurationError('Invalid test-run header.')
    if value.get('version',1) != 1 or value.get('on_error','cancel') not in ('cancel','continue'):
        raise ConfigurationError('Invalid test-run version or error handling.')
    steps=value.get('steps')
    if not isinstance(steps,list) or not 1 <= len(steps) <= 1000:
        raise ConfigurationError('The test run needs 1 to 1000 steps.')
    def no_secrets(obj):
        if isinstance(obj,dict):
            if any(secret_key(k) for k in obj):
                raise ConfigurationError('Sign-in data is not allowed in test-run files.')
            for child in obj.values(): no_secrets(child)
        elif isinstance(obj,list):
            for child in obj: no_secrets(child)
    no_secrets(value)
    if any(step.get('action')=='end' for step in steps[:-1] if isinstance(step,dict)):
        raise ConfigurationError('end is only allowed as the last action.')
    for step in steps:
        action=step.get('action') if isinstance(step,dict) else None
        if action not in STEP_KEYS or set(step)-STEP_KEYS[action]-{'action'}:
            raise ConfigurationError('Unknown step or step parameters that are not allowed.')
        validate_extended(step)
        if action in ('search_word','mode') and not isinstance(step.get('value'),str):
            raise ConfigurationError('Search word and mode need a text value.')
        if action == 'mode' and step['value'] not in ('all','name','content'):
            raise ConfigurationError('Unknown search mode.')
        if action == 'add_filter':
            from .search.criteria import encode
            encode(dict(field=step.get('field'),operator=step.get('operator'),value=step.get('value',''),end=step.get('until','')))
        if action == 'label':
            from .search.nas_query import NasQuery
            keys = set(step) & {'ids', 'names'}
            if len(keys) != 1 or step.get('link','or') not in ('or','and'):
                raise ConfigurationError('A label needs either IDs or names, and OR or AND.')
            values = step[next(iter(keys))]
            if not isinstance(values, list) or len(values) > 100 or any(not isinstance(v, str) or not v.strip() or len(v) > 512 for v in values):
                raise ConfigurationError('A label needs a list of valid IDs or names.')
            if 'ids' in step:
                NasQuery(labels=tuple(step['ids']))
        if action == 'storage_location' and (not isinstance(step.get('path'),str) or step['path'] and not step['path'].startswith('/')):
            raise ConfigurationError('A storage location needs a NAS path or an empty text.')
        if action in ('screenshot','desktop_screenshot','mark_results'):
            if not isinstance(step.get('name'),str) or not step['name']:
                raise ConfigurationError('The name is missing.')
        if action in ('screenshot','desktop_screenshot') and (step['name'] in ('.','..') or not re.fullmatch(r'[\w .-]{1,100}', step['name'])):
            raise ConfigurationError('The screenshot name must be a simple filename.')
        if action == 'setting':
            if step.get('key') not in SETTINGS:
                raise ConfigurationError('This setting is not allowed in a test run.')
            Config.from_settings({step['key']:step.get('value')})
        if 'timeout_s' in step and (type(step['timeout_s']) not in (int,float) or not 0 < step['timeout_s'] <= 3600):
            raise ConfigurationError('The timeout must be between 0 and 3600 seconds.')
        if action == 'wait_until':
            if 'comparison' in step and (not step.get('only_measure') or step['comparison'] not in {'basis', 'extended'}):
                raise ConfigurationError('A search comparison needs only_measure and basis or extended.')
            if 'only_measure' in step and (type(step['only_measure']) is not bool or 'results_min' in step or step.get('state', 'done') != 'done'):
                raise ConfigurationError('only_measure applies only to the total duration of a search.')
            if step.get('state','done') not in ('done','incomplete') or ('results_min' in step and (type(step['results_min']) is not int or step['results_min'] < 0)):
                raise ConfigurationError('Invalid wait condition.')
            if step.get('state')=='incomplete':
                if not isinstance(step.get('reason_contains'),str) or not step['reason_contains'].strip() or 'results_min' in step:
                    raise ConfigurationError('An incomplete state needs reason_contains and no number of results.')
            elif 'reason_contains' in step:
                raise ConfigurationError('reason_contains applies only to incomplete.')
        if action == 'check':
            if not set(step)-{'action'}:
                raise ConfigurationError('Give at least one check.')
            if 'sections' in step and (not isinstance(step['sections'],dict) or any(k not in ('universal','drive','recycle_bin') or type(v) is not int or v < 0 for k,v in step['sections'].items())):
                raise ConfigurationError('The section check needs counts for universal, drive or recycle_bin.')
            for key in ('name_contains','status_contains'):
                if key in step and not isinstance(step[key],str):
                    raise ConfigurationError('The text check needs text.')
    plan = dict(version=1, on_error=value.get('on_error','cancel'), steps=steps)
    if 'language' in value:
        plan['language'] = value['language']
    return plan


def load_plan(path):
    path=Path(path)
    if path.stat().st_size > 2*1024*1024:
        raise ConfigurationError('The test-run file is too large.')
    return validate_plan(json.loads(path.read_text(encoding='utf-8-sig')))


def validate_configured_download_plan(plan):
    """Only one explicitly selected Drive file may reach the actual download folder."""
    steps = plan.get('steps', ())
    if (plan.get('on_error') != 'cancel' or len(steps) != 7
            or steps[0] != {'action':'setting','key':'include_drive_shared','value':True}
            or steps[2] != {'action':'mode','value':'name'}
            or steps[3] != {'action':'search'}):
        raise ConfigurationError('The original download target is allowed only for the limited single check.')
    if (set(steps[1]) != {'action','value'} or steps[1]['action'] != 'search_word'
            or not isinstance(steps[1]['value'],str) or not 1 <= len(steps[1]['value']) <= 180
            or set(steps[4]) != {'action','state','timeout_s'}
            or steps[4]['action'] != 'wait_until' or steps[4]['state'] != 'done'
            or type(steps[4]['timeout_s']) is not int or not 1 <= steps[4]['timeout_s'] <= 180
            or set(steps[5]) != {'action','name','source'}
            or steps[5]['action'] != 'mark_results' or steps[5]['source'] != 'drive'
            or not isinstance(steps[5]['name'],str) or not 1 <= len(steps[5]['name']) <= 255
            or set(steps[6]) != {'action','name','timeout_s'}
            or steps[6]['action'] != 'action' or steps[6]['name'] != 'download'
            or type(steps[6]['timeout_s']) is not int or not 1 <= steps[6]['timeout_s'] <= 240):
        raise ConfigurationError('Only one clearly selected Drive file may be loaded.')


def make_service(config, report, *, transport_factory=None, secondary=False, **kwargs):
    """Observe every client created by the normal service, including renewal reads."""
    from .api.client import DsmClient
    from .api.transport import HttpsTransport
    from .search.service import DocumentService
    holder={}
    def factory(session):
        current=holder['service'].config
        inner=transport_factory() if transport_factory else HttpsTransport(current.dsm_url, timeout=current.timeout_seconds,ca_bundle=current.ca_bundle,account=current.account_id)
        observed = RecordedTransport(inner, report, account_id=current.account_id, secondary=secondary)
        return DsmClient(observed, session=session, session_seconds=current.session_minutes*60)
    service=DocumentService(config,client_factory=factory,**kwargs)
    holder['service']=service
    if transport_factory is None:
        service.network_probe = True
    # A test never opens a login dialog or silently uses retained passwords.
    service.sessions().auto_blocked=True
    return service


class ReportWriteError(Exception):
    """Only raised at the report persistence boundary."""


class TestRun(ExtendedSteps, QObject):
    finished=Signal(int)

    def __init__(self,window,plan,directory,*,report=None,configured_download_destination=False):
        super().__init__(window)
        self.window=window
        self.plan=validate_plan(plan)
        self.use_configured_download_directory=bool(configured_download_destination)
        self.directory=Path(directory)
        self.report=report or RunReport()
        self.position=0
        self.active=None
        self.waiting=None
        self.close_probe=None
        self.close_requested_by_runner=False
        self.pending_failure=False
        self.finishing=False
        self.done=False
        self._executing_step=False
        self.draining=False
        self.extra={}
        self.timer=QTimer(self)
        self.timer.setInterval(20)
        self.timer.timeout.connect(self.tick)
        self.label=QLabel('Test run prepared')
        self.cancel_button=Button('Cancel test run')
        window.statusBar().addPermanentWidget(self.label)
        window.statusBar().addPermanentWidget(self.cancel_button)
        self.cancel_button.clicked.connect(self.cancel)
        self._failed_tasks=set()
        self._task_kinds={}
        self.session_expired = False
        self.trace_cursor=0
        self._preview_kinds={}
        self._wired_tasks=set()
        self._task_events_connected=False
        # Copy of the user's store of terms; the plan must leave nothing behind.
        from .test_run_addendum_p import terms_snapshot
        self.terms_baseline=terms_snapshot(window)

    def start(self):
        try:
            self._start()
        except Exception as error:
            self.done=True
            self.timer.stop()
            if hasattr(self,'recorder'): self.teardown_extended()
            self.report.data['error']=self.report.exception(error)
            try:
                self.report.write(self.directory)
            except OSError:
                pass
            self.finished.emit(1)

    def _start(self):
        self.directory.mkdir(parents=True,exist_ok=True)
        self.window.test_run_runner = self
        self.window.keepalive_timer.stop()
        if not self.window.demo:
            self.window.service.sessions().auto_blocked = True
            session = self.window.service.vault().session()
            if session:
                self.report.remember_secrets({'sid': session.sid})
        self.setup_extended()
        self.report.write(self.directory)
        from .ui.workers import TASK_EVENTS
        TASK_EVENTS.created.connect(self.observe_task)
        self._task_events_connected=True
        self.timer.start()
        QTimer.singleShot(0,self.tick)

    def measurements(self):
        from .ui.window_input import application_filters
        w=self.window
        if len(w.config.accounts) > 1:
            self.report.remember_secondary_hits(w.model.rows, w.config.account_id)
        query = w.search_state.active.query if w.search_state.active else None
        if query is not None and query.photos:
            self.report.remember_private_inputs(*(value for _, value in query.photo_terms),
                                                query.photo_concept, query.photo_album)
        filters = w.proxy.filters
        self.report.remember_private_inputs(filters.photo_tag, filters.photo_place, filters.photo_person)
        from .search.result_filters import PHOTO_FACETS
        for hit, _ in w.model.rows:
            if hit.from_photos:
                photos = [value for field in PHOTO_FACETS for value in getattr(hit, field)]
                if hit.photo_coordinates:
                    lat, lon = hit.photo_coordinates
                    photos.append(f'{lat:.5f}, {lon:.5f}')
                self.report.remember_private_inputs(hit.name, hit.share_path, hit.nas_path, *photos)
        counts={SECTION_NAMES.get(key,key):w.proxy.filtered_counts.get(key,0)
                for key in ('universal','drive','recycle_bin')}
        statuses=[w.search_bar.sentence,w.status.text(),w.result_status.summary.text(),
                  w.result_status.extra,w.total.text(),w.drive.status,w.preview.message.text()]
        return dict(diagnosis_events=self.diagnostic_events[self.diagnostic_cursor:],interface_errors=[r for r in self.diagnostic_events[self.diagnostic_cursor:] if r['event'] in ('ui_exception','failure')],sections=counts,loaded=len(w.model.rows),
                    status_lines=statuses,application_filter=len(application_filters()),
                    **self.result_list_measurements(),
                    preview=w.preview.stack.currentWidget().objectName() or type(w.preview.stack.currentWidget()).__name__,
                    preview_state=preview_state(w.preview),
                    ui_history=[r for r in w.activity.records if r['number']>self.trace_cursor],
                    ui_time_groups={k:v for k,v in w.activity.timings.items()},
                    storage_status=[storage_diagnosis(h,p,mapping_configured=mapping_evidence(getattr(w.service,'resolver',None),h))
                                    for h,p in w.selected_rows()])

    def observe_task(self,task):
        identifier=task.identifier
        self._task_kinds[identifier]=task.kind
        if identifier in self._wired_tasks: return
        self._wired_tasks.add(identifier)
        task.signals.failed.connect(self.task_failed)
        task.signals.exception_raised.connect(self.task_exception)
        task.signals.completed.connect(self.task_completed)

    @Slot(int, str, object)
    def task_completed(self,identifier,kind,value):
        if kind in {"preview","preview_full"}:
            self._preview_kinds[identifier]=getattr(value,"kind",None)

    def filtered_rows(self):
        yield from self.window.proxy.ordered_source_rows()

    def filtered_hits(self):
        for row in self.filtered_rows():
            yield self.window.model.rows[row][0]

    def wire_tasks(self):
        for task in tuple(self.window.jobs.values()):
            self.observe_task(task)

    @Slot(int, str, object)
    def task_exception(self,identifier,kind,error):
        with self.report.lock:
            self.report.data.setdefault('exceptions',[]).append(dict(job=identifier,kind=kind,**self.report.exception(error)))

    @Slot(int, str, str, bool)
    def task_failed(self,identifier,kind,text,expired):
        self._failed_tasks.add(identifier)
        if expired:
            self.session_expired = True
            text = "Session expired, sign in again"
        with self.report.lock:
            self.report.data.setdefault('interface_errors',[]).append(dict(kind=kind,message=self.report.clean(text),session_expired=expired))

    def idle(self):
        w=self.window
        return (not getattr(getattr(getattr(w, 'search_flow_part', None), 'related', None), '_pending_expansions', None)
                and not w.jobs and not w.loading and not w.prefetch_pending and not w.filter_timer.isActive() and not w.drive.running
                and not w.batch.active and not w.tiles.jobs and not w.files.confirming and not w.files.pending_actions
                and not w.transfers.busy)

    def counting(self):
        """Count, photos or spellings of the search are still running; the footer then still shows the progress.

        "Finished" once waited only for the search. If the answer of the count came later (Windows CI), the progress
        bar was still visible in the next step (``test_stability_0400``)."""
        flow = getattr(self.window, 'search_flow_part', None)
        progress = getattr(flow, 'search_progress', None)
        if progress is None:
            return False
        related = getattr(flow, 'related', None)
        spelling = getattr(related, 'spellings_pending', None)
        return (getattr(progress, 'count_state', None) == 'pending' or getattr(progress, 'photos_id', None) is not None
                or bool(callable(spelling) and spelling()))

    def record_search_comparison(self, comparison, *, finished):
        result = self.window.count_presentation()
        native = result.native_file if result.universal_applicable and not result.native_minimum else None
        loaded = finished and result.completed
        current = (native, result.visible, loaded)
        self.extra.update(nas_files=native, search_complete=loaded)
        if comparison == 'basis':
            self._search_baseline = current
            return
        baseline = getattr(self, '_search_baseline', None)
        if baseline is None:
            self.extra.update(comparison_scale='only_measure',
                              comparison_notice='No verdict: a measurement of the basic search is missing.')
            return
        base_native, base_visible, base_loaded = baseline
        self.extra.update(nas_files_basis=base_native, visible_results_basis=base_visible,
                          search_complete_basis=base_loaded)
        if native is not None and base_native is not None:
            self.extra['comparison_scale'] = 'nas_files'
            if native < base_native:
                raise AssertionError('According to Universal Search, the extended search returns fewer files than the'
                                     ' basic search.')
        elif loaded and base_loaded:
            self.extra['comparison_scale'] = 'visible_results'
            if result.visible < base_visible:
                raise AssertionError('The extended search returns fewer visible results than the basic search.')
        else:
            self.extra.update(comparison_scale='only_measure',
                              comparison_notice='No verdict: total numbers of the NAS are missing or are only lower limits, '
                                                'and at least one load is incomplete.')

    def tick(self):
        if self.done or self._executing_step: return
        # The tick of the test run is no Qt event of the app (``qt_ui_event``).
        timing = getattr(QApplication.instance(), 'event_timing', None)
        if timing is not None:
            timing.exclude_current()
        try:
            self.wire_tasks()
            if self.dialog_error:
                error,self.dialog_error=self.dialog_error,None
                raise error
            if self.finishing:
                if self.idle(): self.finish()
                return
            if self.draining:
                if not self.idle(): return
                self.draining=False
            if self.window.closing and self.position<len(self.plan['steps']) and not (self.active and self.active['action']=='end'):
                self.cancel()
                return
            if self.waiting:
                condition,deadline=self.waiting
                self._executing_step=True
                try:ready=condition()
                finally:self._executing_step=False
                if self.finishing or self.done:
                    return
                if ready:
                    self.waiting=None
                    self.complete()
                elif time.monotonic()>=deadline:
                    raise TimeoutError('The wait condition was not met within the timeout.')
                return
            if self.position>=len(self.plan['steps']):
                self.begin_finish()
                return
            step=self.plan['steps'][self.position]
            self.extra={}
            self.step_windows={widget for widget in QApplication.topLevelWidgets() if widget.isVisible()}
            self.report.step_number=self.position+1
            self.active=dict(number=self.position+1,action=step['action'],parameter=step,ok=False)
            self.active_started=time.monotonic()
            self.label.setText(f"Test run {self.position+1}/{len(self.plan['steps'])}: {step['action']}")
            self._executing_step=True
            try:
                self.execute(step)
            finally:
                self._executing_step=False
            if self.finishing or self.done:
                return
            if self.dialog_error:
                error,self.dialog_error=self.dialog_error,None
                raise error
            if not self.waiting: self.complete()
        except ReportWriteError as error:
            self.stop_after_write_error(error.__cause__)
        except Exception as error:
            if self.done:
                return
            try:
                self.fail(error)
            except ReportWriteError as write_error:
                self.stop_after_write_error(write_error.__cause__)

    def write_report(self):
        try:
            self.report.write(self.directory)
        except OSError as error:
            raise ReportWriteError() from error

    def stop_after_write_error(self, error):
        self.done=True
        self.timer.stop()
        self.pending_failure=True
        self.report.data['error']=self.report.exception(error)
        self.window.cancel()
        self.window.test_run_active=False
        self.teardown_extended()
        if self._task_events_connected:
            from .ui.workers import TASK_EVENTS
            TASK_EVENTS.created.disconnect(self.observe_task)
            self._task_events_connected=False
        self.finished.emit(1)

    def wait_for(self,condition,seconds=120):
        self.waiting=(condition,time.monotonic()+seconds)

    def execute(self,step):
        w=self.window
        action=step['action']
        if self.execute_extra(step): return
        if action=='search_word':
            w.search_input.setText(step['value'])
        elif action=='mode':
            w.mode.setCurrentIndex(w.mode.findData(step['value']))
        elif action=='add_filter':
            w.nas_filters.add(dict(field=step['field'],operator=step['operator'],value=step.get('value',''),end=step.get('until','')))
        elif action=='label':
            if 'names' in step:
                self.resolve_label_names(step)
            else:
                self.apply_labels(tuple(step['ids']), step)
        elif action=='storage_location':
            filters=replace(w.filters.values(),share_prefix=step['path'],folders=())
            w.filters.restore(filters)
            w.pending_filters=filters
            w.commit_filters()
        elif action=='search':
            deadline = time.monotonic() + 15

            def start_when_enabled():
                if not w.search_button.isEnabled():
                    if time.monotonic() >= deadline:
                        reason = w.search_button.toolTip()
                        raise ConfigurationError(f'Search still blocked after 15 seconds. {reason}')
                    return False
                self.sorted_pages = self.paging_resets = 0
                self.search_measurement = (time.monotonic(), self.report.step_number,
                                           w.search_flow_part.search_progress.query_generation)
                w.search_button.click()
                self.wire_tasks()
                return True

            if not start_when_enabled():
                self.wait_for(start_when_enabled, seconds=15)
        elif action=='wait_until':
            measurement = getattr(self, 'search_measurement', None)
            timeout = step.get('timeout_s', 120)
            observation_end = (measurement[0] if measurement and step.get('only_measure') else time.monotonic()) + timeout

            def ready():
                if 'results_min' in step:
                    current = w.search_flow_part.search_progress.query_generation
                    if measurement is not None and current == measurement[2]:
                        return False
                    visible = w.proxy.rowCount() - len(w.proxy.header_positions)
                    if visible >= step['results_min']:
                        self.extra['visible_results'] = visible
                        if measurement is not None:
                            elapsed = (time.monotonic() - measurement[0]) * 1000
                            self.extra['first_results_ms'] = round(elapsed, 2)
                            if elapsed >= timeout * 1000:
                                raise AssertionError('The first visible results reached the time limit.')
                        return True
                    return False
                if step.get('only_measure'):
                    finished = self.idle()
                    if not finished and time.monotonic() < observation_end:
                        return False
                    self.extra['search_done'] = finished
                    if measurement is not None:
                        elapsed = round((time.monotonic() - measurement[0]) * 1000, 2)
                        self.extra['total_duration_ms' if finished else 'observed_ms'] = elapsed
                        progress = w.search_flow_part.search_progress
                        self.extra['search_terms_planned'] = sum(not item.excluded for item in progress.search_variants)
                        self.extra['search_terms_queried'] = len(progress.fetched_variants)
                        first = getattr(progress, 'first_visible_page_at', None)
                        if first is not None:
                            self.extra['first_nas_page_ms'] = round((first - measurement[0]) * 1000, 2)
                        with self.report.lock:
                            calls = [call for call in self.report.data['nas_calls']
                                     if call.get('step', 0) >= measurement[1] and 'search_expression' in call]
                        self.extra['nas_search_calls'] = len(calls)
                        self.extra['nas_search_expressions'] = list(dict.fromkeys(call['search_expression'] for call in calls))
                        self.extra['nas_queries'] = [
                            {key: call[key] for key in ('search_expression', 'offset', 'duration_ms') if key in call}
                            for call in calls]
                        self.extra['visible_results'] = w.proxy.visible_hits
                    try:
                        if measurement is not None and (comparison := step.get('comparison')):
                            self.record_search_comparison(comparison, finished=finished)
                    finally:
                        if not finished:
                            w.search_flow_part.cancel_search()
                            self.draining = True
                    return True
                if not self.idle() or self.counting(): return False
                if self.session_expired:
                    raise ConfigurationError("Session expired, sign in again")
                if step.get('state')=='incomplete':
                    reasons=[]
                    if w.paused and w.stalled_offset is not None:reasons.append(w.status.text())
                    if w.drive.enabled and w.drive.incomplete:reasons.append(w.drive.status)
                    reason='; '.join(reasons)
                    self.extra.update(search_complete=False,reason=reason)
                    if not reasons:raise AssertionError('The search is complete, but incomplete was expected.')
                    if step['reason_contains'].casefold() not in reason.casefold():raise AssertionError('The reason for the incomplete state differs.')
                    return True
                if w.paused and w.stalled_offset is not None:
                    raise AssertionError('The search was interrupted by an API or session error.')
                if w.drive.enabled and w.drive.available is not False and w.drive.incomplete:
                    raise AssertionError('The Drive search is incomplete; see the status and the API report.')
                return True
            self.wait_for(ready, timeout + (1 if step.get('only_measure') else 0))
        elif action=='check':
            self.check_extended(step)
            measured=self.measurements()
            for source,count in step.get('sections',{}).items():
                if measured['sections'][source]!=count:
                    raise AssertionError(f'Section {source}: {measured["sections"][source]} instead of {count}.')
            if 'name_contains' in step and not any(step['name_contains'] in hit.name for hit in self.filtered_hits()):
                raise AssertionError('No loaded result contains the expected name.')
            if 'status_contains' in step and not any(step['status_contains'] in line for line in measured['status_lines']):
                raise AssertionError('The expected text is missing in the status lines.')
        elif action=='mark_results':
            self.select_names([step['name']],step)
        elif action=='preview_loading':
            self.load_preview(step)
        elif action=='screenshot':
            name=step['name'] if step['name'].endswith('.png') else step['name']+'.png'
            with test_run_work():
                w.repaint()
                if not w.grab().save(str(self.directory/name)):
                    raise OSError('The screenshot could not be saved.')
            self.active['screenshot']=name
        elif action=='setting':
            key=step['key']
            if key=='expand_default':
                w.expand_check.setChecked(step['value'])
                self.extra['similar_terms']=w.expand_check.isChecked()
                return
            if key=='preview_visible':
                w.preview_button.setChecked(step['value'])
                self.extra['preview_visible']=w.preview_button.isChecked()
                return
            if key=='sections':
                w.drive.set_sections_preference(step['value'], save=False)
                self.extra['sections'] = w.proxy.sections
                if w.proxy.sections != step['value']:
                    raise AssertionError('The section view was not switched.')
                return
            if key=='hide_recycle':
                w.filters.include_recycle.setChecked(not step['value'])
                w.filter_timer.stop()
                w.commit_filters()
                self.extra['hide_recycle']=w.filters.values().exclude_recycle
                return
            values=w.config.to_settings()
            values[key]=step['value']
            config=Config.from_settings(values)
            w.config=config
            w.service.config=config
            if key=='result_view': w.set_result_view(config.result_view,save=False)
            if key=='info_visible': w.preview.details_button.setChecked(config.info_visible)
            if key=='preview_information': w.preview.set_information_mode(config.preview_information,save=False)
            if key=='default_zoom': w.preview.restore_zoom(config.default_zoom,100)
            if key=='preview_default' and config.preview_default in ('right','bottom'):
                w.set_preview_position(config.preview_default)
                w.preview_button.setChecked(True)
            if key in FILE_LIMIT_DEFAULTS:
                self.extra.update(key=key, mb=getattr(config, key))
            w.prepare_query()

    def apply_labels(self, ids, step):
        w = self.window
        w.nas_filters.base = replace(w.nas_filters.base, labels=tuple(ids),
            label_match='all' if step.get('link') == 'and' else 'any')
        w.nas_filters.changed.emit()

    def resolve_label_names(self, step):
        from .ui.workers import Task
        w = self.window
        state = dict(done=False, error=None)
        w.request_id += 1
        task = Task(w.request_id, 'test_run_labels', lambda event: w.service.drive_labels(event))
        def ready(identifier, kind, rows):
            if self.finishing or self.done:
                return
            try:
                ids = []
                for name in step['names']:
                    matches = [row['label_id'] for row in rows if row['name'].casefold() == name.casefold()]
                    if not matches:
                        raise ConfigurationError(f'Label “{name}” not found')
                    if len(matches) != 1:
                        raise ConfigurationError(f'Label “{name}” is ambiguous')
                    ids.append(matches[0])
                w.set_label_catalog(rows)
                self.apply_labels(ids, step)
                self.active['labels'] = [dict(name=name, id=key) for name, key in zip(step['names'], ids)]
            except Exception as error:
                state['error'] = error
            state['done'] = True
        def failed(identifier, kind, text, expired):
            state.update(done=True, error=ConfigurationError('Session expired, sign in again' if expired else text))
        task.signals.completed.connect(ready)
        task.signals.failed.connect(failed)
        task.signals.finished.connect(w.finished)
        w.jobs[task.identifier] = task
        self.observe_task(task)
        w.pool.start(task)
        def complete():
            if state['error']:
                raise state['error']
            return state['done']
        self.wait_for(complete)

    def load_preview(self,step):
        w=self.window
        hit,path=w.selected()
        if hit is None or hit.is_dir or not hit.readable:
            raise ConfigurationError('Mark a readable file for the preview.')
        w.preview_button.setChecked(True)
        w.clear_preview()
        w.preview_timer.stop()
        w.preview.show_details(hit,path,w.search_input.text())
        from .ui.activity import row_key
        expected=row_key(hit)
        before=set(self._failed_tasks)
        w.files.act(hit,'preview')
        self.wire_tasks()
        def ready():
            current,route=w.selected()
            state=preview_state(w.preview)
            self.extra['preview_details']=dict(selection=row_key(current),requested=expected,
                widget=type(w.preview.stack.currentWidget()).__name__,state=state,first_page_picture_drawn=w.preview.pdf.image_painted,
                cache_status=route.availability.value if route else 'unknown')
            if current is None or row_key(current)!=expected:raise AssertionError('The preview selection has changed.')
            failures={i for i in self._failed_tasks-before if self._task_kinds.get(i) in ('file_preview','file_prepare','preview','preview_full','preview_prepare')}
            if failures or state=='error':
                self.extra['preview_details']['error']=w.preview.message.text()
                raise AssertionError('The preview could not be loaded; see the preview state and the API report.')
            if w.preview_id is not None or w.preview_timer.isActive():return False
            if not w.preview.content_ready() and state in ('notice','empty'):
                raise AssertionError('No document preview was returned for the marked file.')
            return w.preview.content_ready() and state=='loaded'
        self.wait_for(ready,step.get('timeout_s',120))

    def complete(self):
        if any(record['event']=='ui_exception' for record in self.diagnostic_events[self.diagnostic_cursor:]):raise AssertionError('Exception in the interface; see diagnosis_events.')
        if self.active.get('action') in ('interface','window_size'):
            from .test_run_window_metrics import foreign_windows
            rows=foreign_windows(self.window,*self.surface_dialogs)
            self.extra['foreign_windows']=rows
            if rows:raise AssertionError('Foreign windows: '+str(rows))
        self.active['ok']=True
        self.record_step()

    @test_run_work()
    def record_step(self):
        if self.close_probe is not None:
            probe, self.close_probe = self.close_probe, None
            try:
                probe.close(self.extra)
            except Exception as error:
                self.note_step_error(error)
        measurements = {}
        try:
            if self.active.get('action') in ('interface','window_size') and 'foreign_windows' not in self.extra:
                from .test_run_window_metrics import foreign_windows
                self.extra['foreign_windows']=foreign_windows(self.window,*self.surface_dialogs)
            measurements = self.measurements()
        except Exception as error:
            self.note_step_error(error)
        if 'error' in self.active and self.plan['on_error'] == 'cancel':
            try:
                self.begin_finish()
            except Exception as error:
                self.note_step_error(error)
        self.active['duration_ms']=round((time.monotonic()-self.active_started)*1000,3)
        self.active['values']={**measurements,**self.extra}
        self.ocr_reaction_events = None
        self.trace_cursor=self.window.activity.sequence
        self.diagnostic_cursor=len(self.diagnostic_events)
        self.effect_step=False
        self.report.data['steps'].append(self.report.clean(self.active))
        self.position+=1
        self.active=None
        self.write_report()

    def fail(self, error):
        failed_action=self.active is not None and self.active['action']=='action'
        self.note_step_error(error)
        try:
            self.recover_failed_step(failed_action)
        except Exception as cleanup_error:
            self.note_step_error(cleanup_error)
        self.dialog_inspector=None;self.dialog_error=None
        self.waiting=None
        self.record_step()

    def note_step_error(self, error):
        self.pending_failure=True
        if self.active is None:
            self.active=dict(number=self.position+1,action='test_run',ok=False)
            self.active_started=time.monotonic()
        self.active['ok']=False
        details = self.report.exception(error)
        if 'error' in self.active:
            self.active.setdefault('follow_up_errors', []).append(details)
        else:
            self.active['error'] = details

    def recover_failed_step(self, failed_action):
        if failed_action and getattr(self,'use_configured_download_directory',False):
            self.extra.setdefault('transfers', [
                dict(state=row.state,network_bytes=row.network_bytes,
                     edited_bytes=row.transferred,size_known=row.total is not None,
                     error_present=bool(row.error))
                for row in self.window.transfers.manager.snapshots()
            ])
        from shiboken6 import isValid
        opened=[dialog for dialog in QApplication.topLevelWidgets() if dialog not in getattr(self,'step_windows',set()) and dialog is not self.window and dialog.isVisible()]
        self.extra['closed_after_error']=[dialog.windowTitle() for dialog in opened]
        for dialog in opened:
            if isValid(dialog):
                dialog.reject() if hasattr(dialog,'reject') else dialog.close()
                self.surface_dialogs.discard(dialog)
        if failed_action and not self.idle():
            self.window.cancel()
            self.window.transfers.cancel()
            self.window.preview_timer.stop()
            self.draining=True

    def cancel(self):
        if self.done or self.finishing: return
        try:
            self.abort('Test run canceled.')
        except ReportWriteError as error:
            self.stop_after_write_error(error.__cause__)

    def abort(self, message):
        self.pending_failure=True
        self.report.data['canceled']=True
        if self.active:
            self.active['error']=dict(type='Abgebrochen',message=message)
            self.record_step()
        self.begin_finish()

    def window_close_requested(self, event):
        if self.done or self.close_requested_by_runner:
            return
        from threading import main_thread
        from .ui.latency import stack_locations

        self.report.data['unexpected_close'] = dict(
            event=event.type().name, spontaneous=event.spontaneous(),
            trigger='system' if event.spontaneous() else 'qt',
            main_thread_stack=stack_locations(main_thread().ident),
            step=dict(number=self.active['number'], action=self.active['action']) if self.active else None)
        try:
            self.abort('The main window was closed during the test run.')
        except ReportWriteError as error:
            self.stop_after_write_error(error.__cause__)
        finally:
            if not self.done:
                try:
                    self.finish()
                except ReportWriteError as error:
                    self.stop_after_write_error(error.__cause__)

    def begin_finish(self):
        if self.finishing:
            return
        self.finishing=True
        self.waiting=None
        if self.pending_failure:
            self.window.cancel()
            self.window.transfers.cancel()
            self.window.preview_timer.stop()

    def finish(self):
        self.done=True
        self.timer.stop()
        if self.window.paused and self.window.stalled_offset is not None:
            self.pending_failure=True
        if self.session_expired:
            self.pending_failure = True
            self.report.data['session_errors'] = 'Session expired, sign in again'
        self.report.data['passed']=not self.pending_failure
        self.report.data['ended']=datetime.now(timezone.utc).isoformat()
        self.report.data['values']=self.measurements()
        self.teardown_extended()
        self.write_report()
        self.label.setText('Test run passed' if not self.pending_failure else 'Test run failed')
        self.cancel_button.setEnabled(False)
        self.window.test_run_active=False
        if self._task_events_connected:
            from .ui.workers import TASK_EVENTS
            TASK_EVENTS.created.disconnect(self.observe_task)
            self._task_events_connected=False
        self.finished.emit(1 if self.pending_failure else 0)


def run_cli(app, config, store, source, directory=None, *, configured_download_destination=False,
            started_at=None, imports_elapsed=0.0):
    started_at = time.perf_counter() if started_at is None else started_at
    sequence = tuple(Path(path) for path in source) if isinstance(source, (list, tuple)) else (Path(source),)
    target = Path(directory) if directory else sequence[0].with_name('test-run-' + datetime.now().strftime('%Y%m%d-%H%M%S'))
    report = RunReport()
    multiple = len(sequence) > 1
    if multiple:
        report.data['plans'] = [dict(file=path.name, passed=False, begun=None) for path in sequence]

    def startup_failure(error):
        report.data['error'] = report.exception(error)
        if sys.stderr is not None:
            print(f"The test run could not be started: {report.data['error']['message']}", file=sys.stderr, flush=True)
        try:
            report.write(target)
        except OSError:
            pass

    try:
        target.mkdir(parents=True, exist_ok=True)
        from .ui.test_run_consent import require_permission
        consent_started = time.perf_counter()
        require_permission(config)
        started_at += time.perf_counter() - consent_started
        plans = [load_plan(path) for path in sequence]
        if configured_download_destination:
            for plan in plans:
                validate_configured_download_plan(plan)
        report.write(target)
        startup_spelling = config.spelling_enabled
        accounts = tuple(replace(account, history_enabled=False, keep_connection=False, logout_on_exit=False)
                         for account in config.with_account_settings().accounts)
        config = replace(config, accounts=accounts, history_enabled=False, spelling_enabled=False,
                         keep_connection=False, logout_on_exit=False)
        offline_actions = {'paint', 'language_check', 'text_comparison', 'language_restart'}
        offline_plans = [all(step['action'] in offline_actions for step in plan['steps']) for plan in plans]
        if not all(offline_plans):
            config.require_connection()
    except Exception as error:
        startup_failure(error)
        return 1

    outcomes = []
    from . import diagnostics, i18n
    previous_language = getattr(app, '_sds_language', None)
    previous_quit = app.quitOnLastWindowClosed()
    app.setQuitOnLastWindowClosed(False)

    def start_plan(index):
        plan_started = started_at if index == 0 else time.perf_counter()
        language = plans[index].get('language', 'de')
        if getattr(app, '_sds_language', None) != language:
            i18n.install_translations(app, language)
        plan_report = report
        folder = target
        if multiple:
            folder = target / f'plan-{index + 1:02d}'

            def publish(data):
                report.data['plans'][index] = dict(file=sequence[index].name, folder=folder.name, **data)
                report.write(target)

            plan_report = RunReport(publish)
        from .downloads import DownloadStore, account_scope
        plan_report.remember_accounts(config.with_account_settings().accounts)

        def service_factory(account_config):
            account_config = replace(account_config, history_enabled=False, keep_connection=False, logout_on_exit=False)
            cache = DownloadStore(folder / 'downloads', scope=account_scope(account_config.dsm_url, account_config.username),
                                  days=account_config.download_keep_days, max_mb=account_config.download_cache_mb)
            return make_service(account_config, plan_report, download_store=cache,
                                secondary=account_config.account_id != config.account_id)

        offline = offline_plans[index]
        window_store = store
        if offline:
            from .config.settings import SettingsStore
            from .ui.demo import DemoService
            service_factory = DemoService
            service = DemoService(Config(history_enabled=False, spelling_enabled=False))
            window_store = SettingsStore(folder / 'paint-settings.json')
        else:
            service = service_factory(config)
            session = service.vault().session()
            if session is None:
                raise ConfigurationError('No saved DSM session. Sign in normally in the application first.')
            plan_report.remember_secrets({'sid': session.sid})
            report.remember_secrets({'sid': session.sid})
        from PySide6.QtCore import QSettings
        saved_layout = QSettings(str(store.path.with_name('layout.ini')), QSettings.Format.IniFormat)
        inspection_layout = QSettings(str(folder / 'layout.ini'), QSettings.Format.IniFormat)
        inspection_layout.clear()
        for key in saved_layout.allKeys():
            inspection_layout.setValue(key, saved_layout.value(key))
        startup_stalls, startup_short_stalls, startup_qt = [], [], []
        needs_typing = any(step['action'] == 'start_input' for step in plans[index]['steps'])
        # Plan 0460 checks with the user's own spelling setting and dictionaries; otherwise the check would always
        # be off in the test run.
        needs_spelling = needs_typing or any(step['action'] in SPELLING_ACTIONS for step in plans[index]['steps'])
        window = None

        def record_startup(record):
            if record['event'] == 'ui_stall':
                startup_stalls.append((window is None or getattr(window, 'first_paint_at', None) is None, record))
            elif needs_typing and record['event'] == 'ui_startup_stall':
                startup_short_stalls.append(record)
            elif needs_typing and record['event'] in {'qt_ui_event', 'qt_sidebar_event', 'qt_dispatch_cycle', 'result_table_paint'}:
                first_paint = getattr(window, 'first_paint_at', None)
                if first_paint is None:
                    return
                end_ms = (time.perf_counter() - first_paint) * 1000
                if end_ms > 10_500 or record.get('elapsed_ms', 0) < 12:
                    return
                startup_qt.append(dict(record, end_ms=round(end_ms, 2)))

        diagnostics.add_listener(record_startup)
        watchdog = getattr(app, 'ui_watchdog', None)
        if watchdog is not None:
            watchdog.beat()
        try:
            import_started = time.perf_counter()
            from .ui.main_window import MainWindow

            window_started_at = time.perf_counter()
            start_config = replace(config, spelling_enabled=startup_spelling) if needs_spelling else config
            if offline:
                start_config = service.config
            window = MainWindow(start_config, window_store, service=service, service_factory=service_factory,
                                demo=offline, auto_check_updates=False, check_session_on_start=False,
                                layout_settings=inspection_layout)
        except BaseException:
            diagnostics.remove_listener(record_startup)
            raise
        runner = TestRun(window, plans[index], folder, report=plan_report,
                          configured_download_destination=configured_download_destination)
        runner.startup_stalls = startup_stalls
        if needs_typing:
            from .test_run_startup import StartupTyping
            runner.startup_typing = StartupTyping(window)
            runner.startup_short_stalls = startup_short_stalls
            runner.startup_qt = startup_qt
        runner.started_at = plan_started
        runner.imports_elapsed = (imports_elapsed if index == 0 else 0) + window_started_at - import_started
        runner.window_started_at = window_started_at
        window.test_run_runner = runner
        if watch_window := getattr(app, 'watch_window', None):
            watch_window(window)

        def finished(code):
            outcomes.append(code)
            if not window.closing:
                window.close()

            def after_close():
                if window.isVisible():
                    QTimer.singleShot(25, after_close)
                    return
                window.deleteLater()
                stop = index + 1 == len(plans) or plan_report.data.get('canceled') or runner.session_expired
                if stop:
                    if multiple:
                        report.data['passed'] = len(outcomes) == len(plans) and not any(outcomes)
                        report.data['ended'] = datetime.now(timezone.utc).isoformat()
                        report.write(target)
                    app.exit(int(any(outcomes)))
                else:
                    QTimer.singleShot(0, lambda: safely_start(index + 1))

            QTimer.singleShot(0, after_close)

        runner.finished.connect(finished)
        window.show()
        if not offline:
            window.connection.reconnect()

        def start_when_checked():
            typing = getattr(runner, 'startup_typing', None)
            if window.closing:
                diagnostics.remove_listener(record_startup)
                startup_failure(ConfigurationError('The main window was closed while the test run started.'))
                app.exit(1)
            elif window.jobs or getattr(window, 'first_paint_at', None) is None or (typing is not None and typing.result is None):
                QTimer.singleShot(25, start_when_checked)
            else:
                diagnostics.remove_listener(record_startup)
                if typing is not None:
                    window.config = config
                runner.start()

        QTimer.singleShot(0, start_when_checked)

    def safely_start(index):
        try:
            start_plan(index)
        except Exception as error:
            startup_failure(error)
            app.exit(1)

    try:
        QTimer.singleShot(0, lambda: safely_start(0))
        return run_event_loop(app)
    finally:
        app.setQuitOnLastWindowClosed(previous_quit)
        if getattr(app, '_sds_language', None) != previous_language:
            i18n.install_translations(app, previous_language)
