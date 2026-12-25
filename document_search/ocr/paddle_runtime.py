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
from ..tool_states import action,check_label,has_action,source,status
from ..tool_usage import updating
from .tools import OcrProvider,UV_ID,winget_command
from . import paddle_models as models
from .private_temp import protect_directory

from PySide6.QtCore import QObject


class PaddleRuntimeTexts(QObject):
    pass


PINS={'paddleocr':'3.7.0','paddlepaddle':'3.3.1','paddlex':'3.7.2','ocrmypdf':'17.13.0'}
SCHEMA=1
VERSION_COMMAND=("import json,sys,platform,importlib.metadata as m,re; "
    "entries=[(re.sub(r'[-_.]+','-',d.metadata['Name'].lower()),d.version) for d in m.distributions()]; "
    "packages=dict(entries); "
    "print(json.dumps({'packages':packages,'package_names_unique':len(entries)==len(packages),"
    "'python':list(sys.version_info[:2]),'platform':sys.platform,'machine':platform.machine()}))")


def base_directory():
    value=os.environ.get('LOCALAPPDATA') if os.name=='nt' else os.environ.get('XDG_DATA_HOME',str(Path.home()/'.local/share'))
    if not value:raise ConfigurationError(PaddleRuntimeTexts.tr("The local application folder is missing."))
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
    if path.is_symlink() or path.stat().st_size>128*1024:raise ConfigurationError(PaddleRuntimeTexts.tr("The runtime receipt cannot be read."))
    data=json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data,dict):raise ConfigurationError(PaddleRuntimeTexts.tr("Invalid runtime receipt."))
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
        raise ConfigurationError(PaddleRuntimeTexts.tr("The package name cannot be read unambiguously."))
    return re.sub(r'[-_.]+','-',name.casefold())


def locked_packages():
    result={}
    for line in lock_file().read_text(encoding='utf-8').splitlines():
        match=re.match(r'^([a-z0-9][a-z0-9_.-]*)==([^ ]+)',line)
        if match:
            name=canonical_package_name(match[1])
            if name in result:raise ConfigurationError(PaddleRuntimeTexts.tr("Ambiguous package names in the approved lock file."))
            result[name]=match[2]
    return result



def package_difference_summary(expected, actual):
    """Bounded, path-free package diagnostics for a private isolated runtime."""
    if not isinstance(actual, dict):
        return PaddleRuntimeTexts.tr("Package metadata cannot be read.")
    missing=sorted(set(expected)-set(actual))
    extra=sorted(set(actual)-set(expected),key=str)
    changed=sorted(name for name in set(expected)&set(actual) if actual[name]!=expected[name])
    def safe_name(value):
        return value if isinstance(value,str) and re.fullmatch(r'[a-z0-9][a-z0-9_.-]{0,63}',value) else PaddleRuntimeTexts.tr("[unknown]")
    def safe_version(value):
        return value if isinstance(value,str) and re.fullmatch(r'[0-9][0-9A-Za-z.!+_-]{0,31}',value) else PaddleRuntimeTexts.tr("[unknown]")
    def sample(names):
        listed=', '.join(safe_name(name) for name in names[:4])
        return (' ['+listed+(' …' if len(names)>4 else '')+']') if names else ''
    #: %1 is a package name, %2 the expected and %3 the installed version.
    versions=[
        PaddleRuntimeTexts.tr("%1 (expected %2, actual %3)").replace('%3',safe_version(actual[name])).replace('%2',safe_version(expected[name])).replace('%1',safe_name(name))
        for name in changed[:4]
    ]
    #: Counts with short samples in brackets: %1 and %2 missing packages, %3 and %4 extra packages, %5 and %6 version differences.
    return (PaddleRuntimeTexts.tr("Missing: %1%2; Additional packages: %3%4; Version differences: %5%6.")
            .replace('%6',' ['+', '.join(versions)+(' …' if len(changed)>4 else '')+']' if versions else '')
            .replace('%5',str(len(changed))).replace('%4',sample(extra)).replace('%3',str(len(extra)))
            .replace('%2',sample(missing)).replace('%1',str(len(missing))))


def binding(specs):
    from .paddle_families import FAMILIES
    registry={key:asdict(family) for key,family in FAMILIES.items()}
    data={'models':[asdict(spec) for spec in specs],'packages':PINS,'plugin':hashlib.sha256(plugin_file().read_bytes()).hexdigest(),
          'lock':hashlib.sha256(lock_file().read_bytes()).hexdigest(),'registry':hashlib.sha256(json.dumps(registry,sort_keys=True).encode()).hexdigest(),'schema':SCHEMA}
    return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()


