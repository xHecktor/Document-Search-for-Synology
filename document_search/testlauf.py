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
from .ui.latency import run_event_loop, testlauf_work

from .errors import ConfigurationError
from .config.settings import Config, FILE_LIMIT_DEFAULTS
from .testlauf_report import RunReport, RecordedTransport, secret_key
from .testlauf_validation import EXTRA_KEYS, validate_extended
from .testlauf_steps import ExtendedSteps
from .storage_status import storage_diagnosis,mapping_evidence

STEP_KEYS = {
    'suchwort': {'wert'}, 'modus': {'wert'},
    'filter_hinzufuegen': {'feld','operator','wert','bis'},
    'kennzeichnung': {'ids','namen','verknuepfung'}, 'speicherort': {'pfad'},
    'suchen': set(), 'warten_bis': {'zustand','treffer_mindestens','timeout_s','grund_enthaelt','nur_messen','vergleich'},
    'pruefe': {'abschnitte','name_enthaelt','status_enthaelt','nas_aufruf_anzahl','oeffnen_ueber_enthaelt','groesse_text','anwendungsfilter','sortierte_abschnitte','nachgeladene_seiten_mindestens','fehlende_endung','vorschau_kopf','trefferfilter_leer','start_ohne_suchhilfe','vorschau_laden_sichtbar','vorschau_laden_oder_textanfang'},
    'markiere_treffer': {'name','quelle','ordner_enthaelt'}, 'vorschau_laden': {'timeout_s'},
    'screenshot': {'name'}, 'einstellung': {'schluessel','wert'},
}
STEP_KEYS.update(EXTRA_KEYS)
# Aktionen, die mit der Rechtschreib-Einstellung des Anwenders laufen (Plan 0460, Teil R).
SPELLING_ACTIONS = frozenset({'echt_suchwoerter', 'rechtschreibung_sprachen', 'rechtschreibung_aufbau',
                              'rechtschreibung_faelle', 'suchwoerter_ersetzen', 'suchwoerter_gemeint',
                              'suchwoerter_menue', 'meinten_sie', 'rechtschreibung_einrichtung', 'gemerkte_suche_text',
                              'begriffe_echt', 'begriffe_fenster', 'wie_getippt_angebot', 'wie_getippt_schutz', 'echt_wie_getippt',
                              'operator_rueckgaengig', 'schreibweisen', 'echt_schreibweisen', 'echt_haenger',
                              'schreibweisen_inhalt_varianten', 'schreibweisen_inhalt_annahme',
                              'schreibweisen_inhalt', 'echt_schreibweisen_inhalt', 'echt_fundstelle'})

# Abnahme L, Punkt 8: ``load_step`` und ``result_memory_mb`` ersetzen ``preload_results``, ``cache_limit`` und
# ``drive_max_hits``. N Punkt 5: Die Pläne 0400 und 0430 setzen ``load_step``; der alte Schlüssel entfällt hier
# (die Übernahme alter Nutzereinstellungen bleibt in ``config/settings.py``).
SETTINGS = {'include_drive_shared','load_step','result_memory_mb','page_size',
            'preview_default','default_zoom','result_view','info_visible','preview_information',
            'timeout_seconds','doubleclick_action','hide_recycle','preview_visible','expand_default','remember_related_choices','sections',
            *FILE_LIMIT_DEFAULTS, 'download_cache_mb', 'download_keep_days'}


