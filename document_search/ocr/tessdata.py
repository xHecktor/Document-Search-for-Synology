"""Complete private tessdata overlays, with local provenance and atomic copies."""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import uuid
from ..errors import ConfigurationError, UserCancelled
from .discovery import environment
from .tool_models import model_directory, safe_path, MAX_MODEL

CODE = re.compile(r'[A-Za-z_]{2,30}(?:/[A-Za-z_]{2,30})?')


def listing(provider, event, folder='', *, system=False):
    env = environment(provider.config.tesseract_executable, folder)
    if system and not folder:
        env.pop('TESSDATA_PREFIX', None)
    path = provider.locate('tesseract', provider.config.tesseract_executable)
    if not path:
        raise ConfigurationError('Tesseract ist nicht verfügbar.')
    code, text = provider.call([path, '--list-langs'], event, timeout=15, env=env)
    match = re.search(r'available languages in "([^"\r\n]+)"', text)
    if code or not match:
        raise ConfigurationError('Der tatsächliche Tesseract-Modellordner konnte nicht gelesen werden.')
    root = Path(match[1])
    if not root.is_absolute():
        raise ConfigurationError('Tesseract meldet keinen absoluten Modellordner.')
    return root, tuple(dict.fromkeys(line.strip() for line in text.splitlines() if CODE.fullmatch(line.strip())))


def provenance(root):
    path = safe_path(Path(root) / 'model-origins.json')
    if not path.exists():
        return {}
    if path.stat().st_size > 1024**2:
        raise ConfigurationError('Der Modellherkunftsbeleg ist zu groß.')
    data = json.loads(path.read_text(encoding='utf-8'))
    if data.get('schema') != 1 or not isinstance(data.get('models'), dict):
        raise ConfigurationError('Modellherkunft ist nicht eindeutig.')
    return data['models']


def record(root, code, origin, digest):
    from .paddle_runtime import write_json
    data = provenance(root)
    data[code] = {'origin': origin, 'sha256': digest}
    write_json(Path(root) / 'model-origins.json', {'schema': 1, 'models': data})


def copied_model(path, code):
    try:
        item = provenance(model_directory()).get(code, {})
        return (item.get('origin') == 'system' and Path(path).is_file()
                and Path(path).stat().st_size <= MAX_MODEL
                and hashlib.sha256(Path(path).read_bytes()).hexdigest() == item.get('sha256'))
    except (OSError, ValueError, ConfigurationError):
        return False


@dataclass(frozen=True)
class ImportPlan:
    files: tuple
    previous: tuple
    size: int
    root: Path


def prepare(provider, event, *, system=False):
    root = safe_path(model_directory())
    source, previous = listing(provider, event, '' if system else provider.config.ocr_tessdata, system=system)
    files = []
    for code in previous:
        if event.is_set():
            raise UserCancelled()
        path = safe_path(source / (code + '.traineddata'))
        target = safe_path(root / (code + '.traineddata'))
        if source.resolve() == root.resolve() or target.exists():
            continue
        if not path.is_file() or not 0 < path.stat().st_size <= MAX_MODEL:
            raise ConfigurationError('Eine bisher verfügbare Sprachdatei ist nicht sicher kopierbar: ' + code)
        files.append((code, path, path.stat().st_size))
    return ImportPlan(tuple(files), previous, sum(item[2] for item in files), root)


def copy_models(plan, event, progress=lambda text: None):
    from .private_temp import protect_directory
    root = safe_path(plan.root)
    root.mkdir(parents=True, exist_ok=True)
    protect_directory(root)
    if shutil.disk_usage(root).free < plan.size + 16 * 1024**2:
        raise ConfigurationError('Nicht genügend Platz für die vollständigen Sprachmodelle.')
    for code, source, expected_size in plan.files:
        if event.is_set():
            raise UserCancelled()
        source = safe_path(source)
        target = safe_path(root / (code + '.traineddata'))
        if target.exists():
            raise ConfigurationError('Modellbestand seit der Bestätigung geändert. Erneut prüfen.')
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name('.' + uuid.uuid4().hex + '.part')
        try:
            digest = hashlib.sha256()
            size = 0
            with source.open('rb') as incoming, part.open('xb') as outgoing:
                while True:
                    if event.is_set():
                        raise UserCancelled()
                    block = incoming.read(65536)
                    if not block:
                        break
                    size += len(block)
                    if size > expected_size:
                        raise ConfigurationError('Systemsprache während des Kopierens geändert.')
                    outgoing.write(block)
                    digest.update(block)
                outgoing.flush()
                os.fsync(outgoing.fileno())
            if size != expected_size:
                raise ConfigurationError('Systemsprache unvollständig kopiert.')
            if os.name == 'nt':
                os.rename(part, target)
            else:
                os.link(part, target)
            record(root, code, 'system', digest.hexdigest())
            progress('Systemsprache übernommen: ' + code)
        finally:
            part.unlink(missing_ok=True)
    return str(root)


def verify_complete(provider, plan, event):
    _, codes = listing(provider, event, str(plan.root))
    if not set(plan.previous) <= set(codes):
        raise ConfigurationError('Der neue Modellordner enthält nicht alle bisher erreichbaren Sprachen. Bisherige Einstellung bleibt erhalten.')
    return codes
