"""Optional native OCR installs, explicit prerequisites and verified package ownership."""
from dataclasses import replace
import json
import os
from pathlib import Path
import re
import shutil
import threading
import urllib.request

from PySide6.QtCore import QObject

from ..formatting import number
from ..errors import ConfigurationError,SearchError,UserCancelled
from ..external_tools import ToolInfo,ToolPlan,stamp,version,latest_winget
from ..tool_states import action,check_label,has_action,source,status
from ..tool_processes import run
from ..tool_registry import installed_programs,refreshed_environment
from ..tool_usage import using,updating
from . import discovery
from .tool_models import install_models,needs_formats
from .tool_selftest import tesseract_test,ocr_test

TESS_ID='tesseract-ocr.tesseract'
UV_ID='astral-sh.uv'
PYPI='https://pypi.org/simple'


class OcrToolTexts(QObject):
    pass


def stage_label(key):
    labels={'path':lambda:OcrToolTexts.tr("Program path"),'executable':lambda:OcrToolTexts.tr("Executability"),
            'version':lambda:OcrToolTexts.tr("Version"),'languages':lambda:OcrToolTexts.tr("Language packs"),
            'origin':lambda:OcrToolTexts.tr("Installation origin"),'updates':lambda:OcrToolTexts.tr("Update source")}
    return labels[key]()


def model_folder():
    return check_label('model_folder')


def not_confirmed():
    return OcrToolTexts.tr("Not confirmed")


def _plain_requirement(value):
    """OCRmyPDF without extras or other sources, at most with a fixed version."""
    if isinstance(value,str):return bool(re.fullmatch(r'ocrmypdf(?:==\d+\.\d+\.\d+)?',value))
    return bool(isinstance(value,dict) and set(value)<={'name','specifier'} and value.get('name')=='ocrmypdf'
                and re.fullmatch(r'(?:==\d+\.\d+\.\d+)?',value.get('specifier','')))


def _official_index(value):
    """The list of package sources holds only PyPI."""
    if not isinstance(value,list) or len(value)!=1:return False
    index=value[0]
    return bool(isinstance(index,dict) and set(index)<={'name','url','default','explicit','format','authenticate'}
                and index.get('url','').rstrip('/')==PYPI and index.get('default') is True
                and index.get('explicit',False) is False and index.get('format','simple')=='simple'
                and index.get('authenticate','auto') in {'auto','never'})


def standard_receipt(directory):
    """uv upgrade also inherits receipt options; require an ordinary PyPI tool."""
    try:
        import tomllib
        receipt=Path(directory)/'uv-receipt.toml'
        if receipt.is_symlink() or not receipt.is_file() or receipt.stat().st_size>65536:return False
        data=tomllib.loads(receipt.read_text(encoding='utf-8'))
        tool=data['tool']
        if set(data)!={'tool'} or not set(tool)<={'requirements','entrypoints','python','options'}:return False
        requirements=tool['requirements']
        if len(requirements)!=1 or not _plain_requirement(requirements[0]):return False
        allowed={'index-url':PYPI,'default-index':PYPI,'python-preference':'only-managed'}
        for key,value in tool.get('options',{}).items():
            if not (_official_index(value) if key=='index' else key in allowed and value==allowed[key]):return False
        python=tool.get('python')
        if python and (not isinstance(python,str) or not re.fullmatch(r'(?:cpython@)?3\.\d+(?:\.\d+)?',python)):return False
        entries=tool['entrypoints']
        return len(entries)==1 and entries[0].get('name') in {'ocrmypdf','ocrmypdf.exe'}
    except (ImportError,OSError,ValueError,TypeError,KeyError,AttributeError):return False


def latest_ocr(event):
    from ..installer_updates import NoRedirect,_read_limited
    request=urllib.request.Request('https://pypi.org/pypi/ocrmypdf/json',headers={'User-Agent':'SynologyDocumentSearch'})
    try:
        with urllib.request.build_opener(NoRedirect()).open(request,timeout=8) as response:
            data=json.loads(_read_limited(response,2*1024*1024,cancelled=event))
        result=data['info']['version'];version(result)
        if not any(not item.get('yanked',False) for item in data.get('urls',[])):raise ValueError()
        return result
    except UserCancelled:raise
    except (SearchError,OSError,ValueError,KeyError,TypeError):
        raise ConfigurationError(OcrToolTexts.tr("The official OCRmyPDF version source cannot be checked.")) from None


