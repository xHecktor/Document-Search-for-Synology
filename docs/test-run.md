# Read-only interface test from plan files

`main.py --test-run <file.json> [--report <folder>]` starts the real
PySide6 interface with a reproducible sequence. First sign in normally in the
application and close it. The test uses the stored SID;
it never starts a new sign-in or password prompt on its own.

From 0.36.0 on, first enable **Settings → Diagnosis and development →
Allow the test run interface** and save. Before **every** run the question
“A test run wants to control the app using your NAS session. Allow it?”
must be confirmed on screen within 60 seconds. Declining, closing or letting
the time expire ends the run before any session access and NAS calls.
Several plans in the same process share this confirmation. Neither the plan
nor the automatic dialog recorder answers the question.
This applies to Git and installer editions.
If the Qt platform is `offscreen` or `minimal` (for example `QT_QPA_PLATFORM`
left over from a module run in the same shell), the question would be invisible:
the run then stops immediately before the question, names the platform on stderr and in
the report (`error.message`) and exits with 1. Remedy: a new
PowerShell window without `QT_QPA_PLATFORM`.
From 0.26.0 on, context menus, ways of opening, filter dialogs,
the tile cache and PDF search can be measured too.

Example from PowerShell in the source directory:

```powershell
.\start.cmd --test-run .\docs\examples\acceptance-example.json --report "$env:LOCALAPPDATA\SynologyDocumentSearch\TestRuns\acceptance"
$LASTEXITCODE
```

Several plans run in the given order, for example with
`--test-run a.json b.json` or `--test-run a.json --test-run b.json`.
Their step numbers and log counters start again for each plan. The shared
`report.json` contains the report sections under `plans`. Evidence files are
in `plan-01`, `plan-02` and so on. The exit code applies to the whole run.
A canceled run or an expired session ends the sequence.

Relative paths are relative to the current PowerShell directory, also through
`start.cmd`. `--test-run=...` and `--report=...` are allowed too.
Without `--report` a new folder `test-run-YYYYMMDD-HHMMSS` (date and time) is created
next to the input file. Git ignores the default folders and `report.json`.
Keep your own report folders outside the repository.

[The small search plan](examples/test-run.json) and
[the full action catalog as a plan](examples/acceptance-example.json)
use synthetic terms only. For acceptance, adapt the search word,
filenames and, if needed, folders to existing test files.
The full plan requires two readable results, one of them a PDF with a
text layer and the word “Beispiel”. It is a template, not a test of arbitrary
NAS data without preconditions.

## File format and safety

A plain list of steps is allowed; the full form is:

```json
{
  "version": 1,
  "on_error": "continue",
  "steps": [
    {"action": "search_word", "value": "Beispiel"},
    {"action": "search"},
    {"action": "wait_until", "state": "done", "timeout_s": 120},
    {"action": "columns"}
  ]
}
```

Plans of version 0.47.0 and earlier have German names and are rejected with a hint. Convert them once;
the originals stay unchanged:

```powershell
py -3.12 .\scripts\convert_test_plan.py <old folder> <new folder>
```

The options `--testlauf` and `--bericht` keep working.

All 1 to 1000 steps are validated completely before the start.
Unknown actions, unknown parameters, credential fields and invalid
limits are rejected. The file is not executable Python code.
`on_error` defaults to `cancel` (stop). With `continue` (continue), further steps
run after a failed step; the overall verdict remains
failed. Canceling and timeouts withdraw a file action's permission
to open anything externally, even if its worker returns late.

The transport allows only known read-only project calls.
Sign-ins, device trust, changes to NAS files, index changes and
unknown methods are blocked. No additional search index is created.

By default the central opening recorder intercepts the browser, the Windows default
program and Explorer. This also covers workers, local
browser openings and the native shell selection. Only the actions `show_in_folder` and `in_file_station` may
really be executed with `"run": true`. Other actions with this
permission are already rejected when the plan is checked. After the run
the recorder is removed. A recorded target does not yet confirm
that Windows would open this target successfully.

Download confirmations of the normal single and multiple actions are
accepted automatically in a test run and logged. The same size,
path and permission checks apply. Other dialogs are canceled and logged
as errors, so a test cannot change a setting unnoticed.
Downloads always go to `<report>/downloads`. The file cache stays the
normal shared cache and is itself under test. Existing
downloads are not overwritten. Settings are changed only at run time;
the temporary download redirection is undone at the end.
Layout data such as column widths and preview position is saved as usual.

## Search and selection

| Action | Parameters, measured values and example |
| --- | --- |
| `search_word` | `value`: text in the real search field. Example: `{"action":"search_word","value":"Beispiel"}`. |
| `mode` | `value`: `all`, `name` or `content`. Example: `{"action":"mode","value":"name"}`. |
| `add_filter` | `field`: Synology field name, `operator`: stored operator, `value`, optional `bis`. Uses the NAS validation and the normal filter state. Example: `{"action":"add_filter","field":"SYNOMDExtension","operator":"exact","value":"pdf"}`. |
| `label` | Exactly one list, `names` or `ids`, optional `link`: `or` or `and`. Names are resolved through the session; missing or ambiguous names are errors. Example: `{"action":"label","names":["Synthetisch"],"link":"oder"}`. Resolved names/IDs are also in the step report. |
| `storage_location` | `path`: NAS prefix of the local result filter; empty clears it. Example: `{"action":"storage_location","path":"/home/Drive/Beispiel"}`. |
| `search` | Presses the real search button; invalid search drafts are errors. Example: `{"action":"search"}`. |
| `wait_until` | `state: "done"` waits for the search, Drive, previews and thumbnail workers. Alternatively `results_min: n`. `timeout_s`: greater than 0 up to 3600, default 120. Interrupted or incomplete requests are not a successful end. Example: `{"action":"wait_until","state":"done","timeout_s":120}`. |
| `mark_results` | `name`: exact filename; optional `source`: `universal`/`drive` and `folder_contains`: part of the containing NAS folder for an unambiguous choice. Selects the real row in the table or tiles and waits for the preview selection. Measured value `selection`. Example: `{"action":"mark_results","name":"Beispiel.pdf","folder_contains":"/Beispiel"}`. |
| `mark_several` | Either `names`: 1 to 1000 different exact names, optionally with a common `source`, or `results`: list of unambiguous references with `name`, optional `source` and `folder_contains`. Ambiguous names are errors. The measured value `selection` is the actual multiple selection. Example: `{"action":"mark_several","names":["Beispiel.pdf","Zweite Datei.pdf"]}`. |

## Context menu and file actions

`context_menu` builds the real context menu of the selected result or the
multiple selection, waits for required Drive lookups and closes it again.
`values.entries` contains, recursively, `text`, `active`, `bold`, `tooltip`,
`divider`, `submenu`. Optionally `expected` checks the **complete top
menu level without separators** in exact order. Submenus stay recorded
separately. Example: `{"action":"context_menu"}`. For a fixed
order, copy the list from an earlier report, for example
`{"action":"context_menu","expected":["Öffnen","Herunterladen", "…"]}`,
where `…` must be replaced by the other actual entries.

`action` needs `name` from this table, optionally `timeout_s` (default 120,
maximum 3600), `run` (default `false`) and an unambiguous `results` reference. The action is triggered through
the real menu entry or the same activation slot.
Missing or disabled menu items are errors; nothing is silently substituted.

| `name` | Effect and example |
| --- | --- |
| `open` | Default program, if needed after the normal download to the cache. `{"action":"action","name":"open"}`. |
| `download` | Copy into the report folder, also for a multiple selection. `{"action":"action","name":"download"}`. |
| `show_in_folder` | Explorer selection of the reachable selected files. `{"action":"action","name":"show_in_folder"}`. |
| `in_file_station` | Real File Station address. `{"action":"action","name":"in_file_station"}`. |
| `in_drive` | Real Drive address with `file_id`, if needed after a limited lookup. `{"action":"action","name":"in_drive"}`. |
| `show_in_browser` | Local/cached file in the browser; supported file types only. `{"action":"action","name":"show_in_browser"}`. |
| `preview_loading` | Normal menu entry “Load preview (…)” including providing the file and the confirmation. `{"action":"action","name":"preview_loading"}`. If the file is already available locally, this menu entry is missing; then use the existing separate preview step. |
| `double_click` | Activation according to the setting, optional `key: "shift_key"` (browser) or `"ctrl"` (open). `{"action":"action","name":"double_click","key":"shift_key"}`. |

Measured values of every file action:

- `way`: `local`, `smb`, `downloads`, `download` or `browser`; for pure
  folder navigation possibly `null`.
- `target`: complete generated URL or local path, not a shortened
  display. This makes `%20` and `file_id` checkable. Secrets are redacted.
- `openings`: all intercepted or executed targets with kind,
  step number and `executed`; also in the report header as `external_actions`.
- `explorer_files`: all file paths passed on for selection.
- `downloaded`: only the downloads newly created in this step, with
  `name`, `size` in bytes and `sha256`.
- `confirmation`: whether a confirmation dialog appeared; `dialogs` names the
  automatically answered dialogs. Below a stored limit for opening without asking,
  `confirmation` is correctly `false`.
- `status_line`: result text of the normal file action.

Explicitly enable real opening:
`{"action":"action","name":"show_in_folder","run":true}`.
This can open external programs and is meant for local acceptance on Windows.

The existing **separate** step `{"action":"preview_loading"}`
remains. It reads the selected file for the built-in preview, optionally
with `timeout_s`; the existing size and path checks apply. A mere
metadata message without text, image or PDF does not count as a loaded preview.

## Filter dialogs and views

| Action | Parameters, measured values and example |
| --- | --- |
| `filter_selection` | `search_text` optionally empty; optional `choose`: field identifier or visible field name. Opens “+ Filter” and sets the search field. `entries` logs the order, `group`, `text`, `field`, `synonym_notice`, `notice`; `scroll_bar` measures the visible vertical bar. With `choose` the entry found is chosen with Enter, `filter_dialog` measures field, comparison, plain-text value and value field type; the real dialog is canceled. Example: `{"action":"filter_selection","search_text":"format","choose":"SYNOMDExtension"}`. |
| `all_filters` | Opens the dialog with all NAS filters and closes it with Cancel. `rows`: all rows currently created with field, comparison, plain-text value, hints, `groupable`, widget `rectangles`, `overlap`, `clipped`. `plain_text` is the real line “Searching with: …”. Example: `{"action":"all_filters"}`. Rows outside the dialog because of scrolling are logged as cut off; that alone is not a layout error. |
| `view` | `value`: `details`, `matches`, `tiles_medium`, `tiles_large`; uses the same view slot as the menu. The measured value `view` is the actual internal mode. Example: `{"action":"view","value":"tiles_large"}`. |
| `scroll` | `direction`: `down`/`up`, `pages`: 1 to 50, `wait_ms`: 0 to 10000, default 200 per page. Moves the real scroll bar. `counter` contains the differences for `nas_thumbnail`, `drive_get_thumbnail`, `windows_thumbnail`, `pdf_renderer`, `cache_memory`, `cache_disk`, `image_cleared_before_replacement`, `tile_first_visible`, `local_tile_request`, `tile_request`; also `repeated_tile_requests`, `tiles_without_picture`, `pending_thumbnails`. Repetitions include tiles requested earlier in the same run. Example: `{"action":"scroll","direction":"down","pages":3,"wait_ms":400}`. |
| `pdf_search` | `word`, optional `forward`/`back`: 0 to 1000 jumps each, `timeout_s` default 120. Needs a loaded PDF. Operates the search field and the previous/next buttons. The public Qt search function is completed page by page while Qt events keep running. `jumps` contains the start position and every jump with `counter`, `page` (from 1), document `rectangle`, `visible` (completely inside the preview viewport), `zoom` as a factor. Without a match, page/rectangle are `null` and visible is `false`. Example: `{"action":"pdf_search","word":"Beispiel","forward":2,"back":1}`. |
| `columns` | `columns`: visible indexes, header texts, widths and `header_fully_readable` based on the real header size hints; also `horizontal_scroll_bar`, `table_width` of the viewport. Example: `{"action":"columns"}`. |
| `window` | `window`: top-level windows currently visible; `appeared_windows`: windows recorded since the start of the run, including brief appearances of windows already observed. For each window title, modality, owner, geometry; on Windows the native style `windows_style`, `owner_present` and `own_taskbar_entry`. On other platforms native values stay `null`. Example: `{"action":"window"}`. |
| `screenshot` | PNG of the app window only, `name` as a simple filename without directories; also under `steps[].screenshot`. Example: `{"action":"screenshot","name":"01-app"}`. |
| `desktop_screenshot` | PNG of the whole desktop across all monitors with virtual screen geometry. `name`: simple filename. Measured values `desktop_screenshot`, `screens`. Missing permission for screen capture is an error. Example: `{"action":"desktop_screenshot","name":"02-desktop"}`. |

The thumbnail counters count **call attempts**; they do not guarantee success.
Memory hits also come from painting and visibility checks.
`image_cleared_before_replacement` counts a change from an existing to a missing
image while the delegate actually paints the same tile. This measures a
possible cause of flicker, not the duration of white frames. A cold and a warm cache
stay distinguishable; the test run does not empty the normal thumbnail cache.
For the second round of scrolling use the same views and the same set of results.

## Settings and file cache

`setting` needs `key` and `value`. Allowed are
`include_drive_shared`, `load_step` (0 = all), `result_memory_mb`, `page_size`,
`preview_default`, `default_zoom`, `result_view`, `info_visible`,
`preview_information`, `timeout_seconds`, `doubleclick_action`, `hide_recycle`,
`preview_visible`, `expand_default`, `remember_related_choices`, `sections`,
the size limits of the preview, `download_cache_mb` and `download_keep_days`.
`preload_results`, `cache_limit` and `drive_max_hits` no longer exist.
The configuration validates the values as the settings dialog does.
`result_view`: `compact`, `snippets`, `tiles_medium`, `tiles_large`.
`doubleclick_action`: `open`, `preview`, `download`, `browser`.
`hide_recycle`: real JSON boolean for the local result filter
`exclude_recycle`; does not change the NAS search.

Examples: `{"action":"setting","key":"doubleclick_action","value":"preview"}`
and `{"action":"setting","key":"hide_recycle","value":false}`.

`downloads` uses `operation: "list"` or `"clear"`. The subcommand is
deliberately called `operation`, because the JSON key `action` already names the step type
`downloads`. The real actions of the cache window are used.
`values.entries` contains name, source, size and `loaded_at` as Unix time.

```json
{"action":"downloads","operation":"list"}
```

Emptying removes local copies from the normal cache, **not the originals on the NAS**.
It is allowed only after explicit confirmation in the plan:

```json
{"action":"downloads","operation":"clear","confirmed":true}
```

The report additionally contains `before`. If copies are locked, the list shows
the remaining entries instead of claiming that everything was emptied.

## Checks and report

`check` accepts one or more conditions:

- `sections`: count for `universal` and/or `drive`, after result filters,
  regardless of mere collapsing.
- `name_contains`: part of a filename that is actually in the filtered list.
- `status_contains`: part of a current status line.
- `open_via_contains`: part of the displayed way of opening of the selected row.
- `size_text`: exact displayed size text of the selected row.
- `nas_call_count`: `api`, `method`, `comparison` (`equal`, `max`,
  `min`) and a non-negative integer `value`. Counts completed
  calls since the previous `check`, for the first one since the start of the run. Every
  `check` step resets this reference point, even if it fails.

```json
{
  "action":"check",
  "nas_call_count":{
    "api":"SYNO.SynologyDrive.Files",
    "method":"search",
    "comparison":"max",
    "value":0
  }
}
```

`report.json` contains the application version, Windows version, operating system,
screen sizes/scaling/DPI, font size and a fixed list of uncritical
settings. For each step: parameters, ok/error, duration and `values`.
General measured values (section counts, loaded results, status lines,
preview type) are kept for every step. Values measured by the action stand beside them.
NAS calls contain API, method, DSM code, HTTP status, duration and `step`.
Every call has `connection` with `kind` (`new` or `held`, that is new or kept open),
`build_ms` (time until the request can be sent) and `sent_again` if a kept
connection had been closed and the reading request was sent once more over a new one.
`network_connections` summarizes this per kind (`count`, `build_ms_sum`, `build_ms_mean`);
this allows runs from before and after connections were kept open to be compared (earlier ones lack the field).
Workers keep the step number assigned at their start, even if they end
later. Exceptions contain cleaned tracebacks. The window observer records
show events on known top-level windows. It discovers new windows on
focus changes, when looking at the window report and by polling every 50 ms.
A new window that opens and closes again between two polls without a focus
change can be missing from `window_history`.

During the painting measurement (`paint`), Qt warnings from
`QBackingStore::endPaint` about an active painter turn the step red.
The step report contains their number under `qt_end_paint_warnings`.

SID, SynoToken, password, OTP, device identifier and authentication headers are
not stored as parameters. Known secret values are also removed from
target addresses and error texts. Private filenames, complete paths,
search terms and document contents can appear in the **local report and screenshot**,
but not in the diagnostic log. A picture of the whole desktop explicitly
captures other open programs too. Reports are never uploaded automatically.
Check them before passing them on and anonymize local files if needed.

Search history, spelling suggestions, keep-alive and the update check are not
started or saved automatically in the CLI test run. The interface stays
usable during NAS requests. The test run's cancel button stops in a controlled way;
a running HTTPS request ends with its network timeout.
Exit code `0`: passed; `1`: failed, canceled or no usable
session. If the session expires, a message says so and asks to sign in again.
An invalid JSON file also produces an error report if the folder
is writable.

## What the test run does not check

- Visible flicker and the duration of white frames still need a
  screen recording. The delegate counter measures only the loss of an image while painting.
- Without `run` only the address or list of paths is checked,
  not real Explorer/browser behavior, file associations or the selection
  in an external program. Even with `run` the recorder confirms only
  the handover; the external window must then be checked locally.
- Taskbar thumbnails and the appearance of the native Windows taskbar
  need acceptance on Windows. The log of style bits and owners is a
  technical hint, not proof of what the screen shows.
- Offscreen tests do not replace acceptance on a real NAS for permissions, run times,
  how Drive provides files and specific PDF/image files. A tile without an image
  while requests are still running is not automatically a cache error.

## Local regression

```sh
QT_QPA_PLATFORM=offscreen QT_STYLE_OVERRIDE=Fusion python -m unittest tests.test_test_run tests.test_test_run_extension -v
QT_QPA_PLATFORM=offscreen QT_STYLE_OVERRIDE=Fusion python scripts/run_test_modules.py
```

By default the module runner shows only one line per successful module,
with its duration and number of tests. On errors or timeouts the full
module output follows; the GitHub error annotation and the final list are kept.
`SDS_TEST_VERBOSE=1` restores the detailed output with module
headings. The total duration stands before the unchanged `Modules:` line.

