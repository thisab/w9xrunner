# Hardware verification (M2)

Status: **in progress.** The first publication failure was caused by SMB1 batch oplocks.
It was resolved by disabling oplocks on the dedicated share (§4.1, D-027). The basic,
non-disruptive tests pass (§4.2). The disruptive tests (H10 crashes, H11, H12, H13, H-PUB)
and the manual H17 and H19 have not been run yet.

Three levels of evidence are kept apart in this file and are never merged:

| Level | Meaning | Where |
|---|---|---|
| **Hardware** | observed on the physical test machine | §4, from `build/m2/results-*.jsonl` |
| **Host simulation** | Linux tests against the simulated runner (M1) | §5 |
| **Static assessment** | derived from the binary or the source | §6 |

A test that passed in simulation or by inspection is still **unverified** on hardware
until §4 says otherwise. Windows 95 and 486-class CPUs remain unverified until they are
tested on such hardware.

## 1. Preconditions

1. M2 is approved, and the operator has confirmed that the manual setup is complete:
   - the dedicated share is provisioned ([SETUP.md](SETUP.md));
   - the Samba create/delete check is done in both directions;
   - `config.local.ini` holds the real `root_id` in `[cli]` and `[runner]`.
2. The CLI reaches the share **only through `w9xrun`**. During M2 the driver uses
   `status`, `run`, `submit` and `wait`. `cleanup` is not used without explicit approval.
3. The test machine has the runner deployed (§2) and running.

## 2. Build and deployment

On Linux:

```sh
make test runner inspect hwtests WATCOM=/path/to/openwatcom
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
(cd build/deploy && sha256sum *.EXE config.ini > SHA256.TXT)
cat build/deploy/config.ini
```

The `T_*.EXE` programs are **not** copied to the test machine. The driver submits them
as jobs. Only `W9XRUN.EXE` and `config.ini` are installed by hand. Move them by a
channel the operator trusts, and do not leave them in the share root.

