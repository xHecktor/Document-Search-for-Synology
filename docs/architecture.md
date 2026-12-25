# Architecture and API contract

```mermaid
flowchart LR
    UI[Qt main window and dialogs] --> Worker[Qt worker with cancellation ID]
    Worker --> Service[Search and sign-in service]
    Service --> API[Encapsulated DSM API client]
    API --> TLS[Verified HTTPS POST]
    TLS --> NAS[Existing Universal Search index]
    Service --> Vault[Windows Credential Manager: scoped SID]
    Service --> Drive[Explicit path mappings]
    Drive --> File[Existing local Drive file]
    Drive --> SMB[Optional SMB fallback]
    File --> Open[Windows file opening]
    SMB --> Open
    UI --> Config[Non-secret local settings]
```

| Module | Responsibility |
| --- | --- |
| `api/` | Form/JSON encoding, TLS, response limits, Auth v6, Finder v1, API information |
| `auth/` | SID model, Windows Credential Manager, named process/thread locks |
| `search/` | Search results/page, session handling, limited read-only retry, local open actions |
| `drive/` | Several prefix mappings, existence and actually resolved folder boundaries |
| `config/` | Validated non-secret values, atomic UTF-8 storage of the settings |
| `ui/` | Qt widgets, table/sort proxy, dialogs, workers and identifiers of outdated responses |
| `preview/` | Limited read-only access to selected local PDF/text/DOCX/ODT files; no indexing |
| `tests/` | Simulated API/session/path tests and real Qt click/worker tests |

## Interactive NAS filter editor

`CriteriaDialog`, `ConditionRow` and `OrGroup` remain the only complete
editor. `search/criteria_structure.py` validates only the positions of
existing rows and simple OR groups. Local widget identifiers never leave
the dialog; the stored criteria format and `criteria.encode()`
stay unchanged. The limits are still 64 conditions and 2–8 alternatives per
group without nesting.

`ui/criteria_drag.py` captures mouse movements only after a click on a handle and
checks the possible drop before the commit. `ui/criteria_interaction.py` moves
the same editor widgets and keeps at most 32 structural changes for undo/redo.
Values and the native histories of text fields are not copied into structural commands.
Removed rows are kept only as long as the history needs them.
The dialog has no search transport; the caller takes over only after Apply.
`ui/criteria_summary.py` only shows the existing plain text from
`condition_sentence()`: two-line preview, expanding and copying the complete
text. It contains no further search logic. Curved vector arrows follow the palette,
the scaling and the disabled state; the structural history stays unchanged.
The interactive filter editor still needs a manual acceptance test.

## API

Requests go by HTTPS POST to the configured base address plus
`/webapi/entry.cgi`. Sign-in: `SYNO.API.Auth`, version 6, `method=login`,
`session=FileStation`, `format=sid`, `account`, `passwd`, optional `otp_code`.
The session matches a Windows PowerShell test that succeeded against a real NAS.
The earlier Finder session led to DSM error 402 when signing in to the
app; the correction must be confirmed locally.
The user enters the TOTP; seeds are never stored. Optionally,
after explicit confirmation, Auth 6 registers a trusted device with `enable_device_token=yes`
and a unique `device_name`. `did` is stored only
in the Credential Manager; later sign-ins use `device_name` and
`device_id` with the password. Signing out uses `method=logout` and the SID. See
SessionManager and the API diagnosis for the source and the security limits.

The Finder search uses version 1, `method=search`, `from`/`size`, `keyword`,
`orig_keyword`, empty `indice`, typed `criteria_list`, known search weights and
the reference sorting `relevance`/`asc`. Requested metadata are paths, name,
directory type, extension, size and modification date. Missing optional values
are not invented; `readable` and `additional.doc_id` are respected
when DSM returns them. A stable `query_id` and a consecutive `query_serial`
identify all groups of the same search; `agent=sus` follows the native client.

Following the examined browser/reference contract, `requestFormat=JSON` is implemented as
a JSON-encoded parameter value in the POST form: arrays, strings, numbers and
booleans are JSON-encoded once. `api`, `method`, `version` and `_sid` are
unchanged routing/authentication values. The body is correctly UTF-8
form-encoded, not one `application/json` object. Whether it fully
matches the specific DSM version is still open until the acceptance test on Windows.

