"""Local test reports and a strict read-only transport observer."""
from .ui.latency import testlauf_work
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import threading
import time
import traceback

from . import __version__
from .config.accounts import account_abbreviation
from .photos.api import PHOTO_READS
from .errors import ConfigurationError

SECRET_KEYS = {"sid", "synotoken", "password", "passwd", "passwort", "otp", "otpcode",
               "deviceid", "devicetoken", "did", "authorization", "cookie", "setcookie",
               "accesstoken", "refreshtoken", "token", "secret"}
READS = {
    ("SYNO.SynologyDrive.Files","get_thumbnail"),
    ("SYNO.API.Info", "query"),
    ("SYNO.Finder.FileIndexing.Search", "search"),
    ("SYNO.Finder.FileIndexing.Indicate", "indicate"),
    ("SYNO.Finder.FileIndexing.Highlight", "highlight"),
    ("SYNO.Finder.File.Thumbnail", "get"),
    ("SYNO.Finder.UserGrp", "list_user"), ("SYNO.Finder.UserGrp", "list_group"),
    ("SYNO.Finder.FileIndexing.Folder", "list"),
    ("SYNO.FileStation.List", "getinfo"), ("SYNO.FileStation.Download", "download"),
    ("SYNO.FileStation.List", "list_share"), ("SYNO.FileStation.List", "list"),
    ("SYNO.SynologyDrive.Files", "search"), ("SYNO.SynologyDrive.Files", "list"),
    ("SYNO.SynologyDrive.Files", "shared_with_me"), ("SYNO.SynologyDrive.Files", "download"),
    ("SYNO.SynologyDrive.Labels", "list"),
}
READS |= PHOTO_READS
# Names of the app in the report: connection of a NAS call.
CONNECTION_NAMES = {'kind': 'art', 'new': 'neu', 'reused': 'gehalten', 'setup_ms': 'aufbau_ms',
                    'sent_again': 'neu_gesendet'}
# Fields of ``storage_diagnosis`` in the report key ``speicherstatus``.
STORAGE_NAMES = {'local_route_verified': 'lokaler_weg_verifiziert', 'sync_mode': 'synchronisationsmodus',
                 'evidence_method': 'nachweis_methode', 'sync_evidence': 'synchronisationsnachweis',
                 'cloud_syncroot_verified': 'cloud_syncroot_verifiziert', 'api_readable': 'api_lesbar',
                 'smb_verified': 'smb_verifiziert', 'app_cache_valid': 'app_cache_gueltig'}


def storage_report(diagnosis):
    values = {STORAGE_NAMES.get(key, key): value for key, value in diagnosis.items()}
    return dict(values, quelle=diagnosis['source'])


# Names of the application and the names the report (``bericht.json``) uses for them.
REPORT_NAMES = {
    # Counters (``observations.count``).
    'cache_memory': 'cache_speicher', 'cache_disk': 'cache_datentraeger', 'windows_thumbnail': 'windows_miniatur',
    'thumbnail_unavailable_404': 'miniatur_nicht_verfuegbar_404',
    'result_filters_rebuilt': 'trefferfilter_neu_aufgebaut',
    'search_bar_measured_again': 'suchleiste_neu_gemessen',
    'image_cleared_before_replacement': 'bild_vor_ersatz_geleert', 'tile_first_visible': 'kachel_erstmals_sichtbar',
    'local_tile_request': 'lokale_kachel_anfrage', 'tile_request': 'kachel_anfrage',
    # Parts of loading the result table (``ui.result_load_metrics``) and their values.
    'model_insert': 'modell_einfuegen', 'model_reset': 'modell_reset', 'proxy_insert': 'proxy_einfuegen',
    'proxy_sort': 'proxy_sortieren', 'proxy_projection': 'proxy_projektion',
    'header_minimum_widths': 'kopf_mindestbreiten', 'column_layout': 'spalten_layout',
    'column_content_width': 'spalten_inhaltsbreite', 'view_layout': 'ansicht_layout',
    'view_geometry': 'ansicht_geometrie', 'sections': 'abschnitte', 'section_spans': 'abschnitt_spannen',
    'paint': 'zeichnen', 'facets': 'facetten', 'facets_photos': 'facetten_photos', 'facets_places': 'facetten_orte',
    'calls': 'aufrufe', 'total_ms': 'summe_ms',
    # Opening a window (``ui.latency``) and the trace of the interface (``ui.activity``).
    'build_ms': 'aufbau_ms', 'first_picture_ms': 'erstes_bild_ms', 'loading_ms': 'nachladen_ms',
    'width': 'breite', 'height': 'hoehe', 'number': 'nummer',
    # Question before opening files (``ui.open_confirmation``).
    'files': 'dateien', 'known_bytes': 'bekannte_bytes', 'unknown_sizes': 'unbekannte_groessen',
    'limits_mb': 'grenzen_mb', 'limit_mb': 'grenze_mb', 'cache_full': 'zwischenspeicher_voll',
}