def winget_command(operation,package,available,*,scope='user'):
    from ..installation_scope import scope_arguments
    return ('winget',operation,'--id',package,'--exact','--source','winget','--version',available,
            '--interactive','--accept-source-agreements','--accept-package-agreements','--disable-interactivity')+scope_arguments(scope)


def uv_environment():
    env=refreshed_environment()
    # Keep only location selectors needed to identify the user's existing tool.
    for key in tuple(env):
        if key.startswith('UV_') and key not in {'UV_TOOL_DIR','UV_TOOL_BIN_DIR'}:env.pop(key)
    env['NO_COLOR']='1';env['UV_NO_PROGRESS']='1'
    return env


def tesseract_version(text):
    """Read the executable's version without confusing it with Leptonica."""
    for line in text.splitlines()[:8]:
        name = re.search(r'\btesseract\b', line, re.I)
        if name is None:
            continue
        # Banners include 'tesseract v5.5.0.20241111' and
        # 'Tesseract Open Source OCR Engine v5.5.0'.
        match = re.search(r'(?<![A-Za-z0-9])v?(\d+\.\d+\.\d+(?:\.\d+){0,2})(?!\d)',
                          line[name.end():], re.I)
        if match:
            return match[1]
    return ''


def registry_tesseract_path_matches(binary, row):
    """Bind a missing InstallLocation to Tesseract's actual NSIS uninstaller."""
    try:
        executable=Path(binary).resolve()
        directory=executable.parent
        location=row.get('InstallLocation','').strip()
        if location:
            return directory==Path(location).resolve()
        icon=row.get('DisplayIcon','').strip()
        uninstall=row.get('UninstallString','').strip()
        # The official Tesseract NSIS installer registers its uninstaller
        # as both DisplayIcon and UninstallString, not tesseract.exe.
        # Permit an icon index and NSIS silent /S, but no arbitrary commands.
        icon_match=re.fullmatch(r'"([^"]+\.exe)"(?:,\s*-?\d+)?|(.+?\.exe)(?:,\s*-?\d+)?',icon,re.I)
        uninstall_match=re.fullmatch(r'"([^"]+\.exe)"(?:\s+/S)?|(.+?\.exe)(?:\s+/S)?',uninstall,re.I)
        if not icon_match or not uninstall_match:
            return False
        icon_path=Path(icon_match[1] or icon_match[2])
        uninstaller=Path(uninstall_match[1] or uninstall_match[2])
        if (not icon_path.is_absolute() or not uninstaller.is_absolute()
                or uninstaller.name.casefold()!='tesseract-uninstall.exe'
                or not uninstaller.is_file()):
            return False
        resolved_uninstaller=uninstaller.resolve()
        return (icon_path.resolve()==resolved_uninstaller
                and resolved_uninstaller.parent==directory)
    except (OSError,ValueError,TypeError):
        return False


class NativeProvider:
    windows_only=True
    def __init__(self,config,*,runner=run,finder=discovery.find_tool,registry=installed_programs,
                 which=None,platform=None,latest=latest_winget,ocr_latest=latest_ocr,receipt_validator=standard_receipt):
        self.config=config;self.runner=runner;self.finder=finder;self.registry=registry
        self.which=which or (lambda name:shutil.which(name,path=refreshed_environment().get('PATH','')))
        self.platform=platform or os.name;self.latest=latest;self.ocr_latest=ocr_latest
        self.receipt_validator=receipt_validator

    def locate(self,name,configured=''):
        found=self.finder(name,configured)
        if found or configured:return found
        return self.which(name)

    def call(self,command,event,**options):
        options.setdefault('env',uv_environment())
        return self.runner(command,event,**options)

    def actual_version(self,path,event):
        with using(self.identifier):code,text=self.call([path,'--version'],event,timeout=15)
        if self.identifier=='tesseract':
            actual=tesseract_version(text)
        else:
            match=re.search(r'^\s*(\d+\.\d+\.\d+)\s*$',text,re.M)
            actual=match[1] if match else ''
        if code or not actual:raise ConfigurationError(OcrToolTexts.tr("The version of the program in use cannot be read."))
        return actual

    def unsupported(self):
        return ToolInfo(self.identifier,**status('update_unknown'),message=OcrToolTexts.tr("Automatic setup is offered on Windows."),checked_at=stamp())


