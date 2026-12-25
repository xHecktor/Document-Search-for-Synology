# Windows acceptance test 0.31.0

**Status:** Code A–F is in `main`, synthetic tests have passed.
The **real Windows, NAS and installation checks listed here have
not been carried out yet**. Do not count any of them as passed before there is a result per
device or test state.

## Common requirements and separation

- **PC:** Synology Drive without on-demand sync (full sync).
- **Laptop:** Synology Drive with on-demand sync; record the existing
  states "online", "local" and "pinned permanently" separately.
- The same app source version (at least 0.31.0), if possible the same
  authorized NAS user and unchanged search filters. The last publicly
  available installer is still 0.18.0; a Git checkout 0.31.0 is **not** an
  installed EXE 0.31.0.
- The 17 JSON plans use existing, **read-only** NAS results.
  All copies go to a new local report folder. The plans
  change neither Synology files nor Drive pin states.
- Installation and upgrade scenarios only in a separate Windows
  Sandbox/VM or with a test user intended for this, with a backup.
  Do not remove existing programs from a production PC for testing.
- No automatic installation, no reset of settings and no
  forced ending of other processes. Real WinGet/uv actions need
  separate deliberate approvals; the test plan does not run them itself.

## Automated part

In the repository, `scripts/testlauf/plan_package/check-all.ps1` starts the
17 JSON plans without questions between the runs. Additional tests:

| Case | Automatic proof | Limit |
| --- | --- | --- |
| G01 Download a Drive PDF twice | Both copies exist, different target names, identical SHA-256 and positive length | No simulated slow line; waits until both are finished |
| G02 Select and download two Drive files at the same time | Exactly two different copies with positive size and valid SHA-256 | No measurement of the actual parallel transfer time |
| 14 isolated regression modules with `-WithModuleTests` | Code paths A–F, Qt dialogs and synthetic errors | Programs, registry, network/installer partly simulated |

The raw reports stay local. `check_reports.py` creates a limited
summary without test filenames. Missing/broken G reports are errors,
not a silent "skipped".

## Additional real acceptance matrix

Record the fields per test state as `OK`, `ERROR`, `OPEN` or `NOT
APPLICABLE`. A mere automatic simulation does **not**
count as `OK` for this matrix.

| ID | Real check | Expected result | Test state |
| --- | --- | --- | --- |
| A01 | Load small, large (within the configured limit) and several deliberately selected files | Every file correct; progress with plausible bytes, sizes, speed and remaining time if known; the end is recognizable | PC + laptop |
| A02 | Throttled connection during a running transfer; keep using search, filters, views, selection and a local PDF | GUI stays responsive, search/preview workers run independently | PC + laptop |
| A03 | Cancel a running download, then one job or all waiting ones | Other file unchanged when one is canceled; no new partial remains; published finished copies are kept | PC + laptop |
| A04 | Disconnect internet/NAS during a transfer, let the session expire, then test again | Error visible per file; further approved jobs under control; no claimed completeness | PC + laptop |
| A05 | Load the same file twice or in two app instances and use the same target name | No damaged duplicate; target conflicts are solved with separate names | PC + laptop |
| A06 | Default limit of 200 MiB, explicitly higher permitted limit up to 2048 MiB, too little local space | Limits apply and errors stay comprehensible; no unlimited downloading | Test device with test files |
| A07 | Close the app during a transfer; restart | No open temporary copies; finished files present; no false promise of resuming | PC + laptop |
| B01 | Result counts Universal Search vs. loaded/shown results under permissions | Native counters separate; technical `Search.total` not confused with the sum visible to the user | 1 device, counter-check on 2nd device |
| B02 | Drive shared, pagination, exclusion filters, local restriction and parallel source | Drive shares not wrongly counted in the native total; incomplete state recognizable | 1 device, counter-check on a difference |
| C01 | App start offline/online and "Help → Check for updates" | No blocking installation; detected version and origin correct, offline ≠ up to date | PC + laptop |
| C02 | Git update from a clean/dirty/diverged/locked test checkout | Local files not overwritten; unsafe states abort | Separate Git test checkout |
| C03 | EXE already installed and a real signed release installer, if available in future | Check of equal version, hash, cancellation and old version after a restart | Sandbox; currently OPEN for lack of a new release |
| D01 | LibreOffice missing, present, up to date, outdated and custom | Correct detection; other instances not replaced without asking; offered only if the origin is safe | Windows Sandbox |
| D02 | Confirmed real LibreOffice installation/update | WinGet/UAC/version and real synthetic ODT→PDF preview correct; search/download possible in parallel | Windows Sandbox |
| E01 | Tesseract missing/present; German and English, models, another installation | Version and language packs correct; no other models overwritten | Windows Sandbox |
| E02 | WinGet Tesseract and optional language model setup, then OCR of a newly created test image | Actual recognition in the installed EXE, also after PATH was updated | Windows Sandbox |
| E03 | uv missing; confirmed uv setup; isolated OCRmyPDF, version/pin/upgrade | Conda, the app's venv and other pip/pipx tools unchanged; a real synthetic image PDF becomes searchable | Windows Sandbox |
| E04 | Cancellation, offline/proxy, permissions, file locks and long OCR during a version check | Honest errors and functional state that stays open, no blocked search | Windows Sandbox |
| F01 | Actually build the Inno Setup and a new installation with none/one/several of the three extra options | Deselected components stay deselected; core app installed independently; assistant with individual confirmations | Windows Sandbox |
| F02 | All eight combinations of the selection, especially OCRmyPDF without Tesseract and without uv | Requirements are offered separately and can be declined | Windows Sandbox |
| F03 | Setup again, app upgrade, `/SILENT` and `/VERYSILENT` also with `/TASKS` | No repeated/secret installation of other programs | Windows Sandbox |
| F04 | Uninstall the app | LibreOffice, Tesseract, OCRmyPDF, uv and language models not removed with it | Windows Sandbox |
| F05 | Setup assistant/settings with large font, unsaved changes and concurrent operations | No cut-off controls; drafts are kept; interface stays active | PC/Sandbox |

## Known limits that must not be read as errors

1. The new download management does not lift the known NAS file limit.
   A download above the configured size must be rejected with a reason.
2. If the total length is unknown, no sound percentage/remaining time can be given;
   an activity indicator is enough. A blocked NAS call can wait until the
   configured timeout, even after cancellation.
3. `G01` and `G02` check neither running cancel buttons nor the state of the
   download overview **during** a slow transfer; use A02/A03 for real for that.
4. The app installer 0.31.0 does not exist as an official release yet;
   checks of the source code replace neither the Inno compiler nor an installation test.
5. Do not upload original documents, complete log files, screenshots with names,
   share paths, IP addresses, sessions, hash lists of personal files or
   detailed WinGet process lists to GitHub. Keep negative proofs
   local as well until they have been made abstract in line with privacy.

## Acceptance record without personal content

For each device record only the app version and kind of source, Windows version, test ID, status
and a short, technically anonymized reason for errors. Original
report ZIPs stay with the respective user and are not committed.
The automatically created `check-result-without-contents.json` can be used internally for
statistics; check it for the absence of data as well before publishing
it. **Release only after real laptop/PC runs and a separate acceptance test of the installer
in the sandbox.**