Search weights: `name` uses `SYNOMDSearchFileName` (8.5; trailing wildcard),
`content` uses `SYNOMDTextContent` (1), `all` adds `SYNOMDWildcard` (1) to both.
These fields are documented in reference sources; content results on the actual
NAS must also be verified locally. `search/query.py` translates AND/OR/NOT
with parentheses/phrases into documented Finder operators (`&&`, `||`, `!`).
`criteria_list` transfers content conditions and approved metadata fields with
escaped text values or inclusive number/UNIX time ranges. Additional conditions
are checked by type; no arbitrary field names. An unchanged simple search
remains possible. Named queries store the search text, mode and all conditions locally.

The APIs `SYNO.Finder.FileIndexing.Highlight` and `SYNO.Finder.File.Thumbnail`, both
version 1, are documented in the official Universal Search package 1.5.1. Before the call
the client checks the API version and the request format through API.Info. Highlights
use the physical `SYNOMDPath` and `additional.doc_id`; thumbnails use the
logical `SYNOMDSharePath`. Search responses may contain
`highlight.SYNOMDTextContent`; further matches are fetched only for the selected file.
Known highlight markers are converted to escaped HTML; foreign HTML,
links and scripts never reach the display. `additional.keyword` receives
the highlight keyword normalized by the NAS. If APIs are missing, the rest of the search keeps working.
The specific current DSM version is checked only locally.

`success`, `hits` and `total` are checked. The next position follows the
number of returned results, also for short pages. Qt shows the first group
immediately and then loads groups of up to 100 results one after the other. An optional
preference for folders is passed to DSM as `sorter_show_directory_first`.
A `QAbstractTableModel` keeps results and resolved paths only in RAM and computes
cells on demand. Sorting the table affects all results loaded so far.
The cache is valid for a single search; a new search, a change of settings and
signing out clear it. Search results are never persisted and there is no additional index.
An adjustable limit (default 50,000, maximum 100,000) bounds the memory.
The next request starts only after the interface has taken over the previous group.
Cancellation and a change of search discard late results through the job identifier and
the search generation. Opening files runs independently of background loading. Errors
keep the existing cache; resuming uses the last confirmed offset.
If the NAS index changes, the paginated result set is not guaranteed to stay the same.
An empty end without errors at `offset < total` keeps the original
DSM total since 0.6.0. The interface names the results actually returned separately and
explicitly marks the completeness as unconfirmed. `search_total_mismatch`
logs only counters. Settled by a browser audit and a counter-check as administrator: `Search.total` counts all
matching index entries without a permission check, Indicate and the returned results
only those visible to the signed-in user (restricted ~1,200, administrator 5,312).
If partial results were reported, fetching again at the same
offset remains available instead.
`has_error` and `unavail` are taken over as flag/count without logging content.

Two `QSplitter`s that can be operated by keyboard separate filters, result table and preview.
`ResultsProxy` filters only metadata in RAM; no file contents are
read for filtering. The preview worker checks the path mapping, readability,
root membership, local availability and file size again. Online placeholders and
SMB are not read automatically. Images without a mapping use
authenticated NAS thumbnails instead (8 MiB, no original file). Images are decoded in the worker
as QImage with EXIF orientation, a pixel/memory limit and an edge length of at most 2048
pixels. QPixmap is created only in the interface. Office files are optionally converted to PDF by
LibreOffice with its own temporary profile and with macros, active content
and link updates disabled. The process can be canceled and is limited to 60 seconds;
no original file is written. Without LibreOffice, DOCX/ODT are
read only as text. Archives are not extracted for this;
XML with DTD/entities is rejected. Text is shown as plain text.
The Qt PDF view receives a limited in-memory buffer; QPdfSearchModel highlights
the active search term and allows navigating between matches. Text gets at most
200 highlighted ranges of positive search terms; NOT expressions are excluded.
File information and NAS snippets stay visible even without a local document preview.
Selection steps are
debounced, previous jobs canceled and late previews discarded.

Rotating local diagnostic logs use a field allowlist. They record
version, run identifiers, numbers, error codes and code positions; never
query/response payloads, exception texts, account data or document contents.

## Concurrency and security

