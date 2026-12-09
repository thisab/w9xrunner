# Release 0.1.0: proposed licensing amendment (draft, not published)

**Status: prepared on 2026-12-09, NOT published.** The GitHub release v0.1.0 is
unchanged. Publishing these files is a separate decision for the maintainer (D-030).

The amendment adds the pinned OpenWatcom source revision, with its provenance
qualification, and gives the standalone `W9XRUN.EXE` asset its own license files. It
does not touch `W9XRUN.EXE` (SHA-256
`7839499b997301411b7370d2ecf332afc4c6265e553ac2015c925ccea5f12d5b`) or
`w9xrunner-0.1.0-win32.zip` (SHA-256
`3e7e2fb6589e1079d72ccf8c9e8a1b67bea932adb0a4e63c9a3a6d1c35fc3b31`). Their checksum
lines are unchanged.

| File | Purpose |
|---|---|
| `RELEASE_NOTES.md` | Final proposed release body: the published body with the Assets and Licenses sections amended, dated 2026-12-09. It links to `THIRD_PARTY.md` at commit `1050bfc`, which must be pushed first |
| `NOTICE.TXT` | New standalone asset (CRLF). It adds the runtime copyright notices and the pinned source revision to the ZIP's notice |
| `OWPL.TXT` | New standalone asset. Byte-identical to `OWPL.TXT` in the published ZIP (SHA-256 `7221bdce…8e9d`) |
| `SHA256SUMS.txt` | Proposed replacement for the published checksum file: the two existing lines unchanged, plus `NOTICE.TXT` and `OWPL.TXT` |

The `NOTICE.TXT` inside the ZIP keeps its original text. The standalone `NOTICE.TXT`
supplements it and says so.

## Publishing, once approved

Push the repository first, so that the commit-pinned link resolves. Then run these from
this directory:

```sh
sha256sum -c SHA256SUMS.txt --ignore-missing
gh release upload v0.1.0 NOTICE.TXT OWPL.TXT
gh release upload v0.1.0 SHA256SUMS.txt --clobber
gh release edit v0.1.0 --notes-file RELEASE_NOTES.md
```

Then download every asset and check it against `SHA256SUMS.txt` (USAGE.md §6, step 8).
Replacing `SHA256SUMS.txt` changes that file's own hash. Its old copy is preserved
locally in `archive/v0.1.0/release-published/`.
