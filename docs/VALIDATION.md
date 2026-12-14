# Hardware verification (M2)

Status: **complete (2026-12-06).** Every mandatory test (§3.1) passed on the physical
test machine: Intel Pentium III 933 MHz, 512 MB physical RAM, Windows 98 SE configured
to use 150 MB. The failed records are kept as recorded (§4.1, §4.2 H20, §4.4). The
optional tests (§3.1) were **not executed**. No validation claim is made for them. The
closure, the validated build and the known limitations are in §7.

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

### 3.1 Acceptance scope (revised 2026-12-06, D-028)

W9xRunner is an internal development tool for SplitWeb, not a high-availability
service. M2 acceptance therefore covers normal operation on the target machine:

- **Mandatory:** H00, H01, H02/H-API, H03, H04, H04-MAX, H05–H09, H10, H14 (observed), H17 (qualitative),
  H18, H20, and the normal-path part of H-LIST.
- **Optional, not executed:** H11, H12, H13, H-PUB, H19, and the failure-path part of
  H-LIST. They stay documented, and `hwtests/m2.py` keeps them. They run only when named
  with `--only`. Until a run is recorded in §4, nothing in this file claims that the
  behaviour they cover works on hardware.

H19 would compare directory listings before and after the tests. Such a comparison does
**not** establish security containment, and W9xRunner provides none: submitted programs
run with the full permissions of the Windows session (SECURITY.md).

### 3.2 Tests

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
| H04-MAX | Exit code 4294967295 (0xFFFFFFFF) without a crash (D-029) | `T_EXIT` (A) | `completed`, exit code 4294967295, local status 100, result collected |
| H10 [10] | Error mode inherited; NULL write; division by zero; screen watched by the operator after each crash | `T_CRASH` (A+M) | (revised 2026-12-06) for each crash: the program runs and ends; `completed`; a valid nonzero 32-bit exit code, recorded as observed (no specific NT exception code is required); result published and collected; no blocking error dialog and no manual action; afterwards the runner is alive and idle. An inherited error mode alone does not prove that dialogs are suppressed. Dr. Watson logs and the console are recorded as observations |
| H11 [11] | *(optional, not executed)* Runner killed during execution, restarted | `T_SPIN sleep 90` (A+M) | `interrupted` (103), started once |
| H-PUB | *(optional, not executed)* **Win32-only fix 1:** collected-file list kept intact across a publication retry, after a file that cannot be opened | `T_HOLD 60 512 300` (A+M) | 60 unique files, `A_LOCK.LOG` not collected, `error_stage=collect`, retry in `runner.log` |
| H-LIST | **Win32-only fix 2:** a directory listing is complete only if it ends with `ERROR_NO_MORE_FILES`. Normal path mandatory; the failure path (share unplugged) is optional, not executed | H01–H04, H02, H12 | jobs claimed at all (share listings end normally); probe reports 18 locally; with the share unplugged, listing errors are logged and the runner recovers |
| H12 [12] | *(optional, not executed)* Network lost while idle and during execution | `T_SPIN sleep 60` (A+M) | runner recovers, result published |
| H13 [13] | *(optional, not executed)* Second runner: same local root, same share root | – (M) | refused (lock file), exit 3 (heartbeat check) |
| H14 [14] | Rename visibility and latency | from H03, H18 (A) | `wall_s` versus `total_ms` recorded |
| H17 [17] | Idle CPU, memory | – (M) | recorded as observed |
| H18 [2, 18] | Long names and case in both directions; all CLI operations through GVFS | `T_OUT list` (A) | inputs listed with case; output collected |
| H19 [19] | *(optional, not executed; not a containment test, §3.1)* Nothing touched outside `C:\W9XRUNNER` and the share | – (M) | `BEFORE.TXT` and `AFTER.TXT` differ only as expected |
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

### 4.3 2026-12-06, supervised group 1: H17 (qualitative)

Record: [`validation/m2-results-20261206-110111.jsonl`](validation/README.md). Verdict
recorded by the operator: pass.

