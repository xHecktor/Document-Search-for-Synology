"""Verified release checks for installed apps, including optional private-repo access."""
import hashlib
import json
import http.client
import os
import time
from pathlib import Path
import re
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from .auth.credentials import WindowsCredentialStore
from .errors import SearchError
from . import __version__
from PySide6.QtCore import QObject


class InstallerUpdatesTexts(QObject):
    pass


REPOSITORY='xHecktor/Document-Search-for-Synology'
BASE='https://api.github.com/repos/'+REPOSITORY
TOKEN_KEY='SynologyDocumentSearch/GitHub/'+REPOSITORY
RELEASE_PAGE='https://github.com/'+REPOSITORY+'/releases/latest'
MAX_INSTALLER=512*1024*1024


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None


def token(store=None):
    try: return (store or WindowsCredentialStore()).read(TOKEN_KEY) or ''
    except SearchError: return ''


def save_token(value,store=None):
    store=store or WindowsCredentialStore()
    if not value: store.delete(TOKEN_KEY); return
    if not value.isascii() or not re.fullmatch(r'(?:github_pat_|ghp_)[A-Za-z0-9_]{20,990}',value):
        raise SearchError(lambda: InstallerUpdatesTexts.tr("Use a valid GitHub token with read access to this repository."))
    store.write(TOKEN_KEY,value)


def _is_newer(version):
    return tuple(map(int,version.split('.')))>tuple(map(int,__version__.split('.')))


def _is_asset_storage(url):
    parts=urllib.parse.urlsplit(url)
    return (parts.scheme=='https' and parts.hostname=='release-assets.githubusercontent.com'
            and not parts.username and not parts.password)


def _allowed_address(url):
    try:
        parsed=urllib.parse.urlsplit(url)
        port=parsed.port
    except (ValueError,TypeError):
        raise SearchError(lambda: InstallerUpdatesTexts.tr("Unsupported update address.")) from None
    if (parsed.scheme!='https' or parsed.hostname not in {'api.github.com','release-assets.githubusercontent.com'}
        or parsed.username or parsed.password or port not in (None,443) or parsed.fragment
        or any(ord(c)<32 for c in url)):
        raise SearchError(lambda: InstallerUpdatesTexts.tr("Unsupported update address."))
    if parsed.hostname=='api.github.com' and not (parsed.path=='/repos/'+REPOSITORY or parsed.path.startswith('/repos/'+REPOSITORY+'/')):
        raise SearchError(lambda: InstallerUpdatesTexts.tr("Update access is limited to this repository."))
    return parsed


def _open(url,*,access='',binary=False,redirects=1):
    parsed=_allowed_address(url)
    headers={'Accept':'application/octet-stream' if binary else 'application/vnd.github+json','User-Agent':'SynologyDocumentSearch/'+__version__}
    if access and parsed.hostname=='api.github.com': headers['Authorization']='Bearer '+access
    opener=urllib.request.build_opener(NoRedirect())
    try: return opener.open(urllib.request.Request(url,headers=headers),timeout=15)
    except urllib.error.HTTPError as error:
        if binary and error.code in {301,302,303,307,308}:
            target=(error.headers or {}).get('Location',''); error.close()
            # GitHub bearer credentials never follow a redirect to asset storage.
            if redirects>0 and _is_asset_storage(target):
                return _open(target,binary=True,redirects=redirects-1)
            raise SearchError(lambda: InstallerUpdatesTexts.tr("Unsupported update redirect.")) from None
        raise


def _read_limited(response, limit, *, deadline=None, cancelled=None):
    deadline = time.monotonic()+15 if deadline is None else deadline
    parts, size = [], 0
    read = response.read1 if isinstance(response,http.client.HTTPResponse) else response.read
    while True:
        if cancelled is not None and cancelled.is_set():
            raise SearchError(lambda: InstallerUpdatesTexts.tr("Update download canceled."))
        if time.monotonic()>=deadline:
            raise TimeoutError()
        block=read(min(65536,limit-size+1))
        if not block:
            return b''.join(parts)
        size+=len(block)
        if size>limit:
            raise SearchError(lambda: InstallerUpdatesTexts.tr("Update response exceeds the size limit."))
        parts.append(block)


def latest():
    deadline=time.monotonic()+15
    with _open(BASE+'/releases/latest',access=token()) as response:
        data=_read_limited(response,2*1024*1024,deadline=deadline)
    release=json.loads(data)
    if not isinstance(release,dict) or release.get('draft') or release.get('prerelease'):
        raise SearchError(lambda: InstallerUpdatesTexts.tr("No regular release available."))
    version=release.get('tag_name','').removeprefix('v')
    if not re.fullmatch(r'\d+\.\d+\.\d+',version):
        raise SearchError(lambda: InstallerUpdatesTexts.tr("Invalid release version."))
    return version,release


def _assets(release,version):
    assets=release.get('assets',[])
    if not isinstance(assets,list):
        raise SearchError(lambda: InstallerUpdatesTexts.tr("Invalid release assets."))
    name=f'Synology-Document-Search-{version}-Windows-x64.exe'
    result=[]
    for expected in (name,'SHA256SUMS'):
        found=[item for item in assets if isinstance(item,dict) and item.get('name')==expected]
        if len(found)!=1 or found[0].get('state','uploaded')!='uploaded':
            raise SearchError(lambda: InstallerUpdatesTexts.tr("Installer or unique checksum missing in the release."))
        declared=found[0].get('size')
        limit=MAX_INSTALLER if expected==name else 65536
        if declared is not None and (type(declared) is not int or not 0<declared<=limit):
            raise SearchError(lambda: InstallerUpdatesTexts.tr("Invalid size of a release asset."))
        _asset_url(found[0])
        result.append(found[0])
    return name,*result


