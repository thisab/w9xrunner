# W9xRunner 0.1.0

First public release. W9xRunner is a lightweight remote test runner for physical Windows 95/98 computers. It is driven from Linux over a dedicated SMB share.

## What it does

- **`w9xrun`** (Linux, Python CLI) publishes a Win32 executable, its arguments and input files as a job on the share.
- **`W9XRUN.EXE`** (Windows, native Win32 runner) claims the job and runs it with a timeout. It then publishes the exit code (all 32 bits), standard output, standard error and selected output files.
- The CLI collects and verifies the result (sizes and CRC-32), prints it, and exits with a status that tells test failures apart from infrastructure failures. `--json` gives structured output.
- Jobs run at most once. A heartbeat reports the runner's state. A job interrupted by a runner stop is reported as `interrupted` and never rerun.

## Hardware validation

Verified on physical hardware: Intel Pentium III 933 MHz, 512 MB RAM, Windows 98 SE (configured to use 150 MB). The tests covered:
- exit codes across the full 32-bit range;
- argument quoting and the 1023-byte command line;
- output and file collection;
- timeouts and the heartbeat;
- crashing programs (completed with no blocking dialog);
- long names over SMB;
- an end-to-end run of a real project test suite.

The results, including failures found and fixed along the way, are in [`docs/VALIDATION.md`](https://github.com/thisab/w9xrunner/blob/v0.1.0/docs/VALIDATION.md).

The `W9XRUN.EXE` in this release is the exact hardware-validated build:
`7839499b997301411b7370d2ecf332afc4c6265e553ac2015c925ccea5f12d5b`

## Requirements

- **Linux CLI:** Python 3.11 or later, standard library only. Use the source at this tag. The share must already be mounted (CIFS or GVFS); W9xRunner never mounts anything.
- **Windows runner:** Windows 95 or later; validated on Windows 98 SE only. No installer: copy `W9XRUN.EXE` and a `config.ini` to `C:\W9XRUNNER` and start it from a command prompt.
- **Share:** a dedicated SMB share, provisioned by hand ([`docs/SETUP.md`](https://github.com/thisab/w9xrunner/blob/v0.1.0/docs/SETUP.md)). For Windows 9x clients, oplocks **must** be disabled on it:
  ```ini
  oplocks = no
  level2 oplocks = no
  ```
  Without this, batch oplocks keep closed files open on the server, and the runner cannot publish results.

## Warning: W9xRunner is not a sandbox

Submitted programs run as ordinary processes of the Windows user who started the runner. They can read, change and delete every local file, mapped drive and reachable network share. Anyone who can write to the job directory can run arbitrary code on the test machine. Use W9xRunner only on an isolated or trusted network, with trusted executables. Never expose it to the Internet. See [`docs/SECURITY.md`](https://github.com/thisab/w9xrunner/blob/v0.1.0/docs/SECURITY.md).

## Known limitations

- **Not verified on hardware:**
  - Windows 95; 486-class and FPU-less machines;
  - programs built with the Microsoft C runtime (argument parsing);
  - behaviour after a network loss, after the runner is killed during a job, or with a second runner on the same share. These tests are documented but were not executed.
- **Limits:**
  - one runner per share, and one job at a time;
  - Win32 executables only;
  - restricted file names (`A–Z a–z 0–9 _ - .`) and flat job directories;
  - arguments cannot contain `"`.
- **Timeouts** stop only the main process; its child processes may survive.
- **Interrupted jobs** may have run partly, and are never rerun.
- **Latency** is about 2 s per job, mostly polling. The heartbeat pauses while the runner is blocked on the share.
- **Resource use** on Windows 98 was observed qualitatively only.

## Assets

| File | Contents |
|---|---|
| `w9xrunner-0.1.0-win32.zip` | `W9XRUN.EXE`, example configuration, installation instructions, MIT license, OpenWatcom license and third-party notices |
| `W9XRUN.EXE` | the runner alone |
| `NOTICE.TXT` | third-party notices for the standalone `W9XRUN.EXE`: OpenWatcom runtime notice, runtime copyright notices, pinned source revision |
| `OWPL.TXT` | Sybase Open Watcom Public License 1.0 (same text as in the ZIP) |
| `SHA256SUMS.txt` | SHA-256 checksums of the four files above |

The Linux CLI is in the source archive.

## Licenses

W9xRunner is MIT-licensed. `W9XRUN.EXE` contains unmodified portions of the Open Watcom C runtime library, covered by the Sybase Open Watcom Public License 1.0 (`OWPL.TXT`). Their source code is available under that license from <https://github.com/open-watcom/open-watcom-v2>. The runtime source at the revision this build is believed to use is:

<https://github.com/open-watcom/open-watcom-v2/tree/863c45c6e5a507a5466c38fbbb7cf1171b23c5f8/bld/clib>

That revision is inferred from upstream CI evidence and has not been independently confirmed. The toolchain archive used for the build (Open Watcom 2.0 beta, 2026-12-05) is byte-identical to the one published with the upstream release [`2026-12-05-Build`](https://github.com/open-watcom/open-watcom-v2/releases/tag/2026-12-05-Build), whose tag points to commit `863c45c`. The toolchain was not rebuilt from source.

See `NOTICE.TXT` and `OWPL.TXT`, here or in the ZIP, and [`THIRD_PARTY.md`](https://github.com/thisab/w9xrunner/blob/1050bfcc3f86801bbbd7c58951f99512db4f59b2/THIRD_PARTY.md) (at commit `1050bfc`). The `NOTICE.TXT` attached to this release also reproduces the runtime copyright notices. The ZIP is unchanged.

*Amended on 2026-12-09: added the pinned runtime source revision and the standalone `NOTICE.TXT` and `OWPL.TXT`. `W9XRUN.EXE` and the ZIP are unchanged.*