class TesseractProvider(NativeProvider):
    identifier='tesseract'

    def languages(self,path,event,config=None):
        config=config or self.config
        code,text=self.call([path,'--list-langs'],event,timeout=15,env=discovery.environment(path,config.ocr_tessdata))
        if code:raise ConfigurationError(OcrToolTexts.tr("The Tesseract language models cannot be read."))
        match=re.search(r'available languages in "([^"\r\n]+)"',text)
        self.model_path=match[1] if match else ''
        self.discovered_language_models=tuple(line.strip() for line in text.splitlines() if re.fullmatch(r'[A-Za-z_]{2,30}(?:/[A-Za-z_]{2,30})?',line.strip()))
        return tuple(line.strip() for line in text.splitlines() if re.fullmatch('[A-Za-z_]{2,20}',line.strip()))

    def managed_version(self,path,actual,event):
        candidates=[]
        for row in self.registry():
            package=row.get('DisplayVersion','')
            publisher=re.sub('[^a-z]','',row.get('Publisher','').casefold())
            if ('tesseract' not in row.get('DisplayName','').casefold()
                    or row.get('RegistryKey')!='Tesseract-OCR'
                    or publisher not in {'tesseractocrcommunity','tesseractocr','ubmannheim'}):continue
            try:
                if not registry_tesseract_path_matches(path,row) or version(package)[:3]!=version(actual)[:3]:continue
            except (OSError,ConfigurationError):continue
            candidates.append(package)
        if len(set(candidates))!=1 or not self.which('winget'):return ''
        code,text=self.call(['winget','list','--id',TESS_ID,'--exact','--source','winget','--disable-interactivity'],event,timeout=15)
        matches=re.findall(re.escape(TESS_ID)+r'\s+(\d+(?:\.\d+){1,4})(?:\s|$)',text)
        if code or len(matches)!=1:return ''
        listed=matches[0]
        # Official packages may map ARP 5.5.3.20260724 to PackageVersion 5.5.3.
        # Keep the package version for upgrades and the binary version for OCR.
        same=version(listed)==version(candidates[0]) or len(listed.split('.'))==3 and version(listed)[:3]==version(candidates[0])[:3]
        return listed if same else ''

    def _missing(self,info):
        """No program found: a registered or configured one is repaired, otherwise a setup is offered."""
        registered=any('tesseract' in row.get('DisplayName','').casefold() for row in self.registry())
        if registered or self.config.tesseract_executable:
            return replace(info,installed=True,path=self.config.tesseract_executable,**status('path_not_found'),
                message=OcrToolTexts.tr("Assign the registered or configured Tesseract first. No further copy is installed."))
        return replace(info,installed=False,**source('winget'),**status('not_installed'),
            **action('install' if self.which('winget') else ''),message='' if self.which('winget') else OcrToolTexts.tr("WinGet is missing. Use the official Tesseract setup."))

    def _missing_languages(self,config,languages):
        return ({'deu','eng'}|set(config.ocr_languages.split('+')))-set(languages)

    def _language_state(self,info):
        """Add what the languages and the version lack; returns the state and whether nothing is lacking."""
        missing=self._missing_languages(self.config,info.languages)
        info=replace(info,checks=info.checks+((stage_label('languages'),OcrToolTexts.tr("Incomplete") if missing else OcrToolTexts.tr("German and English present")),))
        supported=version(info.version)>=version('4.1.1')
        if not supported:
            info=replace(info,**status('unsupported_version'),message=OcrToolTexts.tr("%1. At least Tesseract 4.1.1 is required.").replace('%1',info.message))
        if missing:
            from .languages import tesseract_catalog
            available=missing<=set(tesseract_catalog()) and supported
            info=replace(info,**status('models_missing'),**action('add_languages' if available else ''),
                message=OcrToolTexts.tr("%1. Missing: %2. Use official tessdata_fast models; your own models are kept.").replace('%2',', '.join(sorted(missing))).replace('%1',info.message))
        repair_formats=needs_formats(self.config)
        if repair_formats and not missing:
            info=replace(info,**status('model_config_missing'),**action('add_languages'),
                message=OcrToolTexts.tr("%1. Add output profiles to the app's own model folder after confirmation.").replace('%1',info.message))
        return info,not missing and not repair_formats and supported

    def probe(self,event,*,updates=True):
        if self.platform!='nt':return self.unsupported()
        info=ToolInfo(self.identifier,checked_at=stamp(),**status('update_unknown'))
        stage='path'
        try:
            path=self.locate('tesseract',self.config.tesseract_executable)
            if not path:return self._missing(info)
            from ..installation_scope import tool_scope
            info=replace(info,installed=True,path=str(path),scope=tool_scope(str(path),self.registry()),**status('broken'))
            info=replace(info,checks=((stage_label('path'),OcrToolTexts.tr("Found")),))
            stage='executable'
            with using(self.identifier):code,text=self.call([str(path),'--version'],event,timeout=15)
            if code:raise ConfigurationError(OcrToolTexts.tr("The version query did not finish successfully."))
            info=replace(info,checks=info.checks+((stage_label('executable'),OcrToolTexts.tr("Confirmed")),))
            stage='version'
            actual=tesseract_version(text)
            if not actual:raise ConfigurationError(OcrToolTexts.tr("Version format not recognized."))
            info=replace(info,version=actual,validated=True,**status('update_unknown'),**source('manual'),checks=info.checks+((stage_label('version'),OcrToolTexts.tr("Present")),))
            stage='languages'
            languages=self.languages(str(path),event)
            info=replace(info,checks=info.checks+((model_folder(),getattr(self,'model_path','') or self.config.ocr_tessdata or not_confirmed()),),languages=languages,
                message=OcrToolTexts.tr("Languages: %1").replace('%1',', '.join(languages) or OcrToolTexts.tr("none")))
            info,complete=self._language_state(info)
            stage='origin'
            package=self.managed_version(str(path),actual,event)
            if not package:return replace(info,checks=info.checks+((stage_label('origin'),OcrToolTexts.tr("Cannot be assigned reliably")),))
            info=replace(info,package_version=package,**source('winget_bound'))
            info=replace(info,checks=info.checks+((stage_label('origin'),info.source),))
            stage='updates'
            if not updates:return info
            available=self.latest(TESS_ID,event)
            if version(available)>version(package):return replace(info,available=available,**status('update_available'),**action('upgrade'))
            return replace(info,available=available,**(status('current') if complete else {}))
        except UserCancelled:raise
        except (SearchError,OSError,ValueError):
            key=('language_check_failed' if stage=='languages' else 'update_unknown' if info.validated
                 else 'version_unreadable' if stage=='version'
                 else 'broken' if stage=='executable' else 'path_uncheckable')
            #: %1 names the step of the check, for example Language packs.
            unchecked=OcrToolTexts.tr("%1 could not be checked completely. An unknown origin alone does not mean the program is defective.").replace('%1',stage_label(stage))
            return replace(info,**status(key),checks=info.checks+((stage_label(stage),not_confirmed()),),
                message=(info.message+'. ' if info.message else '')+unchecked)

    def prepare(self,event):
        info=self.probe(event)
        if info.installed is False:
            if not self.which('winget'):raise ConfigurationError(OcrToolTexts.tr("WinGet is missing."))
            info=replace(info,available=self.latest(TESS_ID,event));operation='install'
        elif has_action(info,'upgrade'):operation='upgrade'
        elif has_action(info,'add_languages'):operation=''
        else:raise ConfigurationError(info.message or OcrToolTexts.tr("No confirmed Tesseract action available."))
        from ..installation_scope import application_scope
        scope=info.scope if info.installed else application_scope()
        info=replace(info,scope=scope)
        command=winget_command(operation,TESS_ID,info.available,scope=scope) if operation else ()
        payload=None;explanation=OcrToolTexts.tr("Set up or update Tesseract through the confirmed WinGet mapping. System models stay untouched.")+' '
        if info.installed and info.validated and (self._missing_languages(self.config,info.languages) or needs_formats(self.config)):
            from .tessdata import prepare
            payload=prepare(self,event)
            #: %1 counts the languages; %2 is a size in bytes.
            explanation+=(OcrToolTexts.tr("Complete app model folder: copy %n language(s) reachable so far, space required %1 bytes, then add confirmed new models. Switch only after a complete recognition check.",
                                          "", len(payload.files)).replace('%1',number(payload.size)))
        else:
            explanation+=OcrToolTexts.tr("A necessary transfer of the system languages available afterwards is offered separately with its actual space requirement.")
        return ToolPlan(info,command,self.config,explanation,payload=payload)

    def _run_setup(self,plan,current,event,progress):
        """Run WinGet and check the program anew; returns its state and whether the setup is confirmed."""
        if current.installed and current.source_key!='winget_bound':raise ConfigurationError(OcrToolTexts.tr("The WinGet mapping is no longer confirmed."))
        progress(OcrToolTexts.tr("Installing or updating Tesseract"))
        code,_=self.call(plan.command,event,timeout=None,foreign_setup=True)
        fresh=replace(self.config,tesseract_executable='' if not current.installed else current.path)
        info=self.__class__(fresh,runner=self.runner,finder=self.finder,registry=self.registry,which=self.which,platform=self.platform,
            latest=self.latest,ocr_latest=self.ocr_latest).probe(threading.Event(),updates=False)
        if code not in (0,3010) or not info.validated or info.source_key!='winget_bound' or not info.package_version or version(info.package_version)<version(plan.info.available):
            return replace(info,**status('setup_unconfirmed'),functional=False,
                message=OcrToolTexts.tr("WinGet result %1; check the actual version and whether Windows needs a restart.").replace('%1',str(code))),False
        return info,True

    def _add_languages(self,plan,config,event,progress):
        """Copy the previous languages into the app's own folder, add the missing ones; returns the new configuration."""
        from .tessdata import copy_models,verify_complete
        from .languages import tesseract_catalog
        copied=copy_models(plan.payload,event,progress)
        selected=({'deu','eng','osd'}|set(config.ocr_languages.split('+')))-set(plan.payload.previous)
        if not selected<=set(tesseract_catalog()):raise ConfigurationError(OcrToolTexts.tr("A confirmed source for custom language codes is missing."))
        install_models(event,directory=copied,languages=tuple(sorted(selected)),progress=progress)
        verify_complete(self,plan.payload,event)
        return replace(config,ocr_tessdata=copied)

    def _check_function(self,info,config,event,progress):
        progress(OcrToolTexts.tr("Checking the result and synthetic text recognition"))
        languages=self.languages(info.path,event,config)
        if not {'deu','eng'}<=set(languages):raise ConfigurationError(OcrToolTexts.tr("German and English are not available after the setup."))
        try:
            tesseract_test(info.path,config,event,self.call)
        except UserCancelled:raise
        except (SearchError,OSError,ValueError):
            return replace(info,**status('function_check_failed'),message=OcrToolTexts.tr("Actual version recognized; synthetic OCR check not confirmed."),functional=False)
        message=OcrToolTexts.tr("Version, German and English as well as synthetic text recognition checked.")
        key='present'
        if self.locate('ocrmypdf',config.ocr_executable):
            try:ocr_test(config,event)
            except UserCancelled:raise
            except (SearchError,OSError,ValueError):
                key='ready'
                message+=' '+OcrToolTexts.tr("The combined OCRmyPDF check failed. Check OCRmyPDF and further prerequisites.")
        return replace(info,languages=languages,**status(key),**action(),functional=True,ready_languages=tuple(config.ocr_languages.split('+')),
            settings=(('tesseract_executable',info.path),('ocr_tessdata',config.ocr_tessdata)),
            message=message)

    def execute(self,plan,event,progress=lambda text:None):
        with updating('tesseract','ocrmypdf'):
            info=self.probe(event,updates=False)
            if (info.path,info.version,info.package_version,info.installed)!=(plan.info.path,plan.info.version,plan.info.package_version,plan.info.installed):
                raise ConfigurationError(OcrToolTexts.tr("The Tesseract installation has changed. Check again."))
            if plan.command:
                info,confirmed=self._run_setup(plan,info,event,progress)
                if not confirmed:return info
            if event.is_set():return replace(info,**status('stopped'),functional=False)
            try:
                config=replace(self.config,tesseract_executable=info.path)
                if self._missing_languages(config,info.languages) or needs_formats(config):
                    if plan.payload is None:
                        return replace(info,functional=False,**action('add_languages'),**status('confirm_languages'),
                            message=OcrToolTexts.tr("Tesseract is set up. Now confirm the complete model folder with its actual space requirement."))
                    config=self._add_languages(plan,config,event,progress)
                return self._check_function(info,config,event,progress)
            except UserCancelled:
                return replace(info,**status('stopped'),functional=False)
            except (SearchError,OSError,ValueError):
                return replace(info,**status('language_check_pending'),functional=False,
                    message=OcrToolTexts.tr("The actual version was recognized. Language models or the synthetic check could not be completed; none of your own models were overwritten."))


