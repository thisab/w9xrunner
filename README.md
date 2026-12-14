# W9xRunner

Run Win32 test programs on a real Windows 95/98 PC from your Linux shell, and get the
results back as if they had run locally.

```console
$ w9xrun run build/MYTEST.EXE -- --quick
MYTEST 1.0: 412 checks
all passed
w9xrun: 20261206-104419-3fa2c9d1 completed, exit code 0 (0x00000000), exec 1840 ms, local status 0
$ echo $?
0
```

W9xRunner is a small remote test runner. The **Linux CLI** (`w9xrun`, Python standard
library only) and a **native Win32 runner** (`W9XRUN.EXE`, about 50 KB, built with
OpenWatcom) talk only through files on a dedicated SMB share. No network service runs on
the old machine, and no other software is installed on it.

Repository: https://github.com/thisab/w9xrunner

> **Status.** Normal operation is **verified on hardware** on Windows 98 SE (Pentium III,
> M2). Windows 95, 486-class machines and the failure paths (network loss, a killed
> runner) are **not verified**. Version 0.2.0 adds several test machines on one share.
> It is host-tested, and so far verified on hardware with status checks only
> ([details](#verification-status)). A build that succeeds is never taken as proof of
> compatibility. Only runs on real hardware are.

## Contents

- [Why](#why)
- [How it works](#how-it-works)
- [Quick start](#quick-start)
- [Using the CLI](#using-the-cli)
- [Several test machines](#several-test-machines)
- [Verification status](#verification-status)
- [Security](#security)
- [Limitations](#limitations)
- [Development](#development)
- [Documentation](#documentation)
- [License](#license)

## Why

Software for legacy Windows is easiest to build on a modern Linux machine, but emulators
do not reproduce real hardware, drivers and timing. Copying executables back and forth by
floppy, USB stick or network drive breaks every edit–build–test cycle.

W9xRunner closes that loop:

1. Build a Win32 executable on Linux, for example with OpenWatcom.
2. `w9xrun run PROG.EXE -- args` publishes it as a job on the share.
3. The runner on the Windows 9x machine copies the job to its local disk and runs it
   there, with a timeout.
4. The CLI collects stdout, stderr, the full 32-bit exit code, timings and any files you
   asked for. It prints them, and exits with a status that tells a failing test apart from
   a broken setup.

`--json` gives one structured object per command, for scripts, CI jobs and coding agents.
W9xRunner works with any Win32 console program and depends on no other project.

## How it works

```
Linux workstation               SMB server                  Windows 95/98 machine
w9xrun (Python CLI) --SMB-->    dedicated share   <--SMB--  W9XRUN.EXE (Win32 runner)
                                .w9xrunner-root               | copies the job to C:\W9XRUNNER\work\<id>
                                runner.ini (heartbeat)        | CreateProcessA, no shell
                                jobs/ running/ results/       v
                                                            your program, on the local disk
```

- **Files only.** There is no Winsock, HTTP or custom network protocol. The SMB client
  built into Windows 9x carries everything.
- **Atomic hand-over.** A job moves `jobs/` → `running/` → `results/<id>/` by renames.
  `job.ini` and `result.ini` are each written last, and they mark completion.
- **At most once.** A job interrupted by a crash, a reboot or a lost connection is
  reported as `interrupted`, never rerun automatically.
- **Verified results.** Every collected file is checked against the sizes and CRC-32
  values the runner recorded.
- **Heartbeat.** The runner rewrites `runner.ini` on every poll. `w9xrun status` tells a
  live runner from a stale one without comparing the two machines' clocks.
- **Fail closed.** Both sides refuse to work unless the share carries the expected root
  marker. Every path component is validated, and the CLI opens the share
  descriptor-relative without following links. The runner refuses a root on a drive or
  share listed as forbidden.

The protocol is specified in [PROTOCOL.md](docs/PROTOCOL.md), and the design in
[DESIGN.md](docs/DESIGN.md).

## Quick start

You need:
- a Linux workstation with Python 3.11+;
- a Windows 95/98 PC;
- an SMB server both can reach, for example Samba on the workstation or a home server;
- a trusted, isolated network. Read [Security](#security) first.

The commands below use placeholders: server `fileserver`, share `W9XRUNNER`, drive `W:`.
[SETUP.md](docs/SETUP.md) is the full checklist.

**1. Create a dedicated share** on the server. Windows 9x needs SMB1, usually with guest
access, and oplocks must be off on this share:

```ini
[W9XRUNNER]
   path = /srv/w9xrunner
   read only = no
   oplocks = no
   level2 oplocks = no
   wide links = no
   follow symlinks = no
```

**2. Provision the root by hand.** W9xRunner never creates it:

```sh
ROOT=/srv/w9xrunner                               # the share's directory
python3 -c 'import uuid; print(uuid.uuid4())'     # your root_id
printf '; W9xRunner root marker. Do not delete.\r\n[w9xrunner-root]\r\nformat=1\r\nroot_id=%s\r\n' \
    '<root_id>' > "$ROOT/.w9xrunner-root"
mkdir "$ROOT/jobs" "$ROOT/running" "$ROOT/results"
```

**3. Get the runner.** Download `W9XRUN.EXE` from the
[Releases](https://github.com/thisab/w9xrunner/releases) page (0.1.0, the
hardware-validated build), or build it:

```sh
make runner WATCOM=/path/to/openwatcom            # build/ow/W9XRUN.EXE
```

**4. Set up the Windows machine.** Map the share, then create `C:\W9XRUNNER` with
`W9XRUN.EXE` and a `config.ini`:

```ini
[runner]
share_root=W:\
root_id=<root_id>
poll_ms=2000
work_keep=10
min_free_kb=4096
forbid=X:\;\\fileserver\OTHER
```

`forbid` lists drives and shares the runner must never use as its root. At a command
prompt:

```bat
net use W: \\fileserver\W9XRUNNER
C:\W9XRUNNER\W9XRUN.EXE -v
C:\W9XRUNNER\W9XRUN.EXE
```

**5. Configure the CLI.** Mount the share yourself (`gio mount smb://fileserver/W9XRUNNER`,
or `mount -t cifs`), copy `config.example.ini` to `config.local.ini` (ignored by git),
and fill in `[cli]`:

```ini
[cli]
root=/mnt/smb/w9xrunner
root_id=<root_id>
mount_check=cifs
mount_source=//fileserver/W9XRUNNER
```

For GVFS, use `root=/run/user/<uid>/gvfs/smb-share:server=fileserver,share=w9xrunner`
and `mount_check=gvfs`. The CLI checks that `root` really is that mount and refuses
anything else.

**6. Run something:**

```sh
./w9xrun status                                   # marker valid, runner alive
./w9xrun run build/PROG.EXE -- arg1 arg2
```

`./w9xrun` runs from the repository without installation. You can also put it on your
`PATH`.

## Using the CLI

```sh
w9xrun run PROG.EXE -- -v data.bin                # submit, wait, print, exit with the remote status
w9xrun run --timeout 300 --file data.bin --collect '*.log' PROG.EXE -- -v data.bin
w9xrun --json run PROG.EXE                        # one JSON object instead of the output
w9xrun submit PROG.EXE -- arg                     # queue only; prints the job ID
w9xrun wait 20261206-031522-7f3a9c1e --timeout 600
w9xrun status                                     # marker, heartbeat, queued, running and finished jobs
w9xrun cleanup                                    # dry run; --apply deletes verified, collected results only
```

- Everything after `--` goes to the remote program unchanged.
- `--timeout` is the remote limit (default 300 s). The runner kills the program when it
  is exceeded.
- `--file` sends input files. `--collect` brings back output files that match a pattern.
- Results are kept locally, by default under `~/.local/state/w9xrunner/results/<job_id>/`.
  `cleanup` deletes a result from the share only when every file still matches the
  local copy byte for byte.

**Exit status**, designed for test scripts and CI:

| Code | Meaning |
|---|---|
| 0–99 | The remote program's exit code |
| 100 | A remote exit code of 100 or above (the full 32-bit value is in the summary line and the JSON) |
| 101 | The program failed to start |
| 102 | The program timed out |
| 103 | The job was interrupted (it ran at most once, possibly partly) |
| 104 | Remote infrastructure error, or job rejected |
| 105 | Local error (configuration, share, validation) |
| 106 | The local wait timed out; the job may still finish |

The [CLI reference](docs/USAGE.md#2-linux-cli) covers all options, the JSON fields and
the local store. From 0.2.0, the JSON output keeps every 0.1.0 key and adds `target` and
`root_id`; scripts that ignore unknown keys need no change.

## Several test machines

From version 0.2.0, one share can serve several Windows machines. Each machine gets its
own **root** in a subdirectory of the share: its own marker, queue, heartbeat and
results. An existing single-machine setup keeps working unchanged in the share's top
level.

```
W9XRUNNER/                  share-level root (the first machine, unchanged)
  .w9xrunner-root  jobs/  running/  results/  runner.ini
  PC2/                      nested root for the second machine
    .w9xrunner-root  jobs/  running/  results/  runner.ini
```

The CLI names each root in its configuration and always requires an explicit choice;
there is no default target:

```ini
[target-pc1]
root_id=<root_id of the share-level root>

[target-pc2]
root_id=<root_id of PC2>
root_dir=PC2
```

```sh
w9xrun --target pc2 run PROG.EXE
w9xrun --target pc1 status
```

The second machine's `config.ini` adds `root_dir=PC2` and uses that root's own
`root_id`. A marker can also name the one computer allowed to serve it (`computer=`), as
a guard against a configuration copied to the wrong machine. The roots are separated
against configuration mistakes, not against the programs you submit: see
[Security](#security). Setup: [SETUP.md §2.1](docs/SETUP.md) and
[USAGE.md](docs/USAGE.md#several-runners-in-one-share-targets).

## Verification status

Three levels are kept apart: **verified on hardware**, **host-tested** (simulated on
Linux), and **unverified**.

| Area | Status |
|---|---|
| Protocol 1.0, CLI and runner, normal operation | **Verified on hardware**: Windows 98 SE, Pentium III, CLI over GVFS (M2). Covers exit codes across 32 bits, argument quoting, the 1023-byte command line, output and file collection, timeouts, heartbeat and long file names. VALIDATION records which runner build each test ran on |
| Several runners in one share (0.2.0) | **Host-tested.** On hardware so far: a 0.2.0 runner in a nested root on Windows 98, checked with status only (root identity, version, advancing heartbeat). Jobs in nested roots, two runners at once, and the refusal cases are **not verified yet** |
| Network loss, killed runner, second runner on one root | **Unverified** on hardware |
| Windows 95 | Design target. **Unverified** |
| 386/486-class CPUs, no FPU | Design target. **Unverified.** `make inspect` checks the executable statically for instructions newer than the i486 |

Records and evidence: [VALIDATION.md](docs/VALIDATION.md). Milestones:
[ROADMAP.md](docs/ROADMAP.md).

## Security

> **Anyone who can write to the share can run any code on the test machine.**

Windows 9x has no isolation. A submitted program can reach every file on the machine and
every share the machine can reach, by drive letter or UNC path, including other roots of
the same share. SMB1 and guest access are insecure.

- Use W9xRunner only on an isolated or trusted network, and only with programs you
  trust.
- Use a dedicated share for nothing else. Deny the test machine access to other shares
  on the server side. Removing a drive mapping is not enough.
- Never expose the share or the machine to the Internet.

W9xRunner never mounts shares, never changes server settings and never creates the root
marker. On the share it deletes only results it has collected and verified, and
abandoned submissions, never recursively. The threat model and every
safeguard are in [SECURITY.md](docs/SECURITY.md).

## Limitations

- One runner per root, one job at a time. Detecting a second runner on the same root is
  best-effort, not mutual exclusion.
- Win32 console programs only. File names use `A–Z a–z 0–9 _ - .`, and job directories
  are flat.
- Arguments cannot contain `"`. The command line is limited to 1023 bytes.
- A timeout kills the main process only. Child processes may survive.
- Latency is about 2 s per job, from polling.
- The runner is single-threaded: its heartbeat pauses during a long copy, and `status`
  may then show it as stale.
- A complete hang of Windows needs a manual reset.

## Development

```
cli/        w9xrun and its modules (Python 3.11+, standard library only)
runner/     Win32 runner: portable C89 core, Win32 layer, host tests
vectors/    validation vectors shared by the C and Python tests
tests/      Python tests, with a simulated runner
hwtests/    hardware test programs and the hardware test driver
tools/      static inspection of the executable
docs/       design, protocol, security, setup, usage, validation, decisions
```

```sh
make test                                  # C core (strict C89, gcc) and the Python suite
make sanitize                              # the same under ASan/UBSan (clang)
make runner  WATCOM=/path/to/openwatcom    # build W9XRUN.EXE
make inspect WATCOM=/path/to/openwatcom    # imports, sizes, CPU instruction scan
make hwtests WATCOM=/path/to/openwatcom    # test programs for hardware verification
```

The runner stays within the Windows 95 API, 386 integer instructions and no FPU, and
imports only `KERNEL32.DLL`, plus `USER32.DLL!CharUpperA` from the OpenWatcom runtime.
The CLI uses the Python standard library only. Protocol changes go into
[PROTOCOL.md](docs/PROTOCOL.md) and the shared vectors before the code, and decisions are
recorded in [DECISIONS.md](docs/DECISIONS.md). Contributor and agent rules:
[AGENTS.md](AGENTS.md).

## Documentation

| Document | Contents |
|---|---|
| [SETUP](docs/SETUP.md) | Provisioning the server, the share and the machines |
| [USAGE](docs/USAGE.md) | Building, CLI reference, running and deploying the runner, troubleshooting |
| [PROTOCOL](docs/PROTOCOL.md) | The normative job protocol |
| [DESIGN](docs/DESIGN.md) | Architecture and behaviour |
| [SECURITY](docs/SECURITY.md) | Threat model and filesystem safeguards |
| [VALIDATION](docs/VALIDATION.md) | Hardware verification checklist and results |
| [IMPLEMENTATION](docs/IMPLEMENTATION.md) | Source notes and measurements |
| [ROADMAP](docs/ROADMAP.md) | Milestones |
| [DECISIONS](docs/DECISIONS.md) | Decision log |
| [THIRD_PARTY](THIRD_PARTY.md) | Third-party components and licenses |

## License

MIT, see [LICENSE](LICENSE). Copyright (c) 2026 Thiago Silva.

`W9XRUN.EXE` includes the OpenWatcom C runtime, which is under the Sybase Open Watcom
Public License. See [THIRD_PARTY.md](THIRD_PARTY.md).
