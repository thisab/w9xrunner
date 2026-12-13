# W9xRunner design

Status: design frozen 2026-12-06 (D-024), implemented (M1) and verified on Windows 98 SE
for normal operation (M2). Several runners in one share (M3, D-032 to D-034) are
implemented and host-tested, **not verified on hardware**. The
normative protocol is [PROTOCOL.md](PROTOCOL.md), the rationale for each decision is in
[DECISIONS.md](DECISIONS.md), and the provisioning steps are in [SETUP.md](SETUP.md).

## 1. Goals and constraints

The goal is to run an executable built on Linux on a physical Windows 95/98 computer and
collect its exit code, output and timings without manual work on the test machine.

The priorities, in order:

1. **Filesystem safety.** Other data, including personal documents, may live on the same
   server. Neither component may touch anything outside its dedicated roots
   (SECURITY.md).
2. **Deterministic, conservative recovery.** A job runs at most once, partial data is
   never taken for a result, and every outcome is classified.
3. **Legacy compatibility and low footprint.** The runner uses the Win95 API surface,
   386 integer instructions and no FPU, and must not distort benchmarks.
4. **Minimal code.** One runner, one job at a time, files only, no dependencies. Features
   that are not required are deferred (§11).

## 2. Components

```
Linux workstation              SMB server                  Windows 95/98 machine
w9xrun (Python CLI) --SMB-->   dedicated share   <--SMB--  W9XRUN.EXE (runner)
                               marker, runner.ini            | copy to C:\W9XRUNNER\work\<id>\run
local result store             jobs/ running/ results/       | CreateProcessA
                                                             v
                                                          test executable (local disk)
```

### 2.1 Runner (`runner/`)

A Win32 console program built with OpenWatcom v2 (`-bt=nt -3r -fpc`), with the runtime
linked statically. It imports `KERNEL32.DLL`, plus `USER32.DLL!CharUpperA` from the
OpenWatcom runtime startup (D-025).

| File | Contents | Portable C89, host-tested |
|---|---|---|
| `ini.c` | The INI subset: parsing and writing (PROTOCOL §5) | yes |
| `names.c` | Validation of job IDs, file names, patterns, root directory names and computer names; wildcard matching | yes |
| `crc32.c` | CRC-32 | yes |
| `job.c` | Validation of `job.ini` and of the root marker, command-line building, formatting of `result.ini` and `runner.ini` | yes |
| `fs.c` | Path joining with a `MAX_PATH` check, copying with CRC, moves, bounded deletion of local work directories | Win32 |
| `proc.c` | PE check, `CreateProcessA` with redirection, wait and terminate, timing (QPC or tick) | Win32 |
| `main.c` | Configuration, lock file, log, heartbeat, main loop, claim, publication, recovery | Win32 |

All parsing and validation lives in the portable files. They are tested on Linux with
GCC (`-std=c89 -pedantic -Werror`) and with Clang plus ASan and UBSan. The Win32 files
are thin wrappers and are tested on the hardware (ROADMAP M2).

### 2.2 CLI (`cli/`)

Python 3.11+, standard library only. It consists of three modules and an entry script:

- `proto.py`: INI, names, CRC, and the job, result and heartbeat formats;
- `rootfs.py`: root, mount and marker checks, plus operations kept inside the root;
- `w9xrun.py`: the commands;
- `w9xrun`: the entry script, which runs without installation.

### 2.3 Shared vectors (`vectors/`)

Plain-text tables of names, INI inputs and command lines, each with its expected
outcome. The C tests and the Python tests read the same files, which keeps the two
validators in agreement.

## 3. Configuration

A single INI file in the PROTOCOL §5 format holds a `[cli]` section and a `[runner]`
section. The tracked file `config.example.ini` shows generic values. The real
environment goes in `config.local.ini`, which git ignores. On Windows, the runner reads
`<local_root>\config.ini`, a copy of that file (or of its `[runner]` section).

### 3.1 `[runner]`

The runner is started by hand as `W9XRUN.EXE [local_root]`. `local_root` defaults to
`C:\W9XRUNNER` and must be of the form `X:\NAME`: not a drive root, not UNC.

