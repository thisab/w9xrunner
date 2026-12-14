# Using W9xRunner

Status: implemented (M1). Normal operation is **verified on hardware** (M2, 2026-12-06):
Windows 98 SE on a Pentium III, with the CLI on Linux reaching the share through GVFS
(VALIDATION.md §7). The validated `W9XRUN.EXE` has SHA-256
`7839499b997301411b7370d2ecf332afc4c6265e553ac2015c925ccea5f12d5b`.

Most mandatory tests ran on an earlier, unrecorded runner build, and only H04-MAX and
H10 ran on the validated build.

**Not verified on hardware:**
- several runners in one share (M3, version 0.2.0): host-tested. On hardware, only a
  status check of a 0.2.0 runner in a nested root so far (VALIDATION.md §9);
- Windows 95, 486-class and FPU-less machines;
- the Microsoft C runtime's argument parsing;
- behaviour after a network loss, after the runner is killed during a job, or with a
  second runner;
- the Win32-only publication-retry fix.

The optional tests were not executed. VALIDATION.md §7 lists every limitation.

Placeholders: share `W9XRUNNER` on server `fileserver`, Windows drive `W:`, local root
`C:\W9XRUNNER`. The real values belong in `config.local.ini`, which git ignores.

## 1. Build

```sh
make test                                  # host tests (gcc, python3)
make sanitize                              # the same with ASan/UBSan (clang)
make runner  WATCOM=/path/to/openwatcom    # build/ow/W9XRUN.EXE
make inspect WATCOM=/path/to/openwatcom    # imports, sizes, instruction scan
make hwtests WATCOM=/path/to/openwatcom    # build/hw/T_*.EXE for hardware verification
```

`make inspect` exits non-zero if it finds an instruction newer than the i486, an
unexpected import DLL, or a linked module it could not disassemble. Its output is a
static assessment, not a compatibility result.

## 2. Linux CLI

Run `./w9xrun` from the repository, or put that file on `PATH`. It needs Python 3.11+
and nothing else. The share must already be mounted and provisioned
([SETUP.md](SETUP.md)).

### Configuration

The CLI reads the `[cli]` section of the first file found in this order:

1. `--config FILE`;
2. `$W9XRUN_CONFIG`;
3. `config.local.ini` next to the `w9xrun` launcher;
4. `~/.config/w9xrunner/config.ini`.

If an explicit file (1 or 2) does not exist, the CLI stops with an error. Single keys
can be overridden with options or environment variables:

| Key | Option | Variable | Default |
|---|---|---|---|
| `root` | `--root` | `W9XRUN_ROOT` | none (required) |
| `root_id` | `--root-id` | `W9XRUN_ROOT_ID` | none (required) |
| `mount_check` | `--mount-check` | `W9XRUN_MOUNT_CHECK` | `cifs` |
| `mount_source` | `--mount-source` | `W9XRUN_MOUNT_SOURCE` | any source |
| `store` | `--store` | `W9XRUN_STORE` | `~/.local/state/w9xrunner/results` |
| target | `--target` | `W9XRUN_TARGET` | none: required once targets are configured |

Global options (`--config`, `--root`, …, `--target`, `--json`) go **before** the command.

### Several runners in one share: targets

When several machines share one share, each runner has its own root (SETUP §2.1,
PROTOCOL §2.2). The CLI then names each root in a target section, and every command
selects one:

```ini
[cli]
root=/run/user/1000/gvfs/smb-share:server=fileserver,share=w9xrunner
mount_check=gvfs
mount_source=//fileserver/W9XRUNNER
; no root_id here once targets exist

[target-pc1]
; the share-level root: no root_dir
root_id=<root_id of the share-level marker>

[target-pc2]
root_dir=PC2
root_id=<root_id of PC2/.w9xrunner-root>
```

```sh
w9xrun --target pc2 run PROG.EXE -- -q
w9xrun --target pc1 status
W9XRUN_TARGET=pc2 w9xrun wait 20261213-101500-0a1b2c3d
```

Rules:
- Without target sections, nothing changes: `root_id` in `[cli]` addresses the
  share-level root, and `--target` is refused.
- With target sections, `--target` (or `W9XRUN_TARGET`) is required for every command.
  There is no default target, and `root_id` in `[cli]`, `--root-id` and
  `W9XRUN_ROOT_ID` are refused.
- A target section holds `root_id`, plus `root_dir` for a nested root, and nothing else.
- Two targets may not share a `root_id` or a `root_dir` (case-insensitive), and at most
  one target may omit `root_dir`.
- Target names have 1–25 characters from `a–z 0–9 _ -`. They are local labels only:
  renaming one changes nothing on the share and keeps its collected results.
