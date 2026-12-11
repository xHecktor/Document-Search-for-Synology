"""Read only registered installation identity, never user document metadata."""
import os
from pathlib import Path


def installed_programs():
    if os.name!='nt':return ()
    import winreg
    result=[]
    for hive in (winreg.HKEY_CURRENT_USER,winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY,winreg.KEY_WOW64_32KEY):
            try:
                root=winreg.OpenKey(hive,r'Software\Microsoft\Windows\CurrentVersion\Uninstall',0,winreg.KEY_READ|view)
            except OSError:continue
            with root:
                for index in range(min(winreg.QueryInfoKey(root)[0],4096)):
                    try:
                        registry_key=winreg.EnumKey(root,index)
                        with winreg.OpenKey(root,registry_key) as key:
                            values={'RegistryKey':registry_key,'Scope':'user' if hive==winreg.HKEY_CURRENT_USER else 'machine'}
                            for name in ('DisplayName','DisplayVersion','Publisher','InstallLocation','DisplayIcon','UninstallString'):
                                try:values[name]=str(winreg.QueryValueEx(key,name)[0])
                                except OSError:values[name]=''
                            if values['DisplayName']:result.append(values)
                    except OSError:continue
    return tuple(result)


def office_candidates():
    for item in installed_programs():
        root=item.get('InstallLocation','')
        if root and 'libreoffice' in item.get('DisplayName','').casefold():
            for directory in (Path(root)/'program',Path(root)):
                for name in ('soffice.com','soffice.exe'):
                    yield directory/name


def tool_candidates(name):
    if name=='tesseract':
        for item in installed_programs():
            if 'tesseract' in item.get('DisplayName','').casefold() and item.get('InstallLocation'):
                yield Path(item['InstallLocation'])/'tesseract.exe'
    elif name in {'gswin64c','gs'}:
        for item in installed_programs():
            root=item.get('InstallLocation','')
            if root and 'ghostscript' in item.get('DisplayName','').casefold():
                for folder in (Path(root)/'bin',Path(root)):
                    yield folder/'gswin64c.exe'
        base=Path(os.environ.get('ProgramFiles',r'C:\Program Files'))/'gs'
        if base.is_dir():
            for folder in sorted(base.glob('gs*'),reverse=True):
                if not folder.is_symlink():yield folder/'bin'/'gswin64c.exe'


def refreshed_environment():
    """Read PATH additions made by a just-finished installer, without global mutation."""
    env=os.environ.copy()
    paths=[env.get('PATH','')]
    if os.name=='nt':
        import winreg
        for hive,key in ((winreg.HKEY_LOCAL_MACHINE,r'SYSTEM\CurrentControlSet\Control\Session Manager\Environment'),
                         (winreg.HKEY_CURRENT_USER,r'Environment')):
            try:
                with winreg.OpenKey(hive,key) as handle:
                    paths.append(os.path.expandvars(str(winreg.QueryValueEx(handle,'Path')[0])))
            except OSError:pass
        local=Path(env.get('LOCALAPPDATA',''))
        paths.extend([str(local/'Microsoft/WinGet/Links'),str(Path(env.get('USERPROFILE',''))/'.local/bin')])
    env['PATH']=os.pathsep.join(paths)
    for key in ('PYTHONHOME','PYTHONPATH','VIRTUAL_ENV','CONDA_PREFIX','CONDA_DEFAULT_ENV','_MEIPASS2'):
        env.pop(key,None)
    return env
