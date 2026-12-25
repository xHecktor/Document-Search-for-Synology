"""Read-only model inventory. Language defaults never live in this inventory."""
from dataclasses import dataclass,replace
from pathlib import Path
import re

from PySide6.QtCore import QObject

from ..errors import ConfigurationError,UserCancelled
from ..config.legacy_names import LEGACY_STATUS
from ..tool_states import status
from .language_names import language_name
from .languages import tesseract_catalog
from . import tool_models


class ModelInventoryTexts(QObject):
    pass


def action_text(key):
    texts={'repair':lambda:ModelInventoryTexts.tr("Repair"),'adopt':lambda:ModelInventoryTexts.tr("Adopt"),'unmanageable':lambda:ModelInventoryTexts.tr("Not manageable"),
           'setup':lambda:ModelInventoryTexts.tr("Set up"),'remove_package':lambda:ModelInventoryTexts.tr("Remove package"),'remove':lambda:ModelInventoryTexts.tr("Remove"),
           'external':lambda:ModelInventoryTexts.tr("Managed externally"),'install':lambda:ModelInventoryTexts.tr("Install"),'manual':lambda:ModelInventoryTexts.tr("Set up manually")}
    return texts[key]()


def origin_text(key,family=''):
    if key=='copied':return ModelInventoryTexts.tr("Copied from the system; the original stays in the system folder")
    if key=='app':return ModelInventoryTexts.tr("Loaded by the app")
    if key=='unconfirmed':return ModelInventoryTexts.tr("App model folder, origin not confirmed")
    if key=='external':return ModelInventoryTexts.tr("Managed externally; the app does not remove it")
    if key=='catalog':return ModelInventoryTexts.tr("Official bound tessdata_fast catalog")
    if key=='family_own':return ModelInventoryTexts.tr("Own model family %1").replace('%1',family)
    if key=='family_external':return ModelInventoryTexts.tr("External or origin not confirmed")
    if key=='family_official':return ModelInventoryTexts.tr("Official bound model family %1").replace('%1',family)
    return ModelInventoryTexts.tr("Not installed")


def model_mismatch():
    return ModelInventoryTexts.tr("Own model file differs from the bound source")


def custom_model(code):
    #: %1 is the code of a model file the catalog does not know.
    return ModelInventoryTexts.tr("Custom model (%1)").replace('%1',code)


@dataclass(frozen=True)
class ModelLanguage:
    code:str
    name:str
    present:bool=False
    recognized:bool=False
    ready:bool=False
    managed:bool=False
    installable:bool=False
    origin:str=''
    path:str=''
    error:str=''
    shared:bool=False
    family:str=''
    system_missing:bool=False
    languages:tuple=()
    version:str=""
    # Stable facts for program logic; origin and error are display texts.
    copied:bool=False
    unchecked:bool=False

    def __post_init__(self):
        if not self.origin:object.__setattr__(self,'origin',origin_text(''))

    @property
    def installed(self):return self.present or self.recognized
    @property
    def check_unavailable(self):
        # Inventories of earlier releases marked this only by the German text.
        return self.unchecked or self.error.startswith(LEGACY_STATUS['check_impossible'])
    @property
    def status(self):
        if self.error:return self.error if self.check_unavailable else ModelInventoryTexts.tr("Error: %1").replace('%1',self.error)
        if self.ready:return ModelInventoryTexts.tr("Installed and function-checked")
        if self.recognized:return ModelInventoryTexts.tr("Present\npresent")
        if self.present:return ModelInventoryTexts.tr("File present\nrecognition pending")
        return ModelInventoryTexts.tr("Not installed")
    @property
    def action_key(self):
        if self.error and self.managed and self.installable and not self.shared:return 'repair'
        if self.system_missing:return 'adopt'
        if self.error and self.installed and not self.managed:return 'unmanageable'
        if self.present and not self.recognized and self.managed:return 'setup'
        if self.installed:return ('remove_package' if self.shared else 'remove') if self.managed else 'external'
        return 'install' if self.installable else 'manual'
    @property
    def action(self):return action_text(self.action_key)


