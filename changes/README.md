# Change notes

Every pull request that changes the application adds one file here instead of raising the version:
`changes/<task>-<part>.md` (for example `changes/43-b7.md`), with the bullet points that later go
into `CHANGELOG.md`, written as in the changelog:

```
- Translate the error texts of downloads and settings (task 43 B7). The German interface is unchanged.
```

Why: parallel parts no longer conflict over `document_search/__init__.py` and `CHANGELOG.md`, so a
part does not need an extra round only to merge `main`.

Release: `python scripts/collect_changes.py <version>` moves all notes into a new `CHANGELOG.md`
section, sets `__version__` and deletes the notes. `scripts/check_version.py` enforces both ways in
CI.
