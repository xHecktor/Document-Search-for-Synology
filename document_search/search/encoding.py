"""Recognize unreadable NAS ZIP characters without guessing an encoding."""
from collections import Counter
from collections import OrderedDict
import hashlib
import threading
import unicodedata


def zip_codepoints(name, extension, snippets=(), *, source='universal', include_name=True):
    """Return only suspicious codepoint counts; preserve all original strings."""
    if source == 'drive' or not (extension.casefold().lstrip('.') == 'zip' or name.casefold().endswith('.zip')):
        return Counter()
    texts = (name, *snippets) if include_name else snippets
    return Counter(ord(char) for text in texts for char in text
                   if char == '\ufffd' or char not in '\t\r\n' and unicodedata.category(char) in {'Cc','Co','Cs'})


def codepoint_reason(counts):
    return ', '.join(f'U+{code:04X} x{count}' for code, count in sorted(counts.items()))


class ZipEncodingDiagnostics:
    """One content-free event per hit/search, shared by paged service clients."""
    def __init__(self):
        self._lock=threading.Lock()
        self._searches=OrderedDict()

    def report(self,name,extension,snippets,*,identity,search=None):
        counts=zip_codepoints(name,extension,snippets,include_name=False)
        field='snippet'
        if not counts:
            counts=zip_codepoints(name,extension)
            field='name'
        if not counts:return
        if search is not None:
            scope=hashlib.sha256(str(search).encode('utf-8',errors='surrogatepass')).digest()
            key=hashlib.sha256(repr(identity).encode('utf-8',errors='surrogatepass')).digest()
            with self._lock:
                seen=self._searches.setdefault(scope,set());self._searches.move_to_end(scope)
                if key in seen:return
                seen.add(key)
                while len(self._searches)>32:self._searches.popitem(last=False)
        from .. import diagnostics
        diagnostics.event('snippet_encoding',source='NAS',field=field,count=sum(counts.values()),reason=codepoint_reason(counts))


def repair_zip_snippet(text):
    """Undo DSM's Latin-1 decoding of CP437 control-range filename bytes."""
    return ''.join(bytes([ord(char)]).decode('cp437') if 0x80 <= ord(char) <= 0x9f else char for char in text)
