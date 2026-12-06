# W9xRunner roadmap

The design is frozen (DECISIONS D-024). The plan has two steps: one implementation
milestone, then a list of tests run on the hardware. Each step ends with a review, and
the next starts only after explicit approval. Verification levels are **planned**,
**statically checked** (built, inspected or tested on Linux) and **verified on hardware**
(run on the named physical machine and OS).

| Step | Status |
|---|---|
| M0 Design | approved and frozen (2026-12-06) |
| M1 Implementation: runner, CLI, tests | done (`f350a1f`) |
| M2 Hardware verification on Windows 98 SE | done: mandatory scope passed; optional tests not executed (VALIDATION.md §7) |

No further features or document expansion until a hardware run shows a concrete need.

## M1: Implementation

**Deliverables:**
- the runner (`runner/`), as seven source files with host tests;
- the CLI (`cli/`), with `submit`, `wait`, `run`, `status` and `cleanup`;
- shared vectors (`vectors/`);
- a Makefile with `test`, `sanitize`, `runner` and `inspect`;
- the OWPL notice embedded in the runner (THIRD_PARTY.md);
- minimal usage notes.

**Host tests.** These use only disposable temporary trees and synthetic files, with
`mount_check=none`. A Python simulated runner, following PROTOCOL §8–11, drives the CLI.
They cover:
- publication of jobs and results, including partial states: no `job.ini`, no
  `result.ini`, a leftover `result.tmp`, a leftover `running/<id>`;
- malformed `job.ini`: every grammar rule and limit, the major version, size and CRC
  mismatches;
- names: long names, reserved device names with and without extensions,
  leading and trailing dots, `..`, `~`, invalid characters, case-insensitive collisions;
- containment: path traversal, symbolic links inside the root and as the root, and a
  sentinel tree next to the root that must stay untouched;
- the mount check: `cifs` and `gvfs` path and `mountinfo` parsing, using synthetic
  `mountinfo` input;
- heartbeat: torn or mixed buffers, wrong or missing CRC, a stale `seq`, wraparound;
- recovery: every leftover state is published as `interrupted`, and nothing is executed;
- cleanup: it never deletes anything uncollected, incomplete or unexpected;
- a missing mount, a missing or wrong marker, a missing subdirectory;
- simulated filesystem failures: `ENOSPC`, `EIO`, permission denied, a directory that
  vanishes.

**Acceptance criteria:**
- `make test` and `make sanitize` pass, with strict C89 and warnings treated as errors.
- `make runner` produces `W9XRUN.EXE`, and `make inspect` shows only `KERNEL32.DLL` and
  `USER32.DLL!CharUpperA` (D-025) as
  imports.
- The C and Python validators agree on every shared vector.
- A full test run accesses nothing outside its temporary tree (checked with `strace -f
  -e trace=file` where available).
- Nothing is deployed to the test machine.

## M2: Hardware verification on Windows 98 SE

**Depends on:**
- M1;
- the share provisioned by the operator (SETUP.md);
- the Samba create and delete check in both directions, which the operator reports;
- approval to deploy.

**Static assessment (Linux), reported separately from the hardware results:**
- the imports (`wdump`);
- a `wdis` scan for instructions above the 386 and for x87 code;
- the executable size;
- whether FPU emulation is linked.

**Tests on the Pentium III with Windows 98 SE:**

| # | Test | Settles |
|---|---|---|
| 1 | `.w9xrunner-root` visible and readable from 98 over SMB | the marker name (PROTOCOL §3) |
| 2 | Long job file names created on Linux, then listed, copied and collected on 98, with case preserved | long names over SMB1 |
| 3 | Normal execution with stdout and stderr | `STARTF_USESTDHANDLES` redirection |
| 4 | Exit codes 0, 1, 99, 100, 255, 256, and 0xC0000005 from a crash | exit code fidelity and mapping |
| 5 | Argument vectors with OpenWatcom and Microsoft-runtime echo programs | the quoting rules |
| 6 | Command lines near 1023 bytes | the `CreateProcessA` limit on 9x |
| 7 | Collect patterns | the runner's own matching |
| 8 | Timeout on a busy loop and on a blocked process | `TerminateProcess` and the wait after it |
| 9 | Heartbeat observed from Linux during a long job | liveness, the CRC, caching of `runner.ini` |
| 10 | A child that dereferences NULL | crash dialogs, inheritance of `SetErrorMode` |
| 11 | Runner killed during execution, then restarted | recovery to `interrupted`, with no rerun |
| 12 | Network unplugged while idle and during execution | redirector timeouts, publication retries |
| 13 | A second runner on the same machine, and on the same root | the lock file and the startup check |
| 14 | A rename on Linux, then the claim on 98 | rename visibility and latency |
| 15 | Calling `MoveFileEx` on 98 | the premise of D-008 |
| 16 | QPC frequency and GetTickCount resolution | the timing source |
| 17 | Idle CPU, memory, A/B benchmark | resource consumption |
| 18 | Through the GVFS mount: rename, `fsync`, `O_NOFOLLOW` and `dir_fd` operations, `lstat`, mtime | the CLI's assumptions (D-023) |
| 19 | No file touched outside the share root and `C:\W9XRUNNER` | *optional (D-028)*: a listing comparison, not a containment proof |

**Scope (revised, D-028).** Tests 11, 12, 13 and 19 and the publication-retry test
(H-PUB) are optional and are not part of acceptance. Their results are recorded only if
they are run (VALIDATION.md §3.1).

**Acceptance criteria:**
- The mandatory tests in VALIDATION.md §3.1 pass on the Windows 98 SE machine.
- Every result is recorded as observed, failures included, in `docs/VALIDATION.md`.
- Each deviation leads to a fix or a documented limitation.
- Windows 95 and the 486 stay **unverified** until they are tested on real hardware.