**Test machine** (now confirmed): Intel Pentium III 933 MHz, 512 MB physical RAM. Windows
98 SE is configured to use 150 MB.

These are **qualitative** observations, not CPU or memory measurements:
- no noticeable difference in resource use or responsiveness when the runner starts or
  stops;
- the runner's idle CPU use could not be measured;
- a brief CPU spike when the runner is stopped with Ctrl+C;
- no memory figure was available. The working-set estimate in IMPLEMENTATION.md remains
  an estimate.

Not reported for this group: the deployed `W9XRUN.EXE` size (build check) and the H19
`BEFORE.TXT` snapshot.

### 4.4 2026-12-06, supervised group 2: H10, first run

Record: [`validation/m2-results-20261206-111039.jsonl`](validation/README.md), kept as
recorded. Driver verdicts: `observed` (error mode), **`fail`** (NULL write), **`fail`**
(division by zero), `inconclusive` (traces; the operator left the verdict blank).

| Item | Observed |
|---|---|
| Error mode inherited by the job | 0x0003 (`FAILCRITICALERRORS`, `NOGPFAULTERRORBOX`) |
| Dialogs on the test machine's screen | none, for either crash (operator) |
| Dr. Watson logs | none new (operator) |
| Runner afterwards | idle and responsive (operator; `status`: alive, idle) |
| CLI result of each crash job | local status 105, `invalid number ''`. No state and no exit code |

**Investigation** (CLI `status` and `wait`, local store and source; no job rerun):
- Both crash jobs (`20261206-111047-d540b078`, `20261206-111105-d2dadfec`) were
  claimed, executed and published. `status` lists both as complete in `results/`.
- Collection failed before anything was stored: two empty temporary directories remain
  in the local store. A later `wait` on each job, which only reads, failed the same way
  and left two more. All four directories and both published results are left as they
  are.
- **Runner defect (D-029).** The runner used 0xFFFFFFFF as its internal "unset" value
  for `exit_code`, and wrote it as an empty field. A completed job whose real exit code
  is 0xFFFFFFFF therefore got `exit_code=` (empty). That breaks PROTOCOL §9.1, and the
  CLI rightly rejected it. An empty field arises only from that value (the runner's
  `code` starts at 0), so both crashed programs ended with exit code 0xFFFFFFFF.
  Whether Windows 98 or the program's runtime chose that code is outside W9xRunner's
  scope and was not investigated.
- **Driver defect (D-029).** The driver kept only selected fields, so the CLI's error
  message was not recorded, and it judged a CLI failure as a runner failure.

**Assessment.** The two `fail` verdicts reflect these two defects, not the runner's
handling of the crashes. Crash handling itself is assessed only by the rerun (§4.5),
under the revised H10 criteria.

### 4.5 H10 and H04-MAX rerun with the corrected build

Record: [`validation/m2-results-20261206-112500.jsonl`](validation/README.md). Same
machine and share. Build `W9XRUN.EXE` SHA-256
`7839499b997301411b7370d2ecf332afc4c6265e553ac2015c925ccea5f12d5b`. The operator reported that this build was deployed.

| Test | Verdict | Observed |
|---|---|---|
| H04-MAX | pass | `T_EXIT 4294967295`: `completed`, exit code 4294967295, local status 100, result collected |
| H10 error mode | observed | 0x0003 (`FAILCRITICALERRORS`, `NOGPFAULTERRORBOX`) inherited by the job |
| H10 NULL write | pass | `completed`, exit code 0xFFFFFFFF, `exec_ms` 7, local status 100, result published and collected. No blocking dialog, no manual action, nothing else on screen |
| H10 division by zero | pass | `completed`, exit code 0xFFFFFFFF, `exec_ms` 8, local status 100, result published and collected. No blocking dialog, no manual action, nothing else on screen |
| H10 runner afterwards | pass | `status`: alive, idle |
| H10 traces | observed | no new Dr. Watson logs; runner console normal |

Both crashing programs ended with exit code 0xFFFFFFFF. As the revised criteria allow
(D-029), it is recorded as observed. Which component chose it was not investigated.