The Qt main thread runs no NAS requests and opens no files. Every job
gets an identifier and a cancellation event. Old/canceled results do not change
the interface; pending HTTP connections end at the latest after the timeout.
Closing the window waits asynchronously for them to end, so that no Qt worker
is destroyed during a running request.

By default, signing in again needs a fresh password and, if applicable, a
TOTP. After explicit consent, the device identifier and additionally the
password may be stored, only in the Credential Manager. The SessionManager accepts
SIDs that are valid on the server without deciding on a local TTL and limits repeated sign-ins. Auth locks
coordinate several processes; short state locks protect comparing and
removing the SID. A request with an old SID that fails later cannot remove a new
sign-in from the cache. A canceled sign-in stores no SID.

Paths are checked lexically first and, on Windows, additionally after resolving
junctions/symlinks. Before a file is opened, its existence and its place inside the
intended root are checked again. With `os.startfile`, swapping a file/junction between the check
and the opening by the Windows shell cannot be prevented atomically;
the local user must be able to trust the configured folders. No local index,
no change to original files and no hidden downloads. Only the
PDF check, which is started deliberately, walks through the selected folders; it creates
no full-text index.


## Extension 0.4.0

The preview on the right/at the bottom uses a switchable splitter with separately stored
states and zoom modes. The detached preview window uses the same pane;
closing it docks the pane again. Qt stores the geometry and the state of the table header.
TypedConditionValue creates calendars, numeric ranges, size conversion and
name lists. Finder.UserGrp returns names/IDs; missing API permissions do not prevent a
manual path mapping. Filter facets are counted only from loaded metadata.
All server-side conditions are built before the first search request.

The PDF check is separate from the search index: a QThread schedules files one after the other,
a limited child process analyzes each PDF with pypdf. Text never leaves the
parser. SQLite stores only identity, size/time fingerprint and check status with
page numbers; at most 25,000 entries and about 64 MiB. Resuming means
walking through again and reusing unchanged results. Network locations need
explicit consent; placeholder/junction checks take place before the parser starts.

Windows/NAS path suggestions show where they come from. The Windows SyncRootManager is read only
for registered Synology providers of the current user; SMB is suggested through
Win32_LogicalDisk. Finder.Folder returns the user-defined group,
FileStation.List the accessible shares. Internal volume paths remain hints
and are never converted into a SYNOMDSharePath automatically.

PyInstaller creates a dynamically bundled Windows x64 directory; Inno Setup
installs it per user. The frozen program entry branches to the
PDF worker before any GUI imports. Native smoke tests use synthetic files and
their own short-lived Credential Manager entry. Installer updates read
GitHub releases, verify the checksum of the asset and start only after confirmation.
An optional GitHub read token is stored protected and separate from the DSM SID;
auth headers are removed when a download is redirected. The build has no NAS access.

## Extension 0.12.0: search, help and filters

| Module | Responsibility |
| --- | --- |
| `search/interpretation.py` | Plain-text reading of the search text (operators, date description, warnings, blocking errors); display only |
| `search/condition_text.py` | Plain text per NAS condition; source for chips and `NasQuery.summary_items()` |
| `search/criteria.py` | additionally `PRESENTED_OPERATORS`, `FIELD_GROUPS`, `relative_days` |
| `search/operator_status.py` | Verification status per field and operator and check state per NAS |
| `search/local_match.py` | local replica of the NAS filter semantics; shared by filter validation and fast path |
| `api_diagnostics/nas_check.py` | "Check NAS": order of existing checks, traffic lights, check state |
| `ui/search_bar.py`, `ui/search_help.py` | Search field, mode menu, interpretation line, hint line, help |
| `ui/chip_bar.py`, `ui/nas_filters.py` | NAS filters as chips and their draft state |

What `native_request()` creates from the search text is sent unchanged. The
interpretation only reads the same text. The fast path applies a narrowing
filter to the completely loaded results in RAM and starts
the NAS search in the background as confirmation; if they differ, the
NAS result replaces the view, and only counters are logged.

## Extension 0.13.0: Synology Drive on demand (released in 0.14.1)

`drive/paths.py` separates `LOCAL`, `ONLINE`, `UNAVAILABLE` and unchecked SMB paths
(`REMOTE`). `is_local` stands for the Drive mapping; `content_available`
stands for content that is actually available locally. Local availability filters
use the content status, the table marks online files explicitly.
The Windows canonicalization in `drive/metadata.py` uses reparse metadata instead of
accessing the content and still checks the root membership before every opening.

