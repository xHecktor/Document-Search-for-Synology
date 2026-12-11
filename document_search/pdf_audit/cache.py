"""Disposable SQLite quality cache; no document text or NAS search index."""
import json
import sqlite3
import time
from pathlib import Path
from dataclasses import replace
from .analyzer import PdfResult, ALGORITHM


class AuditCache:
    def __init__(self,path,*,limit=25000):
        self.limit=limit
        self.path=Path(path); self.path.parent.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(self.path,timeout=10)
        existing={row[0] for row in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'last_scan' in existing and 'audit_marks' not in existing:
            self.backup_legacy()
        self.db.execute('PRAGMA max_page_count=16384')
        self.db.execute('CREATE TABLE IF NOT EXISTS checks (path TEXT PRIMARY KEY, signature TEXT NOT NULL, result TEXT NOT NULL)')
        self.db.execute('CREATE TABLE IF NOT EXISTS last_scan (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)')
        self.db.execute('CREATE TABLE IF NOT EXISTS audit_marks (path TEXT PRIMARY KEY, pages TEXT)')
        self.db.execute('CREATE TABLE IF NOT EXISTS ocr_results (path TEXT PRIMARY KEY, payload TEXT NOT NULL)')

    def backup_legacy(self):
        """SQLite backup includes committed WAL pages; never replace an old backup."""
        import os
        target=self.path.with_name(self.path.name+'.v0351.bak')
        try:descriptor=os.open(target,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        except FileExistsError:return
        os.close(descriptor)
        backup=sqlite3.connect(target)
        try:self.db.backup(backup)
        except BaseException:
            backup.close();target.unlink(missing_ok=True);raise
        finally:backup.close()

    def load_marks(self):
        marks={}
        for path,raw in self.db.execute('SELECT path,pages FROM audit_marks LIMIT 25000'):
            try:
                pages=json.loads(raw) if raw else None
                if pages is not None and (not isinstance(pages,list) or len(pages)>10000 or
                        any(type(page) is not int or not 1<=page<=10000 for page in pages)):continue
                marks[path]=tuple(pages) if pages is not None else None
            except (ValueError,TypeError):continue
        return marks

    def save_marks(self,marks):
        if len(marks)>25000:raise ValueError('Too many OCR marks')
        with self.db:
            self.db.execute('DELETE FROM audit_marks')
            self.db.executemany('INSERT INTO audit_marks VALUES (?,?)',
                ((path,json.dumps(pages) if pages is not None else None) for path,pages in marks.items()))

    def save_ocr(self,result):
        from dataclasses import asdict
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO ocr_results VALUES (?,?)',
                (result.source,json.dumps(asdict(result),ensure_ascii=False)))
            if result.status in {'created','replaced'}:self.db.execute('DELETE FROM audit_marks WHERE path=?',(result.source,))

    def load_ocr(self):
        from ..ocr.engine import OcrResult
        result={}
        for path,raw in self.db.execute('SELECT path,payload FROM ocr_results LIMIT 25000'):
            if len(raw)>64*1024:continue
            try:result[path]=OcrResult(**json.loads(raw))
            except (ValueError,TypeError):continue
        return result

    def get(self,path,signature):
        row=self.db.execute('SELECT result FROM checks WHERE path=? AND signature=?',(str(path),signature)).fetchone()
        if not row: return None
        try: return replace(PdfResult.from_dict(json.loads(row[0])),cached=True)
        except (ValueError,TypeError): return None

    def put(self,result,signature):
        payload=json.dumps(result.to_dict(),ensure_ascii=False)
        if len(payload)>512*1024: return
        if (not self.db.execute('SELECT 1 FROM checks WHERE path=?', (result.path,)).fetchone()
                and self.db.execute('SELECT count(*) FROM checks').fetchone()[0]>=self.limit):
            self.db.execute('DELETE FROM checks WHERE rowid IN (SELECT rowid FROM checks ORDER BY rowid LIMIT 1000)'); self.db.commit()
        try:
            self.db.execute('INSERT OR REPLACE INTO checks VALUES (?,?,?)',(result.path,signature,payload)); self.db.commit()
        except sqlite3.OperationalError:
            self.db.rollback()
            # Cache is optional; limit disk growth instead of stopping inspection.
            self.db.execute('DELETE FROM checks WHERE rowid IN (SELECT rowid FROM checks ORDER BY rowid LIMIT 2000)'); self.db.commit()

    def save_scan(self, results, roots, *, complete, total):
        """Bounded historical metadata, never proof that a file is still unchanged."""
        rows, size = [], 0
        for result in results:
            item = result.to_dict()
            size += len(json.dumps(item, ensure_ascii=False).encode('utf-8'))
            if len(rows) >= 25000 or size > 32 * 1024 * 1024:
                break
            rows.append(item)
        payload = dict(algorithm=ALGORITHM, saved_at=time.time(), roots=list(roots),
                       complete=complete, total=total, results=rows)
        try:
            self.db.execute('INSERT OR REPLACE INTO last_scan VALUES (1,?)',
                            (json.dumps(payload, ensure_ascii=False),))
            self.db.commit()
            return len(rows)
        except sqlite3.DatabaseError:
            self.db.rollback()
            raise

    def load_scan(self):
        row = self.db.execute('SELECT payload FROM last_scan WHERE id=1').fetchone()
        if not row or len(row[0]) > 34 * 1024 * 1024:
            return None
        try:
            value = json.loads(row[0])
            # Historical summaries remain readable. Individual check signatures
            # use the current algorithm, so a new scan rechecks the files.
            if (type(value['algorithm']) is not int or not 1 <= value['algorithm'] <= ALGORITHM
                    or len(value['results']) > 25000):
                return None
            if (type(value['complete']) is not bool or type(value['total']) is not int
                    or value['total'] < len(value['results'])
                    or type(value['saved_at']) not in (int, float)
                    or not 0 < value['saved_at'] <= time.time() + 86400
                    or not isinstance(value['roots'], list)
                    or any(not isinstance(root, str) for root in value['roots'])):
                return None
            value['results'] = tuple(PdfResult.from_dict(item) for item in value['results'])
            return value
        except (ValueError, TypeError, KeyError, OverflowError):
            return None

    def statistics(self):
        return self.db.execute('SELECT count(*) FROM checks').fetchone()[0],self.path.stat().st_size

    def clear(self):
        self.db.execute('DELETE FROM checks')
        self.db.execute('DELETE FROM last_scan')
        self.db.execute('DELETE FROM audit_marks')
        self.db.execute('DELETE FROM ocr_results')
        self.db.commit()
        self.db.execute('VACUUM')
    def close(self): self.db.close()


def signature(info,path=None):
    # SMB servers may assign different client-side IDs after reconnecting. The
    # cache is advisory; replacement still uses the full local identity/hash.
    from .engine import network_path
    network=path is not None and network_path(Path(path))
    return json.dumps([ALGORITHM,None if network else info.st_dev,None if network else info.st_ino,info.st_size,info.st_mtime_ns])
