"""Successful searchable-PDF output confirms only the exact unknown field values."""
import hashlib,json
from pathlib import Path
from ..errors import ConfigurationError
from .tool_models import safe_path

def token(field,value):return hashlib.sha256((field+'\0'+str(value)).encode('utf-8')).hexdigest()
class Evidence:
    def __init__(self,root=None):
        from .abbyy_usage import directory
        self.root=safe_path(Path(root)) if root is not None else directory()
    def read(self):
        path=safe_path(self.root/'abbyy-values.json')
        try:
            if not path.exists() or path.stat().st_size>1024**2:return set()
            value=json.loads(path.read_text(encoding='utf-8'))
            return {item for item in value.get('confirmed',[]) if isinstance(item,str) and len(item)==64} if value.get('schema')==1 else set()
        except (OSError,ValueError,TypeError):return set()
    def confirms(self,field,value):return token(field,value) in self.read()
    def confirm(self,values):
        from .abbyy_values import unknown_values
        confirmed=self.read()
        confirmed.update(token(key,value) for key,value in unknown_values(values))
        from .paddle_runtime import write_json
        write_json(safe_path(self.root/'abbyy-values.json'),dict(schema=1,confirmed=sorted(confirmed)))

def confirmed(field,value):
    try:return Evidence().confirms(field,value)
    except (OSError,ConfigurationError):return False