# Sections of the result list (``ResultsProxy.section_titles``).
SECTION_NAMES = {'recycle_bin': 'papierkorb', 'spellings_in_names': 'schreibweisen',
                 'spellings_in_content': 'schreibweisen_inhalt'}
# States of the preview; reports and plans use the German names.
PREVIEW_STATES = {'empty': 'leer', 'loading': 'laden', 'loaded': 'geladen', 'notice': 'hinweis', 'error': 'fehler'}


def preview_state(preview):
    state = getattr(preview, 'preview_state', 'empty')
    return PREVIEW_STATES.get(state, state)


def report_names(values):
    """The same values under the names of the report."""
    return {REPORT_NAMES.get(key, key): value for key, value in values.items()}


def stall_rows(records):
    """Stall events (``ui_stall``) for the report, which calls their kind ``art``."""
    return [{'art' if key == 'kind' else key: value for key, value in record.items()} for record in records]


def secret_key(key):
    return re.sub(r"[^a-z]", "", str(key).lower()) in SECRET_KEYS


class RunReport:
    def __init__(self, publish=None):
        self.publish = publish
        self.lock = threading.RLock()
        self.secrets = set()
        self.private_names = {}
        self._private_pattern = None
        self.step_number = 0
        self.data = dict(version=__version__, begonnen=datetime.now(timezone.utc).isoformat(),
                         bestanden=False, schritte=[], nas_aufrufe=[])

    def remember_accounts(self, accounts):
        with self.lock:
            for account in accounts:
                alias = account_abbreviation(account.id)
                for value in (account.id, account.username, account.name):
                    if value:
                        self.private_names[value] = alias
            self._private_pattern = None

    def remember_secondary_hits(self, rows, active_account):
        with self.lock:
            for hit, path in rows:
                if not hit.account_id or hit.account_id == active_account:
                    continue
                self.remember_private_inputs(hit.name, hit.share_path, hit.nas_path,
                                             str(getattr(path, 'path', '') or ''))

    def remember_private_inputs(self, *values):
        with self.lock:
            for value in values:
                if value and value not in self.private_names:
                    self.private_names[value] = '[geschwärzt]'
                    self._private_pattern = None

    @testlauf_work()
    def remember_secrets(self, value):
        with self.lock:
            if isinstance(value, dict):
                for key, child in value.items():
                    if secret_key(key) and isinstance(child, str) and child:
                        self.secrets.add(child)
                    else:
                        self.remember_secrets(child)
            elif isinstance(value, (tuple, list)):
                for child in value:
                    self.remember_secrets(child)

    @testlauf_work()
    def clean(self, value):
        with self.lock:
            return self._clean(value)

    def _clean(self, value):
        if isinstance(value, dict):
            return {str(k): "[geschwärzt]" if secret_key(k) else self._clean(v) for k, v in value.items()}
        if isinstance(value, (tuple, list)):
            return [self._clean(v) for v in value]
        if isinstance(value, str):
            for secret in sorted(self.secrets, key=len, reverse=True):
                value = value.replace(secret, "[geschwärzt]")
            value = re.sub(r"(?i)((?:_sid|synotoken|password|passwd|otp|device_id|device_token|did)\s*[=:]\s*)[^\s&,;\"']+",
                           r"\1[geschwärzt]", value)
            if self.private_names:
                if self._private_pattern is None:
                    parts = sorted(self.private_names, key=len, reverse=True)
                    self._private_pattern = re.compile(r'(?<!\w)(?:' + '|'.join(map(re.escape, parts)) + r')(?!\w)')
                value = self._private_pattern.sub(lambda match: self.private_names[match[0]], value)
            return value
        return value

    def exception(self, error):
        from .errors import SessionExpired
        message = "Session expired, sign in again" if isinstance(error, SessionExpired) else str(error)
        return self.clean(dict(typ=type(error).__name__, meldung=message,
                               traceback="".join(traceback.format_exception(type(error), error, error.__traceback__))))

    @testlauf_work()
    def write(self, directory):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        with self.lock:
            groups={}
            for row in self.data['nas_aufrufe']:
                group=groups.setdefault(row.get('zeitgruppe','metadaten'),dict(aufrufe=0,summe_ms=0))
                group['aufrufe']+=1;group['summe_ms']+=row.get('dauer_ms',0)
            self.data['netzwerk_zeitgruppen']=groups
            # How often a connection was newly set up or kept, with the time to set it up.
            connections={}
            for row in self.data['nas_aufrufe']:
                connection=row.get('verbindung')
                if not isinstance(connection,dict):continue
                entry=connections.setdefault(connection.get('art','?'),dict(anzahl=0,aufbau_ms_summe=0.0))
                entry['anzahl']+=1;entry['aufbau_ms_summe']=round(entry['aufbau_ms_summe']+float(connection.get('aufbau_ms') or 0),1)
            for entry in connections.values():entry['aufbau_ms_mittel']=round(entry['aufbau_ms_summe']/entry['anzahl'],1)
            self.data['netzwerk_verbindungen']=connections
            self.data['netzwerk_summe_ist_keine_wandzeit']=True
            value = self.clean(self.data)
            if self.publish is not None:
                self.publish(value)
                return
            temporary = directory / "bericht.json.tmp"
            temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
            temporary.replace(directory / "bericht.json")