def validate_plan(value):
    if isinstance(value, list):
        value = {'schritte':value}
    if not isinstance(value,dict) or set(value)-{'version','schritte','bei_fehler','zweck','sprache'}:
        raise ConfigurationError('Ungültiger Testlauf-Kopf.')
    if 'sprache' in value and value['sprache'] not in ('de', 'en', 'pseudo'):
        raise ConfigurationError('Testlauf-Sprache benötigt de, en oder pseudo.')
    # Teil S-c: Plan 0481 nennt im Kopf seinen Zweck (nur Text, wird nicht ausgewertet).
    if 'zweck' in value and (not isinstance(value['zweck'],str) or len(value['zweck'])>4096):
        raise ConfigurationError('Ungültiger Testlauf-Kopf.')
    if value.get('version',1) != 1 or value.get('bei_fehler','abbrechen') not in ('abbrechen','weiter'):
        raise ConfigurationError('Ungültige Testlauf-Version oder Fehlerbehandlung.')
    steps=value.get('schritte')
    if not isinstance(steps,list) or not 1 <= len(steps) <= 1000:
        raise ConfigurationError('Der Testlauf benötigt 1 bis 1000 Schritte.')
    def no_secrets(obj):
        if isinstance(obj,dict):
            if any(secret_key(k) for k in obj):
                raise ConfigurationError('Anmeldedaten sind in Testlauf-Dateien nicht erlaubt.')
            for child in obj.values(): no_secrets(child)
        elif isinstance(obj,list):
            for child in obj: no_secrets(child)
    no_secrets(value)
    if any(step.get('aktion')=='beenden' for step in steps[:-1] if isinstance(step,dict)):
        raise ConfigurationError('beenden ist nur als letzte Aktion erlaubt.')
    for step in steps:
        action=step.get('aktion') if isinstance(step,dict) else None
        if action not in STEP_KEYS or set(step)-STEP_KEYS[action]-{'aktion'}:
            raise ConfigurationError('Unbekannter Schritt oder unzulässige Schrittparameter.')
        validate_extended(step)
        if action in ('suchwort','modus') and not isinstance(step.get('wert'),str):
            raise ConfigurationError('Suchwort und Modus benötigen einen Textwert.')
        if action == 'modus' and step['wert'] not in ('all','name','content'):
            raise ConfigurationError('Unbekannter Suchmodus.')
        if action == 'filter_hinzufuegen':
            from .search.criteria import encode
            encode(dict(field=step.get('feld'),operator=step.get('operator'),value=step.get('wert',''),end=step.get('bis','')))
        if action == 'kennzeichnung':
            from .search.nas_query import NasQuery
            keys = set(step) & {'ids', 'namen'}
            if len(keys) != 1 or step.get('verknuepfung','oder') not in ('oder','und'):
                raise ConfigurationError('Kennzeichnung benötigt entweder IDs oder Namen und ODER oder UND.')
            values = step[next(iter(keys))]
            if not isinstance(values, list) or len(values) > 100 or any(not isinstance(v, str) or not v.strip() or len(v) > 512 for v in values):
                raise ConfigurationError('Kennzeichnung benötigt eine Liste gültiger IDs oder Namen.')
            if 'ids' in step:
                NasQuery(labels=tuple(step['ids']))
        if action == 'speicherort' and (not isinstance(step.get('pfad'),str) or step['pfad'] and not step['pfad'].startswith('/')):
            raise ConfigurationError('Speicherort benötigt einen NAS-Pfad oder einen leeren Text.')
        if action in ('screenshot','bildschirmfoto','markiere_treffer'):
            if not isinstance(step.get('name'),str) or not step['name']:
                raise ConfigurationError('Name fehlt.')
        if action in ('screenshot','bildschirmfoto') and (step['name'] in ('.','..') or not re.fullmatch(r'[\w .-]{1,100}', step['name'])):
            raise ConfigurationError('Screenshot-Name muss ein einfacher Dateiname sein.')
        if action == 'einstellung':
            if step.get('schluessel') not in SETTINGS:
                raise ConfigurationError('Diese Einstellung ist im Testlauf nicht freigegeben.')
            Config.from_settings({step['schluessel']:step.get('wert')})
        if 'timeout_s' in step and (type(step['timeout_s']) not in (int,float) or not 0 < step['timeout_s'] <= 3600):
            raise ConfigurationError('Timeout muss zwischen 0 und 3600 Sekunden liegen.')
        if action == 'warten_bis':
            if 'vergleich' in step and (not step.get('nur_messen') or step['vergleich'] not in {'basis', 'erweitert'}):
                raise ConfigurationError('Suchvergleich benötigt nur_messen und basis oder erweitert.')
            if 'nur_messen' in step and (type(step['nur_messen']) is not bool or 'treffer_mindestens' in step or step.get('zustand', 'fertig') != 'fertig'):
                raise ConfigurationError('nur_messen gilt nur für die Gesamtdauer einer Suche.')
            if step.get('zustand','fertig') not in ('fertig','unvollstaendig') or ('treffer_mindestens' in step and (type(step['treffer_mindestens']) is not int or step['treffer_mindestens'] < 0)):
                raise ConfigurationError('Ungültige Wartebedingung.')
            if step.get('zustand')=='unvollstaendig':
                if not isinstance(step.get('grund_enthaelt'),str) or not step['grund_enthaelt'].strip() or 'treffer_mindestens' in step:
                    raise ConfigurationError('Unvollständigkeit benötigt grund_enthaelt und keine Trefferanzahl.')
            elif 'grund_enthaelt' in step:
                raise ConfigurationError('grund_enthaelt gilt nur für unvollstaendig.')
        if action == 'pruefe':
            if not set(step)-{'aktion'}:
                raise ConfigurationError('Mindestens eine Prüfung angeben.')
            if 'abschnitte' in step and (not isinstance(step['abschnitte'],dict) or any(k not in ('universal','drive','papierkorb') or type(v) is not int or v < 0 for k,v in step['abschnitte'].items())):
                raise ConfigurationError('Abschnittsprüfung benötigt Anzahlen für universal, drive oder papierkorb.')
            for key in ('name_enthaelt','status_enthaelt'):
                if key in step and not isinstance(step[key],str):
                    raise ConfigurationError('Textprüfung benötigt Text.')
    plan = dict(version=1, bei_fehler=value.get('bei_fehler','abbrechen'), schritte=steps)
    if 'sprache' in value:
        plan['sprache'] = value['sprache']
    return plan