The tests operate real Qt widgets and use fake transports. They check
plan validation, selection, menu order, filter dialogs, the opening recorder,
downloads/hash/cache, PDF matches, thumbnail counters, briefly shown windows,
call counting and the existing CLI exit codes including error/token cleaning.
This does not claim any real run on Windows or a NAS.


## Clarifications from 0.27.1 on

Targeted templates for the acceptance of 0.27.1: five small plans under
[examples/acceptance-0271/](examples/acceptance-0271/) separate preview, labels,
thumbnails, storage status and the explicitly allowed desktop evidence.
The synthetic names must match the prepared test files locally.
No file is created or changed on the NAS.

A Drive condition that deliberately cannot be transferred can explicitly be accepted
as a negative case. This form waits for the running jobs to end and
requires an actually incomplete state with a matching reason:

```json
{"action":"wait_until","state":"incomplete","reason_contains":"gibt es in Drive nicht","timeout_s":600}
```

`done` stays strict: an incomplete request is an error. `reason_contains`
is allowed only for `incomplete`; `results_min` must not be used with it.
A complete search does not satisfy the negative expectation either.
An allowed AND expression is for example `Synthetisch AND Dokument`; a year
is not a suitable substitute because dates are rewritten separately.

Results with the same name are chosen unambiguously per action:

```json
{"action":"action","name":"open","results":{"name":"Synthetisch PDF.pdf","source":"drive","folder_contains":"/shared-with-me/Synthetisch"}}
```

For a multiple selection the same form of reference is available as a list under
`results`. It then replaces `names`. If the selection is lost, the test run may
restore only the saved complete identities of the same search
generation. Ambiguous results are rejected. Background pagination
keeps the selection by source, complete share path and document identifier.

`preview_loading` provides the file in the same way as the interface.
Success requires `preview_state: loaded` and ready text, image or
PDF content. `preview_details` contains the anonymized keys `selection` and
`requested`, `cache_status`, `widget`, `state` and, on errors, the cleaned
error text. `cached` means the checked app cache; other states indicate
local data or placeholders. The technical `ui_history` also names the
job, selection changes, the way the file was provided and widget changes. Hash keys
are only correlation values, not exported file identifiers.

For a double-click, `event_target` is the effective setting including
Ctrl/Shift. The internal preview and downloading need no external
browser/Explorer event. What is checked is the actual document content or
a new file in the downloads subfolder. A boolean that is already set does not
by itself confirm a successful preview.

On Windows the desktop picture can wait for the foreground window:

```json
{"action":"desktop_screenshot","name":"file-station","foreground":"browser","focus":true,"timeout_s":30}
```

Allowed are `browser`, `explorer`, `app`. Browsers are recognized by window class
**and** known process name; a Chromium window class alone
is not enough. `app` must belong to the own process. Focus is requested
once, then the step waits until the timeout for the confirmed
foreground. The evidence confirms the window type, but neither the right
browser tab nor the file selection in File Station. That is why
`file_station_marking_confirmed` explicitly stays `false`; the picture must be
judged by hand. Without Windows this additional check is clearly rejected.

`network_time_groups` summarizes the number of calls and the sums of HTTP durations for search,
thumbnails and metadata. Durations running in parallel are **not**
wall time. `ui_time_groups` measures the accumulated wall time of the UI completion callbacks
for Finder, Drive and thumbnails; it does not measure CPU load. The
step duration remains the actual elapsed time including waiting.
Search status and outstanding thumbnails remain separate measured values.

`tile_first_visible` counts newly visible keys regardless of the cache,
`local_tile_request` counts local attempts to create a thumbnail and `tile_request`
counts attempts through the NAS after a cache miss. `repeated_tile_requests` counts
identical NAS keys again, also across steps. A new
file state or another source has a different key. Painting
again from the cache is not a NAS request. API metadata is shared per service/session,
limited and thread-safe. Thumbnail requests already running
are not started again by scrolling or resizing.

For selected results `storage_status` contains the source, path type, configured
Drive mapping, actual OS attributes where available, local content,
online attribute, pin strategy, pin evidence, exact asset ID and technical
reason. Missing evidence proves neither online-only nor pinned. Solid green
requires a confirmed strategy, Drive mapping and PINNED attributes without
contradictions. The old `local_fallback` stays readable but only produces the green
outline for local data. The five SVGs from 0.27.0 stay unchanged.


## Storage status and origin from 0.27.2 on

The storage status rule in the previous, historical section has been
replaced. Solid green can be the **visual**
local fallback display; `pin_proven` then stays `false`. Only a
proven cloud pin with a Drive mapping is called “Always available locally”.
A readable API result without a preferred local route has its own semantics:
`nas_only`, asset `online_cloud`, a text saying that it can be reached only through the NAS, and
`online_placeholder=false`. This is not an invented Windows placeholder.

`storage_status` additionally contains the logical state, status/asset ID,
sync context, method, native reparse/cloud values, current logical and local
amount of data and PinState. Failed or contradictory evidence is
visibly undetermined. The interface reads no file metadata while painting.
`ui_history` can name blocked tooltips with technical area names and
the widget class, but contains no tooltip text.
`runtime` logs the loaded application version, its origin
(Git working tree/Python source code/packaged) and, where it can be determined, the Git commit.
Local changes are **not checked** by this. A different version or
missing evidence of origin must not be presented as acceptance of 0.27.2.
Neither process IDs nor executable paths are exported.
There are two small schema-checked [plans](examples/rework-0272/).


The status template switches off the document preview with
`{"action":"setting","key":"preview_visible","value":false}`.
This operates the existing preview switch and is not a new
Synology/synchronization setting. A metadata acceptance can thus select
results without automatically loading local document contents. The
explicit preview steps stay separate.

### Interface check from 0.39.12 on

`{"action":"interface","area":"search_help"}` opens the real search help,
measures content, header/footer, popup and scrolling and saves a picture. Other
areas: `availability`, `file_information`, `divider`, `storage_locations`,
`storage_location`, `network_shares`, `diagnosis`.

- `availability`: optional `values` as a list of state identifiers;
  `remove: true` checks the × of the shared chip. Measured are the chip,
  the opened sidebar section, search field, search help and progress.
- `file_information`: rectangles of all visible rows, overlaps,
  complete row height and distance in the side panel; errors fail the step.
- `divider`: four movements with a pause of 180 ms each, pictures and row rectangles
  after every step. Widget painting stays enabled. `splitter_drag`
  names the list, PDF/preview, information, toolbar and other headers.
- `storage_location` and `network_shares`: optional `nas_folder`, otherwise the
  folder of the selected result. Opens the storage location dialog or the network shares window, reads Windows states
  and measures texts, prefilled values, and the tree height or the list of drives. Then closes
  without saving. No connection is created or disconnected.
  For each column the report contains `width`, `needed` and `fully_readable`,
  also `horizontal_scroll_bar`. Moving the splitter
  yields `tree_before_divider`, `tree_width` and `tree_grows_with`.
  `storage_location` also waits for the delayed path check and reports
  `reachable` and `take_over_active`. With
  `"access_kind":"network_share"` the step explicitly selects SMB;
  a missing network path or an unsuccessful check fails it.
  For both areas `"cancellation":true` closes the dialog while a check is
  outstanding. The step waits for the check to end and reports
  `canceled_checks` and `cancellation_without_error`; no picture
  of the closed dialog is saved.
- `storage_locations` opens the storage locations; `diagnosis` opens the diagnosis and presses
  “Open folder”. The external effect is recorded as with `action`.
  This check does not permit external execution.

Every area without a cancel check saves a picture; `timeout_s` limits the waiting (default
30 s). `preview_loading` waits for a painted page image and reports
`first_page_picture_drawn`. `scroll` also counts
`thumbnail_unavailable_404` and `thumbnails_with_placeholder`.
All steps contain `diagnosis_events` and `interface_errors`:
allowed technical fields, no request or response contents.
Changing Windows connections, saving address decisions and quitting
remain manual checks with diagnostic events. The on-screen confirmation of the test run
remains required and no action answers it.

## Checking result sections and the log (0.39.13)

`{"action":"section","source":"universal","state":"off"}` collapses
“Your files”; `state:"on"` expands it again. `source:"drive"`
operates the Drive section. The header row must exist in the sectioned
view. The step uses the existing click path and measures
`visible_page` (`list`, `empty_page`, `start_page`), `header_lines` with text
and collapsed state, `result_filters_header`, `results_after_filter` and
`presented_results`. Collapsing must not change the filter count or
hide existing results behind the empty page. A new search opens
the sections again. Automatic expanding when a result is selected
appears as `automatically_expanded_sections` in the report.

`{"action":"check_log","events":["ui_exception"],"max":0}`
checks the sum of the given diagnostic events since the start of the run.
`event_counts` contains the individual counts, `event_count` their sum.
Counting continues after the limit for detailed
diagnostic entries is reached. Exceeding `max` fails the step.
The basic plan checks after dragging the splitter and at the end of the run.
For removed preview menu actions and a deleted popup,
`preview_menu_action_removed` and `preview_menu_destroyed` name
the command concerned and the call sites without paths or document data.

Setup guide: `{"action":"interface","area":"setup_guide","step":1}`
opens the real window through the help entry; `step` is an integer from
1 to 5. Recorded are the window size, the list of steps with done/optional state and
whether they can be clicked, visible fields, buttons with the reason they are disabled, installed programs and
preselection, scrolling, overlap, cut-off content, duration and a picture. Password and
two-factor code are output only as “set yes/no”. The
action checks no connection, does not sign in, installs nothing and
closes without saving. Plan 0399 (basic check)
reaches all five steps and then checks for `ui_exception`.

### Additional read-only check actions

- `result_filters`: `section` = `file_type`, `nas_folder`, `availability`
  or `source`, `values` = list of keys from the loaded results
  (empty resets the section). Reports visible results, chips, the
  sentence below the filters and row heights/counter edges, plus a picture.
- `search_help`: `state` = `open` or `close`. When opening:
  `search_help_geometry`, content height, scrolling and a picture.
- `dialog`: `name` = `network_shares`, `add_storage_location` or
  `storage_location_edit`; optional `nas_folder` and `timeout_s`. Waits for the
  tree and Windows connections, reports duration, tree states, form values
  or drive letters and closes with Cancel. Editing needs
  a matching saved storage location. No connection is created.
- `drag_divider`: `divider` = `list_preview`, `filter_list`
  or `preview_info`; `pixel` = offset (−2000 to 2000, without 0),
  `steps` = 2 to 100, optional `pause_ms` (0 to 10000, default 100).
  Reports `splitter_drag`, pictures during/after dragging and pixel equality
  outside the affected splitter area. The splitter must be visible.
- `preview_layout`: `value` = `right` or `bottom`, optional `tab` =
  `document` or `information`; reports visibility and a picture.
- `office_sequence`: `names` = 1 to 100 unambiguous names of loaded files,
  optional `pause_ms` and `timeout_s`; loads the previews one after another and
  reports `office_convert` and the duration until the view is ready for each file.
- `end`: only as the last action. Closes through the normal closing path.
  `close_step`/`close_timeout` are saved in the report under `close`
  immediately, even while closing. The existing watchdog ends
  the program after eight seconds. If its Python thread is blocked too,
  the native watchdog writes to `logs/close-hang.txt` after
  twelve seconds. On Linux it also ends the process.
  On 64-bit Windows an operating system timer ends the process
  after fourteen seconds through `TerminateProcess`.

Confirmation questions are recognized as `MessageDialog`: only the known
loading questions of the file/preview action are confirmed. “NAS address”
is answered with “Later” (`address_question` with text and answer).
Unexpected questions are declined and reported as step errors. After
errors the test run closes newly opened windows including questions before the
next step (`closed_after_error`). The consent question before the
start stays unchanged and no action answers it.

### Interface check of the move to the kit

`interface` also reaches these areas:

| `area` | Parameters | View reached |
| --- | --- | --- |
| `main_window` | – | Search bar, chips, result filters, list, preview |
| `settings` | `page`: `connection`, `storage`, `search`, `files`, `processing`, `programs`, `diagnosis` | Normal settings page, with opening time; Cancel |
| `my_searches` | `tab`: `saved`, `history` | Both tabs, closes without a change |
| `search_conditions` | – | All NAS filters, controls and row data |
| `check_windows` | `name`: `ocr_language_models`, `ocr_languages`, `ocr_downloads`, `abbyy`, `pdf_check`, `licenses`, `nas_check`, `similar_terms`, `transfers`, `drive_mapping` | Normal windows or embedded areas of their settings page; no start, installation or save buttons are triggered |

`placement_form: true` measures the opened storage options for `check_windows` with `name: "ocr_downloads"`
and for `pdf_check` with preview. The report
contains `divider_lines` per option (target value 0) and checks the row assignment of the
folder action and of the folder structure. In the PDF check, internal and
external OCR are recorded. `marking_header: true` measures there the empty header text,
tooltip, accessible name, column width and the rectangle of the checkbox.
The checkbox must be completely visible (`shortened: false`).

All `interface` pictures contain `controls`: class, object name,
text, kit identifier (`kit` and `component`), rectangle relative to the
checked area, `clipped`, `overlap` (indexes in the same list).
`foreign_controls` counts visible controls without a kit identifier;
target value 0. Nested containers do not count as overlap.

Parts internal to Qt are excluded: scroll bars, tab bars and
headers, their internal buttons, embedded number/date editors
and popups/editors of `Choice`, action buttons inside `TextField`,
and the internal buttons of a `SegmentedGroup` or a `SplitButton`. The composite
controls themselves are recorded with their kit identifier. The surrounding kit components are
still recorded. Normal labels are not controls.

For `interface`/`storage_location`, `nas_folder: "connected"` selects the first
NAS folder with an existing Windows connection. Without a matching connection
the step is reported as `skipped` with a reason. This lets
steps 45 and 48 of the basic plan run on different computers.

`interface` with `area: "check_windows"` and
`name: "pdf_share"` opens the separate PDF approval window with synthetic
metadata. No document is read, no password is set and no
approval is confirmed. Before every preview `office_sequence` waits until
the selection is finished and the selected file is stable. The `overlap` measurement
also takes the text rectangles of visible labels into account.

`{"action":"interface","area":"result_filters"}` measures, after a
completed search, the visible `CheckRow` rows per section:
`box_x`, `counter_right`, `action_x`, `action_visible`, `height` and
`headings` (panel coordinates). `columns_flush` checks the counter/action column
of the topmost rows, `sections_flush` the headings. Subfolders stay
indented on purpose. Deviations fail the step; the picture
is in the report. `result_filters` returns these measured values too.

From 0.40.0 on:

- `{"action":"cancel_search","timeout_s":60}` first waits until everything is idle,
  starts the entered search with the normal search button and immediately
  clicks the button again as “Cancel”. Measured are `button_running`,
  `button_afterwards`, `canceled`, `status`, `duration_ms` and, after the end of all
  requests, `delayed_results_discarded`. Afterwards `search` can check
  that searching resumes. No downloads or OCR jobs are started.
- `{"action":"interface","area":"result_status"}` opens the normal result dialog
  through “Details”, measures status/detail texts, button/text geometry,
  progress area and visibility, saves a picture and closes it.
- The shared plan 0400 contains the basic
  and settings checks as well as the download of a synthetic reference into the
  report folder, the cache list, cancel/restart, phrase, name pattern and photo.
  The permission question at the start stays unchanged and must be confirmed
  on screen. The plan performs no external openings.
- After failing to clean up, temporary OCR directories report
  `private_temp_cleanup` with `code: locked|failed`, number of attempts and duration;
  after a successful retry `code: recovered`.
  This diagnosis does not replace the OCR status itself. In a test run
  such events are recorded like the other diagnostic events.

`setting` with `key: "expand_default"` and a boolean `value` operates
the “Similar terms” checkbox so that `0400.json` reaches this section even if
the user's default is off. No dictionary is installed.

Manual check for 0.40.0:

- `action` with `name: "open"` or `"double_click"` accepts
  `expected_way: "file_station"|"cancel"`. File Station must be the
  recorded URL of the selected folder; real execution is forbidden for
  these checks. Canceling requires the size confirmation question and
  must not cause any external opening or download.
- The question “Download and open?” is always closed with Cancel,
  even on a recording error. The report contains
  `dialogs` (text, answer), `confirmation_buttons`, `confirmation_picture` and
  `open_confirmation` (count, known bytes, unknown sizes, limit in MB).
  The permission question at the start stays unchanged.
- `interface`, `area: "check_windows"`, `name: "open_confirmation"`
  shows the same production dialog with synthetic metadata, without a NAS
  request. The reference size is above the limit currently set.
- `result_filters` supports `reset: true` (normal reset button)
  and `chips_empty: true` (requires empty chips). Its rows contain
  `text` and `ticked`, also for “Show recycle bin”. The stored
  `exclude_recycle` and the setting `hide_recycle` keep their meaning.
- The allowed setting `open_download_confirm_mb` sets the limit for the question
  for this run only. Default 50 MB; 0 means always ask.
- `file_information` waits for two ticks with unchanged geometry before the picture
  and the check; `layout_stable` and `layout_ticks` are in the report.
- Shared plan: `tests/fixtures/test_plans/0400-manual-check.json`.
  It needs purely synthetic NAS references, prepared beforehand, and a manual
  check in the native Explorer.


### Loading times and window sizes

`interface` supports `"max_ms": 300`: only
`open_ms` is checked, from the start of opening to the first paint. The actual
measurement and the screenshot still count separately towards `duration_ms`.
`build_ms` ends at `show`, `loading_ms` after the build and the
background checks started on opening. `ui_open` writes the same times
(`build_ms`, `first_picture_ms`, `loading_ms`)
with the page/window name to the diagnostic log. While loading more,
“Checking …” appears; the page reports errors through the existing diagnostic events.

Test run steps wait with
`test_run_wait.wait_ms` (its own `QEventLoop` with a timer) instead of
`QTest.qWait`. `qWait` hardly releases the GIL and slowed background threads
(loading results, spelling) to about a fifth; times from
test runs before this change (up to plan 0461b) are therefore too high. A guard test
(`tests/test_test_run_wait.py`) forbids `qWait(` in `document_search/`.

The stall watchdog also runs without a test run. `ui_stall` contains the duration and two
stack excerpts (at most twelve places, only filename:function:line).
`ui_stall` (already from 200 ms, that is
always) and `ui_stall_ongoing` (from 5 s, during the stall) also write
`thread_frames`: for each other thread one line “identifier: three places” as in
`ui_startup_stall`, without the watchdog itself.

Plan `0500a-stall-measurement.json`:

- `ui_stall` and `ui_startup_stall` carry `kind`. `gil` denotes a
  delayed watchdog, `qt` a stall in the native
  event loop with a missing GUI tick, and `python` a
  sampled Python call. `gil_wait` records a watchdog delay
  above 100 ms with the duration and the stacks of the other threads, at most
  once per second.
