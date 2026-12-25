"""Read-only import and identification of the user's existing reference package.

Matrix descriptions are expectations, never instructions or proof of indexing.
Raw names, paths and values stay in worker memory.
"""

import csv
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
from ..errors import ConfigurationError, SearchError, SessionExpired, UserCancelled
from ..search.criteria import FIELDS
from ..search.query import literal
from .reports import CONFIRMED_RESULT
from .values import UNKNOWN_VERSION
from .filter_validation import (
    FilterValidator,
    StopValidation,
    metadata,
    identity,
    CONFIRMED,
    UNKNOWN,
    NOT_VERIFIED,
    matches,
)

ALIASES = {
    "Title": "SYNOMDTitle",
    "Author": "SYNOMDAuthors",
    "Artist": "SYNOMDAuthors",
    "Album": "SYNOMDAlbum",
    "Genre": "SYNOMDMusicalGenre",
    "Composer": "SYNOMDComposer",
    "Year": "SYNOMDRecordingYear",
    "Make": "SYNOMDAcquisitionMake",
    "Model": "SYNOMDAcquisitionModel",
    "ISO": "SYNOMDISOSpeed",
    "Aperture": "SYNOMDAperture",
    "Exposure": "SYNOMDExposureTimeString",
    "Codec": "SYNOMDCodecs",
    "Duration": "SYNOMDDurationSecond",
    "Rating": "SYNOMDStarRating",
    "Description": "SYNOMDDescription",
}


@dataclass(frozen=True)
class ReferencePackage:
    rows: tuple
    root: str

    @classmethod
    def load(cls, path, root):
        path = Path(path)
        if path.stat().st_size > 2 * 1024 * 1024:
            raise ConfigurationError("Check matrix too large (at most 2 MiB).")
        try:
            text = path.read_text(encoding="utf-8-sig")
            if path.suffix.lower() == ".csv":
                dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t")
                rows = list(
                    csv.DictReader(text.splitlines(keepends=True), dialect=dialect)
                )
            else:
                rows = json.loads(text)
            if not isinstance(rows, list) or not 1 <= len(rows) <= 100:
                raise ValueError
            cleaned = []
            seen = set()
            for row in rows:
                if not isinstance(row, dict):
                    raise ValueError
                relative = row.get("datei")
                if (
                    not isinstance(relative, str)
                    or len(relative) > 512
                    or "\\" in relative
                ):
                    raise ValueError
                parts = PurePosixPath(relative).parts
                if (
                    not parts
                    or relative.startswith("/")
                    or any(p in ("..", ".") for p in parts)
                    or ":" in relative
                    or any(ord(c) < 32 for c in relative)
                ):
                    raise ValueError
                if relative in seen:
                    raise ValueError
                seen.add(relative)
                expected = row.get("erwartete_metadaten", "")
                if not isinstance(expected, str) or len(expected) > 8192:
                    raise ValueError
                if type(row["bytes"]) is bool:
                    raise ValueError
                size = int(row["bytes"])
                sha = row.get("sha256", "")
                if (
                    size < 0
                    or not isinstance(sha, str)
                    or not re.fullmatch("[0-9a-fA-F]{64}", sha)
                ):
                    raise ValueError
                cleaned.append(
                    dict(
                        datei=relative,
                        erwartete_metadaten=expected,
                        bytes=size,
                        sha256=sha.lower(),
                        dateisystem_mtime=str(row.get("dateisystem_mtime", ""))[:100],
                    )
                )
            root = root.strip().rstrip("/")
            if (
                not root.startswith("/")
                or root.startswith("//")
                or "\\" in root
                or any(p in (".", "..") for p in root.split("/"))
                or any(ord(c) < 32 for c in root)
                or len(root) > 1024
            ):
                raise ValueError
            return cls(tuple(cleaned), root)
        except (ValueError, TypeError, KeyError, csv.Error, UnicodeError):
            raise ConfigurationError(
                "Check matrix invalid. Expected: list with datei, erwartete_metadaten, bytes, sha256 and optionally dateisystem_mtime; NAS root folder as /share/folder."
            ) from None

    def path(self, row):
        return self.root + "/" + row["datei"]

    def expected(self, row):
        values = {
            "SYNOMDFSSize": str(row["bytes"]),
            "SYNOMDExtension": PurePosixPath(row["datei"])
            .suffix.lstrip(".")
            .casefold(),
        }
        for label, value in re.findall(
            r"(?:^|;\s*)([A-Za-z]+)=([^;]*)", row["erwartete_metadaten"]
        ):
            if label in ALIASES:
                # Codec lists, approximate duration/bitrate and document text are
                # not silently reinterpreted as exact scalar index expectations.
                if label == "Codec" and "/" in value:
                    continue
                if label == "Duration":
                    value = value.removesuffix("s")
                    try:
                        Decimal(value)
                    except InvalidOperation:
                        continue
                if label == "Exposure":
                    value = value.removesuffix(" s") + " sec."
                values[ALIASES[label]] = value
            elif label == "DPI":
                values["SYNOMDResolutionWidthDPI"] = value
                values["SYNOMDResolutionHeightDPI"] = value
        return values


