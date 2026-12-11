"""Documented, read-only File Station v2 operations. Secrets stay in POST bodies."""
import json
import os
from pathlib import Path
from dataclasses import dataclass
from .client import _data
from ..errors import ConfigurationError, ProtocolError, SessionExpired, TransportError, UserCancelled


class NotFound(ConfigurationError):
    def __init__(self):
        super().__init__('Die Datei ist auf der NAS nicht mehr vorhanden (408).')


@dataclass(frozen=True)
class FileInfo:
    size: int
    modified: str


class FileStation:
    def __init__(self, client, cancelled):
        self.client, self.cancelled = client, cancelled

    def check(self):
        if self.cancelled.is_set():
            raise UserCancelled()

    def parameters(self, api, method, path, **values):
        if not isinstance(path, str) or not path.startswith('/') or any(p in {'.','..'} for p in path.split('/')) or '\x00' in path:
            raise ConfigurationError('Ungültiger NAS-Dateipfad.')
        self.check()
        return dict(api=api, version='2', method=method, _sid=self.client._session().sid,
                    **{key:json.dumps(value,ensure_ascii=False) for key,value in dict(path=[path],**values).items()})

    def renewed(self, operation):
        for attempt in range(2):
            try:
                return operation()
            except SessionExpired:
                if attempt or self.client.renew_session is None:
                    raise
                self.client.session = self.client.renew_session()

    def info(self, path):
        def read():
            values = self.parameters('SYNO.FileStation.List','getinfo',path,additional=['size','time'])
            data = _data(self.client.transport.post(values))
            self.check()
            rows = data.get('files')
            if not isinstance(rows,list) or len(rows) != 1 or not isinstance(rows[0],dict):
                raise ProtocolError('File Station liefert keine eindeutige Dateiinformation.')
            row = rows[0]
            if row.get('code') == 408:
                raise NotFound()
            if row.get('code') or row.get('isdir'):
                raise ConfigurationError('Diese Datei kann nicht geladen werden.')
            additional = row.get('additional',{})
            size = additional.get('size',row.get('size'))
            modified = additional.get('time',{}).get('mtime')
            if type(size) is not int or size < 0 or type(modified) not in (str,int,float):
                raise ProtocolError('File Station liefert keine gültige Größe oder Änderungszeit.')
            return FileInfo(size,str(modified))
        return self.renewed(read)

    def read_prefix(self, path, max_bytes):
        reader = getattr(self.client.transport, 'read_prefix', None)
        if reader is None:
            return None

        def read():
            values = self.parameters('SYNO.FileStation.Download', 'download', path, mode='download')
            return reader(values, max_bytes=max_bytes, cancelled=self.cancelled)

        return self.renewed(read)

    def download(self, path, target, *, max_bytes, cancelled=None, info=None):
        if type(max_bytes) is not int or max_bytes < 1:
            raise ConfigurationError('Ungültiges Download-Limit.')
        info = info or self.info(path)
        if info.size > max_bytes:
            raise ConfigurationError('Die Datei überschreitet das Download-Limit.')
        target = Path(target)
        partial = target.with_name(target.name+'.part')
        def transfer():
            values = self.parameters('SYNO.FileStation.Download','download',path,mode='download')
            for attempt in range(2):
                created = False
                try:
                    count = 0
                    with partial.open('xb') as output:
                        created = True
                        for block in self.client.transport.stream(values,max_bytes=max_bytes,cancelled=self.cancelled):
                            self.check()
                            count += len(block)
                            if count > max_bytes:
                                raise ConfigurationError('Die Datei überschreitet das Download-Limit.')
                            output.write(block)
                    self.check()
                    if count <= 65536 and not getattr(self.client.transport,'download_has_filename',False):
                        try:
                            payload = json.loads(partial.read_bytes())
                        except (ValueError,UnicodeError):
                            payload = None
                        if isinstance(payload,dict) and payload.get('success') is False:
                            _data(payload)
                    if count != info.size:
                        raise ProtocolError('Die Datei wurde nicht vollständig geliefert oder während des Ladens geändert.')
                    os.replace(partial,target)
                    return target
                except TransportError as error:
                    if error.status != 502:
                        raise
                    if attempt:
                        raise TransportError('DSM konnte die Datei gerade nicht liefern.',status=502) from None
                finally:
                    if created:
                        partial.unlink(missing_ok=True)
        return self.renewed(transfer)