- The CLI refuses a nested root unless:
  - it is spelled exactly as configured and appears once in the share's top level,
    compared case-insensitively;
  - it is a real directory on the share's own filesystem;
  - its marker carries the same `root_dir` and `root_id`.
- `status` shows the target, the operational root and any computer binding in the
  marker. In target mode, the summary line of `run` and `wait` starts with the target
  name.
- Output compatibility. The text output of a configuration without targets is that
  of 0.1.0, except that `status` appends `, bound to computer NAME` when the marker
  has a `computer` key. The JSON output keeps every 0.1.0 key and value, and adds keys
  in both modes:
  - every successful command (`submit`, `run`, `wait`, including the wait-timeout
    object, `status`, `cleanup`): `target` (`null` without targets) and `root_id`;
  - `status` also: `root_dir` (`null` for the share-level root), `store`,
    `operational_root` and `marker_computer` (`null` without a binding).

  Error objects (`error`, `local_exit_status`) are unchanged. A consumer that ignores
  unknown keys needs no change. One that rejects unknown keys does.

### Commands

```sh
w9xrun submit [--timeout S] [--file F]... [--collect PAT]... PROG.EXE [-- ARGS...]
w9xrun wait JOB_ID [--timeout S]
w9xrun run [--timeout S] [--wait-timeout S] [--file F]... [--collect PAT]... PROG.EXE [-- ARGS...]
w9xrun status
w9xrun cleanup [--apply]
```

- **Arguments for the remote program always follow `--`.** Everything after the first
  `--` is passed through unchanged, including arguments that start with `-`.
- `--timeout` (submit, run) is the remote execution limit: 1–86400 s, default 300.
- `--wait-timeout` (run) and `--timeout` (wait) limit the local wait. `run` defaults to
  the remote timeout plus 600 s. `wait` waits indefinitely by default.
- `--file` adds an input file to the job directory. `--collect` adds a pattern (`*`, `?`,
  case-insensitive) for files to bring back from the remote working directory.
- `submit` validates everything before writing to the share: names, case-insensitive
  collisions, arguments, sizes, and the command-line length against the runner's
  advertised `max_exe_path`. It prints the job ID.
- `wait` collects a finished result into the local store and verifies every file
  against the sizes and CRCs in `result.ini`, and the returned inputs against
  `job.ini`. It never deletes anything on the share.
- `run` is `submit` plus `wait`. It prints the remote stdout to stdout and the remote
  stderr to stderr, then one summary line on stderr:
  `w9xrun: <id> completed, exit code 7 (0x00000007), exec 42 ms, local status 7`.
- `status` checks the root, watches the heartbeat for up to 10 s, and lists the entries
  in `jobs/`, `running/` and `results/` by kind.
- `cleanup` is a dry run unless `--apply` is given. It deletes only results that were
  collected and whose every file on the share still matches the local copy, and
  unpublished submissions (no `job.ini`) older than one hour that contain only valid
  names. It lists everything it keeps, with the reason.

### Exit status and JSON

The exit status follows README "Exit status" (0–99 remote code, 100 for 100 or above,
101–104 remote states, 105 local error, 106 local wait timeout).

With `--json`, each command prints one JSON object on stdout. For `run` and `wait` it
holds the `result.ini` fields plus:
- `exit_code` (unsigned), `exit_code_hex` and `exit_code_signed`;
- `local_exit_status`;
- `store`, `stdout_path`, `stderr_path` and `collected` (local paths).

In JSON mode the remote output is not printed. Read it from the paths given.

### Local result store

The share-level root's results go to `<store>/<job_id>/`, as in 0.1.0, with or without
targets. So results collected by 0.1.0 stay visible to `wait`, `status` and `cleanup`. A
nested root's results go to `<store>/roots/<root_id>/<job_id>/` (D-034). The path does not
depend on the target name. A store inside the share is refused.

Each `<job_id>/` directory holds:
- `result.ini`, `stdout.txt` and `stderr.txt`;
- `files/`, holding the collected files;
- `job/`, holding the returned inputs;
- `collected.ok`, written last, which lists every file with its size and CRC.

Collection is done in a hidden temporary directory, which is renamed only when complete.
`cleanup` compares the share against `collected.ok` and the local files.

`store`, `--store` and `W9XRUN_STORE` set one base for every target. Pointing an
override at a namespace directory (`<store>/roots/<root_id>`) mixes roots, so do not.
If a job ID then collides, `wait` refuses to reuse the stored copy, because it differs
from the share's result, and returns no result (D-035).

Before reusing any stored result, `wait` compares it with the share's result, as `cleanup`
does: the same files, byte for byte. It refuses the copy, and changes nothing, if the
share's result changed or gained a file after collection, or if the local copy changed.