def load_plan(path):
    path=Path(path)
    if path.stat().st_size > 2*1024*1024:
        raise ConfigurationError('Testlauf-Datei ist zu groß.')
    return validate_plan(json.loads(path.read_text(encoding='utf-8-sig')))


def validate_configured_download_plan(plan):
    """Only one explicitly selected Drive file may reach the actual download folder."""
    steps = plan.get('schritte', ())
    if (plan.get('bei_fehler') != 'abbrechen' or len(steps) != 7
            or steps[0] != {'aktion':'einstellung','schluessel':'include_drive_shared','wert':True}
            or steps[2] != {'aktion':'modus','wert':'name'}
            or steps[3] != {'aktion':'suchen'}):
        raise ConfigurationError('Das ursprüngliche Downloadziel ist nur für die begrenzte Einzelprüfung zulässig.')
    if (set(steps[1]) != {'aktion','wert'} or steps[1]['aktion'] != 'suchwort'
            or not isinstance(steps[1]['wert'],str) or not 1 <= len(steps[1]['wert']) <= 180
            or set(steps[4]) != {'aktion','zustand','timeout_s'}
            or steps[4]['aktion'] != 'warten_bis' or steps[4]['zustand'] != 'fertig'
            or type(steps[4]['timeout_s']) is not int or not 1 <= steps[4]['timeout_s'] <= 180
            or set(steps[5]) != {'aktion','name','quelle'}
            or steps[5]['aktion'] != 'markiere_treffer' or steps[5]['quelle'] != 'drive'
            or not isinstance(steps[5]['name'],str) or not 1 <= len(steps[5]['name']) <= 255
            or set(steps[6]) != {'aktion','name','timeout_s'}
            or steps[6]['aktion'] != 'aktion' or steps[6]['name'] != 'herunterladen'
            or type(steps[6]['timeout_s']) is not int or not 1 <= steps[6]['timeout_s'] <= 240):
        raise ConfigurationError('Nur eine eindeutig ausgewählte Drive-Datei darf geladen werden.')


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