class OcrProvider(NativeProvider):
    identifier='ocrmypdf'

    def uv_path(self,event):
        path=self.locate('uv')
        if not path:return None
        code,text=self.call([path,'--version'],event,timeout=10)
        return path if not code and re.search(r'^uv \d+\.\d+\.\d+',text) else None

    def uv_state(self,uv,event):
        code,text=self.call([uv,'--no-config','tool','list','--show-paths','--show-version-specifiers','--show-with','--show-extras'],event,timeout=15)
        if code:raise ConfigurationError(OcrToolTexts.tr("The isolated uv installation could not be checked."))
        lines=text.splitlines();entries=[];seen=False
        for index,line in enumerate(lines):
            match=re.fullmatch(r'ocrmypdf v(\d+\.\d+\.\d+)(?: \[required: ([^\]]+)\])? \((.+)\)',line.strip())
            if not match:
                if line.strip().startswith('ocrmypdf '):raise ConfigurationError(OcrToolTexts.tr("The existing uv installation has its own requirements. No second copy is created."))
                continue
            seen=True
            if not self.receipt_validator(match[3]):raise ConfigurationError(OcrToolTexts.tr("The uv installation has custom or unreadable sources and requirements. Check the update manually."))
            for entry in lines[index+1:]:
                if not entry.startswith('- '):break
                executable=re.fullmatch(r'- ocrmypdf(?:\.exe)? \((.+)\)',entry)
                if executable:entries.append((match[1],match[2] or '',executable[1]))
        if len(entries)>1 or seen and not entries:raise ConfigurationError(OcrToolTexts.tr("The existing uv programs cannot be assigned unambiguously."))
        return entries[0] if entries else None

    def installed(self,event):
        uv=self.uv_path(event);managed=self.uv_state(uv,event) if uv else None
        path=self.locate('ocrmypdf',self.config.ocr_executable)
        # A just-installed tool need not be on this process's old PATH yet.
        if not path and not self.config.ocr_executable and managed and Path(managed[2]).is_file():path=managed[2]
        return path,uv,managed

    def _missing(self,info,uv,managed):
        """No program found: repair what is known, otherwise offer the next step of the setup."""
        if self.config.ocr_executable or managed:
            return replace(info,installed=True,**status('path_not_found'),message=OcrToolTexts.tr("Repair the existing or configured installation first. No further copy is installed."))
        if not uv and (self.locate('uv') or any(row.get('DisplayName','').casefold() in {'uv','astral uv'} for row in self.registry())):
            return replace(info,installed=False,**status('check_uv'),message=OcrToolTexts.tr("uv is present or registered but cannot be run. Repair the existing installation first; no second copy is created."))
        return replace(info,installed=False,**source('uv'),**status('not_installed'),
            **action('install' if uv else 'install_uv' if self.which('winget') else ''),
            message=OcrToolTexts.tr("OCRmyPDF needs Tesseract with German and English. uv is present.") if uv else OcrToolTexts.tr("OCRmyPDF needs Tesseract with German and English. uv is missing and is offered as a separate prerequisite."))

    def _tesseract_checks(self,event):
        """Path and model folder of the Tesseract that OCRmyPDF uses."""
        tess=self.locate('tesseract',self.config.tesseract_executable)
        if not tess:return ()
        model=self.config.ocr_tessdata
        if not model:
            code,text=self.call([tess,'--list-langs'],event,timeout=15,env=discovery.environment(tess,''))
            match=re.search(r'available languages in "([^"\r\n]+)"',text) if not code else None
            model=match[1] if match else ''
        return ('Tesseract',tess),(model_folder(),model)

    def probe(self,event,*,updates=True):
        if self.platform!='nt':return self.unsupported()
        info=ToolInfo(self.identifier,checked_at=stamp(),**status('update_unknown'))
        try:
            # Read the active binary before manager probes, preserving its version offline.
            path=self.locate('ocrmypdf',self.config.ocr_executable)
            if path:
                info=replace(info,installed=True,path=str(path),**status('broken'))
                info=replace(info,version=self.actual_version(str(path),event),validated=True,**status('update_unknown'),**source('manual_pip'))
            path,uv,managed=self.installed(event)
            if not path:return self._missing(info,uv,managed)
            if not info.validated:
                info=replace(info,installed=True,path=str(path),version=self.actual_version(str(path),event),validated=True,**status('update_unknown'))
            info=replace(info,checks=info.checks+self._tesseract_checks(event))
            if not managed or Path(managed[2]).resolve()!=Path(path).resolve() or version(managed[0])!=version(info.version):
                return replace(info,message=OcrToolTexts.tr("No reliable uv mapping to the program in use. Custom, pip and pipx installations are kept."))
            pin=managed[1]
            # Only a simple equality pin may be explicitly migrated. Arbitrary custom
            # requirements, URL sources, extras and constraints stay manual.
            if pin and not re.fullmatch(r'==\d+\.\d+\.\d+',pin):
                return replace(info,**source('uv_custom'),message=OcrToolTexts.tr("Custom uv requirements are not replaced automatically."))
            info=replace(info,**source('uv_pinned' if pin else 'uv'))
            chain=discovery.probe(replace(self.config,ocr_executable=str(path),ocr_engine="tesseract"),event)
            info=replace(info,languages=chain.languages,message=chain.message)
            if not updates:return info
            available=self.ocr_latest(event)
            newer=version(available)>version(info.version)
            return replace(info,available=available,**status('update_available' if newer else 'current' if chain.ready else 'check_prerequisites'),
                **action(('unpin_upgrade' if pin else 'upgrade') if newer else ''))
        except UserCancelled:raise
        except (SearchError,OSError,ValueError):
            return replace(info,**status('update_unknown' if info.validated else 'broken'),
                message=OcrToolTexts.tr("The program, uv mapping or official version source could not be checked completely."))

    def prepare(self,event):
        info=self.probe(event)
        if has_action(info,'install_uv'):
            available=self.latest(UV_ID,event)
            return ToolPlan(replace(info,available=available),winget_command('install',UV_ID,available),self.config,
                OcrToolTexts.tr("First only the prerequisite uv is installed through the official WinGet package astral-sh.uv. OCRmyPDF is offered separately afterwards. uv can provide its own Python for isolated tools."))
        if info.installed is False:operation='install'
        elif has_action(info,'upgrade','unpin_upgrade'):operation='upgrade'
        else:raise ConfigurationError(info.message or OcrToolTexts.tr("No confirmed OCRmyPDF action available."))
        tess=self.locate('tesseract',self.config.tesseract_executable)
        if not tess:raise ConfigurationError(OcrToolTexts.tr("First install Tesseract with its own action and check German and English."))
        code,text=self.call([tess,'--list-langs'],event,timeout=15,env=discovery.environment(tess,self.config.ocr_tessdata))
        languages=set(line.strip() for line in text.splitlines())
        if code or not {'deu','eng'}<=languages:raise ConfigurationError(OcrToolTexts.tr("First add the languages German and English to Tesseract."))
        uv=self.uv_path(event)
        if not uv:raise ConfigurationError(OcrToolTexts.tr("uv is missing or its version could not be read."))
        available=info.available or self.ocr_latest(event)
        pin=has_action(info,'unpin_upgrade')
        command=(uv,'--no-config','tool',('install' if pin else operation),'ocrmypdf',
                 *(('--upgrade',) if pin else ()), '--default-index',PYPI,'--python-preference','only-managed')
        explanation=OcrToolTexts.tr("OCRmyPDF is set up as an isolated uv tool from PyPI. The app environment and Conda stay unchanged.")
        if pin:explanation+=' '+OcrToolTexts.tr("The confirmed previous version pin is explicitly released; afterwards the actually active version is checked.")
        return ToolPlan(replace(info,available=available),command,self.config,explanation)

    def _install_uv(self,plan,current,event,progress):
        """The separate step before OCRmyPDF itself."""
        if self.uv_path(event):return replace(current,**status('uv_present'),**action('install'))
        progress(OcrToolTexts.tr("Installing the prerequisite uv"))
        code,_=self.call(plan.command,event,timeout=None,foreign_setup=True)
        confirmed=self.uv_path(threading.Event())
        if confirmed:
            probe_code,text=self.call([confirmed,'--version'],threading.Event(),timeout=10)
            match=re.search(r'^uv (\d+\.\d+\.\d+)',text)
            confirmed=confirmed if not probe_code and match and version(match[1])>=version(plan.info.available) else None
        return replace(current,**status('uv_ready' if code in (0,3010) and confirmed else 'uv_unconfirmed'),
            **action('install' if confirmed else 'install_uv'),functional=False,
            message=OcrToolTexts.tr("OCRmyPDF has not been installed yet. Its own OCRmyPDF action starts the next step.") if confirmed
            else OcrToolTexts.tr("WinGet result %1; check permissions, the Windows setup and the new uv detection.").replace('%1',str(code)))

    def execute(self,plan,event,progress=lambda text:None):
        with updating('tesseract','ocrmypdf'):
            current=self.probe(event,updates=False)
            if has_action(plan.info,'install_uv'):return self._install_uv(plan,current,event,progress)
            if (current.installed,current.path,current.version,current.source_key)!=(plan.info.installed,plan.info.path,plan.info.version,plan.info.source_key):
                raise ConfigurationError(OcrToolTexts.tr("The OCRmyPDF installation has changed. Check again."))
            uv=self.uv_path(event)
            if not uv or str(uv)!=str(plan.command[0]):raise ConfigurationError(OcrToolTexts.tr("The active uv installation has changed."))
            progress(OcrToolTexts.tr("Installing or updating isolated OCRmyPDF"))
            code,_=self.call(plan.command,event,timeout=None,foreign_setup=True)
            fresh_event=threading.Event()
            info=self.probe(fresh_event,updates=False)
            if code or not info.validated or info.source_key not in {'uv','uv_pinned'} or version(info.version)<version(plan.info.available):
                return replace(info,**status('setup_unconfirmed'),functional=False,
                    message=OcrToolTexts.tr("uv result %1; check the active version and version pin.").replace('%1',str(code)))
            if has_action(plan.info,'unpin_upgrade') and info.source_key=='uv_pinned':
                return replace(info,**status('pin_active'),functional=False,message=OcrToolTexts.tr("The new version was recognized, but the confirmed version pin was not released."))
            if event.is_set():return replace(info,**status('stopped'),functional=False)
            progress(OcrToolTexts.tr("Checking the result and the synthetic OCR PDF"))
            config=replace(self.config,ocr_executable=info.path)
            tess=self.locate('tesseract',config.tesseract_executable)
            if tess:config=replace(config,tesseract_executable=str(tess))
            try:chain=ocr_test(config,event)
            except UserCancelled:return replace(info,**status('stopped'),functional=False)
            except (SearchError,OSError,ValueError):
                return replace(info,**status('function_check_failed'),functional=False,
                    message=OcrToolTexts.tr("The active version was recognized; the complete program and synthetic OCR check is not confirmed."))
            return replace(info,**status('present'),**action(),functional=True,languages=chain.languages,ready_languages=tuple(config.ocr_languages.split('+')),
                settings=(('ocr_executable',info.path),('tesseract_executable',config.tesseract_executable)),
                message=OcrToolTexts.tr("Active version, capabilities, languages and synthetic OCR PDF checked."))