- In a test run `qt_dispatch_cycle` logs gaps from 100 ms between
  `aboutToBlock` and `awake` of the Qt dispatcher. `dispatch_from` and
  `dispatch_to` name the two signals, `elapsed_ms` contains the
  gap including possible waiting time. The watchdog's ticks and stacks
  decide how a stall is rated. Painting times of the result list
  come through `paintEvent` as `result_table_paint`.
- Only for targeted troubleshooting, `SDS_QT_EVENTS=1` can be set before the
  start. The global filter then records, inside and outside
  the test run, `qt_ui_event` from 50 ms with event type (`kind`),
  receiver class (`widget`), `object_name` and window title (`window`).
  The title of the “Folder contents” dialog is replaced by a fixed
  name. `ChildAdded`, `ChildPolished`, `Create`, `Polish` and
  `PolishRequest` are excluded from the measurement. PySide can still
  create the receiver as a generic QWidget before the filter is entered.
  While Python widgets are being built this can disturb signal connections
  and therefore clicks. Leave the variable out for regular test runs.
  In the report `qt_widget_measurement` shows whether the filter was active.
- `stall_kind` holds the GIL in a background thread for `duration_ms`
  (`case: gil`), blocks a Qt timer (`case: qt`) or waits in a
  Python function (`case: python`). The step checks `kind`, for the
  GIL case the holder in `gil_wait` (`holder_in_report`) and for Python the
  function in the stack (`frames_contains`). `qt_event: true` checks the
  specific timer when widget measurement is on. The report shows in
  `qt_event_checked` whether this additional check ran.
- `real_stall` types `type` into the search field, starts the real search
  and loads all pages with `all_pages: true`. The step then chooses
  the entries in `sort` through “View → Sort by”. With
  `report_stalls_by_kind: true` the report contains the count per kind,
  stacks, `gil_wait` and dispatcher times. Widget times are added when
  troubleshooting is on. In 0500a no stall limit applies to this
  measurement. In 0500b `no_python_stall_over_ms` checks
  the places in the search bar, result filters and sorting.
  `no_import_stall` checks the main thread's stacks for
  `_find_and_load`. After the first display a worker loads the modules
  for the first search and preview once the quiet period of the network location measurement is over.
  `search_bar_measured_again_max` limits the re-measurements during the
  step. `no_qt_stall_at: {"update_load_controls": 100}` checks
  Qt stalls at this function in milliseconds. The report contains
  the number of re-measurements and the Qt stalls above the limit.
- `close_subprocess` starts its own main window with temporary
  settings. `map_loading` opens the native Windows map with
  synthetic results and closes `close_after_map_start_ms`
  after the reported start of the map. The step checks
  `process_ends_max_ms` and that `close-hang.txt` is absent.
  Without a visible Windows window the step skips the map test.
  `main_thread_blocked` holds the GIL for `block_s` while closing,
  checks `process_ends_max_s` and looks for
  `stack_contains_function` in the main thread stack from `close-hang.txt`.
  The report gives the duration from the start of closing, the exit code and the
  result of the file check.
  Before cleaning up, the test run copies the existing files
  `diagnostics.log`, `close-hang.txt` and `stderr.txt` to
  `closing_<case>/` in the report folder. This also applies on errors or
  canceling. When cleaning up it ends the process tree and reports files
  left over under `subprocess_cleanup_leftovers`. Cleanup errors are shown
  at the step and the plan continues to follow `on_error`.
  If the main window closes unexpectedly, the test run writes under
  `unexpected_close` the Qt event, its origin according to Qt,
  the main thread stack and the active step, and completes the report.

`search_batch_ready` (per block of 100 results) shows where the time after the
NAS response is spent: `own_ms` (assigning results to the
account), `route_ms` (routes of all results), `route_max_ms` (slowest
route), `route_state` and `route_reason` of the slowest route (as in
`storage_route_summary`, no path), `route_part` and `route_part_ms` (its
most expensive sub-call: `share_check`, `drive_type`, `path_check`,
`drive_client`, `download_store` or `classification`) and `route_parts` (all
sub-calls of this route in ms). This only measures and changes nothing.

The resolver checks the root of a
drive or share once per request (`share_check`). If it is
not reachable, it writes `storage_share_unreachable` (`share_kind`
`drive` or `unc`, `letter`, `elapsed_ms`, no path), and the other
results of this share get the route without the share, without a new access
(browser or download). It is checked again on the next search (page 0)
and after a successful “Connect”; `storage_reroute` then determines the routes
of the loaded results again (`hits`, `count` = changed routes). The former native output to `ui-stall-stacks.log`
(`faulthandler.dump_traceback_later`) has been removed; it read other threads' stacks
without a lock and ended the program.
`check_log` can count `ui_stall` like any other event;
`"reset": true` starts a new counting section
for the given events before the block to be checked. The final step without a reset
checks this section.

```json
{"action":"window_size","window":"settings","page":"processing","widths":[1200,900,760,640],"heights":[800,560]}
```

The action measures every combination, saves a picture
`<number>-<window>-<width>x<height>.png` and restores the original size.
Windows: `main_window`, `settings` (with `page`), `storage_location`,
`network_shares`, `drive_mapping`, `pdf_check`, `ocr_languages`,
`ocr_downloads`, `abbyy`, `licenses`. The measured values contain the requested and
actual size, `min_size`, `scrolling_horizontal`, `clipped`
(name, shortened text, pixels) and `text_shortened`. Content that can regularly be
reached in a scroll area counts as reachable; missing
scrolling, siblings covering each other and unintentionally shortened labels
are reported as faults. Below the minimum size values are only recorded,
above it findings lead to an error. All combinations stay in the report,
even if one of them fails.

`{"action":"interface","area":"storage_location","folder_clicks":3}` selects
three already loaded folders through the real tree. No connection is
created or disconnected. `size_change` contains all changes after the
first display (width/height); expected are zero `width_change` and
at most one `height_change`. At least two NAS folders must be readable.

The plan `tests/fixtures/test_plans/0400-manual-check.json` contains the
opening limits, a separate stall check section and the size runs.
The on-screen confirmation stays unchanged.
For `interface` → `settings`, `page: processing`, the step also
switches to the connection page and back to the prepared document processing page.
`click_ms` measures up to the first paint of the page; more than 150 ms is an error.


### Loading times: additional window check

Every `interface` step and every combination of `window_size`
contains `foreign_windows`: visible additional app windows that are neither the
main window, checked dialogs nor menus, tooltips or popups.
Only class, title, width and height are recorded, no contents.
A non-empty list is an error.

For settings pages `upper_empty_space` is also measured in pixels:
from the top visible edge of the page to the first visible section or its heading.
At 1200 × 800 (or larger) and maximized, more than 24 px is an error.
`window_size` also accepts `"maximized": true`; a maximized picture follows
the given sizes. Size and
window state are then restored. The plan `0400-manual-check.json`
checks this for all settings pages (steps 169–175).

In an area collapsed with the splitter handle (0 up to the component's own
minimum size of 40 px) the geometry measurement checks no contents. The
headers and result counts deliberately use shortening kit labels;
complete labels stay available through accessible descriptions and
the existing detail actions. The result count keeps its
existing rule without a tooltip dump. Visible, expanded contents are still checked.

The stall watchdog pauses only during the test run's own synchronous picture, geometry
and report work. Building the app and app events stay
monitored; existing app stalls are completed before the pause. A
nested pause is also ended on exceptions. `check_log`
counts app stalls; stalls explicitly marked with `source: test_run`
do not count. The limits of 300/250 ms remain.

### Event filters and calm build

`check` with `application_filter` checks the number of Python filters installed
on `QApplication`. The measured value is in every step. The value
`1` in step 1 of 0400-manual-check dates from the time of the global
window observer. For this target value the check step now
expects zero filters in a regular test run and one when widget
measurement is on. The report names the value from the plan and the
target value that was checked.

`interface` / `settings` records the first three visible sections
at the first frame and one second later (`sections_first_picture`,
`sections_after_1s`). `shift` is the largest difference of their x/y
positions; more than 2 px is an error. `content_left` names the first
card edge; with the same window width and font size all pages must
agree. Pages appear complete, and the dialog is reused within a
session; a hidden skeleton is no longer filled in visibly.

`preview_layout` also accepts `information: "beside" | "tabs" |
"auto"` and `width` (320 to 2000 px). Example:
`{"action":"preview_layout","value":"right","information":"tabs","width":600}`.
This read-only check changes no stored setting. It reports
`tab` as a list of the existing tabs, `preview_width` and
`distance_top` between the toolbar and the first content (at most 8 px).
At 600 px no tabs are expected for `beside`, and for `tabs` and `auto`
“Document” and “Information” each time. The previous arrangement and the
width limit are then restored. For this step the older
parameter `tab` explicitly requests a tabbed view.

`check_log` supports `first_picture_ms`, e.g.
`{"action":"check_log","events":["ui_stall"],"max":0,"first_picture_ms":300}`.
The limit applies to the `ui_open` events recorded in the run.
The shared plan `tests/fixtures/test_plans/0400-manual-check.json`
contains this check after the window size runs, as well as the three
preview checks and the filter count as the first step.

### PDF check, storage checks and search header

- `interface` with `area: "pdf_check"` checks at 900 px the visible
  mark, file and folder columns. With `preview: true` the step records
  `undrawn` as a share of the window in percent, `top_edges` before and after
  selecting a file, and `shift` of the OCR header in the first frame and after 1 s.
  `preview_overhang_px` measures how far the preview extends beyond the right
  edge of the visible area. The target value is 0.
  With `preview: false` it measures `preview_visible` and `list_width` when
  hiding and after restoring. The sample file and the
  layout settings for this check are in the report folder.
- `interface` with `area: "storage_checks"` counts in
  `storage_checks` the tasks when the settings are opened and after
  switching to “Storage locations” twice.
- `setting` with `key: "sections"` and a boolean `value`
  changes the sectioned view for the test run. `interface` with
  `area: "recycle_bin"` checks the counter, tooltip and assignment of the visible
  recycle bin results. If the NAS search has no such results, the step reports
  `synthetic_results: true` and checks with sample data. `check.sections`
  also understands `recycle_bin`.
- `interface` with `area: "search_header"` checks `search_header_height` and
  `sentence_lines` and the alignment beside the search filter buttons.
  `shortened: true` expects two lines, an ellipsis and a tooltip.
  The step measures the line “Searching for:” (kit.WordLine):
  `sentence_lines` (at most 2), `sentence_lines_unshortened` (lines needed),
  `words`, `shortened` (tooltip with the whole sentence). Words are never
  shortened. Red if more than two lines are needed and the tooltip
  is missing; `shortened: true` expects two lines and the tooltip.
- `interface` with `area: "storage_log"` checks the
  storage route summaries and the upper limit per operation for
  `storage_route` deviations.
- `check_log` accepts `from_ms`. With this filter only
  events with a numeric `elapsed_ms` of at least the given duration count.
  The manual check plan counts `ui_stall` from `1000` ms.

### Sorting, loading more and building windows ahead

- `sort` uses `column` (`name`, `date`, `size`, `type`,
  `relevance`, `none`) and `descending` (true or false). `none`
  uses the original order. Every step reports
  `section_headers` and `sorting`.
- The report records sorting, view and section setting in
  `initial_state`. The run starts with the default sorting,
  list view and the automatic section setting. Afterwards
  it restores the initial state.
- `check` with `sorted_sections` checks the order of the results
  within the expected sections (true) or the flat list (false).
  `loaded_later_pages_min` requires, since the last `search`, the
  given number of inserted pages with sorting active and zero
  `model_resets_while_loading_more`.
- With `await_preparation: true`, `interface` for `settings` waits
  at most 15 seconds for all pages before opening. The waiting time
  appears as `preparation_ms`. The default is false.
- `interface` for `pdf_check` checks the stored preview choice
  already in the first frame. `toolbar_menu` reports whether the preview
  toolbar entry in the “View” menu is active on opening.

### Preview header, unreadable text and menus (0.40.0)

- `check` with `preview_header: true` records, for a loaded file in the
  main window, the header height, the visible icons and the two left
  edges. `interface` `pdf_check` hands over a synthetic PDF through
  the same sequence as “Process with OCR …” and measures selection, mark,
  preview pages and duration of the handover. The step compares the header
  after the PDF preview has loaded with these values and measures the top edges
  of the three areas. With `unreadable_text: true` it checks a synthetic
  PDF without ToUnicode for the file result, result filters, page state and
  extent of OCR. If Tesseract is available with the English language pack and
  `textonly_pdf`, it also checks the result tabs, opening the
  collapsed result section, text mode and visible OCR text.
  The step also measures the page states and OCR preselection for
  an image in the page stream, a graphics page and a scan with a header line.
  It checks hints, filters, XFA, PDF portfolios and the unchanged
  XML attachment of the synthetic OCR result file. It also checks the
  text comparison with a swapped font and additional image text,
  and the estimate, progress and canceling of the thorough check.
- `interface` with `area: check_windows` and `name: pdf_share`
  checks the shared OCR question for unreadable text and three
  kinds of protection, the section for attachments when the original is replaced, and the
  preselection “Overlay a text layer”.
- `interface` `search_header` compares `search_header_height` for an empty and a
  one-line search sentence and checks the bottom margin with `distance_bottom`.
- `interface` `check_windows` with `name: setup_guide` reports
  `step_states` and what the states are based on for connection, sign-in,
  storage locations and selected programs.
- `check` with `missing_extension` checks after a follow-up search that a
  selected extension with zero results still takes effect and that its
  check mark is visible. The report contains `filter_visible`. At the end of the
  test run local result filters are reset.
- `interface` `main_window` with `menu_view: true` and
  `interface` `pdf_check` record `menu_view` with level,
  kind of entry and check marks. `end` checks for exceptions while
  closing.

### Free extension field in the result filters

`check` with `result_filters_empty: true` checks the initial state
including the free extension field. `result_filters` with
`section: file_type`, an empty `values` list and
`enter_extension: doc` types the extension into the free field. The report
contains the field content and the effective extensions after debouncing.

### Search help, limits and synthetic cases (0.40.1)

`check` with `start_without_search_help: true` checks that the search help dialog
has not been built yet and counts UI stalls from 1000 ms since the window was built.
`search_header` records the height and the top and bottom margins.
`setting` sets the preview and opening limits in MB through
`preview_local_mb`, `preview_smb_mb`, `preview_online_mb` and
`open_download_confirm_mb`.

`rework_36` needs `case`. The test data is in the report folder.
The cases `availability` and `size_limits` measure status changes,
partial state, reapplying and the four limits. The opening question
for the Drive placeholder is canceled. `cache` and
`pdf_folder` record the targets of the window actions. `ocr_resume`
checks the remaining queue, the location of the intermediate file, the
protection of a backup and the file, page and total progress. `abbyy_states` checks the four file states,
the return display, “Check now”, the hints about a closed, running
or idle ABBYY Hot Folder and “Cancel” for one order. `programs` measures the
program state of the setup guide with synthetically present programs.

### Size limits and download window from 0.41.0 on

- `check` with `preview_loading_visible` measures visibility, enabled state and
  text of the button after the automatic preview has ended.
- `rework_37_38` with `case: size_limits` checks the settings matrix,
  the lock, the defaults, the status hint at 80 ms and the preview
  for “On this PC”, “Network share” and “Online only”. In the home network the
  case also checks the preview with an opening limit of 0 MB.
- `full_cache` checks, in the same action, the shared question
  and canceling it, using an isolated cache in the report folder.
- `cache` checks the entry through the settings and the “File”
  menu, as well as the delete menu, the fill bar and maximizing with
  synthetic files in the report folder.
- `downloads` checks columns, row action, visibility of “Cancel all”,
  maximizing and cleanup after the window closes, with synthetic jobs.

`setting` can change the nine values from the table and the cache rules
for the duration of the test run. Afterwards the initial values apply again.
The CLI test run creates its local cache in the report folder.

### Network location, search history and text without an extension (0.41.1)

`rework_41` checks setting up the TCP connection and the label of the
connection button with `network_location_tcp`. `search_history_old` checks the cleanup
of an isolated old history and Enter in the search field with the list open.
`preview_without_extension` checks the beginning of the text, limited to 2 MB, locally and
through a simulated SMB route, and the hint for a binary file.
For online text, `check` with `preview_loading_or_text_start` accepts
the beginning of the text or the enabled load button, depending on Range support.

### Word forms

`word_forms_without_dictionary` checks the production word form function with synthetic search terms. The report contains the forms generated per term and the duration in milliseconds.

### Automatic OCR, character mapping and LibreOffice thesauri

`ocr_automatic` checks the choice of engine with synthetic
readiness states. `ocr_char_mapping` creates PDF fonts with
a broken character mapping and runs the production OCR path in a
separate test storage. For each case the step reports the repaired
pages, character deviation, duration and the increase in size. It needs Tesseract
with `textonly_pdf` and the English model.

For the repair, the most frequent character value must reach at least 80 percent of the
spatially assigned observations. The sample needs
at least 20 OCR characters. The output must agree with the OCR by at least
96 percent. If the characters are also available as words in the OCR
text layer, the same threshold applies, taking word spacing into
account. Pages below the threshold get an additional text layer.

`libreoffice_thesauri` records the language packs found, whether they are enabled
and the availability of local license texts. The plan
`tests/fixtures/test_plans/0430-task-41.json` also contains the
settings and, three times, the check of the restored
preview split. To check the stylesheet, start the existing plan
`0400-manual-check.json` once each with the light and the dark interface.