class Testlauf(ExtendedSteps, QObject):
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
        self.label=QLabel('Testlauf vorbereitet')
        self.cancel_button=Button('Testlauf abbrechen')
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
        # Teil P4: Abzug vom Begriffsspeicher des Anwenders; der Plan darf nichts hinterlassen.
        from .testlauf_nachtrag_p import terms_snapshot
        self.terms_baseline=terms_snapshot(window)

    def start(self):
        try:
            self._start()
        except Exception as error:
            self.done=True
            self.timer.stop()
            if hasattr(self,'recorder'): self.teardown_extended()
            self.report.data['fehler']=self.report.exception(error)
            try:
                self.report.write(self.directory)
            except OSError:
                pass
            self.finished.emit(1)

    def _start(self):
        self.directory.mkdir(parents=True,exist_ok=True)
        self.window.testlauf_runner = self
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
        counts={key:w.proxy.filtered_counts.get(key,0) for key in ('universal','drive','papierkorb')}
        statuses=[w.search_bar.sentence,w.status.text(),w.result_status.summary.text(),
                  w.result_status.extra,w.total.text(),w.drive.status,w.preview.message.text()]
        return dict(diagnose_ereignisse=self.diagnostic_events[self.diagnostic_cursor:],oberflaechenfehler=[r for r in self.diagnostic_events[self.diagnostic_cursor:] if r['event'] in ('ui_exception','failure')],abschnitte=counts,geladen=len(w.model.rows),
                    statuszeilen=statuses,anwendungsfilter=len(application_filters()),
                    **self.result_list_measurements(),
                    vorschau=w.preview.stack.currentWidget().objectName() or type(w.preview.stack.currentWidget()).__name__,
                    vorschauzustand=getattr(w.preview,'preview_state','leer'),
                    ui_verlauf=[r for r in w.activity.records if r['nummer']>self.trace_cursor],
                    ui_zeitgruppen={k:dict(v) for k,v in w.activity.timings.items()},
                    speicherstatus=[storage_diagnosis(h,p,mapping_configured=mapping_evidence(getattr(w.service,'resolver',None),h)) for h,p in w.selected_rows()])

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
            self.report.data.setdefault('ausnahmen',[]).append(dict(auftrag=identifier,art=kind,**self.report.exception(error)))

    @Slot(int, str, str, bool)
    def task_failed(self,identifier,kind,text,expired):
        self._failed_tasks.add(identifier)
        if expired:
            self.session_expired = True
            text = "Sitzung abgelaufen, neu anmelden"
        with self.report.lock:
            self.report.data.setdefault('oberflaechenfehler',[]).append(dict(art=kind,meldung=self.report.clean(text),sitzung_abgelaufen=expired))

    def idle(self):
        w=self.window
        return (not getattr(getattr(getattr(w, 'search_flow_part', None), 'related', None), '_pending_expansions', None)
                and not w.jobs and not w.loading and not w.prefetch_pending and not w.filter_timer.isActive() and not w.drive.running
                and not w.batch.active and not w.tiles.jobs and not w.files.confirming and not w.files.pending_actions
                and not w.transfers.busy)

    def counting(self):
        """Zählung, Fotos oder Schreibweisen der Suche laufen noch; die Fußzeile zeigt dann noch den Fortschritt.

        Auftrag 44 S: „fertig“ wartete nur auf die Suche. Kam die Antwort der Zählung danach (Windows-CI),
        war der Fortschrittsbalken beim nächsten Schritt noch sichtbar (``test_stabilisierung_0400``)."""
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
        self.extra.update(nas_dateien=native, suche_vollstaendig=loaded)
        if comparison == 'basis':
            self._search_baseline = current
            return
        baseline = getattr(self, '_search_baseline', None)
        if baseline is None:
            self.extra.update(vergleich_massstab='nur_messen',
                              vergleich_hinweis='Kein Urteil: Es fehlt eine Messung der Basissuche.')
            return
        base_native, base_visible, base_loaded = baseline
        self.extra.update(nas_dateien_basis=base_native, sichtbare_treffer_basis=base_visible,
                          suche_vollstaendig_basis=base_loaded)
        if native is not None and base_native is not None:
            self.extra['vergleich_massstab'] = 'nas_dateien'
            if native < base_native:
                raise AssertionError('Erweiterte Suche liefert laut Universal Search weniger Dateien als die Basis.')
        elif loaded and base_loaded:
            self.extra['vergleich_massstab'] = 'sichtbare_treffer'
            if result.visible < base_visible:
                raise AssertionError('Erweiterte Suche liefert weniger sichtbare Treffer als die Basis.')
        else:
            self.extra.update(vergleich_massstab='nur_messen',
                              vergleich_hinweis='Kein Urteil: NAS-Gesamtzahlen fehlen oder sind nur Untergrenzen, '
                                               'und mindestens eine Ladung ist unvollständig.')

    def tick(self):
        if self.done or self._executing_step: return
        # Runde A, Punkt 2: der Takt des Testlaufs ist kein Qt-Ereignis der App (``qt_ui_event``).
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
            if self.window.closing and self.position<len(self.plan['schritte']) and not (self.active and self.active['aktion']=='beenden'):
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
                    raise TimeoutError('Wartebedingung wurde innerhalb des Timeouts nicht erfüllt.')
                return
            if self.position>=len(self.plan['schritte']):
                self.begin_finish()
                return
            step=self.plan['schritte'][self.position]
            self.extra={}
            self.step_windows={widget for widget in QApplication.topLevelWidgets() if widget.isVisible()}
            self.report.step_number=self.position+1
            self.active=dict(nummer=self.position+1,aktion=step['aktion'],parameter=step,ok=False)
            self.active_started=time.monotonic()
            self.label.setText(f"Testlauf {self.position+1}/{len(self.plan['schritte'])}: {step['aktion']}")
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
        self.report.data['fehler']=self.report.exception(error)
        self.window.cancel()
        self.window.testlauf_active=False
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
        action=step['aktion']
        if self.execute_extra(step): return
        if action=='suchwort':
            w.search_input.setText(step['wert'])
        elif action=='modus':
            w.mode.setCurrentIndex(w.mode.findData(step['wert']))
        elif action=='filter_hinzufuegen':
            w.nas_filters.add(dict(field=step['feld'],operator=step['operator'],value=step.get('wert',''),end=step.get('bis','')))
        elif action=='kennzeichnung':
            if 'namen' in step:
                self.resolve_label_names(step)
            else:
                self.apply_labels(tuple(step['ids']), step)
        elif action=='speicherort':
            filters=replace(w.filters.values(),share_prefix=step['pfad'],folders=())
            w.filters.restore(filters)
            w.pending_filters=filters
            w.commit_filters()
        elif action=='suchen':
            deadline = time.monotonic() + 15

            def start_when_enabled():
                if not w.search_button.isEnabled():
                    if time.monotonic() >= deadline:
                        reason = w.search_button.toolTip()
                        raise ConfigurationError(f'Suche nach 15 Sekunden noch gesperrt. {reason}')
                    return False
                self.sorted_pages = self.paging_resets = 0
                self.search_measurement = (time.monotonic(), self.report.step_number,
                                           w.search_flow_part.search_progress.query_generation)
                w.search_button.click()
                self.wire_tasks()
                return True

            if not start_when_enabled():
                self.wait_for(start_when_enabled, seconds=15)
        elif action=='warten_bis':
            measurement = getattr(self, 'search_measurement', None)
            timeout = step.get('timeout_s', 120)
            observation_end = (measurement[0] if measurement and step.get('nur_messen') else time.monotonic()) + timeout

            def ready():
                if 'treffer_mindestens' in step:
                    current = w.search_flow_part.search_progress.query_generation
                    if measurement is not None and current == measurement[2]:
                        return False
                    visible = w.proxy.rowCount() - len(w.proxy.header_positions)
                    if visible >= step['treffer_mindestens']:
                        self.extra['sichtbare_treffer'] = visible
                        if measurement is not None:
                            elapsed = (time.monotonic() - measurement[0]) * 1000
                            self.extra['erste_treffer_ms'] = round(elapsed, 2)
                            if elapsed >= timeout * 1000:
                                raise AssertionError('Die ersten sichtbaren Treffer haben das Zeitlimit erreicht.')
                        return True
                    return False
                if step.get('nur_messen'):
                    finished = self.idle()
                    if not finished and time.monotonic() < observation_end:
                        return False
                    self.extra['suche_fertig'] = finished
                    if measurement is not None:
                        elapsed = round((time.monotonic() - measurement[0]) * 1000, 2)
                        self.extra['gesamtdauer_ms' if finished else 'beobachtet_ms'] = elapsed
                        progress = w.search_flow_part.search_progress
                        self.extra['suchbegriffe_geplant'] = sum(not item.excluded for item in progress.search_variants)
                        self.extra['suchbegriffe_abgefragt'] = len(progress.fetched_variants)
                        first = getattr(progress, 'first_visible_page_at', None)
                        if first is not None:
                            self.extra['erste_nas_seite_ms'] = round((first - measurement[0]) * 1000, 2)
                        with self.report.lock:
                            calls = [call for call in self.report.data['nas_aufrufe']
                                     if call.get('schritt', 0) >= measurement[1] and 'suchausdruck' in call]
                        self.extra['nas_suchaufrufe'] = len(calls)
                        self.extra['nas_suchausdruecke'] = list(dict.fromkeys(call['suchausdruck'] for call in calls))
                        self.extra['nas_abfragen'] = [
                            {key: call[key] for key in ('suchausdruck', 'versatz', 'dauer_ms') if key in call}
                            for call in calls]
                        self.extra['sichtbare_treffer'] = w.proxy.visible_hits
                    try:
                        if measurement is not None and (comparison := step.get('vergleich')):
                            self.record_search_comparison(comparison, finished=finished)
                    finally:
                        if not finished:
                            w.search_flow_part.cancel_search()
                            self.draining = True
                    return True
                if not self.idle() or self.counting(): return False
                if self.session_expired:
                    raise ConfigurationError("Sitzung abgelaufen, neu anmelden")
                if step.get('zustand')=='unvollstaendig':
                    reasons=[]
                    if w.paused and w.stalled_offset is not None:reasons.append(w.status.text())
                    if w.drive.enabled and w.drive.status.startswith('unvollständig'):reasons.append(w.drive.status)
                    reason='; '.join(reasons)
                    self.extra.update(suche_vollstaendig=False,grund=reason)
                    if not reasons:raise AssertionError('Suche ist vollständig, erwartet wurde unvollstaendig.')
                    if step['grund_enthaelt'].casefold() not in reason.casefold():raise AssertionError('Grund der Unvollständigkeit weicht ab.')
                    return True
                if w.paused and w.stalled_offset is not None:
                    raise AssertionError('Die Suche wurde durch einen API- oder Sitzungsfehler unterbrochen.')
                if w.drive.enabled and w.drive.available is not False and w.drive.status.startswith('unvollständig'):
                    raise AssertionError('Die Drive-Suche ist unvollständig; siehe Status und API-Bericht.')
                return True
            self.wait_for(ready, timeout + (1 if step.get('nur_messen') else 0))
        elif action=='pruefe':
            self.check_extended(step)
            measured=self.measurements()
            for source,count in step.get('abschnitte',{}).items():
                if measured['abschnitte'][source]!=count:
                    raise AssertionError(f'Abschnitt {source}: {measured["abschnitte"][source]} statt {count}.')
            if 'name_enthaelt' in step and not any(step['name_enthaelt'] in hit.name for hit in self.filtered_hits()):
                raise AssertionError('Kein geladener Treffer enthält den erwarteten Namen.')
            if 'status_enthaelt' in step and not any(step['status_enthaelt'] in line for line in measured['statuszeilen']):
                raise AssertionError('Erwarteter Text fehlt in den Statuszeilen.')
        elif action=='markiere_treffer':
            self.select_names([step['name']],step)
        elif action=='vorschau_laden':
            self.load_preview(step)
        elif action=='screenshot':
            name=step['name'] if step['name'].endswith('.png') else step['name']+'.png'
            with testlauf_work():
                w.repaint()
                if not w.grab().save(str(self.directory/name)):
                    raise OSError('Screenshot konnte nicht gespeichert werden.')
            self.active['screenshot']=name
        elif action=='einstellung':
            key=step['schluessel']
            if key=='expand_default':
                w.expand_check.setChecked(step['wert'])
                self.extra['aehnliche_begriffe']=w.expand_check.isChecked()
                return
            if key=='preview_visible':
                w.preview_button.setChecked(step['wert'])
                self.extra['preview_visible']=w.preview_button.isChecked()
                return
            if key=='sections':
                w.drive.set_sections_preference(step['wert'], save=False)
                self.extra['sections'] = w.proxy.sections
                if w.proxy.sections != step['wert']:
                    raise AssertionError('Die Abschnittsansicht wurde nicht umgeschaltet.')
                return
            if key=='hide_recycle':
                w.filters.include_recycle.setChecked(not step['wert'])
                w.filter_timer.stop()
                w.commit_filters()
                self.extra['hide_recycle']=w.filters.values().exclude_recycle
                return
            values=w.config.to_settings()
            values[key]=step['wert']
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
                self.extra.update(schluessel=key, mb=getattr(config, key))
            w.prepare_query()

    def apply_labels(self, ids, step):
        w = self.window
        w.nas_filters.base = replace(w.nas_filters.base, labels=tuple(ids),
            label_match='all' if step.get('verknuepfung') == 'und' else 'any')
        w.nas_filters.changed.emit()

    def resolve_label_names(self, step):
        from .ui.workers import Task
        w = self.window
        state = dict(done=False, error=None)
        w.request_id += 1
        task = Task(w.request_id, 'testlauf_labels', lambda event: w.service.drive_labels(event))
        def ready(identifier, kind, rows):
            if self.finishing or self.done:
                return
            try:
                ids = []
                for name in step['namen']:
                    matches = [row['label_id'] for row in rows if row['name'].casefold() == name.casefold()]
                    if not matches:
                        raise ConfigurationError(f'Kennzeichnung ‚{name}‘ nicht gefunden')
                    if len(matches) != 1:
                        raise ConfigurationError(f'Kennzeichnung ‚{name}‘ ist mehrdeutig')
                    ids.append(matches[0])
                w.set_label_catalog(rows)
                self.apply_labels(ids, step)
                self.active['kennzeichnungen'] = [dict(name=name, id=key) for name, key in zip(step['namen'], ids)]
            except Exception as error:
                state['error'] = error
            state['done'] = True
        def failed(identifier, kind, text, expired):
            state.update(done=True, error=ConfigurationError('Sitzung abgelaufen, neu anmelden' if expired else text))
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
            raise ConfigurationError('Für die Vorschau eine lesbare Datei markieren.')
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
            state=getattr(w.preview,'preview_state','leer')
            self.extra['vorschau_details']=dict(auswahl=row_key(current),angefragt=expected,
                widget=type(w.preview.stack.currentWidget()).__name__,zustand=state,erstes_seitenbild_gezeichnet=w.preview.pdf.image_painted,
                cache_status=route.availability.value if route else 'unbekannt')
            if current is None or row_key(current)!=expected:raise AssertionError('Die Vorschauauswahl hat sich geändert.')
            failures={i for i in self._failed_tasks-before if self._task_kinds.get(i) in ('file_preview','file_prepare','preview','preview_full','preview_prepare')}
            if failures or state=='fehler':
                self.extra['vorschau_details']['fehler']=w.preview.message.text()
                raise AssertionError('Vorschau konnte nicht geladen werden; siehe Vorschauzustand und API-Bericht.')
            if w.preview_id is not None or w.preview_timer.isActive():return False
            if not w.preview.content_ready() and state in ('hinweis','leer'):
                raise AssertionError('Für die markierte Datei wurde keine Dokumentvorschau geliefert.')
            return w.preview.content_ready() and state=='geladen'
        self.wait_for(ready,step.get('timeout_s',120))

    def complete(self):
        if any(record['event']=='ui_exception' for record in self.diagnostic_events[self.diagnostic_cursor:]):raise AssertionError('Oberflächen-Ausnahme; siehe diagnose_ereignisse.')
        if self.active.get('aktion') in ('oberflaeche','fenstergroesse'):
            from .testlauf_window_metrics import foreign_windows
            rows=foreign_windows(self.window,*self.surface_dialogs)
            self.extra['fremde_fenster']=rows
            if rows:raise AssertionError('Fremde Fenster: '+str(rows))
        self.active['ok']=True
        self.record_step()

    @testlauf_work()
    def record_step(self):
        if self.close_probe is not None:
            probe, self.close_probe = self.close_probe, None
            try:
                probe.close(self.extra)
            except Exception as error:
                self.note_step_error(error)
        measurements = {}
        try:
            if self.active.get('aktion') in ('oberflaeche','fenstergroesse') and 'fremde_fenster' not in self.extra:
                from .testlauf_window_metrics import foreign_windows
                self.extra['fremde_fenster']=foreign_windows(self.window,*self.surface_dialogs)
            measurements = self.measurements()
        except Exception as error:
            self.note_step_error(error)
        if 'fehler' in self.active and self.plan['bei_fehler'] == 'abbrechen':
            try:
                self.begin_finish()
            except Exception as error:
                self.note_step_error(error)
        self.active['dauer_ms']=round((time.monotonic()-self.active_started)*1000,3)
        self.active['messwerte']={**measurements,**self.extra}
        self.ocr_reaction_events = None
        self.trace_cursor=self.window.activity.sequence
        self.diagnostic_cursor=len(self.diagnostic_events)
        self.effect_step=False
        self.report.data['schritte'].append(self.report.clean(self.active))
        self.position+=1
        self.active=None
        self.write_report()

    def fail(self, error):
        failed_action=self.active is not None and self.active['aktion']=='aktion'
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
            self.active=dict(nummer=self.position+1,aktion='testlauf',ok=False)
            self.active_started=time.monotonic()
        self.active['ok']=False
        details = self.report.exception(error)
        if 'fehler' in self.active:
            self.active.setdefault('folgefehler', []).append(details)
        else:
            self.active['fehler'] = details

    def recover_failed_step(self, failed_action):
        if failed_action and getattr(self,'use_configured_download_directory',False):
            self.extra.setdefault('uebertragungen', [
                dict(zustand=row.state,netzwerk_bytes=row.network_bytes,
                     bearbeitete_bytes=row.transferred,groesse_bekannt=row.total is not None,
                     fehler_vorhanden=bool(row.error))
                for row in self.window.transfers.manager.snapshots()
            ])
        from shiboken6 import isValid
        opened=[dialog for dialog in QApplication.topLevelWidgets() if dialog not in getattr(self,'step_windows',set()) and dialog is not self.window and dialog.isVisible()]
        self.extra['geschlossen_nach_fehler']=[dialog.windowTitle() for dialog in opened]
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
            self.abort('Testlauf abgebrochen.')
        except ReportWriteError as error:
            self.stop_after_write_error(error.__cause__)

    def abort(self, message):
        self.pending_failure=True
        self.report.data['abgebrochen']=True
        if self.active:
            self.active['fehler']=dict(typ='Abgebrochen',meldung=message)
            self.record_step()
        self.begin_finish()

    def window_close_requested(self, event):
        if self.done or self.close_requested_by_runner:
            return
        from threading import main_thread
        from .ui.latency import stack_locations

        self.report.data['unerwartetes_schliessen'] = dict(
            ereignis=event.type().name, spontan=event.spontaneous(),
            ausloeser='system' if event.spontaneous() else 'qt',
            hauptthread_stapel=stack_locations(main_thread().ident),
            schritt=dict(nummer=self.active['nummer'], aktion=self.active['aktion']) if self.active else None)
        try:
            self.abort('Das Hauptfenster wurde während des Testlaufs geschlossen.')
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
            self.report.data['sitzungsfehler'] = 'Sitzung abgelaufen, neu anmelden'
        self.report.data['bestanden']=not self.pending_failure
        self.report.data['beendet']=datetime.now(timezone.utc).isoformat()
        self.report.data['messwerte']=self.measurements()
        self.teardown_extended()
        self.write_report()
        self.label.setText('Testlauf bestanden' if not self.pending_failure else 'Testlauf fehlgeschlagen')
        self.cancel_button.setEnabled(False)
        self.window.testlauf_active=False
        if self._task_events_connected:
            from .ui.workers import TASK_EVENTS
            TASK_EVENTS.created.disconnect(self.observe_task)
            self._task_events_connected=False
        self.finished.emit(1 if self.pending_failure else 0)


