"""Bounded, single-flight API metadata per service/session; never persisted."""
from collections import OrderedDict
import threading
from ..errors import ProtocolError
from PySide6.QtCore import QObject


class MetadataCacheTexts(QObject):
    pass



class ApiMetadata:
    def __init__(self):
        self.lock=threading.RLock()
        self.entries=OrderedDict()

    def get(self,api,load):
        with self.lock:
            if api in self.entries:
                self.entries.move_to_end(api)
                return dict(self.entries[api])
            value=load()
            if (not isinstance(value,dict) or type(value.get('minVersion')) is not int
                    or type(value.get('maxVersion')) is not int
                    or not 1 <= value['minVersion'] <= value['maxVersion']):
                raise ProtocolError(lambda: MetadataCacheTexts.tr("DSM does not support this preview API."))
            metadata={k:value[k] for k in ('minVersion','maxVersion','requestFormat') if k in value}
            self.entries[api]=metadata
            while len(self.entries)>64:self.entries.popitem(last=False)
            return dict(metadata)


class SessionCatalog:
    def __init__(self):
        self.lock=threading.RLock()
        # Credentials stay only in private transient session values, never in
        # metadata keys, diagnostics or files. Retain at most four generations
        # so overlapping old tasks cannot invalidate the new session's catalog.
        self._generations=[]

    def for_session(self,session):
        marker=session.sid if session else None
        with self.lock:
            for previous,catalog in self._generations:
                if previous==marker:return catalog
            catalog=ApiMetadata()
            self._generations.append((marker,catalog))
            self._generations=self._generations[-4:]
            return catalog