def expected_matches(field, wanted, actual):
    values = actual if isinstance(actual, tuple) else (actual,)
    for value in values:
        try:
            if field in {"SYNOMDAperture", "SYNOMDExposureTimeString"}:
                from fractions import Fraction

                def photo(text):
                    return Fraction(
                        str(text).strip('"').removeprefix("f/").removesuffix(" sec.")
                    )

                if photo(wanted) == photo(value):
                    return True
            elif FIELDS[field][1] in {"number", "size", "duration", "identity"}:
                if Decimal(str(wanted)) == Decimal(str(value)):
                    return True
            elif str(wanted) == str(value).strip('"'):
                return True
        except (ValueError, InvalidOperation, ZeroDivisionError):
            continue
    return False


class ReferenceValidator(FilterValidator):
    def __init__(
        self,
        runner,
        package,
        *,
        privacy_key,
        history=(),
        pagination_pages=5,
        fields=None,
        reuse=True,
        native_references=(),
        native_source_confirmed=False,
        combinations=None,
        or_groups=False,
    ):
        super().__init__(
            runner,
            fields=fields,
            pagination_pages=pagination_pages,
            native_references=native_references,
            native_source_confirmed=native_source_confirmed,
            combinations=combinations,
            or_groups=or_groups,
        )
        self.mode = "name"
        self.package, self.history, self.reuse_enabled = package, history, reuse
        self.salt = privacy_key
        self.anchors = []
        self.snapshot = []
        self.reference_report = dict(
            matrix_files=len(package.rows),
            identified_files=0,
            files=[],
            complete=False,
            checksum_status="matrix_hash_only_not_read_from_nas",
            metadata_availability={field: 0 for field in FIELDS},
        )
        runner.report["reference_package"] = self.reference_report
        self.reuse_candidates = {}
        self.identifications = {}

    def run(self):
        report = super().run()
        seen = {entry["matrix_row"] for entry in self.reference_report["files"]}
        for index, row in enumerate(self.package.rows, 1):
            if index not in seen:
                path = self.package.path(row)
                self.reference_report["files"].append(
                    dict(
                        matrix_row=index,
                        file=self.token("/witness/" + self.token(path)),
                        identified=False,
                        identity_status="not_checked",
                        reason=self.stop_reason or "not_executed",
                        metadata={},
                    )
                )
        self.reference_report["files"].sort(key=lambda entry: entry["matrix_row"])
        self.reference_report["reused_combinations"] = sum(
            bool(row.get("reused_from")) for row in self.rows
        )
        return report

    def identify_name(self, name):
        if name in self.identifications:
            return self.identifications[name]
        rows, partial, ended = [], False, False
        totals = []
        query_id = self.token(name)
        for serial in range(self.pagination_pages):
            self.gate()
            try:
                page = self.runner.client.search(
                    literal(name, phrase=True),
                    mode="name",
                    criteria=(),
                    offset=len(rows),
                    size=100,
                    query_id=query_id,
                    query_serial=serial,
                )
            except SessionExpired:
                raise StopValidation("session_expired") from None
            except UserCancelled:
                raise
            except SearchError as error:
                self.reference_report["identification_error"] = (
                    getattr(error, "code", None) or "request_failed"
                )
                raise StopValidation("reference_identification_error") from None
            totals.append(page.total)
            partial |= len(set(totals)) > 1
            raw = (self.runner.wire.last_response or {}).get("data", {}).get("hits", [])
            partial |= page.server_has_error or bool(page.unavailable_count)
            if not raw:
                ended = not partial
                break
            keys = [identity(h) if isinstance(h, dict) else None for h in raw]
            if not all(keys) or len(set(keys)) != len(keys) or any(key in {identity(old) for old in rows} for key in keys):
                partial = True
                break
            rows.extend(raw)
        self.identifications[name] = rows, partial, ended
        return rows, partial, ended

    def prepare(self):
        for index, row in enumerate(self.package.rows):
            self.gate()
            path = self.package.path(row)
            name = PurePosixPath(path).name
            self.runner.progress(
                index, len(self.package.rows), "reference:identify", ""
            )
            raw, partial, ended = self.identify_name(name)
            matches_path = [
                h
                for h in raw
                if isinstance(h, dict) and h.get("SYNOMDSharePath") == path
            ]
            entry = dict(
                file=self.token("/witness/" + self.token(path)),
                matrix_row=index + 1,
                identified=len(matches_path) == 1 and ended,
                identity_status=(
                    "identified"
                    if len(matches_path) == 1 and ended
                    else (
                        "ambiguous"
                        if len(matches_path) > 1
                        else "not_found_or_incomplete"
                    )
                ),
                metadata={},
            )
            self.reference_report["files"].append(entry)
            if not entry["identified"]:
                self.snapshot.append((path, "not_identified"))
                continue
            hit = matches_path[0]
            if partial:
                entry["identified"] = False
                entry["identity_status"] = "partial_response"
                continue
            self.reference_report["identified_files"] += 1
            actual = {}
            expected = self.package.expected(row)
            for field in FIELDS:
                try:
                    value = metadata(hit, field)
                    actual[field] = str(value)
                    self.reference_report["metadata_availability"][field] += 1
                    state = "not_specified"
                    if field in expected:
                        want = expected[field]
                        state = (
                            "matches"
                            if expected_matches(field, want, value)
                            else "different_index_value"
                        )
                    entry["metadata"][field] = dict(
                        indexed=True,
                        expected_comparison=state,
                        value_token=self.token(value),
                    )
                except (ValueError, InvalidOperation, OverflowError, OSError):
                    entry["metadata"][field] = dict(
                        indexed=False,
                        expected_comparison=(
                            "not_indexed" if field in expected else "not_specified"
                        ),
                    )
            # Filesystem dates, owner and group may change during copying. Report
            # their actual availability, never mistake those differences for an encoder error.
            entry["copy_sensitive_fields"] = [
                "SYNOMDFSCreationDate",
                "SYNOMDContentModificationDate",
                "SYNOMDLastUsedDate",
                "SYNOMDOwnerUserID",
                "SYNOMDOwnerGroupID",
            ]
            entry["checksum_verified_on_nas"] = False
            if row.get("dateisystem_mtime"):
                try:
                    expected_time = int(
                        datetime.fromisoformat(row["dateisystem_mtime"]).timestamp()
                    )
                    indexed_time = metadata(hit, "SYNOMDContentModificationDate")
                    entry["copied_mtime_comparison"] = (
                        "matches"
                        if indexed_time == expected_time
                        else "copy_or_index_difference"
                    )
                except (ValueError, InvalidOperation, OverflowError, OSError):
                    entry["copied_mtime_comparison"] = "not_verifiable"

            self.snapshot.append(
                (
                    path,
                    hit.get("SYNOMDFSSize"),
                    hit.get("SYNOMDContentModificationDate"),
                    actual,
                )
            )
            self.anchors.extend(self.compact([hit], set(FIELDS)))
        self.reference_report["complete"] = len(self.reference_report["files"]) == len(
            self.package.rows
        )
        names = sorted({PurePosixPath(row["datei"]).name for row in self.package.rows})
        self.runner.keyword = (
            "(" + " || ".join(literal(n, phrase=True) for n in names) + ")"
        )
        if len(self.runner.keyword) > 8192:
            raise ConfigurationError(
                "File name expression exceeds the safe request limit."
            )
        context = dict(
            application=self.runner.report["application_version"],
            scope=self.runner.report["scope"],
            dsm=self.runner.report["dsm_version"],
            package=self.runner.report["package_version"],
            matrix=self.package.rows,
            root=self.package.root,
            indexed_snapshot=self.snapshot,
            matching_index_rows=self.identifications,
            keyword=self.runner.keyword,
            pagination_pages=self.pagination_pages,
            native_references=[r.fingerprint for r in self.references],
            native_source_confirmed=self.native_source_confirmed,
        )
        fingerprint = self.token(
            json.dumps(context, sort_keys=True, ensure_ascii=False)
        )
        self.reference_report["context_fingerprint"] = fingerprint
        versions_known = all(
            self.runner.report[k] != UNKNOWN_VERSION
            for k in ("dsm_version", "package_version")
        )
        # Re-read every reference witness before considering previous evidence.
        if (
            self.reuse_enabled
            and versions_known
            and self.reference_report["complete"]
            and len(self.anchors) == len(self.package.rows)
        ):
            for report in self.history:
                if (
                    report.get("reference_package", {}).get("context_fingerprint")
                    != fingerprint
                ):
                    continue
                for row in report.get("filter_validation", {}).get("rows", []):
                    if row.get("status") == CONFIRMED and not row.get("reused_from"):
                        self.reuse_candidates.setdefault(
                            (row["field"], row["operator"]), (report["id"], row)
                        )

    def baseline_witnesses(self):
        self.baseline_count = len(self.anchors)
        if not self.anchors:
            raise StopValidation("no_reference_files_identified")
        return self.anchors

    def reuse_row(self, row):
        candidate = self.reuse_candidates.get((row["field"], row["operator"]))
        if not candidate:
            return False
        run_id, previous = candidate
        selected = row["selected"]
        row.update(json.loads(json.dumps(previous)))
        row.update(
            selected=selected,
            attempted=False,
            reused_from=run_id,
            evidence_run_id=run_id,
        )
        return True

    def side(self, field, clause, anchor, *, positive):
        result = super().side(field, clause, anchor, positive=positive)
        expected_ids, unknown = set(), 0
        for hit in self.anchors:
            try:
                if matches(clause, metadata(hit, field), FIELDS[field][1]):
                    expected_ids.add(self.token(identity(hit)))
            except (ValueError, InvalidOperation, ZeroDivisionError):
                unknown += 1
        returned_ids = set(result.get("identities", []))
        known_ids = {self.token(identity(h)) for h in self.anchors}
        result["reference_identity_comparison"] = dict(
            expected=len(expected_ids),
            returned_in_package=len(returned_ids & known_ids),
            missing_known=list(sorted(expected_ids - returned_ids)),
            unexpected_known=list(sorted((returned_ids & known_ids) - expected_ids)),
            unknown_metadata=unknown,
            outside_package_hits=len(returned_ids - known_ids),
            count_scope="filename_query_including_other_nas_roots",
            status=(
                CONFIRMED_RESULT
                if not unknown
                and result.get("response_complete")
                and returned_ids & known_ids == expected_ids
                else NOT_VERIFIED
            ),
        )
        return result