def run_cli(app, config, store, source, directory=None, *, configured_download_destination=False,
            started_at=None, imports_elapsed=0.0):
    started_at = time.perf_counter() if started_at is None else started_at
    sequence = tuple(Path(path) for path in source) if isinstance(source, (list, tuple)) else (Path(source),)
    target = Path(directory) if directory else sequence[0].with_name('testlauf-' + datetime.now().strftime('%Y%m%d-%H%M%S'))
    report = RunReport()
    multiple = len(sequence) > 1
    if multiple:
        report.data['plaene'] = [dict(datei=path.name, bestanden=False, begonnen=None) for path in sequence]

    def startup_failure(error):
        report.data['fehler'] = report.exception(error)
        if sys.stderr is not None:
            print(f"Testlauf konnte nicht gestartet werden: {report.data['fehler']['meldung']}", file=sys.stderr, flush=True)
        try:
            report.write(target)
        except OSError:
            pass

    try:
        target.mkdir(parents=True, exist_ok=True)
        from .ui.testlauf_consent import require_permission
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
        offline_actions = {'zeichnen', 'sprachpruefung', 'textvergleich', 'sprachneustart'}
        offline_plans = [all(step['aktion'] in offline_actions for step in plan['schritte']) for plan in plans]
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
        language = plans[index].get('sprache', 'de')
        if getattr(app, '_sds_language', None) != language:
            i18n.install_translations(app, language)
        plan_report = report
        folder = target
        if multiple:
            folder = target / f'plan-{index + 1:02d}'

            def publish(data):
                report.data['plaene'][index] = dict(datei=sequence[index].name, ordner=folder.name, **data)
                report.write(target)

            plan_report = RunReport(publish)
        from .downloads import DownloadStore, account_scope
        plan_report.remember_accounts(config.with_account_settings().accounts)

        def service_factory(account_config):
            account_config = replace(account_config, history_enabled=False, keep_connection=False, logout_on_exit=False)
            cache = DownloadStore(folder / 'ablage', scope=account_scope(account_config.dsm_url, account_config.username),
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
            window_store = SettingsStore(folder / 'zeichnen-settings.json')
        else:
            service = service_factory(config)
            session = service.vault().session()
            if session is None:
                raise ConfigurationError('Keine gespeicherte DSM-Sitzung vorhanden. Zuerst normal in der Anwendung anmelden.')
            plan_report.remember_secrets({'sid': session.sid})
            report.remember_secrets({'sid': session.sid})
        from PySide6.QtCore import QSettings
        saved_layout = QSettings(str(store.path.with_name('layout.ini')), QSettings.Format.IniFormat)
        inspection_layout = QSettings(str(folder / 'layout.ini'), QSettings.Format.IniFormat)
        inspection_layout.clear()
        for key in saved_layout.allKeys():
            inspection_layout.setValue(key, saved_layout.value(key))
        startup_stalls, startup_short_stalls, startup_qt = [], [], []
        needs_typing = any(step['aktion'] == 'start_eingabe' for step in plans[index]['schritte'])
        # Teil R (0460a): „Echter Weg“ prüft mit der eigenen Rechtschreib-Einstellung des Anwenders und
        # seinen Wörterbüchern; sonst wäre die Prüfung im Testlauf immer aus.
        needs_spelling = needs_typing or any(step['aktion'] in SPELLING_ACTIONS for step in plans[index]['schritte'])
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
                startup_qt.append(dict(record, ende_ms=round(end_ms, 2)))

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
        runner = Testlauf(window, plans[index], folder, report=plan_report,
                          configured_download_destination=configured_download_destination)
        runner.startup_stalls = startup_stalls
        if needs_typing:
            from .testlauf_startup import StartupTyping
            runner.startup_typing = StartupTyping(window)
            runner.startup_short_stalls = startup_short_stalls
            runner.startup_qt = startup_qt
        runner.started_at = plan_started
        runner.imports_elapsed = (imports_elapsed if index == 0 else 0) + window_started_at - import_started
        runner.window_started_at = window_started_at
        window.testlauf_runner = runner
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
                stop = index + 1 == len(plans) or plan_report.data.get('abgebrochen') or runner.session_expired
                if stop:
                    if multiple:
                        report.data['bestanden'] = len(outcomes) == len(plans) and not any(outcomes)
                        report.data['beendet'] = datetime.now(timezone.utc).isoformat()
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
                startup_failure(ConfigurationError('Das Hauptfenster wurde beim Start des Testlaufs geschlossen.'))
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
