"""Sanitized run history, bounded retention and default-safe exports."""

import html
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
import time
import uuid
import secrets

from .values import current_values


class DiagnosticStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, timestamp REAL NOT NULL, report TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS local_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            db.execute(
                "INSERT OR IGNORE INTO local_settings VALUES ('privacy_key', ?)",
                (secrets.token_hex(32),),
            )
            self._convert_old_values(db)
        self.prune()

    def privacy_key(self):
        with self.connect() as db:
            return bytes.fromhex(
                db.execute(
                    "SELECT value FROM local_settings WHERE key='privacy_key'"
                ).fetchone()[0]
            )

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        try:
            db.execute("PRAGMA secure_delete=ON")
            with db:
                yield db
        finally:
            # sqlite3.Connection's own context only commits/rolls back; it does
            # not close the handle. Windows must be able to remove/replace it.
            db.close()

    def prune(self):
        with self.connect() as db:
            db.execute(
                "DELETE FROM runs WHERE timestamp < ?", (time.time() - 30 * 86400,)
            )
            db.execute(
                "DELETE FROM runs WHERE id NOT IN (SELECT id FROM runs ORDER BY timestamp DESC LIMIT 20)"
            )

    def save(self, report):
        # Only the runner's sanitized wire records enter reports. Never accept raw
        # imported server payloads or a user-provided arbitrary dict in the UI.
        from .reports import annotate, validate_report, ROOT_KEYS
        if set(report) == ROOT_KEYS:
            report = validate_report(report)
        else:
            annotate(report)
        run_id = report["id"]
        with self.connect() as db:
            db.execute(
                "INSERT OR REPLACE INTO runs VALUES (?, ?, ?)",
                (run_id, report["timestamp"], json.dumps(report, ensure_ascii=False)),
            )
        self.prune()
        return run_id

    def history(self):
        self.prune()
        with self.connect() as db:
            return [
                json.loads(row[0])
                for row in db.execute("SELECT report FROM runs ORDER BY timestamp DESC")
            ]

    def _convert_old_values(self, db):
        """Once: reports of 0.47.0 and earlier get the current names."""
        if db.execute("SELECT 1 FROM local_settings WHERE key='values'").fetchone():
            return
        for run_id, text in db.execute("SELECT id, report FROM runs").fetchall():
            try:
                report = json.dumps(current_values(json.loads(text)), ensure_ascii=False)
            except (ValueError, RecursionError):
                continue
            if report != text:
                db.execute("UPDATE runs SET report=? WHERE id=?", (report, run_id))
        db.execute("INSERT OR IGNORE INTO local_settings VALUES ('values', 'english')")

    def import_report(self, report):
        """External projections never replace an existing detailed local run."""
        from .reports import validate_report
        report = validate_report(report)
        # An imported hash is an untrusted claim, never local NAS/account proof.
        report = dict(report,scope=None)
        with self.connect() as db:
            if db.execute("SELECT 1 FROM runs WHERE id=?", (report["id"],)).fetchone():
                return False
            db.execute("INSERT INTO runs VALUES (?, ?, ?)",
                       (report["id"], report["timestamp"], json.dumps(report, ensure_ascii=False)))
        self.prune()
        return True

    def clear(self):
        with self.connect() as db:
            db.execute("DELETE FROM runs")
            db.commit()
            db.execute("VACUUM")


def compare(first, second):
    from .reports import compatible, public_report
    if not compatible(first, second):
        raise ValueError("Reports of different applications or check types or of different or unknown NAS contexts cannot be compared.")
    a, b = first.get("catalog", {}), second.get("catalog", {})
    public_a, public_b = public_report(first), public_report(second)
    schemas_a = {row["id"]: row.get("schemas", []) for row in first.get("tests", [])}
    schemas_b = {row["id"]: row.get("schemas", []) for row in second.get("tests", [])}
    for public, schemas in ((public_a, schemas_a), (public_b, schemas_b)):
        for row in public["results"]:
            if "response_schema" in row:
                schemas[row["id"]] = row["response_schema"]
    parameters_a = {r["id"]: r.get("parameter_schema") for r in public_a["results"]}
    parameters_b = {r["id"]: r.get("parameter_schema") for r in public_b["results"]}
    proofs_a = {r["id"]: (r["status"], r.get("positive"), r.get("negative"), r.get("native_syntax")) for r in public_a["results"]}
    proofs_b = {r["id"]: (r["status"], r.get("positive"), r.get("negative"), r.get("native_syntax")) for r in public_b["results"]}
    return {
        "apis_added": sorted(set(b) - set(a)),
        "apis_removed": sorted(set(a) - set(b)),
        "api_versions_changed": [
            k
            for k in a.keys() & b.keys()
            if any(
                a[k].get(f) != b[k].get(f)
                for f in ("path", "minVersion", "maxVersion", "requestFormat")
            )
        ],
        "response_schemas_changed": [
            k
            for k in schemas_a.keys() & schemas_b.keys()
            if schemas_a[k] != schemas_b[k]
        ],
        "parameter_schemas_changed": sorted(k for k in parameters_a.keys() & parameters_b.keys() if parameters_a[k] != parameters_b[k]),
        "dsm_changed": first.get("dsm_version") != second.get("dsm_version"),
        "package_changed": first.get("package_version")
        != second.get("package_version"),
        "results_changed": sorted(k for k in proofs_a.keys() & proofs_b.keys() if proofs_a[k] != proofs_b[k]),
        "checks_added": sorted(proofs_b.keys() - proofs_a.keys()),
        "checks_removed": sorted(proofs_a.keys() - proofs_b.keys()),
    }


def export(report, path, kind="json"):
    from .reports import write_report
    write_report(report, path, kind if kind in {"json", "csv", "html"} else "json")


def export_filter_csv(report, path):
    """Compatibility entry point; all exports share the closed public schema."""
    from .reports import write_report
    write_report(report, path, "csv")