On the test machine (MS-DOS Prompt; `W:` is the share's drive letter):

```bat
mkdir C:\W9XRUNNER
copy <source>\W9XRUN.EXE C:\W9XRUNNER
copy <source>\config.ini C:\W9XRUNNER
dir /a C:\ > C:\W9XRUNNER\BEFORE.TXT
C:\W9XRUNNER\W9XRUN.EXE -v
dir /a W:\
type W:\.w9xrunner-root
C:\W9XRUNNER\W9XRUN.EXE
```

`W9XRUN.EXE -v` is the first import check. The Windows loader refuses to start a
program with an unresolved import. A loader error at this step, such as a missing
export `KERNEL32.DLL:GetCommandLineW`, settles H-API as failed.

On Linux:

```sh
./w9xrun status                                   # H01 by hand: marker ok, runner alive
python3 hwtests/m2.py --setup-confirmed --only H01,H02
python3 hwtests/m2.py --setup-confirmed           # everything, in order; H20 last
```

`--local-root` must match the runner's local root (default `C:\W9XRUNNER`). H06 derives
its 1023-byte command line from it.

## 3. Checklist

ROADMAP M2 numbers in brackets. **A** marks a test that `hwtests/m2.py` runs; **M** marks
a test where the operator acts or observes, and the driver records the answers.

| ID | Test | Programs | Expected |
|---|---|---|---|
| H00 [1] | Marker visible under its long name from 98 (`dir /a`, `type`) | – | `.w9xrunner-root` listed and readable |
| H01 | `status` | – (A) | marker valid, runner alive |
| H02, H-API [15, 16] | Imports resolve; `GetCommandLineW` and `GetModuleFileNameW` behaviour; `MoveFileExA`; QPC frequency; `GetTickCount` step; inherited error mode; local listing end code | `T_PROBE` (A) | starts and exits 0. The values are recorded as observed |
| H03 [3] | stdout, stderr, empty stdin, collected files, case kept, an invalid name skipped | `T_OUT basic 5` (A) | exit 3; 5+5 lines; `Mixed_Case.Name.log OUT1.LOG data.bin`; `collect_skipped=1` |
| H04 [4] | Exit codes 0, 1, 99, 100, 255, 256, 0xC0000005 | `T_EXIT` (A) | full code kept; local status per README |
| H05 [5] | Argument vectors | `T_ARGS` (A) | `argv[1..]` identical to the submitted arguments |
| H06 [6] | Command line of exactly 1023 bytes; 1024 refused | `T_ARGS` (A) | `cmdline_len=1023`; CLI status 105 for 1024 |
| H07 [7] | Collect patterns `?ut1.*`, `MIXED*` | `T_OUT basic 1` (A) | `Mixed_Case.Name.log OUT1.LOG` |
| H08 [8] | Timeout of a busy and of a blocked process | `T_SPIN busy|block` (A) | `timed_out` (102), `exec_ms` ≈ 10000 |
| H09 [9] | Heartbeat during a 40 s job | `T_SPIN sleep 40` (A) | every sample alive and busy, with the job id |
| H10 [10] | Error mode inherited; NULL write; division by zero; no blocking dialog | `T_CRASH` (A+M) | `completed`, 0xC0000005 and 0xC0000094, no dialog |
| H11 [11] | Runner killed during execution, restarted | `T_SPIN sleep 90` (A+M) | `interrupted` (103), started once |
| H-PUB | **Win32-only fix 1:** collected-file list kept intact across a publication retry, after a file that cannot be opened | `T_HOLD 60 512 300` (A+M) | 60 unique files, `A_LOCK.LOG` not collected, `error_stage=collect`, retry in `runner.log` |
| H-LIST | **Win32-only fix 2:** a directory listing is complete only if it ends with `ERROR_NO_MORE_FILES` | H01–H04, H02, H12 | jobs claimed at all (share listings end normally); probe reports 18 locally; with the share unplugged, listing errors are logged and the runner recovers |
| H12 [12] | Network lost while idle and during execution | `T_SPIN sleep 60` (A+M) | runner recovers, result published |
| H13 [13] | Second runner: same local root, same share root | – (M) | refused (lock file), exit 3 (heartbeat check) |
| H14 [14] | Rename visibility and latency | from H03, H18 (A) | `wall_s` versus `total_ms` recorded |
| H17 [17] | Idle CPU, memory | – (M) | recorded as observed |
| H18 [2, 18] | Long names and case in both directions; all CLI operations through GVFS | `T_OUT list` (A) | inputs listed with case; output collected |
| H19 [19] | Nothing touched outside `C:\W9XRUNNER` and the share | – (M) | `BEFORE.TXT` and `AFTER.TXT` differ only as expected |
| H20 | **End to end:** SplitWeb's `SW_TEST.EXE` (SHA-256 `d64b46ee…2e68a69`) through W9xRunner, after the basic tests pass | `SW_TEST.EXE` (A) | exit 0, `RESULT: 30168 passed, 0 failed`, empty stderr; output identical to the Linux build except `platform:` and `time:` |

Not covered in M2 preparation: the Microsoft-runtime half of ROADMAP test 5. No
Microsoft-runtime toolchain is installed, and adding one needs approval.

## 4. Hardware results

### 4.1 2026-12-06, first deployment (reported by the operator)

Test machine: Pentium III, Windows 98 SE. Runner: `W9XRUN.EXE` 0.1.0 from commit
`f350a1f`, local root `C:\W9XRUNNER`, share on a mapped drive.

| Test | Result | Observation |
|---|---|---|
| H-API (import resolution) | **pass** | `W9XRUN.EXE -v` runs. Every import resolves on Windows 98 SE, including `GetCommandLineW`, `GetModuleFileNameW` and `USER32!CharUpperA`. What those functions return is not yet probed (H02) |
| Startup | pass | runner starts from `C:\W9XRUNNER`; QPC timer available |
| H00 | pass | dedicated share operational from Windows |
| H01 | pass | CLI validates the GVFS root; heartbeat alive, state idle |
| H04, first job (`T_EXIT 0`, `20261206-102722-c8f99c16`) | **fail** | claimed and executed. Publication then failed repeatedly ("publication failed, retrying"). `stdout.txt`, `stderr.txt` and `files/` exist under `results/<id>/`. `running/<id>/` was not moved to `results/<id>/job`, and `result.ini` is missing |

Follow-up, observed through `w9xrun status` only: the last heartbeat (seq 161) says
`stopping`, so the runner exited during the retries. The job was still in `running/`.
The 0.1.0 log did not identify the failing step or the error code. The runner now logs
both (IMPLEMENTATION.md, "Failure diagnostics").

**Cause** (operator's server-side evidence):
- `smbstatus` on the Samba server showed two persistent SMB1 **BATCH oplocks** on the
  job's files, after the runner had closed its handles. Windows 98 keeps a file it has
  closed open on the server while it holds a batch oplock.
- With those files still open, the server refuses to rename their directory, which is
  publication step 3 (moving `running/<id>` to `results/<id>/job`). The error code was
  not captured, because the 0.1.0 log did not record it.

**Correction:** the operator disabled oplocks on the dedicated share only (`oplocks =
no`, `level2 oplocks = no`; D-027, SETUP.md). After reconnecting and restarting the
runner:
- recovery published the original job as `interrupted`, without running it again.
  `w9xrun wait` collected it: state `interrupted`, `error_stage=recover`, local status
  103;
- a new `T_EXIT.EXE` job was claimed, executed and published as `completed`.

**Connection facts** recorded by the operator:
- the Linux GVFS connection negotiated **SMB2_10**, not SMB3;
- the Windows 98 client uses SMB1;
- Samba saw the Windows client at a different address from the one expected. The real
  address is kept in `config.local.ini`.

### 4.2 2026-12-06, basic non-disruptive tests (`hwtests/m2.py`, CLI only)

Same machine and share, with oplocks disabled. Runner instance `8c4b5159`, version
0.1.0. The exact `W9XRUN.EXE` build deployed at restart (the `f350a1f` build or the
diagnostic build) was not recorded. Driver records: [`validation/`](validation/README.md)
(`m2-results-20261206-104419.jsonl`, `m2-results-20261206-104640.jsonl`).

| Test | Result | Observed |
|---|---|---|
| H01 | pass | marker valid, runner alive |
| H02, H-API | pass | `T_PROBE` started and exited 0. Values below |
| H03 | pass | exit 3; 5 stdout and 5 stderr lines; stdin empty; collected `Mixed_Case.Name.log`, `OUT1.LOG`, `data.bin` (256 bytes intact); `bad name.log` skipped (`collect_skipped=1`) |
| H04 | pass | 0, 1, 99, 100, 255, 256 and 0xC0000005 kept in full; local statuses 0, 1, 99, 100, 100, 100, 100 |
| H05 | pass | 10 argument vectors, among them the empty argument, `a b`, `trail\`, `a\ b`, `%PATH%` and `^&|<>`: `argv` identical (OpenWatcom runtime only) |
| H06 | pass | 1023-byte command line accepted, `cmdline_len=1023`, `argv` intact; 1024 refused by the CLI (status 105) |
| H07 | pass | `?ut1.*` and `MIXED*` matched `OUT1.LOG` and `Mixed_Case.Name.log` |
| H08 | pass | busy loop: `timed_out`, `exec_ms` 10364, end uncertainty 0 ms. `Sleep(INFINITE)`: `timed_out`, `exec_ms` 10076, end uncertainty 4 ms |
| H09 | pass | 13 `status` samples during a 40 s job, every one alive. `busy` with the job id, then `idle`. `seq` advanced by 2 per sample, each about 3 s apart |
| H14 | observed | submit to collected: 1.5–2.2 s wall time for jobs with `total_ms` of 34–35 ms. Mostly polling (2 s runner poll, 1 s CLI poll) |
| H18 | pass | `Long_Input_Name.With.Dots.txt`, `UPPER.DAT` and `lower.dat` listed on 98 with case kept; `Returned_Long_Name.Output.log` collected |
| H20 | pass | SplitWeb `SW_TEST.EXE` (SHA-256 checked): exit 0, `RESULT: 30168 passed, 0 failed`, stderr empty, `exec_ms` 2742. The output matches the Linux build except `platform:`, `sizeof(sw_decoder)` (660 versus 736) and `time:`, the differences documented in SplitWeb's benchmarks |

H20 note: the driver first reported the output comparison as a failure. Its filter
omitted the documented `sizeof(sw_decoder)` difference. The same output was compared
again offline, without a new job. A re-evaluation record was appended to the JSONL
file, and the original record was kept. The driver now names each differing line.

**T_PROBE on Windows 98 SE (H02):**

| Item | Value |
|---|---|
| `GetVersion` | 0xC0000A04: 4.10, Windows 9x family |
| `GetCommandLineW` | exported and **working**: returns the command line, last error 0 |
| `GetModuleFileNameW` | exported as a **stub**: returns 0, error 120 (`ERROR_CALL_NOT_IMPLEMENTED`). The OpenWatcom startup copes with this, since every program ran |
| `MoveFileExA` | exported as a stub: returns 0, error 120. This confirms the premise of D-008 (ROADMAP test 15) |
| `USER32!CharUpperA` | present; `"abc"` → `"ABC"` |
| QPC frequency | 1,193,180 Hz (`result.ini` also reports `timing_source=qpc`) |
| `GetTickCount` step | 1–6 ms over 20 samples |
| Error mode inherited by the job | 0x0003 (`SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX`) |
| End of a local listing | error 18 (`ERROR_NO_MORE_FILES`). Share listings also end normally, since the runner claims jobs (H-LIST, first part) |

For each run, record: the date, the `W9XRUN.EXE` SHA-256, the test machine
(CPU, RAM, Windows version from `ver`), the driver's JSONL file, and per test the verdict
and the observed values. Failures are recorded as observed.

## 5. Host simulation (M1, Linux)

`make test` and `make sanitize`: the C core (277 checks) and 49 Python tests, including
end-to-end CLI runs against `tests/simrunner.py`. These runs cover:
- publication and claiming, recovery to `interrupted` without rerun;
- cleanup safety, containment (`strace`-checked), malformed input;
- simulated filesystem failures, exit-code mapping and argument quoting.

They do not execute any Win32 code.

## 6. Static assessment (M1, Linux)

`make inspect` (OpenWatcom 2.0 beta):
- `W9XRUN.EXE` is 48,128 bytes, PE32 console, subsystem 4.0.
- Imports: 54 `KERNEL32.DLL` functions, including the runtime's `GetCommandLineW`,
  `GetModuleFileNameW` and `MultiByteToWideChar`, plus `USER32.DLL!CharUpperA` (D-025).
- No i486, Pentium, P6, MMX or SSE instruction in any of the 100 linked modules.
- One x87 `fnclex`, in the runtime's floating-point fault handler only.

Whether those imports exist on Windows 95/98 is a hardware question (H-API).
