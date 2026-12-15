"""Official Artifex release metadata, bounded downloads and Authenticode checks."""
import base64,json,re,urllib.request,urllib.parse,hashlib,time
from pathlib import Path
from .tool_messages import ToolError,note,refusal
from .errors import ConfigurationError,UserCancelled

API='https://api.github.com/repos/ArtifexSoftware/ghostpdl-downloads/releases/latest'
PREFIX='https://github.com/ArtifexSoftware/ghostpdl-downloads/releases/download/'
MAXIMUM=256*1024*1024

def latest_release(event):
 if event.is_set():raise UserCancelled()
 request=urllib.request.Request(API,headers={'User-Agent':'SynologyDocumentSearch','Accept':'application/vnd.github+json'})
 try:
  with urllib.request.urlopen(request,timeout=25) as response:raw=response.read(2*1024*1024+1)
  if len(raw)>2*1024*1024:raise ValueError()
  release=json.loads(raw)
  if release.get('draft') or release.get('prerelease'):raise ValueError()
  assets=[asset for asset in release['assets'] if re.fullmatch(r'gs\d{5}w64\.exe',asset['name'])]
  if len(assets)!=1:raise ValueError()
  asset=assets[0];digits=re.fullmatch(r'gs(\d{2})(\d{2})(\d)w64\.exe',asset['name'])
  version='.'.join(str(int(part)) for part in digits.groups())
  url=asset['browser_download_url'];tag=release['tag_name']
  if url!=PREFIX+urllib.parse.quote(tag,safe='')+'/'+asset['name'] or not 0<asset['size']<=MAXIMUM:raise ValueError()
  return dict(version=version,url=url,size=asset['size'])
 except UserCancelled:raise
 except (OSError,ValueError,KeyError,TypeError) as error:
  from .network_trust import network_details
  from . import diagnostics
  details=network_details(error)
  if not isinstance(error,OSError):details['reason']=note('release_no_asset')
  diagnostics.event('ghostscript_install',kind='Programme',state='release',**details)
  failure=refusal(details['reason'])
  for key,value in details.items():setattr(failure,key,value)
  raise failure from None

class ReleaseRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,request,fp,code,msg,headers,url):
  parsed=urllib.parse.urlsplit(url)
  if parsed.scheme!='https' or parsed.hostname not in {'github.com','release-assets.githubusercontent.com'} or parsed.username or parsed.password:raise ToolError('download_target')
  return super().redirect_request(request,fp,code,msg,headers,url)

def download(release,path,event,progress=lambda text:None):
 if not release['url'].startswith(PREFIX):raise ToolError('download_source')
 deadline=time.monotonic()+240
 total=0;opener=urllib.request.build_opener(ReleaseRedirect())
 with opener.open(release['url'],timeout=30) as response,path.open('xb') as output:
  while True:
   if event.is_set():raise UserCancelled()
   if time.monotonic()>=deadline:raise ToolError('download_timeout')
   chunk=response.read(1024*1024)
   if not chunk:break
   total+=len(chunk)
   if total>min(MAXIMUM,release['size']):raise ToolError('download_too_large')
   output.write(chunk);progress(note('download_progress',f"{total/1000000:.1f}",f"{release['size']/1000000:.1f}"))
 if total!=release['size']:raise ToolError('download_incomplete')

def verify_signature(path,event,runner=None,*,native_verifier=None):
 from .powershell import run_powershell,json_result,redact_error
 from .tool_processes import run
 from . import diagnostics
 script="$ErrorActionPreference='Stop';if (-not (Get-Command Get-AuthenticodeSignature -ErrorAction SilentlyContinue)) {@{Status='Unavailable';Subject=''}|ConvertTo-Json -Compress;exit 0};$s=Get-AuthenticodeSignature -LiteralPath '"+str(path).replace("'","''")+"';@{Status=[string]$s.Status;Subject=[string]$s.SignerCertificate.Subject}|ConvertTo-Json -Compress"
 try:
  code,text,stderr=run_powershell(script,event,timeout=60,runner=None if runner is run else runner)
 except ConfigurationError:
  from .authenticode import verify
  result=(native_verifier or verify)(path);code=0
 else:
  try:result=json_result(text)
  except (ValueError,TypeError):
   diagnostics.event('ghostscript_install',kind='Programme',state='signature',reason='PowerShell-Ausgabe unlesbar',code=code)
   raise ToolError('signature_unreadable') from None
  if isinstance(result,dict) and result.get('Status')=='Unavailable':
   from .authenticode import verify
   result=(native_verifier or verify)(path);code=0
 if not isinstance(result,dict):raise ToolError('signature_unreadable')
 diagnostics.event('ghostscript_install',kind='Programme',state='signature',reason=str(result.get('Status',''))[:80],source=redact_error(result.get('Subject',''))[:512],code=code)
 if code or result.get('Status')!='Valid' or not artifex_subject(result.get('Subject','')):raise ToolError('signature_invalid')
 return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def artifex_subject(subject):
 """Parse quoted/escaped DN components; never split a quoted company comma."""
 pieces=[];part=[];quoted=False;escaped=False
 for char in subject:
  if escaped:part.append(char);escaped=False;continue
  if char=='\\':escaped=True;continue
  if char=='"':quoted=not quoted;continue
  if char==',' and not quoted:pieces.append(''.join(part).strip());part=[]
  else:part.append(char)
 if quoted or escaped:return False
 pieces.append(''.join(part).strip());values=[]
 for piece in pieces:
  key,separator,value=piece.partition('=')
  if not separator:return False
  if key.strip().upper() in ('CN','O'):values.append(value.strip())
 return 'Artifex Software, Inc.' in values