| Key | Default | Notes |
|---|---|---|
| `share_root` | required | A drive root (`W:\`) or a UNC share root (`\\fileserver\W9XRUNNER` or `\\192.0.2.10\W9XRUNNER`) |
| `root_dir` | absent | The root directory name of a nested root (PROTOCOL §2.2), e.g. `PC2`. Absent: the share-level root, as in 0.1.0. An empty or invalid value is refused |
| `root_id` | required | Must match the marker of the operational root |
| `poll_ms` | 2000 | 1000–60000 |
| `work_keep` | 10 | The number of local work directories kept (0–100) |
| `min_free_kb` | 4096 | Local free space kept in reserve beyond the job's size |
| `forbid` | empty | A `;`-separated list of path prefixes (drives or UNC) that the runner refuses as `share_root`, as the operational root `share_root\root_dir` or as the local root, and never opens |

The operational root is `share_root` itself, or `share_root\root_dir`. Every share path
the runner uses is built from it. A computer binding is configured in the marker, not
here (PROTOCOL §3, D-033).

The heartbeat interval (2000 ms) and the wait slice (250 ms) are constants.

### 3.2 `[cli]`

The CLI looks for its configuration in this order: `--config`, then `$W9XRUN_CONFIG`,
then `config.local.ini` next to the `w9xrun` script, then
`~/.config/w9xrunner/config.ini`. Options given on the command line override the file.

| Key | Meaning |
|---|---|
| `root` | The share's directory as Linux sees it, e.g. `/mnt/smb/w9xrunner` (CIFS mount) or `/run/user/1000/gvfs/smb-share:server=fileserver,share=w9xrunner` (GVFS) |
| `root_id` | The expected `root_id` |
| `mount_check` | `cifs` (default): the root must be a mount point of type `cifs` or `smb3`. `gvfs`: the root must be an `smb-share:` directory directly inside the current user's GVFS FUSE mount (`/run/user/<uid>/gvfs`, type `fuse.gvfsd-fuse`). `none` is for tests on temporary directories only |
| `mount_source` | Optional. A `;`-separated list of accepted sources, compared case-insensitively, e.g. `//fileserver/W9XRUNNER;//192.0.2.10/W9XRUNNER`. With `cifs` it is compared with the mount source; with `gvfs`, with `//<server>/<share>` taken from the directory name |
| `store` | The local result store. Default: `~/.local/state/w9xrunner/results`. It must not lie inside the share |

**Targets** (D-032). Without any `[target-<name>]` section, `root_id` addresses the
share-level root exactly as in 0.1.0. With one or more such sections, each names an
operational root, and every command must select one with `--target <name>` or
`W9XRUN_TARGET`. There is no default target, and a `root_id` in `[cli]` or on the command
line is refused. `<name>` has 1–25 characters from `a–z 0–9 _ -`.

| Key in `[target-<name>]` | Meaning |
|---|---|
| `root_id` | Required. The expected `root_id` of that root |
| `root_dir` | The root directory name of a nested root. Absent: the share-level root |

No other key is accepted in a target section. Two targets may not share a `root_id` or a
`root_dir` (case-insensitive), and at most one may omit `root_dir`. The share settings
(`root`, `mount_check`, `mount_source`, `store`) stay in `[cli]` and apply to every
target.

**Result store layout** (D-034). The share-level root uses `<store>/<job_id>/`, as in
0.1.0. A nested root uses `<store>/roots/<root_id>/<job_id>/`. The target name plays no
part in the path, so renaming a target keeps its collected results.

## 4. Execution model

The runner is a single thread running one loop:

```
start: lock, config, computer name, check root (marker, subdirectories; for a nested
       root also its directory name in the share's top level), check for a second
       runner on this root, recover
loop:  every poll_ms: check marker, list jobs/, claim the oldest -> validate -> deploy
       -> execute -> collect -> publish (with retries) -> prune old work dirs
       heartbeat published every 2000 ms, independently of poll and wait intervals
```

- **Polling:** `FindFirstFileA` on `jobs\*`, then `Sleep`. Change notifications are not
  used.
- **Separate timers:** the wait slice (250 ms), the poll interval and the heartbeat
  interval (2000 ms) are independent. The loop computes the time until the next deadline
  and waits or sleeps for at most that long.
- **Starting the process:** `CreateProcessA` is called with:
  - `lpApplicationName` set to the full local path;
  - a command line built under PROTOCOL §6.1;
  - `bInheritHandles=TRUE`, where only the three standard handles are inheritable;
  - `STARTF_USESTDHANDLES`, with stdin, stdout and stderr as local files;
  - the working directory set to `run\`.

  Using files rather than pipes means the child cannot deadlock on a full pipe.
- **Error mode:** at startup, `SetErrorMode(SEM_FAILCRITICALERRORS |
  SEM_NOGPFAULTERRORBOX)`. It is **unverified** whether 9x passes this setting to child
  processes and suppresses the "illegal operation" dialog. If not, a crashing child shows
  a dialog and ends as `timed_out`.
- **Termination:** `TerminateProcess` is followed by waiting until the handle is
  signalled. Child processes of the job are **not** terminated, because 9x has no job
  objects. Any of them still running may hold files open in `run\`.
- **Single instance on the machine:** the runner creates `<local_root>\runner.lck` with
  share mode 0 and keeps it open while it runs. A second runner fails to open it and
  exits.
- **Local layout:**
  ```
  C:\W9XRUNNER\  config.ini  W9XRUN.EXE  runner.log  runner.lck
                 work\<id>\  stdin.txt  stdout.txt  stderr.txt  run\
  ```
  `runner.log` is truncated at startup once it passes 256 KiB. Work directories beyond
  `work_keep` are deleted oldest first. Deletion happens only under `work\<valid-id>\`,
  with recursion bounded at depth 8, because programs may create subdirectories. Windows
  9x has no symbolic links or reparse points to follow.

## 5. Timing

- **Source:** QPC (`timing_source=qpc`) if `QueryPerformanceFrequency` returns a nonzero
  frequency, otherwise `GetTickCount` (`tick`). On 9x the QPC is expected to run from the
  1 193 182 Hz PIT, and GetTickCount's resolution may be about 55 ms. Both are
  **unverified**.
- **Arithmetic:** integers only. QPC differences use OpenWatcom's `unsigned __int64`,
  which is integer code without the FPU. They are converted with
  `ms = (d / hz) * 1000 + ((d % hz) * 1000) / hz`, which cannot overflow for any
  duration within the timeout limit. Tick differences use unsigned 32-bit subtraction,
  which survives one wrap (49.7 days). That exceeds the 24-hour timeout limit.
- **Phases:**
  - `deploy_ms`: from the claim to the end of the local copy;
  - `exec_ms`: from just before `CreateProcessA` to the observed end of the process;
  - `collect_ms`: from the end of the process to just before `result.tmp`;
  - `total_ms`: from the claim to just before `result.tmp`.

  SMB transfers never count toward `exec_ms`. `exec_end_uncertainty_ms` reports any delay
  in observing the end of the process (PROTOCOL §9.2).

## 6. At-most-once execution and recovery

A job is executed only right after the runner itself has moved it into `running/`, and
it is never moved back. Recovery (PROTOCOL §10) publishes everything found in `running/`
as `interrupted` and executes nothing. Recovery runs at startup and after an ambiguous
claim, and the single-threaded runner has no job in progress at those moments. Because
of this, no local journal is needed.

These properties rest on three assumptions: one runner per root, renames that are atomic
on the server, and no manual moves. **The design does not provide exactly-once
execution.** An interrupted job may have run partly or fully, and is never rerun
automatically. PROTOCOL §10.1 lists what is not guaranteed.

## 7. Failure handling

| Failure | Behaviour | Automatic? |
|---|---|---|
| Unpublished submission | Ignored. `cleanup` removes it after one hour | yes |
| Malformed job, name, size or CRC | `rejected` | yes |
| Not PE, or `CreateProcessA` fails | `failed_to_start` | yes |
| Process crash | `completed` with the exception code. `timed_out` if a dialog blocks the process | yes |
| Timeout | `TerminateProcess`, wait, `timed_out` (descendants survive) | yes |
| Local disk full or copy failure | `infrastructure_error`, with stage and error code | yes |
| SMB unavailable while idle | The poll fails and is logged. The runner retries at each poll. The heartbeat goes stale | yes, once the share is back |
| SMB unavailable during execution | The child runs from the local disk and is unaffected. Heartbeat writes fail. Publication retries until it succeeds | yes, once the share is back |
| Runner killed, crash, power loss | Next start: recovery publishes `interrupted` | yes, at the next start |
| Ambiguous claim | Not executed. Recovery publishes `interrupted` | yes |
| OS hang | Stale heartbeat. The CLI's `wait` ends with code 106 | **no**: needs a manual reset |
| Marker missing or wrong | The runner sets `state=error` and claims nothing. The CLI exits with code 105 | once fixed |

**Heartbeat during blocked filesystem operations.** The runner is single-threaded, so a
blocked SMB call (the 9x redirector can block for tens of seconds) delays the heartbeat,
the timeout check and the detection of process end. The CLI then reports the runner as
stale, not dead. Timeouts are enforced late but still enforced, and the delay shows up in
`exec_end_uncertainty_ms`.

## 8. CLI behaviour

- **`submit`** validates the job locally (PROTOCOL §4–6), publishes it (§7) and prints
  the job ID.
- **`wait`** polls for `result.ini` every second and watches the heartbeat. When the
  result is complete it copies it to `<store>/<id>/` and checks each file's size and CRC.
  It then writes `<store>/<id>/collected.ok`. If its local `--timeout` expires it exits
  with code 106 and leaves the job untouched.
- **`run`** is `submit` followed by `wait`. It prints the remote stdout to stdout, the
  remote stderr to stderr, then a summary line. With `--json` it prints only one JSON
  object instead.
- **`status`** shows the root and marker checks, observes the heartbeat for up to 10 s
  (alive, stale or unreadable), and lists pending, running, complete, incomplete,
  collected and unknown entries.
- **`cleanup`** lists what it would delete. It deletes only with `--apply`
  (SECURITY §4).

**Argument separator:** `w9xrun run [options] EXE [-- ARG ...]`. All options come before
`EXE`. Anything after `--` is passed to the program verbatim. Any other word after `EXE`
is a usage error.

### 8.1 Exit status of `run` and `wait`

| Code | Meaning |
|---|---|
| 0–99 | `completed`, with exactly this remote exit code |
| 100 | `completed`, with a remote exit code of 100 or more (4294967295 is the largest) |
| 101 | `failed_to_start` |
| 102 | `timed_out` |
| 103 | `interrupted` |
| 104 | `infrastructure_error` or `rejected` |
| 105 | Local error: usage, configuration, mount, marker, validation or I/O |
| 106 | The local wait limit was reached, and the job is unfinished |

Every remote code of 100 or above maps to 100. That includes codes Windows reports as
negative values or as exception codes, such as `0xC0000005`. The local exit status cannot
carry more than 8 bits, so the complete value is always kept elsewhere:

- `result.ini` holds it as unsigned decimal;
- the local store holds a copy of `result.ini`;
- the summary line shows it in decimal and in hex;
- the JSON output carries it as `exit_code` (unsigned), `exit_code_hex` (e.g.
  `"0xC0000005"`) and `exit_code_signed` (e.g. `-1073741819`).

## 9. Resource budget (targets, measured during hardware verification)

| Item | Target |
|---|---|
| `W9XRUN.EXE` | ≤ 48 KiB |
| Memory | Static buffers, including a 32 KiB copy buffer. No heap use that grows with the job |
| Idle activity | One directory listing per `poll_ms` and one 512-byte write every 2 s |
| During execution | One 512-byte write every 2 s. No reads from the share |

Windows 9x provides neither `GetProcessMemoryInfo` nor `GetProcessTimes`. The hardware verification measures
with System Monitor and with an A/B CPU-bound benchmark, run once with the runner idle
and once without it.

## 10. Build

The build uses GNU make, run from the repository root:

- `make test`: builds the portable C files with GCC under strict C89 and runs their
  tests, then runs the Python `unittest` suite.
- `make sanitize`: the same, with Clang plus ASan and UBSan.
- `make runner WATCOM=<path>`: builds `build/ow/W9XRUN.EXE`. The portable files are
  compiled with `-za`. The Win32 files need OpenWatcom extensions for `windows.h`.
- `make inspect`: checks the imports with `objdump` (`KERNEL32.DLL`, plus only
  `CharUpperA` from `USER32.DLL`, D-025), and runs a
  `wdis` scan for instructions above the 386 (`cpuid`, `rdtsc`, `cmov*`, `bswap`,
  `cmpxchg`, `xadd`) and for x87 instructions. Its output is a static assessment only.

## 11. Estimated size

| Part | Lines |
|---|---|
| Runner, portable files | 500–650 |
| Runner, Win32 files | 650–850 |
| Runner, host tests | 250–350 |
| CLI | 650–850 |
| CLI tests, including a ~150-line simulated runner | 500–700 |
| Vectors, Makefile, `config.example.ini` | 150–200 |
| **Total** | **≈ 2 700–3 600** (about 1 800–2 350 of it production code) |

This replaces the earlier estimate of 4 600–6 600 lines. The simplifications are:
- no local journal;
- recovery always ends in `interrupted`, with no resumed publication;
- a lock file instead of a mutex plus a lock file;
- a second runner is detected only at startup;
- a fixed heartbeat interval;
- the 64-bit helper module is replaced by the compiler's 64-bit integers;
- no `--sanitize` option;
- fewer modules.

## 12. Out of scope

The following are excluded until a decision says otherwise:
- a TCP or Winsock agent, an HTTP service or any other network protocol;
- a GUI, a database, an installer or automatic startup;
- a scheduler for several machines, or containers. Several machines are supported only
  as explicitly addressed, independent roots in one share (D-032), with no load
  balancing and no job routing by the system;
- runtime dependencies, or any dependency on SplitWeb;
- automatic system administration;
- per-job heartbeat settings;
- nested job directories;
- 16-bit executables.

Possible later extensions: StartUp-folder instructions (after hardware verification), screenshot
collection, GUI testing, other operating systems, a serial transport, a hardware reset.