## 3. Windows runner

### Files on the test machine

```
C:\W9XRUNNER\W9XRUN.EXE   the runner
C:\W9XRUNNER\config.ini   the [runner] section (see config.example.ini)
C:\W9XRUNNER\runner.lck   lock file, held open while the runner runs
C:\W9XRUNNER\runner.log   log (truncated at start when over 256 KiB)
C:\W9XRUNNER\work\<id>\   local copy of each job: run\ (working dir), stdout.txt, stderr.txt
```

For a nested root, `config.ini` also sets `root_dir` (for example `root_dir=PC2`), and
`root_id` is that root's own value. The runner then works in `share_root\root_dir`. A
0.1.0 runner ignores `root_dir`. Given such a file, it looks for the marker in the share's
top level and refuses it, because the `root_id` differs.

`W9XRUN.EXE [local_root]` starts the runner (default local root `C:\W9XRUNNER`; it must
be an existing `X:\NAME` directory). `W9XRUN.EXE -v` prints the version and the OpenWatcom
runtime notice. Stop it with Ctrl+C or Ctrl+Break. It writes a final `stopping`
heartbeat and exits after the current job.

At startup the runner:
1. takes the lock file;
2. reads `config.ini`;
3. reads the computer name (`GetComputerNameA`) for an optional binding in the marker;
4. waits until the operational root is usable: marker (`root_id`, `root_dir`,
   `computer`), subdirectories and, for a nested root, exactly one entry with its name in
   the share's top level;
5. exits with status 3 if `runner.ini` shows another live runner on the same root. This
   check is best-effort (PROTOCOL §11). Runners of other roots are not seen;
6. publishes every leftover job in its own root's `running/`, and every result without
   `result.ini`, as `interrupted`.

It then polls `jobs/` every `poll_ms`.

## 4. Deploying the runner for hardware verification (M2)

Do this only after M2 is approved, with the share provisioned (SETUP.md) and the
operator's Samba create/delete check done in both directions. Replace the placeholders
with the values from `config.local.ini`.

On Linux:

```sh
make test runner inspect WATCOM=/path/to/openwatcom
mkdir -p build/deploy
cp build/ow/W9XRUN.EXE build/deploy/
SECTION=runner python3 - > build/deploy/config.ini <<'EOF'
import os, sys
sys.path.insert(0, "cli")
import proto
with open("config.local.ini", "rb") as f:
    s = proto.parse_ini(f.read())
sys.stdout.buffer.write(proto.format_ini("runner", list(s[os.environ["SECTION"]].items())))
EOF
cat build/deploy/config.ini        # check share_root, root_dir, root_id, forbid
```

With several machines, keep one runner section per machine in `config.local.ini`, for
example `[runner]` for the existing machine and `[runner-pc2]` for the second. Generate
each machine's file with `SECTION=runner-pc2`, into a separate directory. The runner
reads only a section named `[runner]`, and the snippet always writes that name.

Copy the two files from `build/deploy/` to the test machine by any channel the
operator trusts. Do not leave them in the share root.

On Windows 98 (command prompt):

```bat
mkdir C:\W9XRUNNER
copy <source>\W9XRUN.EXE C:\W9XRUNNER
copy <source>\config.ini C:\W9XRUNNER
C:\W9XRUNNER\W9XRUN.EXE -v
dir /a W:\
type W:\.w9xrunner-root
C:\W9XRUNNER\W9XRUN.EXE
```

Then, on Linux:

```sh
./w9xrun status            # marker ok, runner alive, no entries
```

The hardware tests then follow [VALIDATION.md](VALIDATION.md): its test programs are
built by `make hwtests` and submitted as jobs by `hwtests/m2.py`.

## 5. Troubleshooting

### Publication keeps failing ("publication failed, retrying")

The runner logs the step that failed and the Win32 error, for example:

```
<id>: publish step 3 (move job directory) failed: MoveFileA error 5
[W:\running\<id>] -> [W:\results\<id>\job]; afterwards source attributes 0x00000010,
destination absent
```

1. **Oplocks.** On the Samba server, run `smbstatus -L` (as the administrator). If it
   lists BATCH or EXCLUSIVE oplocks on files under `running/<id>` after the job has
   finished, oplocks are enabled on the share. Set `oplocks = no` and `level2 oplocks =
   no` on the dedicated share (SETUP.md, D-027), then reconnect both clients. This was
   the cause of the first failure on Windows 98 SE (VALIDATION.md §4.1).
2. **Other open handles.** A file manager or a shell open in a job directory, on either
   machine, can also keep files open. Close it.
3. **Permissions.** Both clients must be able to rename directories created by the
   other (SETUP.md §1).