## 5. Host simulation (M1, Linux)

`make test` and `make sanitize`: the C core (281 checks), the filesystem
diagnostics against a scripted Win32 stand-in (24 checks) and 49 Python tests, including
end-to-end CLI runs against `tests/simrunner.py`. These runs cover:
- publication and claiming, recovery to `interrupted` without rerun;
- cleanup safety, containment (`strace`-checked), malformed input;
- simulated filesystem failures, exit-code mapping and argument quoting.

They do not execute any Win32 code.

## 6. Static assessment (M1, Linux)

`make inspect` (OpenWatcom 2.0 beta):
- `W9XRUN.EXE` is 48,128 bytes for the M1 build (`f350a1f`) and 50,688 bytes for the
  build with failure diagnostics (`2833a42`, SHA-256 `c7ccc43a…d949a3`). The build with
  the exit-code fix (D-029) is also 50,688 bytes, so only its SHA-256 identifies it:
  `7839499b997301411b7370d2ecf332afc4c6265e553ac2015c925ccea5f12d5b`
  (the file staged in `build/deploy/`). The linker writes the build time into the PE
  header, so every rebuild of the same source has a new SHA-256; the deployed file is
  identified by its hash, not rebuilt. All are PE32 console programs, subsystem 4.0.
- Imports: 54 `KERNEL32.DLL` functions, including the runtime's `GetCommandLineW`,
  `GetModuleFileNameW` and `MultiByteToWideChar`, plus `USER32.DLL!CharUpperA` (D-025).
- No i486, Pentium, P6, MMX or SSE instruction in any of the 100 linked modules.
- One x87 `fnclex`, in the runtime's floating-point fault handler only.

Whether those imports exist on Windows 95/98 is a hardware question (H-API).

## 7. M2 closure (2026-12-06)

**Status: complete.** Every mandatory test in §3.1 passed.

**Test machine:** Intel Pentium III 933 MHz, 512 MB physical RAM, Windows 98 SE
configured to use 150 MB. The Linux CLI reached the share through GVFS (SMB2_10
negotiated by the host); the test machine used SMB1.

**Validated build:** `W9XRUN.EXE` SHA-256
`7839499b997301411b7370d2ecf332afc4c6265e553ac2015c925ccea5f12d5b` (50,688 bytes). H04-MAX and H10 ran on this
build. The earlier mandatory tests (§4.2, §4.3) ran on a build that was not recorded:
either the M1 build or the build with failure diagnostics. They were not repeated on the
final build. Since then, the only runner changes are the failure log lines and the
`exit_code` serialization (D-029). Both are covered by host tests.

**Result.** Over a dedicated share with oplocks disabled:
- the runner claims, executes and publishes jobs;
- exit codes across the whole 32-bit range, arguments, standard output and standard
  error, collection, timeouts and the heartbeat behave as specified;
- a crashing program ends without a blocking dialog, and its job is completed with its
  real exit code, published and collected (H10);
- recovery after a stop with an unpublished result reported the job as `interrupted`
  and did not rerun it (§4.1);
- SplitWeb's `SW_TEST.EXE` runs end to end through W9xRunner, with the same results as
  the manual run (H20).

**Defects found on hardware and corrected:**
- Batch oplocks blocked publication. This is a server setting, now required (D-027).
- The failure log did not name the failing step or a reliable error code. The runner
  now logs both (diagnostics with host regression tests).
- The H20 comparison filter in the driver omitted a documented platform difference.
- Exit code 0xFFFFFFFF was written as an empty field, which the CLI cannot collect. The
  driver also hid the CLI's error message (D-029).

**Known limitations at closure** (in addition to the README list):
- **Not a sandbox.** Submitted programs run with the permissions and reach of the
  Windows user. They can access every local file, mapped drive and reachable share
  (SECURITY.md).