def inventory(provider,event,previous=None):
    info=provider.probe(event,updates=False)
    if previous and previous.functional and (info.path,info.version,info.languages)==(previous.path,previous.version,previous.languages):
        info=replace(info,functional=True,ready_languages=previous.ready_languages,function_checked_at=previous.function_checked_at or previous.checked_at)
    if info.identifier=='paddleocr':return info,paddle_inventory(provider,info,event)
    rows=tesseract_inventory(provider,info,event)
    if any(row.error for row in rows):info=replace(info,functional=False,**status('check_model_files'))
    return info,rows


def _system_folder(provider,owned,event):
    """Model folder of the system, if the app uses its own one instead."""
    if not (owned and hasattr(provider,"locate") and provider.config.ocr_tessdata and Path(provider.config.ocr_tessdata).resolve()==owned.resolve()):
        return None
    from .tessdata import listing
    try:return listing(provider,event,system=True)[0]
    except (ConfigurationError,OSError,ValueError):return None


def _listed_languages(provider,info,event):
    """Model folder and languages that Tesseract itself reports."""
    from .discovery import environment
    code,text=provider.call([info.path,'--list-langs'],event,timeout=15,env=environment(info.path,''))
    if code:return None,set()
    match=re.search(r'available languages in "([^"\r\n]+)"',text)
    lines=(line.strip() for line in text.splitlines())
    return Path(match[1]) if match else None,{line for line in lines if re.fullmatch(r'[A-Za-z_]{2,30}(?:/[A-Za-z_]{2,30})?',line)}


def _model_files(roots,event):
    """Language code → model file; the first folder counts.

    No reads of model contents or traversal through external junctions.
    """
    found={}
    for root in roots:
        if root.is_symlink() or not root.is_dir():continue
        for parent in (root,root/'script'):
            if parent.is_symlink() or not parent.is_dir():continue
            for i,path in enumerate(parent.iterdir()):
                if event.is_set():raise UserCancelled()
                if i>=4096:raise ConfigurationError(ModelInventoryTexts.tr("The model folder contains too many entries for a safe overview."))
                if path.suffix!='.traineddata' or not re.fullmatch('[A-Za-z_]{2,30}',path.stem):continue
                code=('script/' if parent!=root else '')+path.stem
                if path.is_file():found.setdefault(code,path)
    return found


def _ownership(path,code,owned,catalog):
    """Whether the file lies in the app's model folder, is a copy from the system, is verified, and may be changed."""
    from .tessdata import copied_model,provenance
    if not (path and owned and path==owned/(code+'.traineddata') and (code in catalog or code in provenance(owned))):
        return False,False,False,False
    copied=copied_model(path,code)
    verified=bool(tool_models.verified_model(path,code) or copied)
    record=provenance(owned).get(code,{})
    tracked=isinstance(record,dict) and record.get('origin') in {'download','system'}
    return True,copied,verified,bool(verified or tracked and code in catalog)


def _model_folders(provider,info,event):
    """Folders to look in, the app's own and the system's one, and the languages that Tesseract reports."""
    folders=[];languages=set()
    if provider.config.ocr_tessdata:folders.append(Path(provider.config.ocr_tessdata))
    elif info.path:
        folder,languages=_listed_languages(provider,info,event)
        if folder:folders.append(folder)
    try:owned=tool_models.model_directory()
    except ConfigurationError:owned=None
    system=_system_folder(provider,owned,event)
    folders+=[folder for folder in (owned,system) if folder and folder not in folders]
    return folders,owned,system,languages


def _tesseract_row(code,path,*,catalog,owned,system_root,recognized,ready):
    spec=catalog.get(code)
    own,copied,verified,managed=_ownership(path,code,owned,catalog)
    error=model_mismatch() if own and not verified else ''
    origin=('copied' if copied else 'app' if managed and not error else 'unconfirmed' if own
            else 'external' if path is not None or recognized else 'catalog')
    return ModelLanguage(code,language_name(code,custom_model(code)) if spec else custom_model(code),
        present=path is not None,recognized=recognized,ready=ready and recognized and not error,
        managed=managed,installable=bool(spec and spec['size']<=tool_models.MAX_MODEL),origin=origin_text(origin),
        path=str(path or ''),error=error,copied=copied,
        system_missing=bool(path and system_root and path.is_relative_to(system_root) and not recognized))


