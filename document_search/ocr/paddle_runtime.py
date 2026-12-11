"""Immutable, isolated CPU runtime generations; activation requires real OCR proof."""
from dataclasses import asdict,replace
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import uuid

from ..errors import ConfigurationError,SearchError,UserCancelled
from ..external_tools import ToolInfo,ToolPlan,stamp
from ..tool_usage import updating
from .tools import OcrProvider,UV_ID,winget_command
from . import paddle_models as models
from .private_temp import protect_directory

PINS={'paddleocr':'3.7.0','paddlepaddle':'3.3.1','paddlex':'3.7.2','ocrmypdf':'17.13.0'}
SCHEMA=1
VERSION_COMMAND=("import json,sys,platform,importlib.metadata as m,re; "
    "entries=[(re.sub(r'[-_.]+','-',d.metadata['Name'].lower()),d.version) for d in m.distributions()]; "
    "packages=dict(entries); "
    "print(json.dumps({'packages':packages,'package_names_unique':len(entries)==len(packages),"
    "'python':list(sys.version_info[:2]),'platform':sys.platform,'machine':platform.machine()}))")


def base_directory():
    value=os.environ.get('LOCALAPPDATA') if os.name=='nt' else os.environ.get('XDG_DATA_HOME',str(Path.home()/'.local/share'))
    if not value:raise ConfigurationError('Der lokale Anwendungsordner fehlt.')
    return Path(value)/'SynologyDocumentSearch/PaddleOCR'


def plugin_file():return Path(__file__).with_name('paddle_plugin.py')
def lock_file():return Path(__file__).with_name('paddle-windows.lock')


def python_file(root):
    return Path(root)/('runtime/Scripts/python.exe' if (Path(root)/'runtime/Scripts/python.exe').is_file() or os.name=='nt' else 'runtime/bin/python')


def ocr_file(root):
    python=python_file(root)
    return python.parent/('ocrmypdf.exe' if python.suffix=='.exe' else 'ocrmypdf')


def json_read(path):
    path=Path(path)
    if path.is_symlink() or path.stat().st_size>128*1024:raise ConfigurationError('Laufzeitbeleg ist nicht lesbar.')
    data=json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data,dict):raise ConfigurationError('Ungültiger Laufzeitbeleg.')
    return data


def write_json(path,value):
    path=Path(path);part=path.with_name(path.name+'.part')
    try:
        with part.open('x',encoding='utf-8') as target:
            json.dump(value,target,ensure_ascii=False,sort_keys=True);target.flush();os.fsync(target.fileno())
        os.replace(part,path)
    finally:part.unlink(missing_ok=True)


def specs_from(data):
    result=tuple(models.ModelSpec(item['name'],item['revision'],tuple(models.ModelFile(**file) for file in item['files'])) for item in data)
    models.validate(result);return result


def canonical_package_name(name):
    """PEP 503: dots, underscores and hyphens designate the same package."""
    if not isinstance(name,str) or not re.fullmatch(r'[a-z0-9][a-z0-9_.-]*',name.casefold()):
        raise ConfigurationError('Paketname nicht eindeutig lesbar.')
    return re.sub(r'[-_.]+','-',name.casefold())


def locked_packages():
    result={}
    for line in lock_file().read_text(encoding='utf-8').splitlines():
        match=re.match(r'^([a-z0-9][a-z0-9_.-]*)==([^ ]+)',line)
        if match:
            name=canonical_package_name(match[1])
            if name in result:raise ConfigurationError('Mehrdeutige Paketnamen im freigegebenen Lock.')
            result[name]=match[2]
    return result