On Windows the app searches the registered LibreOffice installations
and the usual program folders. LibreOffice's installation configuration
defines `BUNDLED_EXTENSIONS` below `share/extensions`.
[LibreOffice installation configuration](https://github.com/LibreOffice/core/blob/bbb8ea3bc3a1effcd87079572b19df9a41dfb357/instsetoo_native/CustomTarget_setup.mk#L96)

### Dictionary suggestions and WikDict

Plan 0430 runs the PDF steps 224 and 225 as a pair. The
preview check takes over the PDF display mode and the height of the
result area from the preceding step. The measurement names the
settings taken over and the deviation in screen pixels.

`dictionary_suggestions` checks the language selection and source priority,
MyThes meanings, excluded labels, stored
check marks and WikDict translations in both directions with locally
created files. The terms in the report come from this sample data.

WikDict publishes two directional SQLite databases per language pair.
The app downloads both files for a pair, checks the table
`translation` and installs the pair atomically. It sorts meanings
by `score` and keeps the order in `trans_list`. Remembered
check marks take precedence.

[WikDict download page](https://www.wikdict.com/page/download) ·
[Export and SQLite data layout](https://github.com/karlb/wikdict-gen/blob/21d067f/src/generic.py) ·
[Download path in the build](https://github.com/karlb/wikdict-gen/blob/21d067f/Makefile#L119)

For the manual check on Windows, enable an English LibreOffice language pack,
load the pair German – English under “Similar terms”,
check the data source and license in “License information” and then
enter “Rechnung” and “invoice” offline. In the search panel the group
“More suggestions” must provide both directions from the local database.

### Response time of the dictionaries

Directly after the start, plan 0430 measures five searches with similar
terms enabled. The event counters are reset before searches 1 and 5.
`ui_stall` from 200 ms and `vocabulary_foreground` from 50 ms must each
stay at zero. The plan then checks “Manage similar terms” and
“Programs and updates”, each with 800 ms until the first frame.

The app loads the installed LibreOffice dictionaries in the background after the first
frame. The local Hunspell cache is rebuilt when the
path, size or modification time of the dictionary or affix file changes.
While loading, the German terms already available can be
used. LibreOffice packs and WikDict installation data are shown in the
program window from the last background result.

### OpenThesaurus and loading more results

For “Rechnung”, plan 0430 checks the first visible results with a
limit of three seconds. `wait_until` with `only_measure` logs the
first visible NAS page, the total duration, the number of results and the
search expressions, offsets and durations per NAS request in the local report.
`comparison: "basis"` remembers the NAS file count from the “Universal Search” display,
the visible number of results and whether loading was complete.
`comparison: "extended"` expects at least the NAS file count of the base search
if both exact NAS file counts are available. If only one or no
exact count is available, visible results are compared only after two complete
loads. Otherwise the report contains both measured values and the reason for
the missing verdict under `comparison_notice`. The field
`comparison_scale` names the rule applied in each case.
The 60-second window runs from the start of the search. When the observation window expires, the
step reports the observed time and ends this search for the next
plan step. The total duration has no pass limit here.

`openthesaurus_synonyms` installs a synthetic file and checks
the synonyms and their initially empty checkboxes, and that the source data
for “Installed” and “Available” is identical. `results_load_more_3000` feeds 30
synthetic pages into the grouped result model. The report
contains insert signals, recalculated projections, the longest
page processing and stalls from 200 ms.
With `search_bar_measured_again_max` the step also checks how often
the search bar re-measures its controls during the 30 pages.
With `result_filters_rebuilt_max` it counts how often the
result filters are built and checks after the last page the complete PDF count
of 3,000. `no_python_stall_over_ms` and `no_qt_stall_over_ms`
set the stall limit per kind in milliseconds. Without them
200 ms applies. The individual findings are under `python_stall` and `qt_stall`.
`qt_shares` gives the number of calls, the sum and the longest single duration for each part.
The parts are model insert and reset, proxy insert, projection,
reset, filter and sorting, header and column widths,
view layout and geometry, section headers, painting and facets.
The time of an outer call includes the times of the parts called
within it. A part not called in this step appears with 0.
`sort_load` measures, for the given number of `rows`, every entry in
`columns` in both directions. The step checks the actual
order of the results and the limit `max_ms`.
`tls_context` counts the TLS contexts used in the simulated HTTPS calls given by
`requests`. `contexts_max` gives the upper limit.
`network_location` starts in the home network and checks the sequence in `measurements_ms` with
five simulated connection setups each (`builds_per_measurement`).
For each measurement the report shows the smallest value, the network location and whether a
repetition was scheduled after five seconds. `without_load_confirmation`
checks that a low confirmation value prevents the switch to external.
`under_load` checks that the measurement is postponed while the NAS request slot is taken.
`interfaces_slow` holds up the query in the worker and checks that
the changed address is detected and a GUI stall stays below the
given limit.

`dictionary_programs` checks the groups and details under “Programs and
updates”. A generated WikDict database checks loading, switching off,
removing and language detection. The update search uses generated
source versions for loaded and not loaded language pairs. The report records
the number of LibreOffice languages, the position and width of the language columns
and the label of the choice field. Plan 0430 measures both
settings pages with a limit of 800 ms.

`spelling_correction` checks, with generated Hunspell files, the hint shown for
zero results, both search actions and a known word without a hint.
`dictionary_suggestions` checks the single suggestion group, the remembered selection
and the position of “+ Term” while loading more. The program step logs the
width and spacing of the language columns.
With `SDS_QT_EVENTS=1`, `qt_sidebar_event` records for layout, resize
and paint events from 12 ms the area of the left column and the
size of the affected area in square pixels.


### Painting, typing and meaning groups

Plan 0540 (`paint`) loads `results` invented documents page by page
through the app's search. `window` gives width and height in pixels.
`view` selects `snippets` (details with snippets) or `compact`
(details). A plan with only `paint` steps runs
after the usual confirmation without a DSM session or NAS requests.

The report contains the first frames while loading, including the times
for proxy, cell values, app delegate and kit in the first frame. The step
then measures `pictures` complete repaints at rest and, with
`scroll: true`, the same number while scrolling page by page. Each series
reports the individual times, the median and the maximum. The defaults
are 40 frames, a median of at most 20 ms with snippets and
30 ms in the compact view, and at most 50 ms per frame. The fields
`median_max_ms` and `max_ms` set the limits. The
step `measuring_wrapper_outside_test_run: false` checks in a separate
app process whether the methods are called directly outside the
test run.

`results_load_more_3000` logs under `paint_per_picture` the times per
table frame including proxy, cell values, app delegate and kit.
`type_in_search_field` enters “Rechnung” at 80 ms intervals and measures every
character until the next frame, plus the longest GUI tick.
`sense_groups` creates OpenThesaurus and WikDict files. In the
menu of each word in the “Search words” line it checks the subheadings of the groups,
order, duplicates, the three selection states and the
stored deselection. Older installed WikDict pairs provide their previous
translation groups. Descriptions and subject areas become available after
loading again from the new export.


`start_input` measures the beginning of a test plan. As soon as the main window
has painted its first frame, the test run types “rechnung” with a 100 ms
interval between keys. From the first frame until input is possible the limit is 250 ms.
A GUI tick then measures for ten seconds. The step fails if
characters are missing or the tick pauses for more than 100 ms. The draft is
restored afterwards.

### Accounts, Photos, search words and storage locations

`accounts_inventory` checks with a temporary configuration that the
main account is taken over, that history and saved searches are stored separately, that
`/home` paths are unambiguous and that a generated sign-in value is taken over and verified.
The report contains counts and duration.

`accounts_sessions` checks with two generated accounts that a sign-in error
triggers no further sign-in and that the other session stays valid.
Six simultaneous synthetic HTTP calls, one of them a main search page,
check the shared limit of four requests per NAS.

`accounts_bindings` checks generated Drive tasks and SMB sign-in targets for
the same NAS, the display “not detected” and the renewed reading attempt
after a locked Drive database is released.

`accounts_open_routes` checks the order Drive, SMB and HTTPS, and that
opening is refused if write permission is not confirmed. The step also loads
a stored OCR job and checks the NAS destination folder with the
stored account of the result. The test uses generated paths and
responses without NAS access.

`accounts_browser_profiles` shows command lines for Chrome, Edge and Firefox with
a generated default account and result account. It checks the
creation of the Firefox profile and the fallback if the browser is not installed.

`accounts_switch` activates a second existing account and then returns
to the previous account. Separate storage and the
account color are measured. A single account is not enough for this step.

`accounts_search` measures, with generated responses, parallel requests,
loading more, merging and the account filter. For the check on
the NAS, give the search term of the shared test file as `search_text`.
With fewer than two accounts or without this search term the
NAS check is skipped. For it the report contains only counts and times.

`accounts_reports` checks with a generated account that the report contains the
account's short form and that filenames of other accounts are hidden.

`photos_mapping` checks with generated responses the cold request and the
folder cache in both Photos areas. For the NAS measurement give the
path of a picture from the test album as `file_path`. The report
contains the number of entries and the duration of the first and second
assignment. Without a test album or Synology Photos the NAS measurement
is skipped.

`photos_file_information` checks with generated responses all seven
Photos details. With `file_path` from the test album the step measures the
number of details present and the request duration. The details themselves stay
out of the report.

`photos_search` checks Photos search filters for tags, places and people. The
synthetic pass merges one Universal Search result and
recognizes two JPG/DNG pairs. For the NAS measurement give the `tag` of the test
album. Counts and times are reported.

`photos_error_cases` checks with generated responses the hints for a missing installation,
missing read permission and empty Photos areas.

`result_filters_sidebar` checks with generated accounts the order of the sections, the stored collapsed state, the source and account selection, the reset button and the field spacing; also that the file type groups are semibold (`CheckRow(group=True)`) and their subtypes normal (`file_type_groups_semi_bold`).

`map_detach_while_loading` requests detaching while the map is starting and checks that the window is detached only after the map reports that it has loaded.

`map_start` reproduces starting the program in the map view: without
results the start page is shown and the map does not start WebView2 yet. After
the first generated batch (six photos, two places) the map and
the result list must appear instead of “Searching”; on Windows the map then
reports markers. Report: `map_new`, `map_points`, `list_rows`,
`markings`.

`map_during_search` loads three generated batches while a search is running.
After the first batch a result is clicked in the list (selection and
preview), then a group is chosen on the map; after the further batches
the selection is kept and the map shows more points. Report:
`map_points_first_package`, `map_points_end`, `selection_kept`,
`still_loading`.

For `interface` with `area: "network_shares"` and
`check_write_permission: true`, File Station must confirm or
deny write permission. The report contains the displayed NAS access.

`spelling_note` checks with synthetic input the marked
words, replacing a word (one check mark), the OR search (two check marks) and remembering a word
as correct in the menu of each word. The step sends no search request to the NAS.

`spellcheck_start` postpones a spelling check while the
dictionaries are still loading and checks that it is then made up for if the input is still
current (line “Search words” with both corrections); it is not made up for
an input changed in the meantime. Generated data, no
NAS request.

`photos_sidebar` checks the “Photos” sidebar
with generated results:
a normal section, group rows for places, people, topics, tags, albums,
capture with a partial state and an arrow on the right, entries indented one level,
stored expanded state. A group with twelve people shows a field
for searching people; “mar” narrows it to two entries and highlights the match
in the name (`set_match`), the check mark sets the filter. Group rows are
semibold (`CheckRow(group=True)`); in the places tree the search shows the match
with the same highlighting. Stored values for tag, place and person become checkboxes, a value
without an entry stays as a chip; “Search loaded results” finds tags,
places and people.

`suggestions_all_corrections` checks the suggestion list while typing: first
row with all corrections (“qy zor Reifen Rechnung”), then one per word.

`search_words` checks the “Search words” line
with generated data: one
menu per word; with the “Similar terms” button off only the typed word and the correction, with it on
also terms by meaning under gray subheadings
(`CheckMenu.add_caption`; not selectable, not in the state),
“+ custom term …” and the entry for remembering the selection.
Three check marks trigger exactly one search on closing; the search is
“(rechung OR Rechnung OR Beleg)”, the link “rechung +2”, and “Searching for” shows
“rechung” (or Rechnung, Beleg). Saved searches keep the check marks.
Applying all corrections writes “qy zor Reifen Rechnung” into the search field;
choosing only the typed word reverts this. Few results show only
“Only 2 results ·” with “Enable related terms”, without a trial search; the
sidebar has no “Similar terms” section. Report: `searched`, `searched_for`, `few_results`, `probe_search`.

`separate_mapping` checks with a generated Windows backend that “Remove
assignment” disconnects the drive letter of the assignment (`disconnect('X:')`).

`storage_locations_page` checks Settings › Storage locations:
block “Windows sign-ins at
<NAS>” with Drive Client and, per server name, route, account (from the home comparison),
drives, state and action (disconnect, “Connect for <account> …”); no
hint box, no section for other accounts; “Assignments of <account>”,
subfolders marked as reached through `/home`, HTTPS hint; when switching accounts a gray table with
“Reading storage locations for <account> …”.

`storage_location_dialog` checks “Add storage location”
with a generated backend: account fixed as “name · NAS” without a choice,
column “In Windows” with the route only (`Z:`, “through Z:”, “–”), and for a
network share without a connection a connect button (drive Y:) directly in the dialog
with the account's user and password through its name for the NAS.

`network_shares_tool` checks network shares as a tool
with generated accounts: “Tools › Network shares …”
before the separator, “Sign in as” with an account dot without effect on the
app settings, “NAS address” with “· signed in as <account>”/“· free”
and another account's name locked, no checkbox about search results,
the link “Map as storage location …” opens the storage locations prefilled, right
side with scrolling.

`photos_accounts` searches two accounts with generated Photos responses:
both return results with their own account ID; an internal error of one
account (artificially raised `AttributeError`) does not stop the search,
is reported as an error with kind, file:line and attribute and appears in the
log as `photos_account_error`.

`photos_two_searches` starts, with generated responses (Universal Search empty,
Photos with one synthetic photo after 0.3 s), two searches for “urlaub” shortly
after each other, with “Similar terms” on: the first Photos search is
canceled, the result of the second is applied (`photos_status`
`vollständig`, one photo), the search finishes; the log contains
`photos_result` with `count`, `complete`, `errors` and `outcome`
(`applied`|`stale`). Report: `photos_result` (results per job),
`duration_ms`.

`universal_outage` lets Universal Search fail with error 1600 and
Drive end with a timeout (generated responses): the
search finishes, the section row “Your files” shows “Universal Search
reported error 1600”, the button at the bottom reads “Try again” and is enabled,
Drive ends as “limited”, and the status line names the error. The real
waiting times 2, 5 and 10 s are checked by the module test (`tests/test_service.py`).

Small fixes (plan 0620, `document_search/test_run_44_k.py`, generated
responses, without parameters; the steps restore the service, list and sorting afterwards):

- `k_cancellation_empty` (K1): start a search with the search button; the first page
  does not arrive; second click on the button (“Cancel”). The empty area
  shows “Search canceled” and the hint about searching again, never “No
  results”. Report `cancellation_empty`: `title`, `text`, `empty_area`,
  `results`, `button`, `duration_ms`.
- `k_third_click` (K2): three clicks on the header “Filename” with one
  result from “Spellings in filenames”. Expected: ascending,
  descending, then relevance (`column` -1) with the spellings section and
  “Relevance” in the menu View › Sort by. Report `third_click` per
  click: `column`, `descending`, `section_spellings`, `menu`.
- `k_notice_mapping` (K3): path check for `/photo/…` without a mapping;
  the hint names the share “photo” and Settings › Storage locations,
  not Synology Drive. Report `notice_mapping` (text).
- `k_empty_section` (K4): search with one own result and Drive without
  results (state “complete”), sections on. Only the section
  “Your files” is expected. A section without rows is dropped only in a finished
  state (“complete”, “not requested”, empty, Photos “No matching
  photos …”); error and intermediate states keep the header
  (`result_sections.section_visible`). Report `empty_section`: `sections`, `drive_state`,
  `drive_results`, `duration_ms`.

Plan 0610 (`document_search/test_run_44_b.py`): window “Manage similar
terms”. Both steps open the window the same way as the menu at the word
does, with their own term store in the test run folder (no traces in the
remembered terms), and restore the dictionary, the store and the window
afterwards.

- `b_terms_groups` (synthetic): generated dictionary with the example
  “Spülmaschine” (invented English and Spanish words).
  Expects the groups “Own terms”, “Word forms”, “Geschirrspüler,
  Geschirrspülmaschine, Abwaschmaschine”, “Spüle, Spülbecken”, “Translation
  (English) · Haushalt”, “Translation (English), without meaning information” in
  this order, each term only once;
  “washer” (without meaning information) unchecked and “in reserve”; filter
  “Language” with German (2) and English (2), the rows show the chosen
  language; right-click “Move up” is disabled for the first term of a group
  and otherwise moves only within the group; the planner follows
  the same order. Report `terms_groups`: `groups`, `state`,
  `sources`, `languages`, `first_to_top`, `moved`, `after_move`,
  `planner` (compared with the order in the table), `without_word` (tab with a
  number, hint “Choose a search word on the left” instead of the table, no button
  for resetting), `build` (column widths,
  width of “State”, toggle, height of the source line; fails if the
  columns do not fill the table, “State” is too narrow, the toggle is
  shortened or the source line wraps); screenshot `terms-groups-b`.
- `b_terms_real` (`word`, default “Rechnung”): the same rules with the
  installed dictionaries: fixed group order, each term once,
  filter “Language” (first 50 rows per language), in the first group with
  two terms “Move up” disabled and “Move down” only within the group,
  planner in group order, no translation without meaning information checked
  in advance. Report `terms_real`: `word`, `groups` (kind, title, count),
  `sources`, `words`, `without_sense_note` (title, first five terms),
  `read_again_pending` (WikDict pairs that still have to be read in again),
  `languages`, `group`, `after_move`, `planner`, `build` (as above);
  screenshot `terms-real-b`.
  For “Spülmaschine” (plan 0610, step 3) expected: “dishwasher” under
  “Translation (English), without meaning information” as soon as the pair
  German–English has been read in again.
  `stall_ms` is the longest stall of the interface
  in the step (longest gap of a 10 ms tick from opening the window through
  jumping to the word and moving terms to the end, without the screenshot),
  `stall_max_ms` the limit (optional, integer from 1, default
  1000); above it the step fails and names both values. Both
  values are in the report.

`smb_deviations` checks the account assignment of SMB sign-ins with
deviations: `#recycle` and `@eaDir` do not count, one missing
folder (“vorlagen”) leaves the match at 0.8 (owner recognized);
if a second account is less than 0.2 below, the owner stays
unknown. Every `smb_owner` event contains `match`, `accounts`,
`overlap`, `windows_count`, `nas_count`, `outcome` (no names).

`network_shares_accounts` opens “Network shares” from a generated
settings page (data of the first account) with two generated accounts:
under the first account the tree shows its folders, after signing in as
account B only the folders of B (no folders of the page, no
connection of another account); the access check runs through the service
of B, connecting uses the password of B. Preselected address: the account's
own name, otherwise the first free one; the name of the other account is
disabled. “In Windows” (without a path in the state):
“not connected” with the detail “‘Connect’ uses <Name>” or “connected through
Z:” with the detail “to <Name> as <Konto>”.

`connect_without_password` checks with a generated Windows interface:
without a saved password the app calls Windows without a prompt (no
flags 8/16) and reports that no password is saved; with a password the
prompt stays allowed. `share_connect` keeps `password` and `interactive`
(yes/no only). The real Windows connection remains a manual check.

`suggestion_list_correction` types “Rechung” with a generated dictionary: the word
with the cursor stays as typed while typing;
Enter replaces it in the field with “Rechnung” and searches for “(Rechnung OR Rechung)”.
The menu has “Search for ‘Rechung’”, under “Did you mean” “Rechnung” (selected, “chosen
automatically”) and “also search for ‘Rechung’” (checked).

`search_words_limited` builds the menu of a word with generated terms
(four meaning groups with nine terms, three translations):
only the first meaning, at most 4 dictionary terms and 2
translations; “More terms and meanings …” is a plain entry
that opens the window “Similar terms” (no expanding, no submenu).

`map_result_filters` loads generated photos (37 with the tag “2011” without a place, 5 with
a place) into the map view: without a filter 5 points; with the tag “2011”
no points, map hint “No photos with a place for the current
result filters (37 without place)” with the link “Photos without place”; with an additional
map group zero results, the map view stays visible, the list
next to it shows the hint, the map group appears as a chip. The map
follows all result filters except its own (map section,
group, “without place”).

`search_button_width` measures the search button in a wide (1280 px) and a narrow
(640 px) search bar for “Search”, “Update search”/“Search again” and
“Cancel”: the width is enough for text, icon and spacing
(`sizeHint()` of the button per label).

**Plan 0460 “Real path”** (with real accounts and data of the user,
read-only, one screenshot per step of only the window or menu concerned):

- `real_network` (`window`: `network_shares` or
  `add_storage_location`): for each account go to Settings › Storage locations, choose the account
  in the selection, open the window with “Manage network shares …” or
  “Add …”, measure after loading and close without applying.
  Measured per account: tree rows (folder, “In Windows”), state lines,
  address list with disabled entries, foreign servers. Rules: no drive
  from a connection of another account, tree and state of the selected
  folder do not contradict each other, no text from `ConfigurationError`
  (`drive/paths.py`). Before the click the step brings the button into
  the visible area (`ensureWidgetVisible`), checks with
  `childAt(center)` that the click hits the button, and records what arrives at the
  button (`press`, `release`, `clicked`); both are under `click`
  and, on a timeout, in the message. The
  step registers the expected window with `dialog_inspector` before the click;
  `handle_dialog` leaves a registered window open until the measurement delivers a
  result (`waits`). It still closes unregistered windows
  immediately and reports them as unexpected dialogs. The step measures only
  once `DeferredContents` has built the contents and, for the storage location,
  the Windows connections are loaded (`connections_loaded`,
  `wait_ms`). “Add storage location” also matches
  the owners of the sign-ins itself; red if `foreign_server` is empty
  although connections of another account exist
  (`connections_of_other_accounts`). Also red if
  the tree shows folders that come only from a connection of another account
  (`foreign_folders_in_tree`). Folders that the NAS itself
  delivers stay (without a drive).
- `real_search_words` (`word`, `similar`, `way`: `search_button`,
  `suggestion_list_enter`, `enter_before_sign_in`): type words with real key presses
  (word, space, next word), “Similar terms” according to the
  parameter, then after a pause of 1.5 s the search button or Enter (`suggestion_list_enter`;
  the suggestion list no longer has “Did you mean”) or Enter immediately; then open the
  menus of the words in the line “Searching for:”. Per word
  `words`: trigger (`word_finished` or `search_start`), duration, result and
  `start_ms`/`end_ms` relative to the start of the search. Rule: a word with a suggestion
  is checked before the search (`end_ms` < 0). All three ways measure the
  start of the search after the waiting phase for word checks. `enter_rule` reports
  `waited_ms`, `done`, `is_open` and `key_press_until_start_ms`. Only if
  `enter_before_sign_in` searched after 400 ms without a result (`done` false)
  may the last word take up to 2 s after the start of the search. The
  checks run one after the other in their own lane (one thread);
  the report gives `last_suggestion_ms` (from the first key press),
  `last_suggestion_after_search_start_ms` and `checks_parallel`
  (at most 1). The step does not wait for the warm-up.
  Rule: if `spelling_result` reports `suggestion`, a correction is in one
  of the menus. Measured: events, menu entries per word, screenshot of the menu.
  Also `time_per_language` (`route_details` per check),
  `checks_ms`, `dictionary_folder` (relative to `~`), `test_run_folder`
  (is the folder inside the test run folder? Expected: no, the test run uses
  the user's folder), `found`, `chosen`, `prepared`, `warmed` and
  `warm_up_wait_ms`. `warm_up` names finished and open languages,
  `ms_per_language`, starts, reloads, pauses caused by typing and ended runs.
  Correctly spelled words are covered too
  (“rechnung” in plan 0460): if all checks report `known`, this is
  not an error (`spelled_correctly`), but then no menu may
  show a correction. With “Similar terms” the step waits until the
  terms for the text are planned, expands the further terms with a click
  and records per word: `similar_basis` (spelling of the
  dictionary, for an open typo the first suggestion),
  `similar_heading`, `similar_shown`, `similar_groups` and
  `similar_all`. Red if headings are duplicated, if word forms
  (“Rechnungen”) are under “Similar terms”, or if the same
  basis had other terms in an earlier step
  (`similar_comparison`: the same through “rechung” and typed “rechnung”).
  Also `line_build_ms` (building the line “Searching for:”),
  `ui_stall_ms` and `ui_stall_line_ms`; red if the interface stalls while building
  the line. In addition:
  - `time_rule` (default true): only with it do the time rule (the suggestion
    is there before the search) and the requirement of a suggestion for
    misspelled words apply. Plan 0460 sets it to false; a word
    without a suggestion is then listed as `without_suggestion` in the report, late
    suggestions under `too_late`.
  - Always checked: check marks other than the typed word only for an unambiguous,
    complete suggestion (never for a partial result), and the menu structure
    (“Search for …”, then the correction if there are suggestions, then
    “Similar terms …” exactly when switched on). For each menu the
    typed word is under `typed`.
  - The step waits only for the first result page (`first_page_ms`),
    not for loading more; `search_still_running` shows whether loading is still going on.
- `real_network` additionally reports per account
  `connections` (drive, state text “not connected”/“not
  reachable”/“connected …”, `at_start`) and `sign_ins` (rows of the
  Storage locations page). Red if the state text `split` appears in the tree, state or table, and
  if a path appears in a visible button. Read-only; no connection
  is removed.
- `real_map` (`search`): search according to the parameter, map view, tag checkbox
  in the sidebar with a click. The
  step determines two cases from the result rows (without tag names in the report, only
  `tag_position`). It checks all tags of the result rows, not
  only the 6 visible checkboxes, and if needed expands “N more” with a click
  on the link text (`further_expanded`):
  - `with_place`: the first checkbox under “Places” whose results
    contain at least one photo with a place (search for at most 30 s). For this
    the step opens with clicks the section “Photos”,
    the group “Places” and collapsed parent places (`places_state`:
    visible, open, setting `photos_show_places`, counters, rows,
    clicks; without place names). If there is none, the step is red; the message
    gives this state, the number of results with place names and with
    coordinates, and a screenshot of the sidebar. Fitting the view and
    “Show all” are checked here: if the map reports no map section or a
    point lies outside it, the step is red.
  - `without_place`: the first tag without a photo with a place, if there is one. Expected
    are 0 points, “without place” greater than 0 and the hint “No photos with a place
    …”.
  - In both cases the step takes the screenshot of the map area with
    `QScreen.grabWindow` over the rectangle of the map (`picture_source`:
    `screen`, offscreen `widget`), because WebView2 stays empty with
    `widget.grab()`. It reads the texts of `emptyLabel` and `loadingLabel` through
    JavaScript (`photoMap.labels()`) as `notices_map`.
  The step waits up to 60 s for `photo_map_load` “ready”;
  otherwise it is red and names the load events and the hint of the map.
  It counts points only after that. Also measured: `map_loaded` and
  `without_place_origin` (results without a place from Photos or only from the
  file search).
  The step first closes the list of earlier
  searches, clears the field (`clear()`, `reset_words()`) and then types.
  It does not wait for the search from the previous step
  but checks exactly this path: if that search is still running, the button must read
  “Search” (or “Update search”/“Search again”) after typing, and the
  click searches for the new text. In the report `button`, `previous_search_ran`,
  `loaded_while_click`, `canceled`. If
  the field then does not contain exactly `search`, or another text was searched for,
  it is red (an earlier run searched for five words). In the report: `search_field`,
  `searched` (text of the search that ran) and `search_text` (sent to the NAS).
- `spellcheck_languages` (`deselected`, optional `word`):
  deselects the language in memory only (nothing is saved), types the
  word and checks that `route_details` does not contain this language and does contain
  German. `de` is allowed too: then the
  remaining languages found count as document languages during the step, and
  their main language is checked; without another language with a dictionary the
  step is red. In the report `languages` and `expected`. Suggestion for plan 0460: `{"action": "spellcheck_languages",
  "deselected": "fr"}`.

Spelling (module `test_run_spellcheck.py`, plan 0470):

- `spellcheck_build` (optional `wait_s`, default 900): waits until
  the word lists of the chosen languages are built (one separate
  process per language). In the report per language `state`, `percent`,
  `size_mb`, `duration_s` (0 for a list that was already finished), `message`, plus
  `done`/`total` and `wait_s`. Red if building is still going on after `wait_s`
  or a language is not ready.
- `spellcheck_cases` (`sentence` `fixed`, `document_words` or `correct`;
  optional `min`, `wrongly_replaced`, `wrongly_replaced_max`,
  `marked_max`, `main_language`): types the fixed cases
  (`FIXED`, `DOCUMENT_COMPOUNDS`, `RIGHT`) one by one into the search field (word,
  space; umlauts as a key event); the check goes through
  `SearchField.word_finished` in the background. In the report per word the reason, route
  (`symspell`, `parts`, `hunspell`), suggestions, `under_first_three`,
  `by_itself`, `ms`; plus totals, `wrongly_replaced`, `marked`,
  `time_median_ms`, `time_max_ms` and `ui_stall_ms` (over 100 ms while
  typing). Red if limits are missed, for a median over 100 ms, a maximum over
  400 ms or a `ui_stall` over 100 ms. `main_language` applies only for the
  duration of the step (in memory).

Search words (module `test_run_search_words.py`, plan 0480). All steps use a generated
dictionary (`test_run_vocabulary.fixture` with `MEANT_WORDS`: “reifn” has
several corrections, “rechung” exactly one), a mocked search service (no
request to the NAS) and leave no traces in the user's settings (search history only in
memory). Typing is key by key, choices are made with the mouse in the open menu.
Every step is red for a `ui_stall` over 100 ms (`ui_stall_ms`).

- `search_words_replace` (`type`; plus `expected_field`, `unclear`, `replaced`,
  `back` [`backspace`, `ctrl_z`], `cursor_stays`; or
  `cursor_in_word_unchanged`, `focus_lost_replaced`; or `enter_at_once`,
  `enter_waits_max_ms`): an unambiguous correction replaces the finished word
  in the field (dotted, tooltip “typed: …”), unclear words stay wavy;
  Backspace right after it and Ctrl+Z bring back what was typed; the word with
  the cursor stays until the field loses focus; Enter right after the
  last letter waits at most 400 ms (`waited_ms`). Screenshot of the field.
  `after_back_wavy`: after Backspace and Ctrl+Z the
  word stays wavy with a menu in “Searching for”, under “Did you mean” “as typed” is
  preselected, and the word is not replaced again when searching either
  (`after_back` per way: `wavy`, `kind`, `chosen`, `not_replaced_again`).
- `search_words_meant` (`type`, `word`, `choose` [word or `as_typed`],
  `expected_field`; optional `similar_to`, `previous_ticks_dropped`,
  `marking`, `no_repeated_replacing`): a choice under “Did you mean” changes field,
  line and similar terms while the menu is open; check marks of the previously chosen
  word are dropped; “as typed” without a mark and without replacing again.
- `search_words_menu` (`type`, `word`; `only_first_meaning`,
  `more_opens_window`, `plus_counts`, `first_open_max_ms`,
  `median_max_ms`): only the first meaning (at most 4 and 2),
  “More terms and meanings …” opens the window, “+n” counts
  “also search for” and checked terms; opening measured for the first time and as a median.
- `did_you_mean` (`search`, `case` `with_results`, `without_results`,
  `result_filters_priority`; `no_notice`, `button`):
  with results no hint (`no_notice`; the word stays wavy in
  field and line); without results “Did you mean” in the empty area, the
  first suggestion as a button (`button`, component `Button`) and “Or choose the words
  individually in the line.” (`EmptyState.set_followup`); a click on the
  button chooses it and searches again; with result filters only their message.
  Only for `case` `without_results`: `after_as_typed` with `choose`
  (word, choice) chooses “as typed” in the menu at the word with one
  click before the search, even if the choice is already preselected (`choice_confirmed`;
  `chosen`). With 0 results
  “Did you mean” still offers the word (`button`); `line_wavy: false`: field
  and line without a wavy line. `after_remembered`: the word is permanently remembered as “as
  typed”; `did_you_mean: false` means no “Did you mean” and no
  wavy line. Both variants use their own term store in the
  test run folder (`terms-meant-you-<variant>.json`). The report adds
  `variant`, `wavy`, `line`, `line_wavy`, `search_request`, `chosen`.
- `operator_undo` (`text`, `word`, `commands` from `Ausschließen (NOT)`,
  `Alternative hinzufügen (OR)`, `Als Phrase`, `Wortanfang (*)`;
  `ctrl_z_one_step`, `ctrl_y`): per command, `text` into the field
  (without history), cursor in `word`, command from the menu of the search field; then
  Ctrl+Z (must give exactly `text`) and Ctrl+Y (must give the text after the
  command again). Report per command `afterwards`, `selection` (for OR the
  placeholder `Begriff`), `ctrl_z`, `ctrl_y`.
- `repetition_1600` (`case` `timeout` or `code_1600`,
  `serials_rise`, `query_id_equal`, `success_after_attempt`):
  `DocumentService.search` with a mocked client and session, without
  waiting time and without the NAS; the first request (for `code_1600` the first
  `success_after_attempt`) fails. Every retry sends `query_serial` + 1
  with the same `query_id`. Report `serials`, `query_ids`, `waits_s`.
- `spellings_variants` (`word` with `contains`, `does_not_contain` or
  `search` with `words`): variants of a word
  or the words of a search text for the variant search
  (`search/name_spellings.py`), without a window and without the NAS.
- `spellings` (`case` from `section`, `requests`, `only_one_word`,
  `double`, `is_searched`, `only_spelling`, `empty_during_variant_search`,
  `empty_without_spelling`, `result_filters`,
  `other_sorting`, `none`, `setting_off`, `only_content`,
  `text_changed`, `no_new_search`, `counting_time_limit`, `error`;
  `type`, `normal`, `variants` as `{Variante: Zahl}`):
  generated dictionary as in plan 0480 and a mocked service that delivers
  `normal` results for the normal search and, per condition on
  `SYNOMDSearchFileName`, the given number of files per variant (no NAS; the
  setting applies only in memory). The case `requests` searches over two mocked
  accounts (`per_account`). Checked depending on the case: `section_first`,
  `section_title`, `section_number`, `line` (part of “Searching for”),
  `line_without`, `result_filters` (`{row: number}`), `result_filters_section`,
  `counting` (footer), `requests_size`, `condition_field`,
  `search_word_of_variant_search` (search for the word with the variants from
  `variants`), `own_query_id`, `start_after_first_page`, `already_normal`,
  `result_filters_meanwhile`, `footer_meanwhile`,
  `selection_stays` (same row selected, at the same position on screen; if
  the whole list fits on screen, as far as possible: `picture_position_limited`),
  `notice` (sentence above the list), `did_you_mean`, `empty_state`, `empty_text`, `tick` and
  `tick_afterwards` with `shown` and `shown_afterwards`, `sections` (with
  `sorting`), `back_relevance`, `requests_variants`, `discarded` (after
  `type_meanwhile`), `more_variant_searches` (after `afterwards`:
  `paging`, `sort`, `result_filters`), `counting_normal` and
  “at least” (after `counting_with_field_raises`), `message` and the reason in the
  log (after `variant_search_raises`). `picture`: screenshot of the window.
  The two cases with an empty main search check for `empty_text_before_first_page`
  the text “Loading results …”. They measure `empty_title_meanwhile`,
  `empty_text_meanwhile` and `did_you_mean_meanwhile` during the
  variant search. After the end, `empty_state` and `empty_text` show whether
  the result list or again the empty message is visible.
- `real_spellings` (`type`, `file`, `normal`, `notice`, `error_1600`,
  `max_ms_after_first_page`, `picture`, `sorting`, `counting_with_field`,
  `main_search_unchanged`, `room_wait_page_max_ms`;
  real path): search and variant searches on the NAS (read-only). `file`
  must be found through the spelling; no error 1600; first section
  at most `max_ms_after_first_page` after the first page. With
  `main_search_unchanged`, first the same search without the variant search (first
  page identical); `counting_with_field`: count with the field given without a
  timeout; waiting time for a slot per page of loading more
  at most `room_wait_page_max_ms`. Report `requests` (word,
  `query_id`, duration, results delivered and accepted), `section_after_ms`,
  `counting`, `footer`. Before the measured run the
  step waits until all requests of the comparison run have ended (jobs with
  `task_start` without `task_finish`, occupied slots), at most 60 s; report
  `comparison_ended_after_ms`, `comparison_open` and, if requests were still
  running, `comparison_reason`. If a page of loading more waits longer than
  100 ms for a slot, `room_holder` names per page the requests that held
  slots during that time (`number`, `kind`, `comparison_run`). For this the
  step wraps `HttpsTransport.request_slot` only for its own duration; the app
  stays unchanged.
- `spellings_content_variants` (`word` with `base_forms`, `contains`,
  `does_not_contain`, `without_dictionary` or `search` with `words`;
  plan 0520): base forms and variants of a word
  (`search/content_spellings.py`) with the generated German dictionary
  (`test_run_vocabulary.fixture` with the words from `SE_WORDS`) or without a
  dictionary; without a window and without the NAS. Variants with spaces are given as a
  phrase in quotation marks. Report `base_forms`, `variants` (count),
  `examples`.
- `spellings_content_acceptance` (`word`, `match`, `accepted`, `kind`):
  accepting a result based on an excerpt; in the plan the
  markers of the NAS are written as «…». Report `kind`, `found_as`.
- `spellings_content` (`case` from `section`, `requests`, `two_words`,
  `two_words_without_fund`, `two_words_b_full`, `lang`, `double`,
  `page_full`, `is_searched`, `only_spelling`, `empty_during_search`,
  `result_filters`, `preview`, `other_sorting`, `none`, `setting_off`,
  `only_name`, `only_content`, `text_changed`, `no_new_search`,
  `new_search_discards`, `counting_without_field`, `search_load_event`,
  `match_doc_id`, `match_catch_up`, `orig_keyword`, `error`,
  `last`): like `spellings` (plan 0490) with a
  generated dictionary and a mocked service, plus requests A and B in the mode
  “content only” (no NAS, settings only in memory). `content`
  (`{Art: Zahl}`) gives, per kind, that many files with a matching excerpt for the
  target word (`zwirbelquast` or `kraftfahrzeughaftpflichtversicherung`; reports write such made-up
  words with an underscore, so that a report backed up on the NAS is not found by the next run);
  `filename` like `variants` in plan 0490; `already_normal` and
  `already_by_name`: that many of them are already results of the normal search or
  of the filename spellings; `content_results` with `content_accepted`: that many results, of which that
  many have a matching excerpt; `in_second_request` and `b_results`: what
  request B delivers; `content_without_snippet` with `match_delivers`:
  results without an excerpt and what fetching the match delivers (`Fehler 605` =
  error); `content_duration_ms`, `content_search_raises`. Checked depending on
  the case: `section_title`, `section_number`, `section_number_text` (e.g.
  “at least 97”), `line`, `section_title_result_filters`, `sublines`,
  `result_filters`, `counting`, `footer_min`, `requests_size`,
  `mode`, `own_query_id`, `start_after_first_page`,
  `after_spellings_filename`, `per_account`, `requests_per_word`,
  `requests_a_min`, `chars_per_request_max`,
  `second_request_contains`, `result_filters_meanwhile`, `selection_stays`,
  `notice`, `did_you_mean`, `empty_state`, `empty_text_meanwhile`,
  `did_you_mean_meanwhile`, `tick`/`shown`, `tick_afterwards`/
  `shown_afterwards`, `match_marked` and `sentence` (preview of the
  result numbered `choose`), `sections` (with `sorting`),
  `back_relevance`, `requests_content`, `discarded`,
  `more_requests_content` (after `afterwards`), `sent_after_new_search`
  (filename and content spelling requests of the old search, after the
  `new_search` started after `after_ms`), `indicate_with_field`, `message` and the reason in the log,
  `acceptance_in_worker` (`last`). Every case checks `ui_stall` against
  `no_stall_over_ms` from its plan step (default 100 ms). Case
  `search_load_event`: exactly one event `search_load` with the `kinds`, without
  search words and paths. Report `search_load_wait_per_kind_ms` and
  `count_start_after_first_page_ms`. Case `match_doc_id`: `doc_id` sent as a
  number, with a mocked transport. Case `orig_keyword`: per kind of request, whether
  `orig_keyword` is sent (`service.sends_history` with the values of the
  call; further pages by paging; kinds that were not triggered with the values
  of their call, report `observed`). `picture`: screenshot of the window.
- `real_spellings_content` (`type`, `files`, `normal`, `notice`,
  `error_1600`, `max_ms_after_first_page`, `picture`, `sorting`,
  `main_search_unchanged`, `room_wait_page_max_ms`,
  `no_stall_over_ms`, `report_duration`; real path): search,
  filename spellings and content spellings on the NAS (read-only). `files` must be found through the
  content spellings; no error 1600; section at most `max_ms_after_first_page`
  after the first page; no `ui_stall` over `no_stall_over_ms`. With
  `main_search_unchanged`, first the same search without spellings (first
  page identical). The first page and every further page loaded wait at most
  `room_wait_page_max_ms` for a slot. Report `requests` per word
  (kind A, B or match, characters, account, results delivered, waiting time,
  duration), `section_after_ms`, `dictionary`, `search_load`,
  `search_load_wait_per_kind_ms`, `count_start_after_first_page_ms`.
- `terms_window` (`word`, `other_edited`, `stays_chosen`):
  “More terms and meanings …” in the menu of the word opens the
  window “Manage similar terms” with the word selected on the right and on the left
  (ignoring upper and lower case; if it is not under
  “Edited”, filter “All”); after `dictionary_changed` and a change
  in the term store it stays selected (`opened`,
  `after_dictionary_changed`, `after_memory`). `other_edited` count as
  edited only in memory; the step writes nothing to the
  remembered terms. Screenshot of the window.
- `spellcheck_setup` (`type`): without finished word lists, preliminary
  suggestions from Hunspell, nothing replaced automatically, hint in the menu.
- `search_filter_chips` (`filter`, `width`): two search filters as chips at the
  window width; words of the line complete, muted part visible or in the
  tooltip of “Searching for:”. Screenshot of the window.
- `search_button_load_more`: the mocked service delivers page by page and holds from the
  second page on: “Cancel” at the top, no line below the search bar,
  footer “Loading more results …”; changed text “Update
  search”; “Cancel” while loading more: “Loading stopped” and
  a button to continue; when finished, no progress and no button; before the first page
  “Search canceled”. Also `fast`: 20 pages without
  a pause (`pages`, `results`, `duration_ms`, `largest_gap_ms` from a
  heartbeat every 2 ms, `repaints` of the list); rule: gap at most
  100 ms, at most one repaint per 100 ms (plus 2). And `paint_ms`:
  median of seven complete repaints of the list with 200 and 2,000
  rows (`zeilen_200`, `zeilen_2000`; 200 instead of 20, because
  with 20 the visible area is not full); rule: 2,000 at most the value for 200
  plus 10 ms. The measurement itself does not count as a stall (`test_run_work`).
  `count_text_during`: the mocked service holds the count;
  while it is running, the summary shows “Universal Search:
  counting …” (not “file count unknown”), then the number (`counting`).
- `saved_search_text` (`type`): “Recently searched” and a saved search
  contain the text of the field (what was meant) including additions.

`did_you_mean` also has `button_highlighted` (button with
`primary=True`) and `picture_before_click`: the screenshot without results is taken
before the click (`meant-you-without_results-before-click`).

“Use as typed” (module `test_run_as_typed.py`, plan 0481;
with results no banner). Only a word that was replaced automatically in this
search and is still replaced in the field when the search starts is
checked: after the first page, two searches per word with `size=1` and
their own `query_id` (typed word, correction), at most three words. An offer appears only
if the typed word finds something and the correction does not. `as_typed_offer` and
`as_typed_protection` run like plan 0480 with a generated dictionary; the
mocked service delivers for a search if one of its words is in `delivers`,
and records probes (`size=1`) with `query_id` and time. The step writes own words
and remembered terms only to a file in the
test run folder (`terms-<Fall>.json`), never to the user's term store. Every
step is red for a `ui_stall` over 100 ms.

- `as_typed_offer` (`case`, `type`, `delivers`, `does_not_deliver`; per case
  the values of the plan). Report: `probes`, `probes_size`, `query_ids`,
  `own_query_id`, `duration_ms`, `result` (log of the probes:
  `offer`, `no_offer`, `probe_error`, `text_changed`, `new_search`,
  `canceled`), `offers`, `line`, `log`. Cases:
  - `offer`: the line “Searching for” shows the replaced word as `typo` with
    “+1” and the sentence as a tooltip; field still dotted; no banner and
    no hint above the list (`band`, `notice`); the word does not count for
    “Did you mean” in the empty area (`did_you_mean`); in the menu at the word first the sentence, under
    “Did you mean” “finds nothing” and “finds files”, directly below “Use
    as typed” (`menu`, `menu_subheadings`);
    `start_after_first_page_ms` (probes after the first page). Screenshots
    `as-typed-line`, `as-typed-menu`.
  - `click` (`way` `menu`): the field becomes the typed word without a mark, the word
    is in the own words, new search without an offer; typed again it is
    not replaced and not wavy (`field_again`, `wavy_again`).
  - `both_deliver`, `typed_empty`: two probes, no offer.
  - `without_results` (`include_off`, `way` `empty_area`): deselect “also search
    for ‘…’” in the menu; the new search delivers nothing; in the empty
    area the sentence and the highlighted button “Use as typed”
    (`sentence`, `button`, `button_highlighted`), line still `typo`; click as
    in the menu. Screenshot `as-typed-without-results`.
  - `self_chosen` (`choose` [word, choice]): chosen by the user under “Did you mean”,
    no probes.
  - `probe_error` (`probe_raises`): a probe fails; no offer, no
    message, reason `probe_error` in the log.
  - `text_changed` (`probe_duration_ms`, `type_meanwhile`): the text changes
    during the probes; result discarded.
  - `result_filters_priority`: the mocked service always delivers three results for the normal
    search; a result filter empties the list; only its
    message, no follow-up offer.
  - `no_new_probes` (`afterwards` from `paging`, `sort`,
    `result_filters`): no further probes afterwards (`more_probes`).
    With `without_probes: true` (only in this case) the same
    sequence with the same mocked service and the same pages, but probes
    off (`typed_probes_enabled` in `search_typed.py`, then the old value):
    no offer expected and none checked (with `offer: false` red if
    one appears after all), `probes` 0; `ui_stall` over 100 ms red as usual.
    Report as without the switch (`ui_stall_ms`, `pages`, `probes`), plus
    `without_probes`. Purpose: a comparison of whether a stall while loading more comes from the
    probes.
- `as_typed_protection` (`way` `selection_remember`, `not_as_error`,
  `offer`, `only_as_typed`; `type`, `restart`, `replaced`, `wavy`):
  follow the way in the menu, then restart (term store read again from disk,
  search states empty) and type once more. Report `field`, `line`,
  `wavy`, `search_request`, `own_words`. Protected means: not replaced,
  not wavy, field, line and search request only what was typed; “as typed”
  without remembering it applies only to this search (replaced again afterwards). Screenshot of the
  search bar.
- `real_as_typed` (`word`, `correction_simulated`, `offer`, `error_1600`,
  `main_search_unchanged`, `offer_max_ms`): real accounts,
  read-only. The step sets up the replacement (the field shows `correction_simulated`,
  `word` was typed, “also search for” on) and searches; the probes go to the NAS.
  With `main_search_unchanged`, first the same search without probes; the first
  page must be identical (`main_search_equal`). Report: `query_id` of the
  normal search, per probe `kind`, `query_id`, `duration_ms`, `delivers`,
  `error`; `offer_after_ms` (first page to the result of the probes),
  `error_1600` (retries and errors with code 1600 in the run with
  probes, from its normal search and from the probes; judged with
  `error_1600: false`), `error_1600_comparison` (the same for the
  comparison run without probes, including what its jobs still report after its
  end; not judged), `room_wait_ms` (event
  `nas_slot_wait` in the run with probes: waiting time for one of the four slots per
  NAS), `room_wait_pages_ms` (per page of loading more, job
  `fetch`, whose waiting time falls into the time of the probes: `request`,
  `wait_ms`, sum if there are several waiting times),
  `room_wait_page_max_ms` (largest value of these; red above
  `room_wait_limit_ms` = 500), `requests`.

Module `test_run_round_0460g.py`:

- `word_line_empty`: clears the search field and
  measures “Searching for:” and “nothing entered yet” in the main window:
  same top edge (`top_edge`), no wrapping (`wrap`), empty text not
  cut off (`empty_text_width`: width, required width), line one text line
  high (`line_height`).
- `history_while_typing`: clear the field, click into it (opens the
  list of earlier searches, `empty_clicked_open`), type “rech”; while the
  list is open, into the list as under Windows. Red if the list is open after a key
  (`open_after_key`) or in the 2.5 s after it (`open_while_wait_ms`,
  result of the spelling check). Arrow down still opens it
  (`arrow_opens`). Cause of the earlier bug: Qt itself calls
  `completer.complete()` after every key press, after `textEdited`; the list filled by the
  click opened again. Without history (setting off),
  click and arrow are not required.
- `word_menu_before_search`: generated dictionary, the search service only
  counts. Type “Rechung”, open the menu of the word with a click, choose
  “Rechnung” under “Did you mean” with Enter (closes): no search job, field “Rechnung”
  (already replaced), line “Rechnung” (`before_search`). Then Enter in the field: one
  search (`enter`); then the menu again, “Rechung · as typed” with Enter: exactly
  one search on closing (`after_search_while_close`). The last search run by the
  window is set aside for the step and restored afterwards.
  The step first waits for the end of a
  previous search and after that only for its own search job (not for
  counting or photos). The mocked search service never passes search, count, photo
  and preview calls on to the NAS (`locked_nas_calls`,
  `counting` “unavailable”); search over further accounts and photo search are
  off for the step. An earlier version counted on the real NAS because the mocked
  service passed on every name.
- `search_button_running_search`: mocked
  search service that keeps every search open (no request to the NAS). Case
  “unchanged”: search running, same text → button “Cancel”, the click
  cancels, no new job (`unchanged`). Case “changed”: search running,
  other text typed → button “Search” or “Update search”/“Search
  again”, the click starts the new search like Enter (`changed`:
  `ran_while_click`, `searched`). Empty or incomplete text cannot
  start a new search; then “Cancel” stays.
- `network_restart`: window
  “Network shares” with generated connections; nothing is
  connected or removed in Windows. “docker” (W:, not connected after the restart):
  “In Windows: not connected (W:)”, button “Connect”, “Remove W: …”,
  no yellow message, no “Change address …”, checkbox “Connect when the app
  starts” enabled; clicked twice, it saves and deletes share and
  drive per account (`box_saved`). A click on “Connect” fails
  artificially (error 53): “not reachable (W:)”, detail “Connecting at HH:MM
  failed: network path not found”, yellow message “Windows
  cannot reach …”, “Change address …” visible; the connection uses the user and
  no password (`connect_calls`). “login” (L:) fails
  artificially with 1326 → “In Windows: not connected (L:) · sign-in needed”,
  no yellow message, no “Change address …” (`sign_in_needed`). “music” (mapped, without a drive):
  checkbox checked and disabled with the hint “Used as a storage location
  (/music) …”, “Remove …”, “In the app: mapped (/music)”. A share
  with 60 characters without a drive: “In Windows: not connected” without parentheses.
  Red if a path appears in a button or state, and if buttons are cut
  off at the minimum size (`min_size`).
- `storage_locations_sign_ins`: Storage locations
  page with generated sign-ins that are not connected. Expected:
  `\\nas…` “unknown”, “W:, Z:”, “not connected · 1 of 2 at start”
  (W: checked) and `\\192.0.2.20` with four drives “none at
  start”; four columns, row height 32 (`row_height`). For each selected row the
  buttons below (`buttons`): Drive Client “Connect” and “Sign out …”
  disabled; for a sign-in that is not connected both enabled; none highlighted.
  A click on “Connect” calls the generated backend without a prompt for W: and Z:,
  with the user and password of the account (`connect`). Without a
  password in the keyring: first ask Windows without user and
  password; if it refuses, the message “Windows has no saved credentials for
  <Server>, and the app has no saved password for <Konto>. Connect the share once in Explorer with
  ‘Remember my credentials’ or choose ‘Remember password’ in the app.”
  (`without_password`);
  if Windows has credentials, connected without a message
  (`windows_credentials`). The step opens the page before
  filling it (like the app) and is red if “Account” or “State” are shortened
  (`shortened`). The step registers the settings window
  (modal) as its own window (`surface_dialogs`), closes it at the end and
  waits until it is gone (`closed` in ms); so does `network_restart`. Check status of a mapping over a drive that is not
  connected: “Z: not connected” (`check_status`).
- `network_program_start`: the start
  connects with the user and password of the account from the
  keyring (without a password silently `without_password`, no call); a
  Synology Drive target on the drive (`Q:\Drive`)
  and a UNC target through another name of the same NAS (IP) also count as “mapped”. The event
  with `phase` “end” additionally gives `checked`, `not_connected` and
  `mappings` (report: `checked`, `not_connected`, `mappings`). Error 1326 means “sign-in needed”, 53 “not
  reachable”. Without a password in the app
  the start connects without user and password, not interactively, with the
  credentials saved in Windows (`route` “windows”, otherwise “app”); only
  when Windows refuses does `without_password` apply (K: refuses, S: has
  credentials, `ways`). Under Windows the summary of
  “Connect when the app starts” for this start (`start`: count, result,
  per connection drive, result, code, duration; waits up to 30 s). Then
  rules with generated connections (`generated`): checked and mapped
  ones that are not connected are connected, connected and unselected ones are not,
  a missing password is skipped silently (`without_password`), a failure
  remembers “not reachable”; one `share_autoconnect` event per connection
  and one with `phase` “end”.

`terms_unchanged` (last step of the plans 0400, 0430, 0440)
compares the user's term store (own words, edited terms,
remembered selections) with the state at the start of the test run. Whatever a
step added is removed and reported as an error; the report
gives only counts, no words.

`share_diagnosis` creates invented error entries with path,
share, file, host, address, email and quoted search text, opens
Settings → Diagnosis and clicks “Share diagnosis”: the text in the
clipboard starts with the app version, contains none of these values and
no user name of the device, but the placeholders `[path]`, `[file]`,
`[host]`, `[address]`, `[e-mail]` and `[text]`. Then with “Share in full”:
the path is included, and the option is off again afterwards. The clipboard
and the error list are restored; the report gives only counts
(`diagnosis_cleaned_leaks`, `diagnosis_placeholders_missing`) and booleans.

`storage_locations_account_switch` creates a mapping under account B, switches to
A, reloads the settings and switches back: the mapping is there and
unsaved; the footer shows “Unsaved: account B (1 mapping)”,
saving writes both accounts, canceling discards all drafts.

`smb_owner` checks with generated services how an
SMB sign-in is assigned to an account: `\\name\home` is compared with the
File Station contents of `/home` of every account of the same NAS; a
Windows user such as “MicrosoftAccount\x” does not matter; without an unambiguous
match the owner stays unknown and nothing is blocked.

`network_share_account` checks with a generated Windows backend: connecting with
the user and password of the account, on error 1219 through a free name of
the same NAS with a hint, otherwise the message “Windows allows only one
sign-in per server name …”; a connection of another account appears in the
folder tree as “connected as <Benutzer>”. The real Windows connection remains a
manual check. The step `dialog` additionally reports `account` (line “Account:”).

`map_view` always starts in the list view (`start_view` in the
report); starting in the map view is covered by `map_start`.
In addition: map menu (`map_menu`), ⋯ opens
the native menu, a click on a single photo filters the list to this photo
(chip “Map photo: <Dateiname>”).

`spellcheck_settings` checks the saved setting and
the two place actions with synthetic coordinates.

`manage_nas` checks the assistant, the removal of a NAS and
the protection of the last NAS in its own temporary configuration.

## Interface language (plan 0650)

In the plan header `language` can be set to `de`, `en` or `pseudo`. The default is `de`.
The consent shown beforehand follows the normal app language. A plan with only the three
following actions needs no NAS session once consent has been given explicitly.

| Action | Parameters | Measured values and acceptance |
| --- | --- | --- |
| `language_check` | `window` is `test_run_consent`, `about`, `preview`, `main_window`, `ocr`, `filter_bar`, `search_conditions`, `pdf_check`, `network_dialogs`, `setup`, `settings`, `settings_accounts` or `rest_b` | Opens the window in the pseudo language and reports `texts`, `texts_without_brackets`, `clipped_without_tooltip` and `outside`. All three lists of objections must be empty. Elements inside a scroll viewport that extend beyond the window edge are counted separately under `outside_in_scroll_areas`. |
| `text_comparison` | the same values for `window` | Opens the window in German. For the dialogs `texts_0440` is the reference, including window titles. The version number in the About dialog follows the tested version. For the preview and the main window the test run compares the states with `texts_reference` from `tests/fixtures/texts_de/`. `unchanged` must be true. The main window uses a demo service with invented results and temporary settings. For `ocr` the reference is `tests/fixtures/texts_de/ocr.json`, for `filter_bar` `tests/fixtures/texts_de/filter_bar.json`, for `search_conditions` `tests/fixtures/texts_de/search_conditions.json`, for `pdf_check` `tests/fixtures/texts_de/pdf_audit.json`, for `network_dialogs` `tests/fixtures/texts_de/network_dialogs.json`, for `setup` `tests/fixtures/texts_de/setup.json`, for `settings` `tests/fixtures/texts_de/settings.json`, for `settings_accounts` `tests/fixtures/texts_de/settings_accounts.json`, for `rest_b` `tests/fixtures/texts_de/rest_b.json`. |
| `language_restart` | optional `language` with `en` (default), `de` or `auto` | Starts a separate demo process with temporary settings and search history switched off. Clicks “Restart now” and, after the process change, checks `before` and `after` with window geometry, entered text, executed query and number of results. Reports `language`, `loaded` and `restored`. |
| `language_menu` | none | Reads Help › Language / Sprache in the open window (`name`, `entries`, `checked`), clicks a language that would restart the app and answers the question with “Cancel”. The check mark and the saved settings must stay as they were (`checked_after_cancel`, `nothing_saved`). |

All text snapshots (`text_comparison` and `language_check` for every window) run in the
shared frame `isolated()` from `document_search/snapshot_isolation.py`: profile and
program folders and `PATH` point to an empty temporary folder, program folders and the
invented Windows program paths of the snapshots are not readable, the store for column widths and
splitter sizes and the store of earlier versions (under Windows the registry) are empty files,
network and registry are blocked, diagnostic events go to a temporary log. Numbers
use the format of the references (“C”), not the regional format of the computer. New jobs of the
snapshot windows are not reported to the test run, so their (invented) errors do not appear under
`exceptions` or `interface_errors`; the searches of a snapshot have their own load report
(`search_load`), which is not written anywhere. A computer with saved settings, installed
programs and dictionaries thus delivers the same texts as an empty CI computer; afterwards everything is as
before. `language_check` measures only once the geometry of the window no longer changes, and gives
the measuring branch (`branch`) and the required size (`needed_width`, `needed_height`) in `text_geometry`.
`tests/test_snapshot_isolation.py` (with `_2` and `_3`) checks every snapshot with an empty and with an invented
full profile next to a used main window, the case with the full profile in a
running event loop as in the test run; `tests/test_snapshot_desktop.py` measures the filter bar, search conditions and
main window under Windows with the real platform plugin.

For `ocr` the test run builds the following offscreen with invented data: the OCR confirmation
before the start (with and without protected, unreadable and differing files,
forms, attachments, password), “Manage OCR language models” (installed,
missing, download running, error, empty selection, packages), the filing, the
language selection and “Unfinished OCR”. It captures the messages from
`document_search/ocr` for progress, errors, time limit, missing programs,
program check, and language and model states. Paths, language codes,
program names and numbers of the invented data stay without pseudo brackets.

For `filter_bar` the test run starts the main window offscreen on the
demo service with invented results (file types, NAS folders, result sources,
owners, recycle bin) and temporary settings. Captured are the
sidebar “Result filters” before the first search, without results, with results,
with collapsed and expanded sections, with a search field in a facet,
with several accounts, with a selection in several facets, with filters without results
and after “Reset”; the chips of the active result filters above the list; the
search filter chips single, highlighted, with a warning, unchecked, with overflow and
expanded; the filter picker with a synonym and without a match, and the context menus
of a facet, a chip and an OR group. Context menus are built without
`exec()`; the snapshot opens no modal window. The texts of the
search conditions in the chips and their hints, the field names of the
filter picker, the section “Photos” and the tooltip for expanding a
NAS folder are covered elsewhere and stay excluded in the pseudo
language. Invented values such as extensions, folders, owners and numbers stay
without pseudo brackets. Before each capture the snapshot waits until no
filter change, typed extension or facet count is pending.

For `search_conditions` the test run builds “All search filters” offscreen with invented values and
without the NAS: empty, with conditions of every field kind
(date, period, “in the last N days”, size, Synology category,
extensions, owner, text, number, duration, aperture, OR group, excluded
OR group, result type, flags), with the comparison menus of every
field kind including saved and technical comparisons, with
highlighted conditions, after “Form OR group” and “Undo”, with
expanded search logic, in the view “Synology code”, with invalid
input and its message, with contradictory conditions, with incomplete
input and at the limit of 64 conditions. Added to this are the dialog
“Search filter” for single field kinds, “Manage similar terms” with and
without suggestions and without a match, the selection of similar terms in the
sidebar (with meanings, translation, reserve, exclusion, unknown
word, invalid input, dictionary question and switched off), “My searches”
empty and filled with history, the confirmations for deleting, remembering and clearing,
“Save search” with a taken and an empty name, and the search help.
Messages are recorded instead of shown; the snapshot registers the other windows
with the test run step. The snapshot writes no `failure` diagnostic
events. Invented values such as names, extensions and numbers stay without
pseudo brackets.

For `pdf_check` the test run opens “PDF check and OCR” offscreen with
temporary settings, a temporary check cache and small generated PDFs. It
captures the empty dialog, the folder selection, a running check with
progress, canceling, the results with all result kinds, hints and
protection kinds, the filters and their menus, “No results”, the context menus of the
result list, the confirmation “Check thoroughly”, the preview of a page with
the page list, step 3 with OCR in the app and with an external program (other
program and ABBYY task), handoff and filing with success and with an error, the
return list in all states and the OCR results of a run. The
worker threads (check, selection check, OCR, recovery, replacement,
trial recognition) run without their own thread and with replaced dependencies; their
messages, the reasons of the PDF analysis, protection and hint labels, and
titles and file filters of the file dialogs are under `messages_*`. Synthetic
errors do not reach the diagnostic log. Modal windows of the snapshot belong
to the test run step. Paths, filenames, program names, date, time,
file sizes and numbers of the invented data stay without pseudo brackets.

For `network_dialogs` the test run opens “Network shares”, “Add storage
location” (also for editing), “Choose NAS folder” (also as “Set up network
shares”) and “Check NAS” offscreen with invented accounts, shares,
Windows connections and addresses from the documentation networks. It captures the
network shares while reading, empty, found with and without a drive, with all
access rights, remembered and after a failed connection (not reachable,
sign-in needed, other error), with errors (NAS not found, open
files, invalid address, server name in use, missing password), with a
public address, address question, sign-in of another account and after
connecting and removing; the mapping with a suggestion from Synology Drive, a
valid, unreachable and incomplete path, conflict with an
existing target, network share without and with a connection, connecting with
a hint and an error, linked Drive Client and without a check; the NAS folder tree
while loading, with subfolders, empty folders, limit and loading error, and the
setup of network shares with existing mappings; “Check NAS” with
all traffic light values, hints on the check state and the errors of the check run; plus
the folder selection of the filter bar. Tasks run through an invented
controller in the GUI thread; confirmations, menus, field and file dialogs are
recorded instead of shown, message windows under `*_prompt_*`, titles and
warnings of the file dialogs under `messages_mapping`. Window sizes and
splitter positions are in temporary settings. Neither the NAS nor
a Windows path is read; synthetic errors do not reach the diagnostic
log. Modal windows of the snapshot belong to the test run step. Paths,
computer names, addresses, drive letters and account names of the invented data
stay without pseudo brackets.

For `setup` the test run builds the setup assistant offscreen with a demo main window,
temporary settings and invented values: every
page, the connection during the check, reachable, failed and without an
address, the sign-in during the check, failed, with the
two-factor prompt including a wrong code, and signed in, the access ways of the
accounts with an error, the programs with an available update, and the summary
finished and with program setup running. Added to this are the setup
overview (state, checked, check failed, every step), the
sign-in dialog, footer and confirmations of the settings window (unsaved,
invalid, question with three buttons before a program action), the programs page
with updates and links, the program paths, the program table and the
program management with installed, missing, outdated, faulty and
running programs, the update banner at start, the cache empty,
filled, with a selection, with files not deleted and the confirmation for clearing,
and the ABBYY processing tasks without and with tasks. Under
`tool_messages` are states and messages of the program check, installation,
update and uninstallation, the confirmations before installation and
uninstallation, and the summary of the program setup. The
program states come from the real checks with invented answers for
commands, registry and release sources; results of the worker threads go to the
controller without a thread. No program, no network and no NAS is reached;
synthetic errors do not reach the diagnostic log. Modal windows are
recorded instead of shown, the others belong to the test run step.
Pages covered by other windows (storage locations, sign-in fields) are not captured
again in the follow-up states. Paths, program and product names, versions, date,
time and numbers of the invented data stay without pseudo brackets.

For `settings` the test run builds the settings window offscreen with a demo main window,
temporary settings and invented values: the
navigation as a page list and as a compact selection with all entries, the
pages General, Connection, Search, Photos, Files and downloads,
Document processing, Programs and updates, and Diagnosis and development with
default values and changed values. Added to this are the session connected, with
keeping it open switched off and without DSM, the dictionaries not loaded, ready,
from LibreOffice, outdated, loading, being checked and with an error (search page and
dictionary rows of the program table), every OCR engine and every preset
for OCR jobs, a PC with one core and a measured duration, the stock of
PDF checks filled and not checkable with the confirmation for clearing, the
program paths with an open, a checked and a failed draft, the diagnosis with an
empty and a filled error list including the shared report, and an invalid value
with a message. Titles and file filters of the file dialogs are under `filedialogs`,
message windows under `dialog`. Background jobs run without a thread with
invented answers, timers are stopped, and processor, memory,
browser and time are fixed. Numbers use the C locale, paths are unshortened with
`/`, and the Hunspell row of the dictionaries (bundled under Windows, system under
Linux) is missing in the snapshot; this way the reference is valid on every system. The pages Accounts and Storage locations as well as the NAS list and
sign-in of the connection page belong to `settings_accounts` and appear
only as a navigation entry. No program, no network and no NAS is
reached; synthetic errors do not reach the diagnostic log. Modal
windows are recorded instead of shown, the others belong to the
test run step. Paths, program, product and language names, versions, date,
time and numbers of the invented data stay without pseudo brackets.

For `settings_accounts` the test run builds the pages
“Accounts”, “Connection” and “Storage locations” of the settings window offscreen with a
demo main window, temporary settings and invented accounts: the
account list empty and with three accounts (expired session, deactivated account,
password saved, not saved and not readable, hints for
unsaved settings, a failed action and a duplicate account), the
assistant “Add NAS account” per step with valid and missing
entries, recognized and unrecognized web addresses, a failed sign-in and
the two-factor field, the NAS page (reachable, being checked, not reachable, without
account management, only one NAS), the saved and orphaned sign-ins
including confirmations and the cleanup of old lab sign-ins, the storage locations
with local and network mappings, every check result, the steps while reading
the NAS folders, errors, Windows sign-ins with their buttons and confirmations,
the account line with its menu and the legend of the storage icons. Background tasks
are answered with invented answers in the GUI thread; neither the NAS nor the network,
the Windows Credential Manager or Windows connections are reached;
synthetic errors do not reach the diagnostic log. Modal windows are
recorded instead of shown, the others belong to the test run step. The
section “Applies to all NAS and accounts” of the connection page belongs to `settings`
and is not captured; its texts in the captured sections do not count as a
missing translation. Addresses, account and folder names, paths, date and time
of the invented data stay without pseudo brackets.

For `rest_b` the test run builds the remaining windows offscreen
with invented values: the file actions (unreadable result,
check of the access way, duplicate job, too many jobs, confirmations for
loading over the network, over the network share and with a full cache with
File Station, canceling and opening, copy from the cache, preview and
download limit, missing access way, folder local or in File Station, download
with “Show in folder”), the photo map in a demo main window (without WebView2,
without Qt Quick, loading, error while loading, separate window, list without matching
results) including the hints in the map (with and without places, selection outside
or without a place), the photo filters and the places with and without a search field, the
keyboard shortcuts, the license information with and without a dictionary, the delayed
dialog while loading and after an error, the splash screen per step, after an
update and with settings taken over, the availability selection with
changed results, and the status line when closing the main window.
Tasks run in the GUI thread with invented answers, programs are not
started, downloads are not written, network and NAS are not reached; synthetic
errors do not reach the diagnostic log. Confirmations are recorded instead of
shown, the other windows belong to the test run step. Filenames of the
license texts, place names, paths, program and product names, versions and numbers
stay without pseudo brackets.

The window sample for the consent shows its own dialog. The start dialog of the test run
must still be confirmed in person on the screen. For the start time, `real_start` in
plan 0500c remains responsible.

## Plans without the NAS in CI

Plans whose steps need no NAS (`language_check`, `text_comparison`,
`language_restart`, `paint`) run on every pull request in the CI job
`test-run-windows` on a Windows computer. Errors thus show up in CI and not
only on the owner's computer.

**Adding a plan:** enter the filename of the plan from `tests/fixtures/test_plans/` as
its own line in `tests/fixtures/test_plans/ci-plans.txt`; `#` starts a
comment. A plan with a NAS step is rejected before anything starts
(`tests/test_test_plans_ci.py` checks the list under Linux too). Like
the plans, the list belongs to the lead.

**Sequence:** `tests/test_test_plans_ci.py` starts a separate process per plan and scaling
with `QT_QPA_PLATFORM=windows` and `QT_SCALE_FACTOR` 1, 1.25 and 1.5. In it,
`run_plan` from `document_search/test_run_inprocess.py` runs the plan through the same runner
as `start.cmd --test-run`, with `DemoService`. Profile, settings and layout store
are in a temporary folder as with `isolated()`; network and registry are
blocked. `run_plan` exists only for tests: no switch, no environment variable. The
consent of `--test-run` still applies unchanged.

The test fails if a step has a non-empty field `error`, a step is missing in the
report or the run does not start. The message names plan, scaling, step and
error. Under Linux and without `QT_QPA_PLATFORM=windows` (such as in the job `test`, which runs
offscreen) it is skipped. Locally under Windows:

```powershell
$env:QT_QPA_PLATFORM = 'windows'; $env:SDS_TEST_PATTERN = 'test_test_plans_ci.py'
python scripts/run_tests.py
```

Afterwards use a new PowerShell window or delete both variables, otherwise they stay in effect
for later starts.

**Report:** per run `build/test-run-reports/<plan>/scale-<scale>/` with
`report.json`, `diagnostics.log` and `probe.log` (output of the process). In CI the
job always uploads these folders, even on success, as the artifact `test-run-reports`
(kept for 14 days; Actions run → “Artifacts”). All values in them are invented.

**Deviations in CI:** if a step behaves differently in CI than on the computer (missing fonts,
other desktop), the check is not loosened. The step goes with a reason into
`EXCEPTIONS` in `tests/test_test_plans_ci.py` (plan, scaling or `*`, step number),
the cause into the PR description. The test names steps of an exception that pass again
in the log (“remove them from EXCEPTIONS”).

Current state: the Windows runner has a screen of 1024 × 768 pixels (at 125 %
819 × 576 logical pixels available, at 150 % 683 × 480); `Set-DisplayResolution` does not change that. The
windows of the text snapshots are up to 1400 × 850 in size; Qt shrinks them to the screen. For this reason
the exception list contains, for plan 0650 at 125 % and 150 %, the windows with a narrow layout or with wrapped or
shortened texts, and at all scalings `language_restart` (the
restored window does not fit into the available height and moves up). At 100 %
all window steps pass.

## Splash screen and start measurement (plan 0500c)

The splash screen is its own process (`main.py --splash -`) with
`kit.StartScreen`. It reads text lines from its standard input (protocol in
`document_search/splash.py`) and ends on `done`, when the channel closes
or when the process from the last `pid` line is no longer running. The test run
does not start a splash screen itself; the action `splash` starts it on purpose, keeps
its own end of the channel open and uses it to query the state
(`state`, `image`). Except for `stall`, a real
`main.py --measure-start` runs alongside with an empty settings folder in a temp folder
(no request to the NAS, no trace in the user's own settings). With
`--measure-start`, `main.py` ends directly after `window.show()` and reports
`done_at`, the duration per step and `app_ready` as a JSON line.
The first line is `{"pid": …}` with its own process number:
under Windows the `python.exe` of the virtual environment starts the real
Python as a separate process; the test run compares and ends that one.
The channel carries keys (`step load`, `step settings take_over`);
the splash screen shows them in its interface language and shows texts from older senders
unchanged. Besides the texts (`steps`), its state in the report holds the keys
(`key`, `key_history`). Splash screen and test run can run in
different languages; therefore the keys are compared. The
German step texts of the test plans (`steps`, `steps_begin_with`)
are translated into keys by `test_run_splash.step_keys`.

- `splash`, `case: sequence`: steps from `main.py` as from the bootstrap
  (channel through an environment variable). Checks the steps `steps` in
  order, 460 × 250 px, and closing at most
  `closes_when_done_ms` after `done`; `picture: true` puts state A
  (`NN-splash-a.png`, only the splash screen) into the report.
- `case: main_process_ends`: `main.py` is ended during “Loading program parts …”;
  the channel of the test run stays open, and the splash screen must end through
  the PID within `closes_after_ms`.
- `case: stall`: the test run itself is the main process, with the
  heartbeat thread from `main.py`. The main thread stands still for `standstill_s`
  seconds in one place (`splash_standstill`); shortly before the end
  the splash screen must show state D (`state: no_response`, screenshot
  `NN-splash-d.png` with `picture: true`), then the hint disappears with
  the next heartbeat.
- `case: dialog_before`: taking over old data fails (broken
  `pdf-audit.sqlite` in the temp folder); `main.py` closes the splash screen before
  the dialog and reports `splash_closed` (`closed_before_dialog`).
- `case: update_lang`: real bootstrap with `--update`
  (`python -m document_search.test_run_update_lang`); the update step does not call
  git but waits `update_duration_s` seconds (without network, without
  changing the checkout). Meanwhile the bootstrap sends `alive` every
  second; expected are no “No response” (`no_response:
  false`), “Loading update …” visible and the steps starting with
  `steps_begin_with`. Without a virtual environment in the checkout (development)
  the running Python counts as the environment (`position.environment: simulated`).
- `real_start` copies the user's own settings folder without logs,
  cache, browser profiles and map tiles into a temp folder and
  starts `main.py --measure-start` alternately without (`--no-splash`) and
  with the splash screen, `repetitions` times each. Measured is the time from process start to
  `window.show()`; median per kind, extra cost at most
  `extra_cost_splash_max_ms`. `app_ready: true` requires
  `imports_ms`, `build_ms`, `elapsed_ms` and `splash` in `app_ready`.
  Without sign-in, checks and saving; the temp folder is deleted.

Diagnosis: `app_ready` (directly after `window.show()`: `imports_ms`,
`build_ms`, `elapsed_ms`, `splash`, when started through the bootstrap
`bootstrap_ms`) and `search_ready` (`elapsed_ms`, as soon as the sign-in is
confirmed), at most two events per start. Heartbeats and
step messages do not go into the log.

## Loading and memory (plan 0530)

Implementation `document_search/test_run_loading.py`, validation `test_run_validation.py`
(`validate_loading`). `loading` works with a mocked search service (`LoadingSearch`):
invented results page by page, no request to the NAS; load step (`load_step`) and
memory limit (`result_memory_mb`) apply only in memory and are reset afterwards
(as are search text, sorting and window size). The search is for “rechnung”. Drive (`drive_results`)
runs through the real page loop `DriveApi.search_pages` (500 per page) with the real
retry `DriveRetry`. `picture`: screenshot of the main window or the settings window.

- `loading` with `case`:
  - `load_step_setting` (`rows_performance`, `no_longer`, `load_step_default`):
    rows of the section “Performance” under Settings › Search (without saving),
    removed labels nowhere in the window, default of `Config().load_step`.
    The settings window is registered with the test run; the step closes it itself
    and waits until it is deleted (so does `memory_setting`).
  - `load_step` (`load_step`, `results`, `loaded`, `pages`, `footer`, `buttons`,
    `click`, `same_query_id`, `terms`, `term_started`, `loaded_afterwards`,
    `accounts`, `drive_results`, `drive_loaded`): `pages` are the requested
    page sizes in their order; `footer` the state on the right of the footer;
    `buttons` the visible buttons (“Next N”, “Load all”, “Try again”).
    With `click` and without `loaded_afterwards`, `loaded` stands for the state after the click
    (before it exactly `load_step`). `same_query_id`: the main search asks before and after
    the click with the same `query_id` and a rising `query_serial` and continues at the
    load step. `terms` (`{term: results}`) starts the similar term
    after the main search (`search_related_term`); `term_started`: the term is
    started within the step but not finished. `accounts` (`{name: results}`) searches over
    mocked accounts (`AccountSearch`). `drive_loaded`: Drive rows independent of the
    load step.
  - `cancel` (`load_step`, `results`, `cancel_after` or `error_temporary`,
    `footer`, `buttons`): the service holds the page from `cancel_after` on, then
    “Cancel”; `error_temporary` (`Code 1600`) makes the second page fail.
  - `no_scroll` (`scroll_to_end`, `loaded`): scrolling to the end of the list requests
    nothing more (report `new_requests`).
  - `sort_partial` (`sorting`, `notice`, `loaded`): hint above the list
    as text without link markup (`null` = no hint); sorting requests nothing more.
  - `memory_setting` (`memory_mb`, `standard_mb`, `display`,
    `input_mb`, `display_afterwards`): `ocr/capacity.specs()` returns
    `memory_mb` for the step; checked are the default, “enough for about N results”, the
    display after typing and the value taken over.
  - `memory_limit` (`result_memory_mb`, `snippets_per_result`, `loaded_max`,
    `footer`, `buttons`, `drive_results`, `drive_loaded_max`): loading stops at
    the limit; Drive reports “memory limit reached”. Report `estimated_bytes`,
    `limit_bytes`.
  - `end_nas` (`page_fails_from`, `error`, `repetitions`, `footer`, `buttons`
    or `drive_results`, `drive_fails_from`, `drive_footer`,
    `drive_repetitions`): the service delivers up to that point, then every
    page fails. The retry of Universal Search (2, 5, 10 s) is in the real service and
    is not run through here (`repetitions` goes into the report as `repetitions_in_service`);
    checked is that the app asks exactly once at that point
    (`requests_at_the_position`). Drive with the real retry (`drive_repetitions`).
  - `migration` (`old`, `new`, `not_taken_over`): `Config.from_settings(old)`.
  - `cancellation_connection` (`request_duration_ms`, `cancel_after_ms`,
    `back_max_ms`, `result`, `room_free` or `close`,
    `ended_max_ms`, `killed`): local server (127.0.0.1) that accepts
    and never answers; the request goes through `HttpsTransport`. Without `close` the
    cancel signal is set after `cancel_after_ms` (report `back_ms`, result,
    free slot). With `close`, `CloseCoordinator` runs with a substitute window
    (the test run window stays open); measured until ready to close; hard
    termination is only recorded. Caution: `abort_reads` closes all open
    read accesses of the process here. Report `steps` (closing steps with their outcome);
    required are `result` `UserCancelled` and no failed step.
    Handshake and reading wait in slices of 50 ms and check the
    cancel signal in between (`api/transport.py` `_sliced`), because `shutdown` does not wake the
    waiting thread under Windows.
  - `footer_narrow` (`window_width`, `buttons_visible`, `overlap`): window
    at `window_width`, after the load step no overlap of the footer parts,
    buttons complete, nothing outside on the right. Report `footer_shortened`.
    `gap_before_downloads` (px from the last visible element before it), at most
    `tokens.SPACE_M`; hidden parts take up no space.
  - `memory_measurement` (`results`, `snippets_per_result`,
    `deviation_max_factor`, `report`): `main.py --memory-measurement N S` in a
    fresh process (main window not shown, mocked service, settings in the
    temp folder); in the running test run, memory released by earlier steps would be
    reused. Report `growth_bytes`, `estimate_bytes`, per result and
    `ratio`. If the measuring process ends with an error: `returned`, `stdout` and `stderr`
    (the last 20 lines each) as well as `error` and `place` from the measuring process.
- `real_loading` (`type`, `load_step`, `expected_loaded`, `clicks`,
  `sorting_afterwards`, `picture`, `without_stop`): search on the NAS (read-only), load step
  only in memory. After every click the step waits until the search is idle (at most 15
  minutes); “Next N” loads up to twice the step, after “Load all” no buttons.
  `expected_loaded` and “Next N” apply to `loaded_main_search` (results of the
  main search without filename and content spellings and without Drive); `loaded` counts all
  rows except Drive and only goes into the report.
  `sorting_afterwards`: sorting loads nothing more, report `notice`. `without_stop`: with
  load step 0 the search does not stop.
### Match in the preview (plan 0550)

- `match` generates PDFs from `pdf_text` (one line per entry).
  A mocked service delivers them and, from `nas_snippets`, invented
  index excerpts in a main window with its own settings in the
  test run folder. `search_word` is the search term, `found_as` and `kind`
  describe a result from “Spellings in content”. The action
  selects results in the table, operates the two pairs of buttons and types
  `own_term` into the search field of the preview.
- The cases `hyphenation`, `only_nas`, `paging`, `nas_paging_while_loading`,
  `own_term`, `collapse`, `pdf_switch`, `only_name` and `lang`
  check the initial jump, both counters, the change of source, the
  visibility, the header and footer text, the height and the scroll bar.
  `clicks` and `clicks_while_loading` contain pairs of button name
  (`area_previous`, `area_next`, `preview_previous`, `preview_next`)
  and expected counter. In the case `only_nas` the preview search shows
  `0 / 0` and the section counts available index excerpts. The
  restart opens a new main window with the same test layout file.
- `match` reports with `area_place` the right information column
  (`right_column`, also in the tab “Information”) or the column below the
  document (`below_document`). If the right column is expected, the
  synthetic window is opened wider. `above_file_information` checks that the
  visible area lies above the heading “File information”.
  `file_information_off: true` switches the file information off. The
  action then expects `area_visible: false` and goes on checking the document.
  `column_scrolling` reports the visible scrolling of the information column.
  `file_information_own_scrolling` reports additional scrolling
  of the metadata. `area_counter_clipped` checks the width and the
  right edge of the section counter. `filename_while_loading` records the form row
  “Name” that is visible directly after selecting the result.
- Step 8 checks the active match in the excerpt on opening and on
  every click. `place_in_snippet_visible` requires the match rectangle
  in the visible area. `place_centered_deviation_rows_max`
  limits the distance to the center in line heights, as far as the scroll bar
  allows centering. `current_place_highlighted` checks the
  strong highlight of the active match and the weaker one of the others.
- `real_match` searches read-only through “Spellings in content” for
  `search_word` with the search prefix of the test folder from `folder_like_plan`
  and selects `file` in the result list. For plan 0550 the
  test files from plan 0520 must already be in the NAS index. The step
  checks `counter_min`, `source_after` and
  `switch_nas_document_max`.
- Both actions measure `no_stall_over_ms` in milliseconds.

### Operators in function form (plan 0600)

`operators_function` checks a synthetic `search_text`. The step expects
`request` (the translated NAS keyword, empty if needed) or `error`
(blocking message), optionally `notice` as well as `words` in search order.
The report also contains `message_areas` as half-open character ranges
and `date_filter` as the dates recognized at the top level. The existing
expressions from plan 0560 are suitable as input.

`real_operators_function` compares `search_text` in function form with `old_form`
through two read-only Finder count requests on the signed-in NAS account. The measured values
are called `results_function_form` and `results_old_form`. If the numbers differ,
the step fails. For the comparison the plan can use two terms from
its test data.

### Search help, formula line and highlights (plan 0600)

`operators_help` opens the search help and checks the examples expected under `pattern`
including the insert button and the hint about the previous syntax. The report
contains `visible`, `pattern`, `paste` and `notice` from the visible
controls. A plan can expect `ODER(Rechnung; Quittung)`, `NICHT(Entwurf)` and
`UND(Strom; Gas)`.
With `wildcard` the step then clicks “+” of the first row
(`Begriff`) into the cleared search field and expects the character ranges of the
inserted placeholders, e.g. `[[0, 7]]`; the inserted term counts as a placeholder, as
with the context menu. The report additionally contains `pasted`,
`field` and `wildcard`; the search field is afterwards as before.

`operators_argument` types `search_text` key by key into the cleared search field
(Ctrl+A, Del) and moves the cursor with ← to `cursor` (character position from
0). The step expects `function` and the highlighted `bold` from the
syntax hint in the floating box (`SearchField.popup_state()`).
Both values are empty if no
function applies at the cursor. The report also contains `visible`, the full
`notice`, `list`, `position` of the box and `geometry_before` and
`geometry_with_notice` (`search_bar` and `filter_line` each: `y`, `height`,
`visible`). If one of them moves with the hint, the step fails.
The hint appears only while the app window is active. The action therefore brings the window
to the front first (`raise_()`, `activateWindow()`, waiting at most about 1 s)
and writes `active` into the report. If the window is not
active afterwards, the step fails with the message that the app window is not in the foreground and does not measure
the hint.

`operators_error` types `search_text` key by key and waits for the
typing pause. Before submitting, neither a message nor a
highlight may appear (report `before_submitting`:
`error`, `notices`, `markings`, `empty` with “(no search yet)”,
`line_under_search_bar`, `geometry`). Then Enter (Esc first if the list
of function names is open). The step expects the text excerpt
`message` and the half-open `area` `[start, end]`. The report reads
`message` (red entries in “Searching for”), `kinds` (kinds of all entries),
`markings` (error ranges, `SearchField.highlights('error')`), `wavy`
(typos, `marks()`), `results` from the result heading (must be “not
searched”), `rows` of the result list (0: no results of the previous search),
`words` (visible words as links, empty), `line_under_search_bar` (empty)
and `geometry_before`/`geometry_after` (unchanged). Instead of `message` and
`area` the step can expect `notice`, such as “Closing parenthesis added” for
`ODER(Rechnung; Angebot`: then the hint must be green (`notice`) as the last
entry of the line; the step does not submit.

The following four actions put `search_text` into the search field, build the line
“Searching for” without a typing pause and restore text, cursor and focus
afterwards. They send no request. The report always contains all
measured values from the widget tree: `formula` (`WordLine.full_text()`), `visible`
(texts from `visible_items()`), `words` (visible clickable words),
`shortened` (`elided()`), `rows`, `tooltip`, `wildcard`,
`old_operators` and `pair` (character ranges from `highlights(kind)`,
half-open, counted in characters of the search text).

`operators_formula` expects `formula` as a one-line formula, such as
`Strom · ODER(Rechnung; Angebot) · NICHT(Entwurf)`, optionally `words` in
order. The top level uses “·”, `UND` only inside a function,
the old notation appears in function form. Example:
`Strom (Rechnung OR Angebot) -Entwurf 2024` gives
`Strom · ODER(Rechnung; Angebot) · NICHT(Entwurf) · 2024`.

`operators_wrap` expects `shortened` (`true` or `false`). The
line has at most two `rows`; with `shortened` it ends with “…” and
`tooltip` is the whole `formula`. A long search text is about fourteen times
`ODER(Rechnung1; Angebot1)` with changing numbers.

`operators_pair` additionally moves the cursor to `cursor`
(character position from 0) and expects `pair` as two ranges, such as
`[[4, 5], [13, 14]]` for `ODER(a; "b c")` with cursor 5, or an empty list
if there is no closed pair at the cursor. Optional `old_operators`: the
ranges of `OR`, `AND`, `NOT`, `&&`, `||`, `!` and `-` in the search text.

`operators_wildcard` expects `wildcard` as ranges of the
placeholders from the hint (`Wort1`, `[Wort2]`, `…`) and `formula` without them;
placeholders alone give an empty `formula`. The step also measures
`request`, `searched` and `error` like `operators_function`; a placeholder in
`searched` or in the visible line makes the step fail.

### Suggestion list, context menu, scope and term filter (plans 0600 and 0610)

Real path with keys; field text, cursor and focus afterwards as before. Geometry
as for `operators_argument` (`search_bar`, `filter_line`: `y`, `height`,
`visible`).

`operators_name_list` types `search_text` and expects `list`, the
function names offered (empty if no list appears; only for words
in capital letters outside quotation marks). Optional `choose`
(`enter` or `tab`) chooses the highlighted name; `afterwards` is then the
expected field text, such as `Strom NICHT(` for `Strom N`. Report: `list`,
`chosen`, `position`, `geometry_before`, `geometry_with_list`, after the choice
`afterwards`, `notice`, `list_afterwards`, `focus_in_field`, `search_started`
(Enter in the list must not start a search), `geometry_afterwards`.

`operators_context_menu` types `search_text`, moves the cursor with ←
to `cursor` (a word), opens the context menu at the cursor position
(right-click event) and chooses `entry` with Enter: `alternative`
(“Add alternative”, `ODER(Wort; Begriff)`) or `exclude`
(“Exclude”, `NICHT(Wort)`). Optional `text` (field text afterwards),
`wildcard` (ranges of the inserted, unchanged placeholders in the field text)
and `searched` (search text without placeholders, as it would go to the NAS). Report:
`entries` (labels of the menu, without “(OR)”/“(NOT)”), `text`,
`selection` (the placeholder is selected), `wildcard`, `marked`
(`highlights('placeholder')`), `searched`, `searched_words` (without
placeholders). Example: `Strom Rechnung`, cursor 8, `alternative` gives
`Strom ODER(Rechnung; Begriff)`, `wildcard` `[[21, 28]]`, `searched`
`Strom ODER(Rechnung)`.

`operators_scope` optionally sets `mode` (`all`, `name`,
`content`), types `search_text`, waits for the typing pause and expects
`visible`: the scope in “Searching for” appears only if it differs from the
default. Optional `shown` (part of the visible scope text, such as
`im Dateinamen`) and `tooltip` (part of the tooltip over “Searching for:”,
such as `in Name oder Inhalt`). The tooltip comes from a tooltip event as
when hovering with the mouse and must never be empty. “Spellings in …” appears
only in the tooltip; in the line it is an error. Report: `scope`
(`WordLine.scope_state()`), `tooltip_text`, `tooltip_shown`,
`line_width`, `scope_width`, `mode`, `preset`.

`terms_filter` opens “Manage similar terms” with the
dictionary of the app and its own term store and measures
`stall_open_ms`: largest gap of a heartbeat every 5 ms from opening
until the word list is complete (limit `open_max_ms`, default 100). Then
it types `search_word` key by key into the filter field; `per_key_ms` is, per key,
the time of the key press plus the combined filter run after it
(`filter_ms`, limit `per_key_max_ms`, default 100). `rank` is the
position of the exactly equal word in the filtered list (expected default
1). The report also has `words`, `results` and `first` (the first five rows).
The list shows rows in batches (`ROW_BATCH`, 500 each);
`words` and `results` count the whole filtered list, not the rows
shown.
The window loads the selected word on the right only after the
typing pause; `filter_ms` and `per_key_ms` do not contain it. The step
waits for it after the last key and reports `selection_ms` (loading the
selected word), `memory_cleanup_ms` (duration of each generation 2
garbage collection while typing), `field` (text in the filter field; if it differs from
`search_word`, the step fails) and `chosen`.

`search_button_load_more` reports
`details_x` (x position of “Details” in the window) and `details_distance_right`
(px from the right edge of “Details” to the next visible element on the right
in the same row: loading buttons, otherwise folder/“Downloads”; `null` if
there is nothing) in `during`, `halted` and `done`. The distance must be
the bar spacing `tokens.SPACE_S` in every state. `details_x_loading`
are two positions while loading with different state texts (during
and after the count); they must be equal. “Details” moves only when the
loading buttons appear or disappear. `loading` with `case`
`footer_narrow` still measures `gap_before_downloads`.

### Similar terms in expressions (plan 0600)

`operators_terms` plans `search_text` with a mocked dictionary:
`terms` is `{word: [term, …]}` (as own terms, without word forms).
The step expects `expected` as `{word: [searched terms]}`; an empty
list means “no terms”, such as for a word under `NICHT`. Optional
`left_out`: number of terms that the limit of 1024 characters no longer
allowed. The report contains `searched` and `left_out`. Example:
`ODER(Vertrag; Angebot) NICHT(Entwurf)` with
`{"Vertrag": ["Kontrakt"], "Angebot": ["Offerte"], "Entwurf": ["Skizze"]}`
expects `{"Vertrag": ["Kontrakt"], "Angebot": ["Offerte"], "Entwurf": []}`.

`operators_terms_menu` puts `search_text` into the search field, waits up to 20 s
for the planning and opens the menu of the word `word` in the formula line. The
step expects at least `terms_min` (default 1) similar
terms in the menu. The report contains `menu_terms`,
`menu_headings`, `number_at_word`, `number_without_operators` and `groups`
(headings by `term_groups`, own terms first, without translations
without meaning information). It needs the installed dictionary.
`number_at_word` is the addition “+n” at the word as displayed, read after finished
planning and after closing the menu; `number_without_operators` is the same value
when only the words of the expression are in the field, without operators. “+n” counts
the terms checked in the menu (and what was typed for a replaced word),
not the planned word forms; without a choice it is empty, with and without a function.
The step fails if the two values differ. Optional `number`: expected
number at the word as text as displayed, such as `"+1"` or `""` for none.

`real_operators_terms` plans `search_text` with the dictionary and the
term store of the app and, with two read-only Finder count requests, counts the
search text without and with `ODER(Wort; Begriff …)` per word. The report contains
`words`, `terms` (number per word), `terms_without_operators` (the same
words planned without operators, number per word), `results_without_terms` and
`results_with_terms`. Per word the search uses confirmed word forms as well as
own and chosen terms; meanings and translations not chosen in the menu
stay off. A word without such terms therefore gets
none without operators either. The step fails if a word in the expression gets other terms
than without operators, if no word gets terms, or if the
number of results with terms is smaller. Default: `ODER(Rechnung; Angebot)`.