The automatic preview may read only local content or limited NAS image thumbnails.
An online result only carries an online hint. A click on
"Load full preview" starts `DocumentService.prepare_full_preview` in
a worker. The confirmation in the interface follows only after the metadata/size check.
Selection and job identifiers prevent an approval from applying to another result selected since then.

`preview/access.py` holds a metadata snapshot and the approval, which is limited to one read
job. `preview/on_demand.py` starts `main.py --preview-worker`
or the frozen program entry before any GUI imports. Only this
confirmed job may pass the online lock in `preview/reader.py`.
File access `rb`, check of size/identity before and after reading, at most the
limit plus one detection byte; no HTTP download of the original. Afterwards
the existing viewers work on a limited private temporary copy, which is
removed again. The separate read process has a time limit of 60 seconds and is ended on
cancellation; a hydration started by the provider may continue.

Search protocol, index, result counting and saved searches stay unchanged.
NAS PDF thumbnails and Windows cache-only thumbnails are not
enabled automatically without proof on a live system and the acceptance test on Windows.

## Extension 0.14.0: confirmed file lists

`preview/batch.py` creates immutable job lists in the background from
deliberately marked results or from the completely loaded, currently filtered
result list. The preparation reads only metadata, deduplicates
Windows targets and keeps one `PreviewRequest` per online file. The interface has the
number of files and the total size confirmed before any content access or joint shell call.
`ui/batch_actions.py` then starts one task per entry, one after the other.
The existing individual approvals, limits and isolated read processes apply
unchanged to every entry. Results update the path metadata in the
RAM model; only a currently selected document is shown in the viewer.
File lists are released on completion/cancellation. There is no global
permission to read online files and no persistent additional preview cache.


## Developer tools (integrated since 0.16.0)

The only entry in the interface: menu bar at the top → Tools → Developer tools.
`ui/developer_center.py` contains `DeveloperToolsDialog(QDialog)` and creates only
checks, an optional browser audit loaded later and the shared history.
The old diagnosis dialog and its inheritance are removed.
`ui/diagnostic_jobs.py` controls exactly one cooperative QThread without depending on
concrete widgets: progress is delivered in the GUI thread, completion only
after `QThread.finished`; epoch numbers discard old signals after invalidation.
Closing/Escape and the end of the program wait asynchronously for the actual end.
`NasCheckDialog` uses this controller as well.

`ui/diagnostic_specials.py` builds the visible check table and the existing
`ApiCatalogPanel` and reports selection actions through signals. The separate
`SessionTrialDialog` collects explicitly confirmed measuring parameters; the operation
still uses `session_trial.trial/evidence`. The guard `trial_active` applies
already during the preparation and is released in the worker's finally.
`native_reference_import.py` returns explicit import results instead of calling a
method of another dialog whose attributes happen to match.

`api_diagnostics/probe_catalog.py` is a GUI-free caller of the same
`DiagnosticRunner`/`FilterValidator`. JSON can only describe existing typed
metadata positive/counter probes. The double safety remains:
catalog validation before the start and the allowlist/budget in the actual transport.
The catalog has no URL, API, method, import or Python extension.

`api_diagnostics/reports.py` offers the versioned public report schema,
a safe projection of existing reports, import validation and export.
`DiagnosticStore` keeps unchanged tables and detailed old reports.
External summaries do not replace an existing local report.
Comparisons need a matching application, check type and confirmed local context.
Unknown twice is not compatible. The import discards claimed context hashes;
the export contains no permanent NAS/account hash. Changes of the run time
alone do not count as a changed proof that a filter works.

The standalone Python entries in `scripts/spyder/` use the generated,
checksum-protected existing engine. JSON checks need no Qt start and no installed
app; the browser route additionally needs Playwright/Edge.
`browser_observation.py` provides only controlled observation infrastructure.
The semantics of new applications are introduced only through documented approvals in the separate
investigation program. The main application does not load such programs.
No empty adapters, no marketplace and no new local search index.

The existing Universal Search ticket check in `browser_audit_qt.py` is unchanged.
The rules for keep-alive, sign-in and device trust stay unchanged.
The interface of the session measurement and its control are completely decoupled.
