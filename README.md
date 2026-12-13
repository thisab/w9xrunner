# W9xRunner

Lightweight SMB-based remote test runner for physical Windows 95/98 computers, with a
native Win32 runner and Linux CLI.

Repository: https://github.com/thisab/w9xrunner

> **Status: verified on hardware (M2 complete).** Normal operation is verified on
> Windows 98 SE on a Pentium III (docs/VALIDATION.md). Windows 95, 486-class machines
> and the infrastructure-failure paths are **not** verified. Several runners in one
> share (M3, version 0.2.0) are implemented and host-tested, **not verified on
> hardware**. A feature is marked "verified on hardware" only once that is actually
> true.

## Motivation

Software for legacy Windows is easiest to build on Linux, but it needs real hardware to
be tested properly. Copying files back and forth by hand slows every iteration.
W9xRunner automates that loop:

1. Build a Win32 executable on Linux, for example with OpenWatcom.
2. `w9xrun run PROG.EXE -- args` publishes it as a job on a dedicated SMB share.
3. A small runner on the Windows 9x machine claims the job and copies it to the local
   disk. It runs the job there and publishes stdout, stderr, the exit code, the timings
   and any requested files.
4. The CLI collects the result, prints it, and exits with a status that tells test
   failures apart from infrastructure failures. A JSON mode serves scripts and coding
   agents.

W9xRunner is independent and works with any Win32 console program.

## Architecture

```
Linux workstation              SMB server                  Windows 95/98 machine
w9xrun (Python CLI) --SMB-->   dedicated share   <--SMB--  W9XRUN.EXE (Win32 runner)
                               .w9xrunner-root               | copies job to C:\W9XRUNNER\work\<id>
                               runner.ini (heartbeat)        | CreateProcessA, no shell
                               jobs/ running/ results/       v
                                                          test executable (local disk)
```

- The two sides communicate **only through files**. There is no Winsock, HTTP or other
  network protocol.
- A job moves `jobs/` → `running/` → `results/<id>/job` by atomic renames. `job.ini` and
  `result.ini` are the completion markers, and each is written last.
- Executables always run from the local disk, never from the share.
- Execution is **at most once**: a job that was interrupted or whose state is ambiguous
  is reported as `interrupted` and is never rerun automatically.
- Liveness is detected through a heartbeat protected by a CRC. The clocks of the two
  machines do not need to agree.
- Several test machines can share one share. Each runner gets its own operational root
  in a subdirectory, with its own marker, queue and heartbeat. The CLI selects one with
  `--target` (PROTOCOL §2.2, USAGE §2).

Documentation:
- [DESIGN](docs/DESIGN.md): architecture and behaviour;
- [PROTOCOL](docs/PROTOCOL.md): the normative job protocol;
- [SECURITY](docs/SECURITY.md): threat model and filesystem safeguards;
- [SETUP](docs/SETUP.md): manual provisioning;
- [USAGE](docs/USAGE.md): building, CLI reference, running and deploying the runner;
- [IMPLEMENTATION](docs/IMPLEMENTATION.md): source layout and measurements;
- [VALIDATION](docs/VALIDATION.md): hardware verification checklist and results;
- [ROADMAP](docs/ROADMAP.md): milestones;
- [DECISIONS](docs/DECISIONS.md): decision log;
- [THIRD_PARTY](THIRD_PARTY.md): components and licenses.

## Target platforms

| Platform | Status |
|---|---|
| Windows 98 SE on a Pentium III | verified for normal operation (M2, VALIDATION.md) |
| Windows 95 | design target. **Unverified** |
| 386/486-class CPUs without an FPU | design target. **Unverified** |
| Linux with Python 3.11+ and the share mounted through CIFS or GVFS | CLI host |

A successful build is not a compatibility claim. Only runs on real hardware are.

## Requirements

- **Build:** OpenWatcom v2 (pass `WATCOM=<install dir>` to make), GNU make, and GCC or
  Clang for the host tests.
- **CLI:** Python 3.11+ with the standard library only. The share must already be
  mounted. W9xRunner never mounts anything.
- **Runner:** Windows 95 or later. It imports `KERNEL32.DLL`, plus `USER32.DLL!CharUpperA`
  from the OpenWatcom runtime startup.
- **Share:** a dedicated SMB share that both machines can read and write. It is
  provisioned by hand (see [SETUP.md](docs/SETUP.md)). Oplocks must be disabled on it
  for Windows 9x clients (`oplocks = no`, `level2 oplocks = no`; D-027).