def package_difference_summary(expected, actual):
    """Bounded, path-free package diagnostics for a private isolated runtime."""
    if not isinstance(actual, dict):
        return 'Paketmetadaten nicht lesbar.'
    missing=sorted(set(expected)-set(actual))
    extra=sorted(set(actual)-set(expected),key=str)
    changed=sorted(name for name in set(expected)&set(actual) if actual[name]!=expected[name])
    def safe_name(value):
        return value if isinstance(value,str) and re.fullmatch(r'[a-z0-9][a-z0-9_.-]{0,63}',value) else '[unbekannt]'
    def safe_version(value):
        return value if isinstance(value,str) and re.fullmatch(r'[0-9][0-9A-Za-z.!+_-]{0,31}',value) else '[unbekannt]'
    def sample(names):
        listed=', '.join(safe_name(name) for name in names[:4])
        return (' ['+listed+(' …' if len(names)>4 else '')+']') if names else ''
    versions=[
        safe_name(name)+' (Soll '+safe_version(expected[name])+', Ist '+safe_version(actual[name])+')'
        for name in changed[:4]
    ]
    return (f'Fehlend: {len(missing)}'+sample(missing)+
            f'; Zusätzliche Pakete: {len(extra)}'+sample(extra)+
            f'; Versionsabweichungen: {len(changed)}'+
            (' ['+', '.join(versions)+(' …' if len(changed)>4 else '')+']' if versions else '')+'.')


def binding(specs):
    from .paddle_families import FAMILIES
    registry={key:asdict(family) for key,family in FAMILIES.items()}
    data={'models':[asdict(spec) for spec in specs],'packages':PINS,'plugin':hashlib.sha256(plugin_file().read_bytes()).hexdigest(),
          'lock':hashlib.sha256(lock_file().read_bytes()).hexdigest(),'registry':hashlib.sha256(json.dumps(registry,sort_keys=True).encode()).hexdigest(),'schema':SCHEMA}
    return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()


def chain(root,message='PaddleOCR bereit',*,family='latin',languages=('deu','eng'),ready_languages=None):
    from .discovery import OcrToolchain
    from .paddle_families import FAMILIES
    from .paddle_checks import orientation_ready
    return OcrToolchain('ready',message,str(ocr_file(root)),'',PINS['ocrmypdf'],'',tuple(languages),('--mode','skip'),('--mode','redo'),True,
        engine='paddleocr',engine_version=PINS['paddleocr'],
        extra_args=('--plugin',str(plugin_file()),'--pdf-renderer','fpdf2','--use-threads'),
        orientation_ready=orientation_ready(root),
        engine_environment=(('SDS_PADDLE_MODELS',str(Path(root)/'models')),('SDS_PADDLE_FAMILY',family),('SDS_PADDLE_RECOGNIZER',FAMILIES[family].model),('SDS_PADDLE_LANGUAGES','+'.join(languages)),('SDS_PADDLE_READY','+'.join(ready_languages or languages))))


def self_test(root,event):
    from .tool_selftest import ocr_test,synthetic_image
    from ..config.settings import Config
    tools=chain(root)
    ocr_test(Config(ocr_engine='paddleocr'),event,probe=lambda config,event:tools,
        image_factory=lambda:synthetic_image('Grüße 4826'),expected='grüsse 4826')