- **Not verified on hardware:**
  - Windows 95; 486-class CPUs; FPU-less machines;
  - the Microsoft C runtime's argument parsing (only the OpenWatcom runtime was tested);
  - behaviour after a network loss, after the runner is killed during execution, or
    with a second runner (H11, H12, H13);
  - the Win32-only publication-retry fix (H-PUB). It has no host test either, because
    the code is Win32-only. Inspection and the build are its only checks.
- **Build coverage:** only H04-MAX and H10 ran on the validated build (see above).
- **Uncollectable results:** the two H10 crash results from the first run (§4.4)
  stay on the share, and the CLI cannot collect them. Four empty temporary directories
  remain in the local store. Both are left as they are until cleanup is approved.
- **Resource use** was observed qualitatively only (H17). The memory figures in
  IMPLEMENTATION.md are estimates.
- **Function stubs on Windows 98:** `GetModuleFileNameW` and `MoveFileExA` are stubs
  (H02). W9xRunner does not use them; the OpenWatcom runtime imports the first and copes
  with the stub.
- **Latency:** about 2 s per job, mostly polling (H14).
- **Server requirement:** oplocks must be disabled on the dedicated share (D-027).


## 8. M3 host validation: several roots in one share (2026-12-13)

**Level: host simulation and static assessment only.** Nothing was deployed. No share
was accessed, and no physical job was submitted. Several runners in one share are
**not verified on hardware**. The physical plan is ROADMAP M3, P1–P9.

| Check | Result |
|---|---|
| `make test` (gcc, strict C89, then the Python suite) | `test_core`: 425 checks, 0 failures; `test_fsdiag`: 24 checks, 0 failures; Python: 109 tests, OK (99 at 63c4d13; 6 added by the compatibility check and 4 by the D-035 revision below) |
| `make sanitize` (clang, ASan and UBSan) | same counts, 0 failures |
| `make runner inspect` on 0.2.0, built into `build/ow-0.2.0/` | no problems found; imports `KERNEL32.DLL` (55, adds `GetComputerNameA`) and `USER32.DLL!CharUpperA`; nothing above the 386; x87 only the runtime's `fnclex` |
| `tools/inspect.py` on a copy of the archived 0.1.0 executable | no problems found (unchanged) |
| `strace -f -e trace=%file` over the whole Python suite | no access to GVFS, `/run/user`, `/mnt`, `config.local.ini` or the default store. Outside the temporary trees and the repository, only system paths, git and Python start-up files, and gcc temporaries |

What the host tests cover (`tests/test_targets.py`, `tests/test_compat.py`):
- the single-root configuration behaves as 0.1.0, even with nested roots present;
- three simulated runners on three roots in parallel: every job reaches the runner of
  its own target, and the stores stay separate;
- recovery after a crash, and `cleanup`, stay inside one root while a job runs in
  another, and sibling roots are byte-identical before and after a full lifecycle;
- refusals:
  - a missing or unknown target;
  - `root_id` outside the target sections;
  - duplicate `root_id` or `root_dir` values, also differing only in case;
  - invalid names and traversal;
  - links, also with the `lstat` check bypassed;
  - a directory on another filesystem;
  - a marker copied with its tree, or between kinds of root;
  - case-insensitive duplicates on the share, including a non-ASCII folding;
  - an invalid `computer` value;
- computer binding, through the simulated runner;
- the 0.1.0 runner's configuration and root checks, compiled from the baseline commit:
  given the new configuration, it ignores `root_dir` and refuses the share-level
  marker because of the `root_id`;
- the 0.1.0 CLI: it refuses the target configuration, and its mount checks refuse
  nested paths;
- store migration from the single-root configuration, target renaming, and
  reprovisioning;
- output compatibility: the 0.1.0 CLI and the 0.2.0 CLI run the same commands with
  one legacy configuration on one root (`submit`, `wait` with a result and with a
  timeout, `status`, `cleanup`, and an error). Every 0.1.0 JSON key keeps its value. The
  added keys are exactly those listed in USAGE "Targets". The text output is identical
  apart from job IDs and the heartbeat sequence number;
- a store override that points into another root's namespace, with a forced job-ID
  collision: `wait` refuses the stored copy and changes nothing (D-035);
