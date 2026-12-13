# Implementation notes (M1)

These notes describe how the code realizes [DESIGN](DESIGN.md) and
[PROTOCOL](PROTOCOL.md). They define no new behaviour. Wherever they disagree with
PROTOCOL.md, PROTOCOL.md is right and the code is wrong.

Verification levels, as in the ROADMAP:
- **measured on Linux**: built, inspected or tested on the workstation;
- **static assessment**: derived from the binary or the source, not from a run;
- **estimate**: an informed estimate;
- **verified on hardware**: nothing yet.

## Source layout

```
runner/w9x.h      portable API: limits, INI, names, CRC, job, result, heartbeat
runner/ini.c      INI subset parser and CRLF writer (PROTOCOL §5)
runner/names.c    job/root IDs, file names, reserved device names, patterns (§4, §6)
runner/crc32.c    CRC-32 (zlib polynomial), table built at startup
runner/job.c      job.ini validation, command line, result.ini and runner.ini formatting
runner/win.h      Win32 helpers shared by the three files below
runner/fs.c       paths, small reads, copy with CRC, listing, bounded tree delete
runner/proc.c     timer (QPC, GetTickCount fallback), PE check, CreateProcessA
runner/main.c     configuration, lock, log, heartbeat, recovery, claim, execution, publication
runner/tests/test_core.c   host tests of the four portable files, plus the vector runner
runner/tests/test_fsdiag.c fs.c failure diagnostics against a scripted Win32 stand-in
cli/proto.py      Python twin of the portable C code
cli/rootfs.py     mount check, marker check, dir_fd-contained operations
cli/w9xrun.py     the commands
w9xrun            launcher
vectors/*.txt     shared vectors, read by both the C and the Python tests
tests/            Python tests; simrunner.py is a test double of the runner
tests/test_targets.py      several roots in one share (M3): routing, isolation, store
tests/test_compat.py       0.1.0 runner logic and CLI against the M3 layout; mutation controls
tools/inspect.py  static inspection of the executable
```

The portable files (`ini.c`, `names.c`, `crc32.c`, `job.c`) include no Windows header.
They are built three ways:
- with GCC as strict C89 (`-std=c89 -pedantic -Werror`);
- with Clang under AddressSanitizer and UBSan;
- with OpenWatcom (`-za`).

The Win32 files use only the APIs listed by `make inspect`.

## Vector format

One case per line, with space-separated fields. `\xHH` encodes one byte, so spaces,
backslashes, CR, LF and non-ASCII bytes inside a field are always escaped. `\-` is the
empty field. Lines starting with `#` are comments.

| File | Fields |
|---|---|
| `names.txt` | kind (`jobid`, `file`, `pattern`, `rootid`, `arg`), expected (`1`/`0`), value |
| `match.txt` | expected, pattern, name |
| `cmdline.txt` | `ok`/`err`, expected command line, arguments… (executable `C:\W\run\T.EXE`) |
| `ini.txt` | `ok`/`err`, sections, keys, content |
| `job.txt` | `ok`/`err`, directory ID, content of `job.ini` |
| `marker.txt` | `ok`/`err`, root directory name (`\-` = share-level root), computer name (`*` = not compared, `\-` = unavailable), content of the marker |

`names.txt` also holds the kinds `rootdir` (PROTOCOL §2.2) and `computer` (§3).

## Points the specification leaves to the implementation

- **`max_exe_path`** follows PROTOCOL §6 (D-026), which includes a worked example. The
  C and Python formulas are checked against each other on every `cmdline.txt` vector,
  and a unit test pins the worked example.
- **A file that cannot be read during collection** gives `error_stage=collect`, with
  the name in `error_detail`. The other collected files are still published.
- **A rejected job's inputs** come back in `results/<id>/job/` unverified, because they
  are the evidence of the rejection. For every other state, the CLI verifies them
  against `job.ini`.
- **Incomplete directory listings.** `fs_list` treats any end of `FindNextFileA` other
  than `ERROR_NO_MORE_FILES` as an error. A failed listing of `running/` or `results/`
  leaves recovery incomplete, and it is retried at the next poll. A failed listing of the
  working directory gives `error_stage=collect`. M2 confirms that the Windows 98
  redirector ends listings with that code.
- **Failure diagnostics.** `fs.c` records each failing Win32 call in `fs_diag`: the
  operation, the path or paths, and `GetLastError()` captured immediately after the
  call, before any cleanup call can overwrite it. For `MoveFileA` it also records the
  attributes of the source and the destination afterwards. The runner logs this with the
  name of the step, for example `publish step 3 (move job directory) failed: MoveFileA
  error 5 [T:\running\<id>] -> [T:\results\<id>\job]; afterwards source attributes
  0x00000010, destination absent`. `runner/tests/test_fsdiag.c` checks the capture
  order against a scripted Win32 stand-in (`runner/tests/shim/`).
- **Stop during publication retries.** Ctrl+C ends the retry loop. The result stays
  unpublished, and recovery at the next start reports the job as `interrupted`.
- **The runner never allocates from the heap.** All buffers are static or on the stack.
  The OpenWatcom startup code allocates its own small heap (environment, argv).

## Several roots in one share (M3, 0.2.0)

- **Where the root is.** The runner keeps `share_root` (`g_base`) and the operational
  root (`g_share`: `g_base` or `g_base\root_dir`) apart. Every share path is built from
  `g_share`, exactly as in 0.1.0, so the queue, recovery, publication and heartbeat code
  is unchanged.