class PaddleProvider(OcrProvider):
    identifier='paddleocr'
    windows_only=True
    def __init__(self,config,*,base=None,manifest=models.manifest,installer=models.install,selftest=self_test,**options):
        super().__init__(config,**options)
        self.base=Path(base) if base is not None else base_directory()
        self.manifest,self.installer,self.selftest=manifest,installer,selftest

    def active_root(self):
        if self.config.paddle_runtime:return Path(self.config.paddle_runtime)
        pointer=self.base/'active.json'
        if not pointer.exists():return None
        name=json_read(pointer).get('generation','')
        if not re.fullmatch('runtime-[a-f0-9]{32}',name):raise ConfigurationError('Aktive Paddle-Laufzeit nicht eindeutig.')
        return self.base/name

    def versions(self,root,event):
        python=python_file(root)
        if not python.is_file() or python.is_symlink():raise ConfigurationError('Die isolierte Python-Laufzeit fehlt.')
        code,text=self.call([str(python),'-I','-c',VERSION_COMMAND],event,timeout=15)
        if code:raise ConfigurationError('Die isolierte Paketbestandsabfrage ist fehlgeschlagen.')
        data=json.loads(text)
        expected=locked_packages() if self.platform=='nt' else PINS
        actual=data['packages'] if self.platform=='nt' else {key:data['packages'].get(key) for key in PINS}
        if self.platform=='nt' and data.get('package_names_unique') is not True:
            raise ConfigurationError('Paketnamen der isolierten Laufzeit sind nicht eindeutig.')
        # Keep receipt shape stable for runtimes already validated by older releases.
        data.pop('package_names_unique',None)
        if actual!=expected:
            raise ConfigurationError('Die isolierten Paketversionen entsprechen nicht dem freigegebenen Stand. '+
                package_difference_summary(expected,actual))
        if self.platform=='nt' and (data['python']!=[3,11] or data['platform']!='win32' or data['machine'].casefold() not in {'amd64','x86_64'}):
            raise ConfigurationError('Eine Windows-x64-CPU-Laufzeit mit Python 3.11 ist erforderlich.')
        return data

    def inspect(self,root,event):
        if root.is_symlink() or getattr(root.stat(),'st_file_attributes',0)&0x400:raise ConfigurationError('Die Laufzeit darf keine Verknüpfung sein.')
        receipt=json_read(root/'installed.json')
        if receipt.get('schema')!=SCHEMA:raise ConfigurationError('Der Laufzeitbeleg ist veraltet.')
        specs=specs_from(receipt['models']);versions=self.versions(root,event)
        models.verify(root/'models',specs,event)
        from .paddle_checks import ready_keys
        proved=bool(ready_keys(receipt,specs)) and receipt.get('packages')==PINS and receipt.get('runtime')==versions
        return specs,versions,proved

    def probe(self,event,*,updates=True):
        info=ToolInfo('paddleocr',checked_at=stamp(),source='Isolierte Windows-CPU-Laufzeit')
        try:
            root=self.active_root()
            if root is None:
                foreign=self.which('paddleocr')
                uv=self.uv_path(event) if self.platform=='nt' else None
                action='Installieren' if uv else 'uv installieren' if self.platform=='nt' and self.which('winget') else ''
                return replace(info,installed=bool(foreign),path=str(foreign or ''),status='Fremde Laufzeit nicht geprüft' if foreign else 'Optional, nicht installiert',action=action,
                    message='Einrichtung nur nach Bestätigung. Eine vorhandene fremde Python-Installation bleibt unverändert; eingerichtet wird eine getrennte App-Laufzeit.')
            info=replace(info,installed=True,path=str(python_file(root)),status='Laufzeit nicht bestätigt')
            specs,versions,proved=self.inspect(root,event)
            from .paddle_checks import installed_keys,ready_keys
            from .paddle_families import app_languages
            receipt=json_read(root/'installed.json')
            info=replace(info,version=PINS['paddleocr'],available=PINS['paddleocr'],validated=True,functional=proved,languages=app_languages(installed_keys(specs)),ready_languages=app_languages(ready_keys(receipt,specs)),
                function_checked_at=json_read(root/'installed.json').get('checked_at','') if proved else '',
                status='Vorhanden' if proved else 'Vorhanden' if installed_keys(specs) else 'Sprachpaket fehlt',action='' if proved or not installed_keys(specs) else 'Funktionsprüfung',
                message=('Kein Erkennungspaket installiert. Unter Sprachpakete verwalten ein Paket wählen. ' if not installed_keys(specs) else '')+'OCRmyPDF '+PINS['ocrmypdf']+' verarbeitet PDFs innerhalb dieser isolierten Laufzeit. Keine Dokumentinhalte verlassen den Rechner.',
                checks=(('Laufzeit','Geprüfte CPU-Paketversionen'),('Laufzeitordner',str(root)),('Modelle',', '.join(spec.name for spec in specs)+'; Commitbindung und Prüfsummen bestätigt'),
                    ('Synthetische PDF-Prüfung','Bestanden' if proved else 'Offen')))
            if updates and proved:
                try:
                    current=models.family_manifest(event,installed_keys(specs),orientation=any(s.name=='PP-LCNet_x1_0_doc_ori' for s in specs)) if receipt.get('families') is not None and self.manifest is models.manifest else self.manifest(event)
                    if current!=specs:return replace(info,status='Modellupdate verfügbar',action='Aktualisieren')
                    return replace(info,status='Aktuell')
                except UserCancelled:raise
                except (SearchError,OSError,ValueError):return replace(info,status='Update nicht prüfbar',message=info.message+' Die Modellquelle ist derzeit nicht prüfbar; der bestandene lokale Selbsttest bleibt gültig.')
            return info
        except UserCancelled:raise
        except (OSError,ValueError,TypeError,KeyError,SearchError):
            return replace(info,status='Laufzeit nicht bestätigt',action='Isoliert einrichten' if self.platform=='nt' else '',
                message='Laufzeit, Modelle oder Funktionsbeleg fehlen beziehungsweise stimmen nicht überein. Es erfolgt keine automatische Reparatur.')

    def prepare(self,event):
        info=self.probe(event,updates=False)
        if info.action=='uv installieren':
            available=self.latest(UV_ID,event)
            return ToolPlan(replace(info,available=available),winget_command('install',UV_ID,available),self.config,
                'Zuerst wird ausschließlich uv über astral-sh.uv eingerichtet. PaddleOCR wird anschließend gesondert angeboten.')
        if info.action=='Funktionsprüfung':
            return ToolPlan(info,('selftest',),self.config,'Die vorhandene isolierte Laufzeit wird mit einer neu erzeugten deutschen Bild-PDF geprüft. Keine Dokumente oder Modelle werden heruntergeladen.',payload=self.active_root())
        if self.platform!='nt':raise ConfigurationError('Die automatische Laufzeiteinrichtung ist für Windows vorgesehen.')
        uv=self.uv_path(event)
        if not uv:raise ConfigurationError('Zuerst uv als eigene Voraussetzung einrichten.')
        from .paddle_families import select
        key=select(self.config.ocr_languages.split('+'))
        if not key:key='latin'
        specs=models.family_manifest(event,tuple(dict.fromkeys(('latin',*getattr(self,'desired_families',(key,)))))) if self.manifest is models.manifest else self.manifest(event);size=models.validate(specs)
        return ToolPlan(replace(info,available=PINS['paddleocr']),('install',str(uv)),self.config,
            'PaddleOCR wird als eigene Windows-x64-CPU-Laufzeit mit Python 3.11 eingerichtet. App-Python, Conda und fremde Installationen bleiben unverändert. '
            f'Bestätigte Modelle: {", ".join(spec.name for spec in specs)}, {size} Bytes. Alle Dateien sind an die jetzt geprüften Modellcommits und Prüfsummen gebunden. '
            'Geprüfte Python-Pakete und OCRmyPDF werden separat aus PyPI geladen, ihre Größe kann mehrere Hundert MB betragen. '
            'Vor Aktivierung wird ausschließlich eine synthetische deutsche PDF mit Umlaut und Zahl erkannt und zurückgelesen.',payload=specs)

    def prepare_families(self,keys,event):
        from .paddle_checks import installed_keys
        from .paddle_families import FAMILIES
        if not keys or any(key not in FAMILIES for key in keys):raise ConfigurationError('Unbekannte Modellfamilie.')
        from ..component_lifecycle import owned_paddle
        root=owned_paddle(self,require_inventory=False)
        specs,versions,proved=self.inspect(root,event)
        all_keys=tuple(dict.fromkeys((*installed_keys(specs),*keys)))
        bound=models.family_manifest(event,all_keys)
        by_name={spec.name:spec for spec in specs}
        wanted=tuple(by_name.get(spec.name,spec) for spec in bound)
        size=models.validate(wanted)
        try:owned_paddle(self)
        except (ConfigurationError,OSError,ValueError):
            uv=self.uv_path(event)
            if not uv:raise ConfigurationError('Für diese ältere oder nicht vollständig eigene Laufzeit ist eine getrennte Neueinrichtung nötig. Zuerst uv unter Programme einrichten.')
            return ToolPlan(self.probe(event,updates=False),('install',str(uv)),self.config,
                f'Diese Laufzeit hat keinen vollständigen eigenen Dateibeleg. Statt unbekannte Dateien zu übernehmen, wird eine getrennte Windows-x64-Laufzeit mit Python 3.11, den gebundenen Paketen und den Modellfamilien {", ".join(all_keys)} neu eingerichtet. Die bisherige Laufzeit und alle fremden Inhalte bleiben unverändert. Mindestens 3 GiB freier Speicher und ein Paketdownload von mehreren Hundert MB können nötig sein. OCR-Standardsprachen bleiben unverändert.',payload=bound)
        return ToolPlan(self.probe(event,updates=False),('families',str(root)),self.config,
            f'Modellfamilien {", ".join(all_keys)} mit insgesamt {size:,} Modellbytes einrichten. Der Detektor und das Ausrichtungsmodell werden gemeinsam verwendet. Die vorhandene Python-Laufzeit bleibt an ihrem Ort. Neue Modelle werden separat geladen und vor Freigabe geprüft. OCR-Standardsprachen bleiben unverändert.',payload=wanted)

    def execute(self,plan,event,progress=lambda text:None):
        if plan.info.action=='uv installieren':
            result=super().execute(plan,event,progress)
            return replace(result,message='uv ist eine eigene Voraussetzung. PaddleOCR wird erst im nächsten bestätigten Schritt eingerichtet.')
        with updating('paddleocr'):
            if plan.command[0]=='families':
                from .paddle_family_install import execute
                return execute(self,plan,event,progress)
            created=None
            try:
                if plan.command[0]=='selftest':
                    root=Path(plan.payload);specs,versions,proved=self.inspect(root,event)
                    from .tool_models import safe_path
                    safe_path(root)
                    write_json(root/'installed.json',dict(json_read(root/'installed.json'),selftest=False,families={}))
                else:
                    specs=plan.payload;models.validate(specs)
                    self.base.mkdir(parents=True,exist_ok=True);protect_directory(self.base)
                    if self.base.is_symlink() or shutil.disk_usage(self.base).free<3*1024**3:raise ConfigurationError('Mindestens 3 GiB freier lokaler Speicherplatz sind für die isolierte Einrichtung erforderlich.')
                    root=self.base/('runtime-'+uuid.uuid4().hex);root.mkdir();protect_directory(root);created=root
                    write_json(root/'building.json',{'schema':SCHEMA})
                    progress('Installiere isolierte CPU-Laufzeit')
                    uv=plan.command[1]
                    if str(self.uv_path(event))!=str(uv):raise ConfigurationError("Die aktive uv-Installation hat sich geändert. Erneut prüfen.")
                    command=[uv,'--no-config','venv','--python','3.11','--python-preference','only-managed',str(root/'runtime')]
                    code,_=self.call(command,event,timeout=900)
                    if code:raise ConfigurationError('Die isolierte Python-Laufzeit konnte nicht eingerichtet werden.')
                    code,_=self.call([uv,'--no-config','pip','sync','--python',str(python_file(root)),
                        '--require-hashes','--only-binary',':all:','--default-index','https://pypi.org/simple',str(lock_file())],event,timeout=900)
                    if code:raise ConfigurationError('Die gehashten CPU-Pakete konnten nicht vollständig eingerichtet werden.')
                    versions=self.versions(root,event)
                    progress('Lade ausdrücklich bestätigte Modelle')
                    (root/'models').mkdir();self.installer(root/'models',specs,event,progress)
                if event.is_set():raise UserCancelled()
                progress('Prüfe synthetische OCR-PDF je Modellfamilie')
                from .paddle_checks import check_families,family_binding,installed_keys
                if self.selftest is self_test:
                    family_proofs=check_families(root,specs,event,progress)
                    if not any(p.get('ready') for p in family_proofs.values()):raise ConfigurationError('Keine Modellfamilie hat die synthetische Funktionsprüfung bestanden.')
                else:
                    self.selftest(root,event)
                    family_proofs={key:{'ready':True,'proof':family_binding(specs,key)} for key in installed_keys(specs)}
                from .paddle_checks import check_orientation,orientation_binding
                from .paddle_families import ORIENTATION
                orientation={'ready':False,'message':'Modell für Ausrichtung fehlt'}
                if any(spec.name==ORIENTATION for spec in specs):
                    try:
                        if self.selftest is self_test:check_orientation(root,event,self.call)
                        orientation={'ready':True,'proof':orientation_binding(specs)}
                    except UserCancelled:raise
                    except ConfigurationError as error:orientation={'ready':False,'message':str(error)}
                if event.is_set():raise UserCancelled()
                write_json(root/'installed.json',{'schema':SCHEMA,'models':[asdict(spec) for spec in specs],
                    'orientation':orientation,'families':family_proofs,'packages':PINS,'runtime':versions,'selftest':True,'proof':binding(specs),'checked_at':stamp()})
                (root/'building.json').unlink(missing_ok=True)
                if created:
                    # Removal ownership is separate from OCR functional proof.
                    # A later extra document prevents deletion of the generation.
                    from ..component_lifecycle import file_digest
                    members={p.relative_to(root).as_posix():file_digest(p) for p in root.rglob('*') if p.is_file() and p!=root/'installed.json'}
                    write_json(root/'owned-files.json',{'schema':1,'files':members})
                confirmed_specs,confirmed_versions,proved=self.inspect(root,event)
                if not proved:raise ConfigurationError('Die Funktionsprüfung konnte nicht an die installierte Laufzeit gebunden werden.')
                if event.is_set():raise UserCancelled()
                if created:write_json(self.base/'active.json',{'generation':root.name})
                created=None
                from .paddle_families import app_languages
                return ToolInfo('paddleocr',True,PINS['paddleocr'],str(python_file(root)),PINS['paddleocr'],
                    'Isolierte Windows-CPU-Laufzeit','Vorhanden','',stamp(),
                    'Versionen, Modelle und echte synthetische OCR-PDF mit zurückgelesenem Prüftext bestätigt.',
                    validated=True,functional=True,settings=(('paddle_runtime',str(root)),),languages=app_languages(installed_keys(specs)),ready_languages=app_languages(key for key,value in family_proofs.items() if value.get('ready')))
            finally:
                if created is not None:shutil.rmtree(created,ignore_errors=True)