- identical `result.ini` files with different artifacts, all refused by `wait`:
  - a `stdout.txt` with the same size and CRC-32 but other bytes, constructed in the test;
  - a changed returned input in `job/`;
  - an extra file on the share;
  - a changed local copy.

**Negative controls.** Each critical isolation test has a control that removes the
safeguard and shows that the failure then happens or is detected:
- link following without `lstat` and `O_NOFOLLOW`;
- duplicates without the top-level lookup;
- a copied marker without the `root_dir` check;
- a misrouted runner;
- recovery by a second runner on the same root;
- a change to a sibling root;
- a reused `root_id` with the 0.1.0 runner logic;
- the computer binding without the comparison;
- the store check removed: `wait` then reports another root's result (D-035);
- the output comparison itself, fed a changed, a missing and an extra key;
- seven mutations of the portable C code and four of the Python validators, each
  caught by the shared vectors.

Not covered on the host: the Win32 code of `main.c`, meaning the nested path and
top-level listing through the 9x redirector, and `GetComputerNameA` on Windows 95/98.
These need P2, P5 and P6.

## 9. M3 hardware, Stage A: status only (2026-12-13/14, UTC)

**Level: verified on hardware, status operations only.** No job was submitted. No marker
or root was modified. Every observation comes from `w9xrun status` (JSON and text),
with a CLI configuration holding two targets: `pc1` (share-level root) and `pc2` (nested
root `PC2`). The single-root `config.local.ini` was left unchanged. Driver records are
kept locally in `build/m3/` (ignored).

Setup, as reported by the operator:
- the nested root `PC2` was provisioned by hand in the existing share (SETUP §2.1). The
  share-level root and its marker were left in place;
- runner 0.2.0 (the `build/ow-0.2.0/` build) runs on a second Windows 98 machine,
  configured for `root_dir=PC2`;
- the existing 0.1.0 runner of the share-level root is stopped.

**First attempt (2026-12-13 23:50 UTC), not passed:**
- the CLI did not find `PC2` in the share's top level ("missing");
- the share-level heartbeat was stale: instance `13f0ca51`, version 0.1.0, seq 103853,
  unchanged over 3.5 minutes;
- the share-level root was valid, with the same `root_id`, no `root_dir` and no
  computer. The legacy `status` and `--target pc1 status` reached the same instance;
- target selection refusals passed.

The operator then corrected the provisioning. The 0.1.0 runner stayed stopped.

**pc2 (2026-12-14 00:08 UTC):**

| Check | Result | Observed |
|---|---|---|
| Explicit target selection | pass | no target, unknown target `pc3`, and `--root-id` with targets: status 105, refused before the share is opened. `W9XRUN_TARGET=pc2` selects pc2 |
| Nested root identity (P2, CLI side) | pass | root valid; `root_id` of the PC2 marker; `root_dir` `PC2`; operational root `<share>/PC2`; no computer binding |
| Runner version | pass | 0.2.0 in every sample |
| Advancing heartbeat | pass | alive in 4 consecutive samples, instance `d9903a7a`, seq 50, 51, 52, 53 (54 in the text status), state idle, no entries |
| Store namespace | pass | `<store>/roots/<root_id of PC2>` reported. Not yet created; it is created by the first collection |
| Text status | pass | `target: pc2, root: <share>/PC2 (valid)`, `runner: alive (instance d9903a7a, …)` |

A 0.2.0 runner kept a heartbeat in a nested root through the Windows 98 redirector. Its
marker was accepted by the CLI through GVFS. The runner's own top-level listing and
marker check are verified indirectly: the runner could not heartbeat in `PC2` without
passing them.

**Pending:**
- P1, the existing 0.1.0 runner alive and addressed as `pc1`;
- P3, both runners alive at the same time with independent heartbeats. This
  simultaneous-runner validation is pending until the share-level runner runs again;
- the byte identity of the share-level marker. The CLI shows only that the marker is
  valid, with the same `root_id` and no `root_dir` or `computer` key. The operator's
  checksum comparison has not been reported;
- Stages B and C (P4–P9).