class RecordedTransport:
    """Record technical outcomes and search terms in the local test report."""
    def __init__(self, inner, report, *, account_id='', secondary=False):
        self.inner, self.report = inner, report
        self.account = account_abbreviation(account_id)
        self.secondary = secondary

    def __getattr__(self, name):
        return getattr(self.inner, name)

    @property
    def api_paths(self):
        return getattr(self.inner, "api_paths", {})

    @api_paths.setter
    def api_paths(self, value):
        self.inner.api_paths = value

    @property
    def timeout(self):
        return self.inner.timeout

    @timeout.setter
    def timeout(self, value):
        self.inner.timeout = value

    def begin(self, parameters):
        self.report.remember_secrets(parameters)
        api, method = parameters.get("api"), parameters.get("method")
        if (api, method) not in READS:
            raise ConfigurationError("This API call is not allowed in a read-only test run.")
        from .diagnostics import REQUEST
        from . import external
        captured=external.permission.get()
        search_details = {}
        if api == 'SYNO.Finder.FileIndexing.Search' and method == 'search':
            for parameter, label in (('keyword', 'suchausdruck'), ('orig_keyword', 'ursprungswert'),
                                     ('from', 'versatz'), ('size', 'seitengroesse')):
                if parameter in parameters:
                    if not self.secondary or label in ('versatz', 'seitengroesse'):
                        search_details[label] = json.loads(parameters[parameter])
        if self.account:
            search_details['konto'] = self.account
        return dict(api=api, methode=method, api_version=parameters.get("version"),
                    auftrag=REQUEST.get(), schritt=captured[1] if captured is not None else self.report.step_number,
                    dsm_code=None, http_status=None, **search_details), time.monotonic()

    def finish(self, record, started, error=None):
        api=record['api']
        record['zeitgruppe']=('miniatur' if 'Thumbnail' in api or record['methode']=='get_thumbnail' else 'suche' if api.endswith('.Search') or api=='SYNO.SynologyDrive.Files' and record['methode']=='search' else 'metadaten')
        record["dauer_ms"] = round((time.monotonic() - started) * 1000, 3)
        record["http_status"] = getattr(self.inner, "last_http_status", None)
        # New or kept connection and time until sending (connection setup per request).
        connection = getattr(self.inner, "last_connection", None)
        if isinstance(connection, dict):
            record["verbindung"] = {CONNECTION_NAMES.get(key, key): CONNECTION_NAMES.get(value, value)
                                    for key, value in connection.items()}
        if error is not None:
            record["fehler"] = self.report.exception(error)
            record["dsm_code"] = getattr(error, "code", None)
            record["http_status"] = getattr(error, "status", None) or record["http_status"]
        with self.report.lock:
            self.report.data["nas_aufrufe"].append(self.report.clean(record))

    def post(self, parameters):
        record, started = self.begin(parameters)
        error = None
        try:
            result = self.inner.post(parameters)
            self.report.remember_secrets(result)
            if isinstance(result, dict):
                record["erfolg"] = result.get("success")
                failure = result.get("error")
                record["dsm_code"] = failure.get("code") if isinstance(failure, dict) else None
            return result
        except Exception as exc:
            error = exc
            raise
        finally:
            self.finish(record, started, error)

    def post_binary(self, parameters, **kwargs):
        record, started = self.begin(parameters)
        error = None
        try:
            return self.inner.post_binary(parameters, **kwargs)
        except Exception as exc:
            error = exc
            raise
        finally:
            self.finish(record, started, error)

    def read_prefix(self, parameters, **kwargs):
        reader = getattr(self.inner, 'read_prefix', None)
        if reader is None:
            return None
        record, started = self.begin(parameters)
        error = None
        try:
            return reader(parameters, **kwargs)
        except Exception as exc:
            error = exc
            raise
        finally:
            self.finish(record, started, error)

    def stream(self, parameters, **kwargs):
        record, started = self.begin(parameters)
        error = None
        try:
            yield from self.inner.stream(parameters, **kwargs)
        except Exception as exc:
            error = exc
            raise
        finally:
            self.finish(record, started, error)