def chain(root,message=None,*,family='latin',languages=('deu','eng'),ready_languages=None):
    from .discovery import OcrToolchain
    from .paddle_families import FAMILIES
    from .paddle_checks import orientation_ready
    if message is None:message=PaddleRuntimeTexts.tr("PaddleOCR ready")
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


def model_proofs(provider,root,specs,event,progress):
    """Result of the function check for each installed model family."""
    from .paddle_checks import check_families,family_binding,installed_keys
    if provider.selftest is self_test:return check_families(root,specs,event,progress)
    provider.selftest(root,event)
    return {key:{'ready':True,'proof':family_binding(specs,key)} for key in installed_keys(specs)}


def orientation_state(provider,root,specs,event):
    """Whether the model for page orientation works; its failure does not prevent recognition."""
    from .paddle_checks import check_orientation,orientation_binding
    from .paddle_families import ORIENTATION
    if not any(spec.name==ORIENTATION for spec in specs):return {'ready':False,'message':'orientation model missing'}
    try:
        if provider.selftest is self_test:check_orientation(root,event,provider.call)
        return {'ready':True,'proof':orientation_binding(specs)}
    except UserCancelled:raise
    except ConfigurationError as error:return {'ready':False,'message':str(error)}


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
        if not re.fullmatch('runtime-[a-f0-9]{32}',name):raise ConfigurationError(PaddleRuntimeTexts.tr("The active Paddle runtime is ambiguous."))
        return self.base/name

    def versions(self,root,event):
        python=python_file(root)
        if not python.is_file() or python.is_symlink():raise ConfigurationError(PaddleRuntimeTexts.tr("The isolated Python runtime is missing."))
        code,text=self.call([str(python),'-I','-c',VERSION_COMMAND],event,timeout=15)
        if code:raise ConfigurationError(PaddleRuntimeTexts.tr("The isolated package inventory query failed."))
        data=json.loads(text)
        expected=locked_packages() if self.platform=='nt' else PINS
        actual=data['packages'] if self.platform=='nt' else {key:data['packages'].get(key) for key in PINS}
        if self.platform=='nt' and data.get('package_names_unique') is not True:
            raise ConfigurationError(PaddleRuntimeTexts.tr("The package names of the isolated runtime are not unique."))
        # Keep receipt shape stable for runtimes already validated by older releases.
        data.pop('package_names_unique',None)
        if actual!=expected:
            #: %1 lists the differences.
            raise ConfigurationError(PaddleRuntimeTexts.tr("The isolated package versions do not match the approved state. %1").replace('%1',
                package_difference_summary(expected,actual)))
        if self.platform=='nt' and (data['python']!=[3,11] or data['platform']!='win32' or data['machine'].casefold() not in {'amd64','x86_64'}):
            raise ConfigurationError(PaddleRuntimeTexts.tr("A Windows x64 CPU runtime with Python 3.11 is required."))
        return data

    def inspect(self,root,event):
        if root.is_symlink() or getattr(root.stat(),'st_file_attributes',0)&0x400:raise ConfigurationError(PaddleRuntimeTexts.tr("The runtime must not be a link."))
        receipt=json_read(root/'installed.json')
        if receipt.get('schema')!=SCHEMA:raise ConfigurationError(PaddleRuntimeTexts.tr("The runtime receipt is outdated."))
        specs=specs_from(receipt['models']);versions=self.versions(root,event)
        models.verify(root/'models',specs,event)
        from .paddle_checks import ready_keys
        proved=bool(ready_keys(receipt,specs)) and receipt.get('packages')==PINS and receipt.get('runtime')==versions
        return specs,versions,proved

    def _missing(self,info,event):
        """No own runtime yet: what the setup offers next."""
        foreign=self.which('paddleocr')
        uv=self.uv_path(event) if self.platform=='nt' else None
        step='install' if uv else 'install_uv' if self.platform=='nt' and self.which('winget') else ''
        return replace(info,installed=bool(foreign),path=str(foreign or ''),**status('foreign_runtime' if foreign else 'not_installed'),**action(step),
            message=PaddleRuntimeTexts.tr("Setup only after confirmation. An existing foreign Python installation stays unchanged; a separate app runtime is set up."))

    def _details(self,info,root,specs,proved):
        from .paddle_checks import installed_keys,ready_keys
        from .paddle_families import app_languages
        receipt=json_read(root/'installed.json');installed=installed_keys(specs)
        #: %1 is the OCRmyPDF version.
        message=(PaddleRuntimeTexts.tr("OCRmyPDF %1 processes PDFs inside this isolated runtime. No document content leaves the computer.") if installed else
            PaddleRuntimeTexts.tr("No recognition package installed. Choose a package under Manage language packs. OCRmyPDF %1 processes PDFs inside this isolated runtime. No document content leaves the computer.")).replace('%1',PINS['ocrmypdf'])
        return replace(info,version=PINS['paddleocr'],available=PINS['paddleocr'],validated=True,functional=proved,languages=app_languages(installed),ready_languages=app_languages(ready_keys(receipt,specs)),
            function_checked_at=receipt.get('checked_at','') if proved else '',
            **status('present' if proved or installed else 'language_pack_missing'),**action('' if proved or not installed else 'self_test'),
            message=message,
            checks=((PaddleRuntimeTexts.tr("Runtime"),PaddleRuntimeTexts.tr("Checked CPU package versions")),(check_label('runtime_folder'),str(root)),
                #: %1 lists model names.
                (PaddleRuntimeTexts.tr("Models"),PaddleRuntimeTexts.tr("%1; commit binding and checksums confirmed").replace('%1',', '.join(spec.name for spec in specs))),
                (PaddleRuntimeTexts.tr("Synthetic PDF check"),PaddleRuntimeTexts.tr("Passed") if proved else PaddleRuntimeTexts.tr("Open"))))

    def _with_update(self,info,root,specs,event):
        """Compare a proved runtime with the models offered now."""
        bound=json_read(root/'installed.json').get('families') is not None and self.manifest is models.manifest
        try:
            if bound:
                from .paddle_checks import installed_keys
                current=models.family_manifest(event,installed_keys(specs),orientation=any(s.name=='PP-LCNet_x1_0_doc_ori' for s in specs))
            else:current=self.manifest(event)
            if current!=specs:return replace(info,**status('model_update_available'),**action('upgrade'))
            return replace(info,**status('current'))
        except UserCancelled:raise
        except (SearchError,OSError,ValueError):return replace(info,**status('update_unknown'),message=PaddleRuntimeTexts.tr("%1 The model source cannot be checked at the moment; the passed local self-test stays valid.").replace('%1',info.message))

    def probe(self,event,*,updates=True):
        info=ToolInfo('paddleocr',checked_at=stamp(),**source('isolated_runtime'))
        try:
            root=self.active_root()
            if root is None:return self._missing(info,event)
            info=replace(info,installed=True,path=str(python_file(root)),**status('runtime_unconfirmed'))
            specs,versions,proved=self.inspect(root,event)
            info=self._details(info,root,specs,proved)
            return self._with_update(info,root,specs,event) if updates and proved else info
        except UserCancelled:raise
        except (OSError,ValueError,TypeError,KeyError,SearchError):
            return replace(info,**status('runtime_unconfirmed'),**action('setup_isolated' if self.platform=='nt' else ''),
                message=PaddleRuntimeTexts.tr("The runtime, models or function proof are missing or do not match. No automatic repair takes place."))

    def prepare(self,event):
        info=self.probe(event,updates=False)
        if has_action(info,'install_uv'):
            available=self.latest(UV_ID,event)
            return ToolPlan(replace(info,available=available),winget_command('install',UV_ID,available),self.config,
                PaddleRuntimeTexts.tr("First only uv is set up through astral-sh.uv. PaddleOCR is offered separately afterwards."))
        if has_action(info,'self_test'):
            return ToolPlan(info,('selftest',),self.config,PaddleRuntimeTexts.tr("The existing isolated runtime is checked with a newly created German image PDF. No documents or models are downloaded."),payload=self.active_root())
        if self.platform!='nt':raise ConfigurationError(PaddleRuntimeTexts.tr("The automatic runtime setup is intended for Windows."))
        uv=self.uv_path(event)
        if not uv:raise ConfigurationError(PaddleRuntimeTexts.tr("First set up uv as a separate prerequisite."))
        from .paddle_families import select
        key=select(self.config.ocr_languages.split('+'))
        if not key:key='latin'
        specs=models.family_manifest(event,tuple(dict.fromkeys(('latin',*getattr(self,'desired_families',(key,)))))) if self.manifest is models.manifest else self.manifest(event);size=models.validate(specs)
        return ToolPlan(replace(info,available=PINS['paddleocr']),('install',str(uv)),self.config,
            #: %1 lists model names; %2 is their size in bytes.
            PaddleRuntimeTexts.tr("PaddleOCR is set up as its own Windows x64 CPU runtime with Python 3.11. App Python, Conda and foreign installations stay unchanged. Confirmed models: %1, %2 bytes. All files are bound to the model commits and checksums checked now. Checked Python packages and OCRmyPDF are loaded separately from PyPI; their size can be several hundred MB. Before activation, only a synthetic German PDF with an umlaut and a number is recognized and read back.")
            .replace('%2',str(size)).replace('%1',", ".join(spec.name for spec in specs)),payload=specs)

    def prepare_families(self,keys,event):
        from .paddle_checks import installed_keys
        from .paddle_families import FAMILIES
        if not keys or any(key not in FAMILIES for key in keys):raise ConfigurationError(PaddleRuntimeTexts.tr("Unknown model family."))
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
            if not uv:raise ConfigurationError(PaddleRuntimeTexts.tr("This older or not completely own runtime needs a separate new setup. First set up uv under Programs."))
            return ToolPlan(self.probe(event,updates=False),('install',str(uv)),self.config,
                #: %1 lists model family keys.
                PaddleRuntimeTexts.tr("This runtime has no complete receipt of its own files. Instead of taking over unknown files, a separate Windows x64 runtime with Python 3.11, the bound packages and the model families %1 is set up anew. The previous runtime and all foreign content stay unchanged. At least 3 GiB of free space and a package download of several hundred MB may be needed. The default OCR languages stay unchanged.").replace('%1',", ".join(all_keys)),payload=bound)
        return ToolPlan(self.probe(event,updates=False),('families',str(root)),self.config,
            #: %1 lists model family keys; %2 is a size in bytes.
            PaddleRuntimeTexts.tr("Set up the model families %1 with %2 model bytes in total. The detector and the orientation model are shared. The existing Python runtime stays where it is. New models are loaded separately and checked before approval. The default OCR languages stay unchanged.").replace('%2',f'{size:,}').replace('%1',", ".join(all_keys)),payload=wanted)

    def _new_generation(self):
        """Empty private folder for a new runtime; the active one stays untouched."""
        self.base.mkdir(parents=True,exist_ok=True);protect_directory(self.base)
        if self.base.is_symlink() or shutil.disk_usage(self.base).free<3*1024**3:raise ConfigurationError(PaddleRuntimeTexts.tr("At least 3 GiB of free local storage is required for the isolated setup."))
        root=self.base/('runtime-'+uuid.uuid4().hex);root.mkdir();protect_directory(root)
        return root

    def _install_runtime(self,root,uv,specs,event,progress):
        """Load Python, packages and models; returns the installed versions."""
        write_json(root/'building.json',{'schema':SCHEMA})
        progress(PaddleRuntimeTexts.tr("Installing the isolated CPU runtime"))
        if str(self.uv_path(event))!=str(uv):raise ConfigurationError(PaddleRuntimeTexts.tr("The active uv installation has changed. Check again."))
        command=[uv,'--no-config','venv','--python','3.11','--python-preference','only-managed',str(root/'runtime')]
        code,_=self.call(command,event,timeout=900)
        if code:raise ConfigurationError(PaddleRuntimeTexts.tr("The isolated Python runtime could not be set up."))
        code,_=self.call([uv,'--no-config','pip','sync','--python',str(python_file(root)),
            '--require-hashes','--only-binary',':all:','--default-index','https://pypi.org/simple',str(lock_file())],event,timeout=900)
        if code:raise ConfigurationError(PaddleRuntimeTexts.tr("The hashed CPU packages could not be set up completely."))
        versions=self.versions(root,event)
        progress(PaddleRuntimeTexts.tr("Loading explicitly confirmed models"))
        (root/'models').mkdir();self.installer(root/'models',specs,event,progress)
        return versions

    def _withdraw_proof(self,root,event):
        """The earlier proof no longer counts while an existing runtime is checked again."""
        from .tool_models import safe_path
        specs,versions,proved=self.inspect(root,event)
        safe_path(root)
        write_json(root/'installed.json',dict(json_read(root/'installed.json'),selftest=False,families={}))
        return specs,versions

    def _prove(self,root,specs,versions,event,progress):
        """Check every model family and record the result as the receipt of the runtime."""
        if event.is_set():raise UserCancelled()
        progress(PaddleRuntimeTexts.tr("Checking the synthetic OCR PDF for each model family"))
        proofs=model_proofs(self,root,specs,event,progress)
        if self.selftest is self_test and not any(p.get('ready') for p in proofs.values()):raise ConfigurationError(PaddleRuntimeTexts.tr("No model family passed the synthetic function check."))
        orientation=orientation_state(self,root,specs,event)
        if event.is_set():raise UserCancelled()
        write_json(root/'installed.json',{'schema':SCHEMA,'models':[asdict(spec) for spec in specs],
            'orientation':orientation,'families':proofs,'packages':PINS,'runtime':versions,'selftest':True,'proof':binding(specs),'checked_at':stamp()})
        (root/'building.json').unlink(missing_ok=True)
        return proofs

    def _record_ownership(self,root):
        """Removal ownership is separate from OCR functional proof.

        A later extra document prevents deletion of the generation.
        """
        from ..component_lifecycle import file_digest
        members={p.relative_to(root).as_posix():file_digest(p) for p in root.rglob('*') if p.is_file() and p!=root/'installed.json'}
        write_json(root/'owned-files.json',{'schema':1,'files':members})

    def execute(self,plan,event,progress=lambda text:None):
        if has_action(plan.info,'install_uv'):
            result=super().execute(plan,event,progress)
            return replace(result,message=PaddleRuntimeTexts.tr("uv is a separate prerequisite. PaddleOCR is set up only in the next confirmed step."))
        with updating('paddleocr'):
            if plan.command[0]=='families':
                from .paddle_family_install import execute
                return execute(self,plan,event,progress)
            created=None
            try:
                if plan.command[0]=='selftest':
                    root=Path(plan.payload);specs,versions=self._withdraw_proof(root,event)
                else:
                    specs=plan.payload;models.validate(specs)
                    root=created=self._new_generation()
                    versions=self._install_runtime(root,plan.command[1],specs,event,progress)
                proofs=self._prove(root,specs,versions,event,progress)
                if created:self._record_ownership(root)
                if not self.inspect(root,event)[2]:raise ConfigurationError(PaddleRuntimeTexts.tr("The function check could not be bound to the installed runtime."))
                if event.is_set():raise UserCancelled()
                if created:write_json(self.base/'active.json',{'generation':root.name})
                created=None
                from .paddle_checks import installed_keys
                from .paddle_families import app_languages
                return ToolInfo('paddleocr',True,PINS['paddleocr'],str(python_file(root)),PINS['paddleocr'],
                    checked_at=stamp(),**source('isolated_runtime'),**status('present'),
                    message=PaddleRuntimeTexts.tr("Versions, models and a real synthetic OCR PDF with read-back check text confirmed."),
                    validated=True,functional=True,settings=(('paddle_runtime',str(root)),),languages=app_languages(installed_keys(specs)),ready_languages=app_languages(key for key,value in proofs.items() if value.get('ready')))
            finally:
                if created is not None:shutil.rmtree(created,ignore_errors=True)