A result left unpublished when the runner stops is reported as `interrupted` at the
next start, and the job is never run again. `w9xrun status` shows `running/<id>` and an
`incomplete` `results/<id>` meanwhile. Do not delete them by hand while you
investigate. Restarting the runner publishes them.

### `status` reports the runner as stale

The runner may be stopped, hung, or blocked in a slow SMB call; the heartbeat pauses
while the runner is blocked on the share. Check the runner's console and `runner.log`.

### Error codes

Common `GetLastError` values in the log:

| Code | Meaning |
|---|---|
| 2 / 3 | file or path not found |
| 5 | access denied (also an open file below a directory being moved) |
| 32 | sharing violation |
| 53 / 64 | network path not found / network name no longer available |
| 120 | function not implemented on this Windows version |
| 183 | already exists |


## 6. Binary release checklist

Follow this for every published `W9XRUN.EXE`. It records the evidence that the licensing
interpretation in THIRD_PARTY.md and D-030 relies on. It is a technical procedure, not a
guarantee of legal compliance. Redo the licensing review if any check below changes:
- a new library;
- a runtime DLL (`-br`);
- modified or replaced runtime or startup code;
- a different toolchain license text.

1. **Toolchain identity.**
   - Record the `wcc386` and `wlink` banners and the SHA-256 of the toolchain archive.
   - Find the dated upstream release whose `ow-snapshot.tar.xz` is byte-identical to
     that archive. Rolling tags such as `Current-build` move, so a dated release is
     needed.
   - Record the commit its tag points to, and the CI run that built it. State the
     revision as inferred from CI evidence unless it was confirmed by a reproducible
     build.
2. **Link evidence.**
   - Build with `option map` (the Makefile default).
   - Check that the map's time stamp matches the executable's.
   - Check that the map lists only `clib3r.lib`, `kernel32.lib` and `user32.lib`, and
     that `make inspect` passes.
3. **Embedded notices.**
   - `strings W9XRUN.EXE` must show the W9xRunner OWPL notice and the runtime's own
     copyright string.
   - `W9XRUN.EXE -v` must print the notice.
4. **Release package.** Use CRLF text files.
   - `LICENSE.TXT` (MIT).
   - `OWPL.TXT`: the toolchain's `license.txt`, identical apart from line endings.
   - `NOTICE.TXT` with:
     - the scope of the OWPL and the statement that differing terms are offered by the
       W9xRunner author alone (§2.2(e));
     - the runtime copyright notices quoted in THIRD_PARTY.md;
     - the source location pinned to the commit, with its provenance qualification.
   - `INSTALL.TXT`.
   - When the executable is also published on its own, publish `NOTICE.TXT` and
     `OWPL.TXT` as separate assets too.
5. **Release notes.** Include a Licenses section with the notice, the pinned source URL
   and its provenance qualification.
6. **Documentation.**
   - Update the toolchain table in THIRD_PARTY.md.
   - Record any change of interpretation in DECISIONS.md.
   - Avoid categorical claims of guaranteed legal compliance.
7. **Local preservation.** Keep the following in `archive/v<version>/` (ignored by
   Git, outside `build/`):
   - the toolchain archive;
   - the upstream source archive of the recorded commit;
   - the banners;
   - the link map, objects and executable;
   - the published assets;
   - a provenance note;
   - a `SHA256SUMS` list.

   The directory is deliberately outside Git and is the only local copy of this
   evidence. Upstream rolling tags move, and dated releases may be removed. Make the
   directory read-only. Keep an **independent backup** on another device or medium,
   and check it against `SHA256SUMS`. `make clean` does not touch the directory, but
   `git clean -x`, or losing the workstation, would remove it.
8. **After publishing.** Download the assets and check them against `SHA256SUMS.txt`.

### Toolchain provenance policy

Release notes and documentation state the provenance level of the toolchain in these
words. They never state a higher level than the one reached.

| Level | Evidence | Wording |
|---|---|---|
| Reproduced | The toolchain was rebuilt from the upstream commit and its runtime libraries match the ones used | "confirmed by an independent rebuild" |
| Dated-release match | The toolchain archive is byte-identical to an asset of a dated upstream release, whose tag points to the commit | "inferred from CI evidence, not independently confirmed" |
| Rolling only | The archive matches only a rolling tag such as `Current-build` | not sufficient for a release |

Rules:
- Install release toolchains from a dated upstream release, or match the archive to one
  before publishing. If neither is possible, publish no binary until the provenance is
  resolved.
- Preserve the toolchain archive and record its SHA-256 before the release build.
- The released executable is the hardware-validated build. Changing the toolchain means
  a new build and new validation.
- No release so far has reached the Reproduced level. 0.1.0 is at the Dated-release
  match level (THIRD_PARTY.md, D-031).
