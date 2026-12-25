# Repeatable Windows acceptance test with a local NAS test profile

The 17 JSON templates can be shared publicly and contain **no real
filenames, owners, share locations, label names or credentials**.
The templates use placeholders such as `{{PHOTO_NAME}}`. The private mapping
is only in a local `values.private.json` outside the repository.

## One-time preparation on Windows

The existing personal plan package stays as it is. The private test values that belong to it
can be taken over from its folder without typing them again. Plans of version 0.47.0 and earlier
have German keys; `convert_test_plan.py` first writes a copy with the current names:

```powershell
$repo = Join-Path $HOME 'Document-Search-for-Synology'
$tool = Join-Path $repo 'scripts\test_run\plan_package'
$old = Join-Path $env:LOCALAPPDATA 'SynologyDocumentSearch\Abnahme'
py -3.12 (Join-Path $repo 'scripts\convert_test_plan.py') $old (Join-Path $old 'converted')
py -3.12 (Join-Path $tool 'migrate_values.py') --source (Join-Path $old 'converted') --output (Join-Path $env:LOCALAPPDATA 'SynologyDocumentSearch\Abnahme\values.private.json')
```

The entry `PHOTO_FOLDER_HINT`, which is taken over automatically, is
`__ADD_FOLDER_PART__` at first and must be replaced with a unique part of the
share path, so that images with the same name are not
mixed up by chance. Existing private value files are not
overwritten. For a fresh test environment, `values.example.json` is a
**synthetic** guide; its names are not proven to be results on a NAS.

## Complete acceptance test without confirmations in between

```powershell
$repo = Join-Path $HOME 'Document-Search-for-Synology'
& (Join-Path $repo 'scripts\test_run\plan_package\check-all.ps1')
```

The call creates private plans in `%LOCALAPPDATA%\SynologyDocumentSearch\Abnahme\generated`
and uses the existing `scripts\test_run\run-all.cmd` in the repository.
The 17 individual tests run one after the other, also after errors. The existing
batch starter creates a ZIP report and returns an
error exit code after failures. The separate test-run profile that is already in use is not
deleted. Actual report files and screenshots can contain personal
data and do **not** belong into the GitHub repository.

The batch starter runs the plans `g01-drive-single-download` (the same PDF file twice) and
`g02-drive-multiple-download` (two selected Drive files)
**only if they are in the plan folder**.
This keeps it compatible with older packages of 15 plans. The downloads only go
to the temporary report folder and never write to the NAS. G01
checks that two different target names have the same SHA-256 content;
G02 requires two files with distinguishable target names and valid digests.
The private evaluation of the reports is written as `check-result-without-contents.json`
to the **local** report folder and contains no original names, search texts or
paths. The complete run reports an error if a G proof is missing.

For additional isolated code regressions against the current 0.31 implementation:

```powershell
& (Join-Path $repo 'scripts\test_run\plan_package\check-all.ps1') -WithModuleTests
```

These 14 additional modules check downloads, counts, updates and the
setup of external programs **with simulated tools**. They change neither
WinGet programs nor NAS documents and do not replace a practical test.

By default, plan E starts no external Explorer/File Station windows.
A one-time deliberate approval for this run is given with
`-ExternalActions` in the PowerShell call; there are no questions in between per
test. The existing test-run adapter remains responsible for really unexpected dialogs
and grants no global write permissions.

## Rework in 0.31.1: C as well as B04/G02

The mass-result test C switches and scrolls on while the
loading is still running and does not require its complete end after a rigid
120 seconds. After the change of search, the two
following limited searches must still end completely.

For B04/G02, the previous combined label query had excluded one of the
hard-coded test files. A counter-check in the interface
confirmed that selecting two Drive results that actually exist
works. Its selection plan, which exists only **locally**,
`%LOCALAPPDATA%\SynologyDocumentSearch\Abnahme\phase2\labor-d-auswahl.privat.json`,
can be reused when the B04/G02 plans are created. The renderer
takes only the two checked names/source/folder selectors from it and
checks that they match the private OR labels. No data is
written to GitHub or to the NAS.

`check-all.ps1` uses the local file at the path named above if
it exists; another storage location is possible with the parameter
`-DriveSelectionPlan`. Without a suitable file the old references, which cannot be
fulfilled reliably, stay active, and a
warning appears. After this correction, G02 must still download and check two
**actually different** files locally. The confirmed
multiple selection alone does not replace this proof of the download.

## Changes since the acceptance test 0.26

- A04–A08 check the **expected** incompleteness for NAS filters that cannot be
  transferred to Drive. A Drive share that is correctly excluded
  is not a failed search test as such.
- The search form `AND` in A01, which the protocol does not allow, is no longer expected
  to be a successful query. Invalid search language needs a separate
  validation test of the interface.
- B01/D/E use a unique part of the photo folder; B04 uses individual
  source references for multiple selection.
- The context menu action "Select columns", which no longer exists, is not
  expected as a file context action any more. The real column control is checked with
  the existing action `spalten`.
- The preview of a PDF/file is started explicitly through `preview_loading` instead of
  a file context menu entry that no longer exists.
- With large result sets, the image/tile stress test continues while results are still loading
  as soon as a minimum number is reached. An
  API 404 for the thumbnail and an end of loading that is not confirmed later must
  still be evaluated as separate diagnostic findings and not be filtered out.

## Privacy and security limits

The values are inserted only locally at run time. The renderer
refuses a target directory inside a Git checkout. Do not check in raw reports,
original files, screenshots, network captures or private value
files. Before publishing the repository later, still check the commit history
and open PRs for old data; `.gitignore` does not remove secrets that are already
published.

The JSON test-run interface of 0.31 allows **completed** single
and multiple downloads. It has no step yet for throttling a
running transfer, for clicking its cancel button or for
starting real third-party installations. These points are explicitly
documented in [the Windows acceptance matrix](acceptance-windows-0310.md) and
stay open until the real test on laptop and PC. In particular, a successful
code regression does not claim an actual WinGet/uv installation
or NAS network test. The last published Windows installer
is still 0.18.0, although the rework is based on the source state 0.31.1.

From 0.36.0 on, allow the test-run interface under Settings → Diagnosis and development
and save. Every started run also needs your
confirmation within 60 seconds. Without consent no session is read.