def _checksum(asset,name,access,cancelled=None):
    with _open(_asset_url(asset),access=access,binary=True) as source:
        raw=_read_limited(source,65536,cancelled=cancelled)
    matches=[]
    for line in raw.decode('utf-8').splitlines():
        match=re.fullmatch(r'([a-fA-F0-9]{64})[ \t]+\*?(.+)',line)
        if match and match[2]==name:
            matches.append(match[1].lower())
    if len(matches)!=1:
        raise SearchError(lambda: InstallerUpdatesTexts.tr("No unique checksum for this installer version."))
    return matches[0]


def _connection_state(error):
    if isinstance(error,urllib.error.URLError):error=error.reason
    return 'timeout' if isinstance(error,TimeoutError) else 'offline'


def _state_without_release():
    """Releases/latest answers 404 both for an inaccessible repository and for one without a published release."""
    try:
        with _open(BASE,access=token()) as response:
            repository=json.loads(_read_limited(response,2*1024*1024))
        visible=isinstance(repository,dict) and str(repository.get('full_name','')).casefold()==REPOSITORY.casefold()
        return 'no_release' if visible else 'incomplete'
    except urllib.error.HTTPError as failure:
        denied=failure.code in {401,403,404}
        failure.close()
        return 'private' if denied else 'offline'
    except OSError as failure:return _connection_state(failure)
    except (ValueError,SearchError,http.client.HTTPException):return 'incomplete'


def _refused_state(error,*,release_found):
    code=error.code
    limited=code==429 or code==403 and error.headers and error.headers.get('X-RateLimit-Remaining')=='0'
    error.close()
    if limited:return 'rate_limited'
    if code==404:return 'incomplete' if release_found else _state_without_release()
    return 'private' if code in {401,403} else 'offline'


def check():
    """State of the check and the new version, if there is one."""
    version=None
    try:
        version,release=latest()
        if not _is_newer(version):return 'current',''
        name,installer,checks=_assets(release,version)
        _checksum(checks,name,token())
        return 'available',version
    except urllib.error.HTTPError as error:return _refused_state(error,release_found=version is not None),''
    except OSError as error:return _connection_state(error),''
    except http.client.HTTPException:return 'offline',''
    except (ValueError,SearchError,AttributeError,TypeError):return 'incomplete',''


def _asset_url(asset):
    url=asset.get('url','')
    if not isinstance(url,str) or not re.fullmatch(re.escape(BASE)+r'/releases/assets/\d+',url): raise SearchError(lambda: InstallerUpdatesTexts.tr("Invalid release asset."))
    return url


def _receive(installer,access,output,cancelled):
    """Write the installer to the open file; returns its size and checksum."""
    digest=hashlib.sha256()
    count=0
    with _open(_asset_url(installer),access=access,binary=True) as source:
        read=source.read1 if isinstance(source,http.client.HTTPResponse) else source.read
        while True:
            if cancelled.is_set():raise SearchError(lambda: InstallerUpdatesTexts.tr("Update download canceled."))
            block=read(65536)
            if not block:break
            count+=len(block)
            if count>MAX_INSTALLER:raise SearchError(lambda: InstallerUpdatesTexts.tr("Installer exceeds the size limit."))
            digest.update(block)
            output.write(block)
    return count,digest.hexdigest()


def _move_to_free_name(temporary,directory,name):
    """Never replace an existing file; a taken name gets a number."""
    for index in range(1,1001):
        target=directory/(name if index==1 else Path(name).stem+f' ({index}).exe')
        try:
            if os.name=='nt':os.rename(temporary,target)
            else:os.link(temporary,target)
            return target
        except FileExistsError:continue
    raise SearchError(lambda: InstallerUpdatesTexts.tr("Too many installers with the same name in the update folder."))


def download(cancelled,directory,*,expected_version=None):
    temporary=None
    try:
        if cancelled.is_set():raise SearchError(lambda: InstallerUpdatesTexts.tr("Update download canceled."))
        version,release=latest()
        if expected_version is not None and version!=expected_version:
            raise SearchError(lambda: InstallerUpdatesTexts.tr("The offered release has changed. Check for updates again."))
        if not _is_newer(version):
            raise SearchError(lambda: InstallerUpdatesTexts.tr("No newer installer release available."))
        name,installer,checks=_assets(release,version)
        access=token()
        expected=_checksum(checks,name,access,cancelled)
        directory=Path(directory)
        directory.mkdir(parents=True,exist_ok=True)
        from .download_lock import unsafe
        if unsafe(directory):raise SearchError(lambda: InstallerUpdatesTexts.tr("Invalid update folder."))
        with tempfile.NamedTemporaryFile(dir=directory,prefix='download-',suffix='.part',delete=False) as output:
            temporary=Path(output.name)
            count,checksum=_receive(installer,access,output,cancelled)
            output.flush()
            os.fsync(output.fileno())
        if cancelled.is_set():raise SearchError(lambda: InstallerUpdatesTexts.tr("Update download canceled."))
        if count==0:
            raise SearchError(lambda: InstallerUpdatesTexts.tr("The installer is empty."))
        if checksum!=expected:
            raise SearchError(lambda: InstallerUpdatesTexts.tr("Installer checksum does not match. The file is not run."))
        return _move_to_free_name(temporary,directory,name)
    except SearchError:raise
    except (OSError,ValueError,KeyError,StopIteration,AttributeError,TypeError,http.client.HTTPException):
        raise SearchError(lambda: InstallerUpdatesTexts.tr("The installer could not be downloaded safely.")) from None
    finally:
        if temporary is not None:temporary.unlink(missing_ok=True)