def remove_managed_model(provider,name,event):
    """Remove only a complete, digest-bound family in our own runtime generation."""
    from ..component_lifecycle import owned_paddle
    from .tool_models import safe_path
    from .paddle_families import DETECTOR,ORIENTATION
    if name in {DETECTOR,ORIENTATION}:raise ConfigurationError('Grundbausteine werden nur zusammen mit PaddleOCR entfernt.')
    root=owned_paddle(provider,require_inventory=False)
    receipt=json_read(root/'installed.json');specs=specs_from(receipt['models'])
    spec=next((spec for spec in specs if spec.name==name),None)
    if spec is None:raise ConfigurationError('Unbekannte Paddle-Modellfamilie bleibt erhalten.')
    folder=safe_path(root/'models'/name)
    if {p.name for p in folder.iterdir()}!={f.name for f in spec.files}:
        raise ConfigurationError('Fremde Dateien im Modellordner. Keine Entfernung.')
    for file in spec.files:
        path=safe_path(folder/file.name)
        if path.stat().st_size!=file.size or models.digest(path,file)!=file.digest:
            raise ConfigurationError('Die Modellherkunft ist nicht mehr bestätigt. Keine Entfernung.')
    if event.is_set():raise UserCancelled()
    # Invalidate the functional claim before the first modification.
    write_json(root/'installed.json',dict(receipt,selftest=False))
    for file in spec.files:(folder/file.name).unlink()
    folder.rmdir()


def remove_family(provider,key,event):
    from ..component_lifecycle import owned_paddle
    from .paddle_checks import installed_keys
    from .paddle_families import FAMILIES
    root=owned_paddle(provider,require_inventory=False)
    receipt=json_read(root/'installed.json');specs=specs_from(receipt['models'])
    keys=installed_keys(specs)
    if key not in keys:raise ConfigurationError('Diese Modellfamilie ist nicht installiert.')
    name=FAMILIES[key].model
    models.verify(root/'models',specs,event)
    remove_managed_model(provider,name,event)
    remaining=tuple(spec for spec in specs if spec.name!=name)
    families=dict(receipt.get('families',{}));families.pop(key,None)
    write_json(root/'installed.json',dict(receipt,models=[asdict(s) for s in remaining],families=families,proof=binding(remaining),selftest=bool(any(p.get('ready') for p in families.values()))))
