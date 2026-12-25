"""Local test reports and a strict read-only transport observer."""
from .ui.latency import test_run_work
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

# Made-up words of the plans that must not be found anywhere except in their own test files. Reports are often
# backed up on the NAS; written unchanged there, the next run would find them.
_PLAN_WORDS = re.compile(r'(zwirb)(el)|(qzurl)(aubqz)', re.IGNORECASE)


def without_plan_words(value):
    """``value`` as it is written: made-up words of the plans carry an underscore (``zwirb_elquast``)."""
    text = json.dumps(value, ensure_ascii=False)
    return json.loads(_PLAN_WORDS.sub(lambda match: '_'.join(filter(None, match.groups())), text))


SECRET_KEYS = {"sid", "synotoken", "password", "passwd", "password", "otp", "otpcode",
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


# Sections of the result list (``ResultsProxy.section_titles``) with other names in plans and report.
SECTION_NAMES = {'spellings_in_names': 'spellings', 'spellings_in_content': 'spellings_content'}


def preview_state(preview):
    return getattr(preview, 'preview_state', 'empty')


def stall_rows(records):
    """Stall events (``ui_stall``) for the report."""
    return [dict(record) for record in records]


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
        self.data = dict(version=__version__, begun=datetime.now(timezone.utc).isoformat(),
                         passed=False, steps=[], nas_calls=[])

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
                    self.private_names[value] = '[redacted]'
                    self._private_pattern = None

    @test_run_work()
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

    @test_run_work()
    def clean(self, value):
        with self.lock:
            return self._clean(value)

    def _clean(self, value):
        if isinstance(value, dict):
            return {str(k): "[redacted]" if secret_key(k) else self._clean(v) for k, v in value.items()}
        if isinstance(value, (tuple, list)):
            return [self._clean(v) for v in value]
        if isinstance(value, str):
            for secret in sorted(self.secrets, key=len, reverse=True):
                value = value.replace(secret, "[redacted]")
            value = re.sub(r"(?i)((?:_sid|synotoken|password|passwd|otp|device_id|device_token|did)\s*[=:]\s*)[^\s&,;\"']+",
                           r"\1[redacted]", value)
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
        return self.clean(dict(type=type(error).__name__, message=message,
                               traceback="".join(traceback.format_exception(type(error), error, error.__traceback__))))

    @test_run_work()
    def write(self, directory):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        with self.lock:
            groups={}
            for row in self.data['nas_calls']:
                group=groups.setdefault(row.get('time_group','metadata'),dict(calls=0,total_ms=0))
                group['calls']+=1;group['total_ms']+=row.get('duration_ms',0)
            self.data['network_time_groups']=groups
            # How often a connection was newly set up or kept, with the time to set it up.
            connections={}
            for row in self.data['nas_calls']:
                connection=row.get('connection')
                if not isinstance(connection,dict):continue
                entry=connections.setdefault(connection.get('kind','?'),dict(count=0,build_ms_sum=0.0))
                entry['count']+=1;entry['build_ms_sum']=round(entry['build_ms_sum']+float(connection.get('build_ms') or 0),1)
            for entry in connections.values():entry['build_ms_mean']=round(entry['build_ms_sum']/entry['count'],1)
            self.data['network_connections']=connections
            self.data['network_sum_is_no_wall_time']=True
            value = without_plan_words(self.clean(self.data))
            if self.publish is not None:
                self.publish(value)
                return
            temporary = directory / "report.json.tmp"
            temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
            temporary.replace(directory / "report.json")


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
            for parameter, label in (('keyword', 'search_expression'), ('orig_keyword', 'original_value'),
                                     ('from', 'offset'), ('size', 'page_size')):
                if parameter in parameters:
                    if not self.secondary or label in ('offset', 'page_size'):
                        search_details[label] = json.loads(parameters[parameter])
        if self.account:
            search_details['account'] = self.account
        return dict(api=api, method=method, api_version=parameters.get("version"),
                    job=REQUEST.get(), step=captured[1] if captured is not None else self.report.step_number,
                    dsm_code=None, http_status=None, **search_details), time.monotonic()

    def finish(self, record, started, error=None):
        api=record['api']
        record['time_group']=('thumbnail' if 'Thumbnail' in api or record['method']=='get_thumbnail' else 'search' if api.endswith('.Search') or api=='SYNO.SynologyDrive.Files' and record['method']=='search' else 'metadata')
        record["duration_ms"] = round((time.monotonic() - started) * 1000, 3)
        record["http_status"] = getattr(self.inner, "last_http_status", None)
        # New or kept connection and time until sending (connection setup per request).
        connection = getattr(self.inner, "last_connection", None)
        if isinstance(connection, dict):
            record["connection"] = dict(connection)
        if error is not None:
            record["error"] = self.report.exception(error)
            record["dsm_code"] = getattr(error, "code", None)
            record["http_status"] = getattr(error, "status", None) or record["http_status"]
        with self.report.lock:
            self.report.data["nas_calls"].append(self.report.clean(record))

    def post(self, parameters):
        record, started = self.begin(parameters)
        error = None
        try:
            result = self.inner.post(parameters)
            self.report.remember_secrets(result)
            if isinstance(result, dict):
                record["success"] = result.get("success")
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