## Configuration

Copy `config.example.ini` to `config.local.ini`. Git ignores that file, so the real host
names, addresses, paths and forbidden locations stay out of the repository. The `[cli]`
section configures the Linux CLI. The `[runner]` section is copied to
`C:\W9XRUNNER\config.ini` on the test machine. With several test machines, each root gets
a `[target-<name>]` section, and each machine its own `config.ini` (USAGE §2, §4).

## Usage

```sh
w9xrun run build/PROG.EXE -- -q                   # submit, wait, print, exit with the mapped remote status
w9xrun run --timeout 300 --file data.bin --collect '*.log' PROG.EXE -- -v data.bin
w9xrun --json run PROG.EXE                        # one JSON object, for scripts and agents
w9xrun submit PROG.EXE -- arg                     # prints the job ID
w9xrun wait 20261206-031522-7f3a9c1e --timeout 600
w9xrun status                                     # marker, heartbeat, pending, running and finished jobs
w9xrun cleanup                                    # dry run; --apply deletes collected results only
w9xrun --target pc2 run PROG.EXE                  # several roots: the target is always explicit
```

Exit status:

| Code | Meaning |
|---|---|
| 0–99 | The remote exit code itself |
| 100 | A remote exit code of 100 or above |
| 101 | `failed_to_start` |
| 102 | `timed_out` |
| 103 | `interrupted` |
| 104 | Remote infrastructure error, or job rejected |
| 105 | Local error |
| 106 | The local wait timed out |

The complete 32-bit exit code is always available in the summary line and in the JSON
output.

From 0.2.0 the JSON output keeps every 0.1.0 key and adds `target` and `root_id`, also
without targets (`target` is then `null`); `status` adds a few more. Scripts that ignore
unknown keys need no change (USAGE §2, "Output compatibility").

## Project status

| Area | Planned | Implemented | Verified on hardware |
|---|---|---|---|
| Protocol 1.0 | frozen | yes (host tests) | with Windows 98 SE (M2) |
| Linux CLI | yes | yes (host tests) | against Windows 98 SE, share through GVFS (M2) |
| Win32 runner | yes | yes (host tests of the C core and diagnostics; static inspection) | Windows 98 SE |
| Windows 98 SE / Pentium III | yes | yes | normal operation (M2); failure paths not verified |
| Windows 95, 486 | yes | same runner build | – (not verified) |
| Several runners in one share (M3, 0.2.0) | yes | yes (host tests) | – (not verified) |

## Security warning

**Anyone who can write to the job directory can run arbitrary code on the test
machine.** Windows 9x provides no isolation. A submitted program can reach every file on
that machine and every share it can reach, by drive letter or by UNC path. SMB1 and guest
access are insecure. Use W9xRunner only on an isolated or trusted network, with trusted
executables. Restrict the test machine's access to other shares on the server side. Never
expose W9xRunner to the Internet. See [SECURITY.md](docs/SECURITY.md).

## Known limitations

- One runner per operational root, and one job at a time. A share may hold several
  roots. The check for a second runner on the same root is best-effort, not mutual
  exclusion.
- Roots in one share are isolated from configuration mistakes, not from submitted
  programs, which can reach every root of the share.
- Win32 executables only.
- File names are limited to the characters `A–Z a–z 0–9 _ - .`, and job directories are
  flat.
- Arguments cannot contain `"`, and the command line is limited to 1023 bytes.
- A timeout kills only the main process. Its child processes may survive.
- An interrupted job is never rerun, so it may have run partly.
- Polling adds about 2 s of latency, plus SMB caching on 9x.
- The runner is single-threaded: its heartbeat pauses while it is blocked on the share,
  for example during a long copy. `status` may then report it as stale.
- A complete hang of Windows needs a manual reset.
- **Not a sandbox:** submitted programs run with the permissions and reach of the
  Windows user who started the runner (SECURITY.md).
- Verified on hardware: Windows 98 SE on a Pentium III only, for normal operation.
  Infrastructure-failure behaviour (network loss, killed runner, second runner) is not
  verified on hardware (VALIDATION.md §7).

## License

MIT, see [LICENSE](LICENSE). Copyright (c) 2026 Thiago Silva. The runner executable
includes the OpenWatcom runtime, which is covered by the Sybase Open Watcom Public
License; see [THIRD_PARTY.md](THIRD_PARTY.md).