- **Marker.** `w9x_marker_check` (job.c) and `proto.check_marker` implement PROTOCOL §3
  for both components and are checked against `vectors/marker.txt`. The runner passes
  its computer name, and the CLI passes none, so the CLI checks only the syntax of
  `computer`.
- **Finding the root directory.** The runner lists `share_root\*` the first time the
  root is validated, and again after any failed validation. It is not listed at every
  poll: once the root is valid, the per-poll cost stays at one marker read and three
  attribute checks, as in 0.1.0. An entry counts if its long name or its short alias
  matches, ASCII case-insensitively.
- **CLI comparison.** The CLI compares with `str.casefold`, a superset of the ASCII
  comparison. A non-ASCII name that folds onto the root directory name, such as one
  starting with KELVIN SIGN, therefore counts as a duplicate and makes the root unusable.
  The CLI also requires the exact spelling. The runner does not, because 9x compares
  names case-insensitively anyway.
- **Same filesystem.** The CLI compares `st_dev` of the share and of the opened nested
  root. Through GVFS every entry of the FUSE mount has the same `st_dev`, so there the
  check catches only a local mount stacked over the name.
- **Computer name.** `GetComputerNameA` is called once at startup into a 16-byte
  buffer. If it fails, for example with a name longer than 15 characters, the name is
  empty, and a marker with `computer` is refused.
- **Store.** `load_config` resolves the store once: `<store>` for the share-level root,
  or `<store>/roots/<root_id>` for a nested root. `wait`, `status` and `cleanup` use
  that directory. Before reusing an existing copy, `collect` calls `check_collected`,
  which runs `compare_collected`, the comparison `cleanup` uses before deleting
  (D-035).
- **Output.** `target_info` adds `target` and `root_id` to every JSON object except
  errors, in both modes. Without targets, the text output is that of 0.1.0, and
  `status` prints the configured `root` as 0.1.0 did. `tests/test_compat.py` compares
  the two CLIs command by command on one root.
- **What the host tests cannot show.** The Win32 part of the runner (`main.c`) is not
  host-tested. `tests/test_compat.py` compiles the baseline 0.1.0 configuration and
  root checks with file-system stubs, but neither 0.1.0 nor 0.2.0 Win32 code runs on
  Linux. The runner's nested-root listing and `GetComputerNameA` are checked statically
  only, until the hardware tests P1–P9 (ROADMAP M3).

## Measurements

The values below are **measured on Linux** with OpenWatcom 2.0 beta (Dec 2026 build)
using `make runner inspect`. The rows marked otherwise are **static assessments** or
**estimates**.

| Item | Value |
|---|---|
| `W9XRUN.EXE` size | 48,128 bytes |
| PE | PE32, console, subsystem 4.0 |
| Code (`_TEXT`) | 36,696 bytes, 19,799 of which come from the runner's own objects |
| Initialized data (`CONST`, `CONST2`, `_DATA`) | 4,678 bytes |
| Zero-initialized data (`_BSS`) | 78,417 bytes. Largest: `main.c` 42,721 (INI, job and result structures, file text), `fs.c` 32,768 (copy buffer), `crc32.c` 1,028 |
| Stack | 1 MiB reserved, 64 KiB committed (linker defaults) |
| Heap | 8 KiB reserved (linker default). Used only by the C runtime startup |
| Imports | `KERNEL32.DLL`: 54 functions. `USER32.DLL`: `CharUpperA` (see below) |
| Instructions (static assessment) | 100 of 100 linked modules disassembled, 11,485 instructions. No i486, Pentium, P6, MMX or SSE instructions |
| x87 (static assessment) | One `fnclex` in the runtime's `_ClearFPE`. It is reached only from the runtime's floating-point signal handler, never in normal operation. The runner's own code has no floating point (`-fpc`). No FPU emulator is linked |
| Peak stack depth (estimate) | under 8 KiB. The deepest path is about 5 KiB of local buffers |
| Image in memory (static assessment) | `SizeOfImage` 143,360 bytes |
| Process working set (estimate) | under 300 KiB on top of what Windows itself needs for a console process. To be measured on hardware (M2 test 17) |

### 0.2.0 build (M3)

**Measured on Linux** with the same toolchain, built into `build/ow-0.2.0/` (the
validated 0.1.0 executable in `build/ow/` was left untouched):

| Item | 0.1.0 (validated, `archive/v0.1.0`) | 0.2.0 |
|---|---|---|
| `W9XRUN.EXE` size | 50,688 bytes | 53,248 bytes |
| Code (`_TEXT`) | 38,776 bytes | 39,928 bytes |
| Zero-initialized data (`_BSS`) | 78,953 bytes | 79,241 bytes |
| Imports | `KERNEL32.DLL`: 54, `USER32.DLL`: `CharUpperA` | `KERNEL32.DLL`: 55 (adds `GetComputerNameA`), `USER32.DLL`: `CharUpperA` |
| Instructions (static assessment) | 12,178, nothing above the 386 | 12,543, nothing above the 386 |
| x87 (static assessment) | the runtime's `fnclex` only | the runtime's `fnclex` only |

The 48,128-byte figure in the table above is from the M1 build, before the M2
diagnostics were added. Both 0.1.0 and 0.2.0 exceed the DESIGN §9 target of 48 KiB
(49,152 bytes). That target is not a hard limit, and the overrun is recorded here.

### Import of `USER32.DLL!CharUpperA`

The OpenWatcom C runtime startup code pulls in this import (multibyte support in
`mbcupper.c`, reached from the environment setup). The runner's own code does not call
it. It is accepted by D-025, and `make inspect` fails on any other `USER32.DLL` import.