def ghostscript(event,**options):
    return ghostscript_check(event,**options)[1]


def ghostscript_check(event,*,runner=run,finder=discovery.find_tool,configured=''):
    """Whether Ghostscript passed its function check, and the message to show."""
    path=finder('gswin64c',configured) if configured else finder('gswin64c') or finder('gs')
    if not path:return False,OcrToolTexts.tr("Ghostscript not detected. Optional for normal PDFs; PDF/A not available.")
    code,text=runner([path,'--version'],event,timeout=10)
    match=re.fullmatch(r'\s*(\d+\.\d+(?:\.\d+)?)\s*',text)
    if code or not match:return False,OcrToolTexts.tr("Ghostscript is present, but its version cannot be checked.")
    from .private_temp import private_directory
    from pypdf import PdfReader
    with private_directory(prefix='sds-gs-test-') as folder:
        root=Path(folder);source=root/'synthetic.ps';output=root/'synthetic.pdf'
        source.write_text('%!PS\n/Helvetica findfont 20 scalefont setfont 72 720 moveto (SDS 4826) show showpage\n',encoding='ascii')
        code,_=runner([path,'-dSAFER','-dBATCH','-dNOPAUSE','-sDEVICE=pdfwrite','-sOutputFile='+str(output),str(source)],event,timeout=30)
        try:
            checked=not code and output.is_file() and 0<output.stat().st_size<1024**2 and '4826' in (PdfReader(output,strict=True).pages[0].extract_text() or '')
        except (OSError,ValueError,IndexError):checked=False
    if checked:return True,OcrToolTexts.tr("Function-checked · Ghostscript %1").replace('%1',match[1])
    return False,OcrToolTexts.tr("Ghostscript %1 detected, function check failed. Optional for normal PDFs.").replace('%1',match[1])
