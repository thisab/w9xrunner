# Using W9xRunner

Status: implemented (M1) and tested on Linux against a simulated runner only. **Nothing
here has been verified on Windows 95/98 hardware yet** (ROADMAP M2).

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

Global options (`--config`, `--root`, …, `--json`) go **before** the command.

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

`<store>/<job_id>/` holds:
- `result.ini`, `stdout.txt` and `stderr.txt`;
- `files/`, holding the collected files;
- `job/`, holding the returned inputs;
- `collected.ok`, written last, which lists every file with its size and CRC.

Collection is done in a hidden temporary directory, which is renamed only when complete.
`cleanup` compares the share against `collected.ok` and the local files.

## 3. Windows runner

### Files on the test machine

```
C:\W9XRUNNER\W9XRUN.EXE   the runner
C:\W9XRUNNER\config.ini   the [runner] section (see config.example.ini)
C:\W9XRUNNER\runner.lck   lock file, held open while the runner runs
C:\W9XRUNNER\runner.log   log (truncated at start when over 256 KiB)
C:\W9XRUNNER\work\<id>\   local copy of each job: run\ (working dir), stdout.txt, stderr.txt
```

`W9XRUN.EXE [local_root]` starts the runner (default local root `C:\W9XRUNNER`; it must
be an existing `X:\NAME` directory). `W9XRUN.EXE -v` prints the version and the OpenWatcom
runtime notice. Stop it with Ctrl+C or Ctrl+Break. It writes a final `stopping`
heartbeat and exits after the current job.

At startup the runner:
1. takes the lock file;
2. reads `config.ini`;
3. waits until the share root is usable: marker, `root_id` and subdirectories;
4. exits with status 3 if `runner.ini` shows another live runner on the same root;
5. publishes every leftover job in `running/`, and every result without `result.ini`,
   as `interrupted`.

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
python3 - > build/deploy/config.ini <<'EOF'
import sys
sys.path.insert(0, "cli")
import proto
with open("config.local.ini", "rb") as f:
    s = proto.parse_ini(f.read())
sys.stdout.buffer.write(proto.format_ini("runner", list(s["runner"].items())))
EOF
cat build/deploy/config.ini        # check share_root, root_id, forbid
```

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