def tesseract_inventory(provider,info,event):
    catalog=tesseract_catalog()
    folders,owned,system_root,languages=_model_folders(provider,info,event)
    recognized=set(info.languages)|set(getattr(provider,"discovered_language_models",()))|languages
    found=_model_files(folders,event)
    ready=set(info.ready_languages or ('deu','eng')) if info.functional else set()
    result=[]
    for code in set(catalog)|recognized|set(found):
        if event.is_set():raise UserCancelled()
        result.append(_tesseract_row(code,found.get(code),catalog=catalog,owned=owned,system_root=system_root,
                                     recognized=code in recognized,ready=code in ready))
    return tuple(sorted(result,key=lambda row:row.name.casefold()))


def _paddle_package(provider,root,event):
    """Receipt, models, installed and ready families of the runtime, own origin and problem."""
    from ..component_lifecycle import owned_paddle
    from .paddle_runtime import json_read,specs_from
    from .paddle_checks import installed_keys,ready_keys
    from . import paddle_models
    keys=();ready=();managed=False;error='';receipt={};specs=()
    if root and Path(root).is_dir():
        try:
            receipt=json_read(Path(root)/'installed.json');specs=specs_from(receipt['models'])
            keys=installed_keys(specs)
            paddle_models.verify(Path(root)/'models',specs,event)
            ready=ready_keys(receipt,specs)
            try:owned_paddle(provider,require_inventory=False);managed=True
            except (ConfigurationError,OSError,ValueError):pass
        except UserCancelled:raise
        except (OSError,ValueError,KeyError,ConfigurationError):error=ModelInventoryTexts.tr("Model package not confirmed")
    return receipt,specs,keys,ready,managed,error


def paddle_inventory(provider,info,event):
    from .paddle_families import FAMILIES
    root=provider.active_root()
    receipt,specs,keys,ready,managed,error=_paddle_package(provider,root,event)
    result=[]
    for key,family in FAMILIES.items():
        present=key in keys
        state=receipt.get('families',{}).get(key,{})
        failed=present and key not in ready and bool(state.get('message'))
        problem=state['message'] if failed else error if present else ''
        origin=origin_text('family_own' if managed and present else 'family_external' if present else 'family_official',key)
        version=next((s.revision for s in specs if s.name==family.model),'') if receipt and not error else ''
        result.extend(ModelLanguage(code,language_name(code,code),present=present,recognized=present,ready=key in ready,
            managed=managed and present,installable=True,origin=origin,error=problem,shared=True,family=key,
            unchecked=failed and state.get('unavailable') is True,
            path=str(Path(root)/'models'/family.model) if root else '',version=version) for code,lang in family.languages)
    return tuple(sorted(result,key=lambda r:(not r.installed,r.name.casefold(),r.family)))


PACKAGE_NAMES={
    'latin':lambda:ModelInventoryTexts.tr("Latin script"),'eslav':lambda:ModelInventoryTexts.tr("East Slavic languages"),
    'cyrillic':lambda:ModelInventoryTexts.tr("Cyrillic script"),'korean':lambda:ModelInventoryTexts.tr("Korean"),
    'arabic':lambda:ModelInventoryTexts.tr("Arabic script"),'devanagari':lambda:ModelInventoryTexts.tr("Devanagari"),
    'th':lambda:ModelInventoryTexts.tr("Thai"),'el':lambda:ModelInventoryTexts.tr("Greek"),'ta':lambda:ModelInventoryTexts.tr("Tamil"),
    'te':lambda:ModelInventoryTexts.tr("Telugu"),'en':lambda:ModelInventoryTexts.tr("English"),
    'standard':lambda:ModelInventoryTexts.tr("Chinese and Japanese"),
}


def package_name(key):
    name=PACKAGE_NAMES.get(key)
    return name() if name else key


def packages(rows):
    """Presentation only: one actionable row per shared recognition family."""
    groups={}
    for row in rows:
        groups.setdefault(row.family,[]).append(row)
    result=[]
    for family,members in groups.items():
        if not family:
            result.extend(members);continue
        members=sorted(members,key=lambda row:(row.code not in {'deu','eng','fra'},row.name.casefold()))
        first=members[0]
        #: %1 is the name of a recognition package.
        title=ModelInventoryTexts.tr("%1 · %n language(s)","",len(members)).replace('%1',package_name(family))
        result.append(replace(first,code=family,name=title,
            present=all(row.present for row in members),recognized=all(row.recognized for row in members),
            ready=all(row.ready for row in members),managed=all(row.managed for row in members),
            languages=tuple((row.code,row.name) for row in members)))
    return tuple(sorted(result,key=lambda row:row.name.casefold()))