def remove_managed_model(provider,name,event):
    """Remove only a complete, digest-bound family in our own runtime generation."""
    from ..component_lifecycle import owned_paddle
    from .tool_models import safe_path
    from .paddle_families import DETECTOR,ORIENTATION
    if name in {DETECTOR,ORIENTATION}:raise ConfigurationError(PaddleRuntimeTexts.tr("Base components are only removed together with PaddleOCR."))
    root=owned_paddle(provider,require_inventory=False)
    receipt=json_read(root/'installed.json');specs=specs_from(receipt['models'])
    spec=next((spec for spec in specs if spec.name==name),None)
    if spec is None:raise ConfigurationError(PaddleRuntimeTexts.tr("Unknown Paddle model family is kept."))
    folder=safe_path(root/'models'/name)
    if {p.name for p in folder.iterdir()}!={f.name for f in spec.files}:
        raise ConfigurationError(PaddleRuntimeTexts.tr("Foreign files in the model folder. Nothing is removed."))
    for file in spec.files:
        path=safe_path(folder/file.name)
        if path.stat().st_size!=file.size or models.digest(path,file)!=file.digest:
            raise ConfigurationError(PaddleRuntimeTexts.tr("The model origin is no longer confirmed. Nothing is removed."))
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
    if key not in keys:raise ConfigurationError(PaddleRuntimeTexts.tr("This model family is not installed."))
    name=FAMILIES[key].model
    models.verify(root/'models',specs,event)
    remove_managed_model(provider,name,event)
    remaining=tuple(spec for spec in specs if spec.name!=name)
    families=dict(receipt.get('families',{}));families.pop(key,None)
    write_json(root/'installed.json',dict(receipt,models=[asdict(s) for s in remaining],families=families,proof=binding(remaining),selftest=bool(any(p.get('ready') for p in families.values()))))
