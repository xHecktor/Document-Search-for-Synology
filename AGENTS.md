# Instructions for agents and contributors

This file applies to every AI agent and every person who changes this repository, whichever tool
they use. `CLAUDE.md` and similar files only point here.

## Roles

- **Maintainer** (repository owner): decides, runs acceptance test runs on Windows against a real
  NAS, creates tags and releases.
- **Lead**: an AI agent or person the maintainer appoints. Writes tasks, reviews pull requests,
  merges part PRs into a collector branch, squash-merges PRs into `main` (see Workflow), owns `document_search/ui/kit/`, the test-run plans in
  `tests/fixtures/test_plans/`, `.github/` and `scripts/privacy_check.py`. The lead may change;
  everything it needs from this repository is in this file.
- **Builder**: implements a task on its own branch and opens a draft PR. Does not merge, does not
  tag, does not push to `main`.

A task reaches the builder as text from the lead or the maintainer. If something is unclear, ask in
the PR description under "Open questions" and continue with the rest; do not guess NAS behaviour or
API calls.

## Privacy comes first

This repository is public. Every push is visible at once, including work-in-progress branches.

1. **No real data.** No real names, places, companies, file or folder names, host names, IP
   addresses, user names, e-mail addresses or search words in code, tests, fixtures, docs, images,
   commit messages or PR texts. Use reserved example values: hosts `*.example` / `*.invalid`, IPv4
   from 192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24, user folder `C:\Users\example`, e-mail
   `@example.com`, coordinates only on whole or half degrees.
2. **Invented values are catalogued.** A new invented name goes into `tests/invented.txt` in the same
   PR; ordinary words into `tests/test-words.txt` (`python scripts/privacy_check.py --add-words`).
3. **Check before every push.** `start.cmd` activates the Git hook `scripts/hooks/pre-push`, which runs
   `scripts/pre_push_check.py` on the files and commit messages of every push and stops it on a
   finding. Where the hook is not active (agent sandboxes), run `python scripts/privacy_check.py`
   yourself before each push. With `SDS_PRIVATE_BEGRIFFE` set, both also check private terms and never
   print them. The workflow `privacy.yml` repeats the check on every push, pull request, issue and
   comment, but only after publication.
4. **No test-run output in the repository.** Reports, ZIP files, logs and screenshots from test runs
   against a real NAS contain real file names. They never go into the repository, a commit, a PR, an
   issue or a comment. Only invented reproductions (a test with catalogued values) and numbers.
5. **Images** only in `docs/images/` (made by `scripts/github_images.py` from invented data) and
   `tests/fixtures/`.
6. **No credentials** anywhere, not even example tokens that look real.
7. **Commit identity:** author name and e-mail of every commit are public. Use a GitHub noreply
   address (`<id>+<user>@users.noreply.github.com`) or the identity your agent platform assigns; never
   a private address.
8. **If something private was pushed:** stop, do not try to hide it with further commits, report it to
   the lead and the maintainer at once with file and line only.

## Workflow

- One branch per task part: `feature/<task>-<part>`. Draft PR against the branch the task names.
- Push at least every 30 minutes and after each finished step, also unfinished and untested.
  Message starts with `WIP <part>:`. **Never use `[skip ci]` or similar markers**: they would also skip
  the privacy check. Tests in CI run only for pull requests that are ready for review; keep the PR a
  draft while working and say in the PR description when the part is done.
- **Quick CI run for diagnosis** (e.g. Windows-only failures): on a draft PR, list test modules in
  `tests/ci-modules.txt`; while it lists modules, every push runs only those modules on Linux and
  Windows (`.github/workflows/test-modules.yml`, a few minutes). The lead and the maintainer can also
  start it by hand with a module list, runner and repeat count. A green quick run is diagnosis only
  and never counts for a merge; empty the file again before the PR is ready for review (the full
  test workflow fails otherwise).
- **Status lives in the PR description**, updated with every push: done items (file, line), the item
  in progress with its next step, open questions. Another session must be able to continue without
  asking. If your tool cannot edit the description, post the status as a PR comment instead.
- **Version and changelog:** do not change `__version__` or `CHANGELOG.md`. A part that changes the
  application adds one change note `changes/<task>-<part>.md` with its changelog bullets
  (`changes/README.md`); CI accepts the part only with it. The version is set for a release with
  `scripts/collect_changes.py`. Parallel parts therefore do not conflict over these files.
- Commits, PR texts and new code comments in English.
- `git fetch` before every push. Never rewrite pushed history of a shared branch.
- Builders do not change `document_search/ui/kit/`, `tests/fixtures/test_plans/`, `.github/` or
  `scripts/privacy_check.py`; missing building blocks or plan steps are reported in the PR.
- `main` receives changes only by squash merge. The lead merges after reading the diff, when the
  privacy check and the full test workflow on Linux and Windows are green; otherwise the maintainer decides.
  Tags and releases stay with the maintainer.

## Building

- Before changing a window read `docs/ui-rules.md` and `document_search/ui/kit/README.md`.
- Whoever changes a file switches its controls to the kit and lowers the guard list
  (`docs/ui-rules.md`, "Switching while passing by").
- Every function with a user interface must be checkable through the test run
  (`start.cmd --test-run`) in the same task (`docs/ui-rules.md`, "Checkable through the test run").
- User-visible changes update the manual in `docs/handbuch/` in the same task.
- Only open-source dependencies. Do not tie solutions to Windows APIs where a cross-platform way
  exists.

## Tests

- During work only the affected modules: `python scripts/run_test_modules.py <module or pattern>`.
- Full run before the final commit of a part (mandatory):
  `QT_QPA_PLATFORM=offscreen QT_STYLE_OVERRIDE=Fusion PYTHONFAULTHANDLER=1 python scripts/run_test_modules.py --jobs auto`
- Time-critical modules are listed in `tests/serial.txt`.
- Blocked times of the interface: `python scripts/measure_ui.py`. Windows is several times slower than Linux, so
  measure there with `test_measure_ui.py` in `tests/ci-modules.txt`; the numbers are in the log of the Windows job.
- Complexity: new functions of the application have a complexity of at most 20, existing ones do not grow
  (`tests/test_complexity.py`, `python scripts/complexity.py`; the test run and the tests are not measured). After
  simplifying run it with `--write`. An exception for a function that is long but easy to read needs an entry with a
  `reason` in `tests/complexity_baseline.json` and the consent of the lead. Do not split a function only for the number.
- `ruff check .` (rules in `ruff.toml`) finds unused imports and variables, names defined twice and unknown names. A name
  that other modules import from here keeps `# noqa: F401`; better import it from its own module.
- Comments, docstrings and developer documentation are English. `tests/test_german_comments.py` allows only the
  German lines counted in `tests/german_comments.json`; after translating run
  `python scripts/german_text_index.py --write`. `python scripts/same_code.py` proves that only comments and
  docstrings changed.
- No screenshots or self-review of the UI when a test-run step can check the effect; extend the plan
  instead. Do not load long logs into the context; raw logs stay local.
