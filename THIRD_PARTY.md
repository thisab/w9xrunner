# Third-party components

W9xRunner's own code is MIT-licensed ([LICENSE](LICENSE)). The repository contains no
third-party source code. The only third-party text in it is a copy of the Sybase Open
Watcom Public License, kept for the release assets
([docs/release/v0.1.0/OWPL.TXT](docs/release/v0.1.0/OWPL.TXT)). This file lists the
third-party components used to build or run W9xRunner, with their licenses and the
redistribution conditions that W9xRunner applies.

| Component | Version | License | Use | Category |
|---|---|---|---|---|
| OpenWatcom C/C++ v2 (compiler, linker, tools) | 2.0 beta, upstream build of 2026-12-05 (see below) | Sybase Open Watcom Public License 1.0 (SPDX `Watcom-1.0`, OSI-approved) | Builds `W9XRUN.EXE`. `wdump` and `wdis` provide the static inspection. Not redistributed | build tool |
| OpenWatcom C runtime library (`lib386/nt/clib3r.lib`: startup code, runtime and code-generator support routines), plus the Win32 import libraries `kernel32.lib` and `user32.lib` | same | Sybase Open Watcom Public License 1.0 | **Linked statically into `W9XRUN.EXE`** | redistributed in the binary |
| Python standard library | 3.11 or later | PSF-2.0 | Runs the CLI. Not redistributed | runtime (host) |
| GCC | as installed | GPL-3.0-or-later WITH GCC-exception-3.1 | Host builds and tests of the portable C code. Their output is never distributed | build tool |
| Clang (sanitizer builds) | as installed | Apache-2.0 WITH LLVM-exception | Same as GCC | build tool |
| GNU make | as installed | GPL-3.0-or-later | Build driver | build tool |
| GNU binutils (`objdump`) | as installed | GPL-3.0-or-later | `make inspect`: PE headers, sections and imports | build tool |
| `KERNEL32.DLL` | part of Windows | Microsoft (system component) | Imported by the runner. Not redistributed | platform |
| `USER32.DLL` (`CharUpperA` only) | part of Windows | Microsoft (system component) | Imported by the OpenWatcom runtime startup (D-025). Not redistributed | platform |

## OpenWatcom toolchain used for release 0.1.0

The published `W9XRUN.EXE` 0.1.0 (SHA-256
`7839499b997301411b7370d2ecf332afc4c6265e553ac2015c925ccea5f12d5b`) was built with:

| Item | Value |
|---|---|
| Compiler banner | `Open Watcom C x86 32-bit Optimizing Compiler` / `Version 2.0 beta Dec  5 2026 08:28:46 (64-bit)` |
| Linker banner | `Open Watcom Linker Version 2.0 beta Dec  5 2026 08:25:15 (64-bit)` |
| Toolchain archive | `ow-snapshot.tar.xz`, SHA-256 `04dad87fb4193e697cdfb6ad3a32c92c8ea58ae1e4aa2dddddfedd52b25753d5`, downloaded on 2026-12-05 from the rolling upstream release `Current-build` |
| Dated upstream release with a byte-identical archive | [`2026-12-05-Build`](https://github.com/open-watcom/open-watcom-v2/releases/tag/2026-12-05-Build), checked on 2026-12-09 |
| Upstream source revision | [`863c45c6e5a507a5466c38fbbb7cf1171b23c5f8`](https://github.com/open-watcom/open-watcom-v2/tree/863c45c6e5a507a5466c38fbbb7cf1171b23c5f8) (tree `f38c06769c702fc906cd53a96f87460cc319464b`). **Inferred from upstream CI evidence. Not independently confirmed** |
| Runtime source at that revision | [`bld/clib`](https://github.com/open-watcom/open-watcom-v2/tree/863c45c6e5a507a5466c38fbbb7cf1171b23c5f8/bld/clib) |
| Compile options | `wcc386 -q -bt=nt -3r -fpc -ox -wx -we`, plus `-za` for the portable core ([Makefile](Makefile)) |
| Link | `wlink system nt option map`: default startup, no extra libraries |

**Provenance of the revision.** The annotated tag `2026-12-05-Build` points to commit
`863c45c`. The scheduled upstream workflow "Release Build (daily and monthly)" ran on
that commit from 08:10 to 09:39 UTC on 2026-12-05. The compiler and linker build times
fall inside that run, and the toolchain archive is byte-identical to the archive
attached to that release. The binaries were not rebuilt from source, so the
correspondence rests on upstream's CI. It is not the result of a reproducible build.
This is the "dated-release match" level of the provenance policy (USAGE.md §6): strong
evidence, but distinct from an independently reproduced toolchain build.
The `Current-build` tag moves with every daily build and no longer identifies this
toolchain.

**What is linked.** The release link map lists 100 modules. 94 come from `clib3r.lib`:
- **startup:** `cstrtwnt`, `cmain386.c`, `mainwnt.c`, `main2wnt.c`, `initrtns.c`,
  `argcv.c`, `initargv.c`;
- **environment and multibyte support:** `setenvp.c`, `putenv.c`, `mbinit.c`,
  `mbcupper.c` and the other `mb*` modules;
- **near heap:** `nmalloc.c`, `nfree.c` and related modules;
- **string and memory functions;**
- **exception and signal handling:** `excptwnt.c`, `signlwnt.c`, `fclex387.c`;
- **code-generator support routines:** `i8d` and `i8m` (64-bit divide and multiply),
  `__stos`, `segdefns`, `dosseg`.

The import libraries contribute only import stubs. No OpenWatcom DLL is used at run
time. The OpenWatcom headers are used only at compile time and are not distributed.
The runtime is unmodified.

**Preserved evidence (local, not tracked).** The maintainer keeps the following in
`archive/v0.1.0/`, which Git ignores:
- the toolchain archive;
- the upstream source archive of commit `863c45c`;
- the compiler and linker banners;
- the release link map, objects and executable;
- the published release assets;
- a provenance note and a SHA-256 list.

This evidence is kept outside Git on purpose. An independent backup is needed, because
the local directory is the only copy and upstream rolling tags move.

## Runtime copyright notices

`W9XRUN.EXE` contains this string from the runtime library, unchanged:

> Open Watcom C/C++32 Run-Time system. Copyright (c) Open Watcom Contributors 2002-2026.
> Portions Copyright (C) Sybase, Inc. 1988-2002.

The runtime source files carry headers of these forms (the years vary by file):

> Copyright (c) 2002-YYYY The Open Watcom Contributors. All Rights Reserved.
> Portions Copyright (c) 1983-2002 Sybase, Inc. All Rights Reserved.

`NOTICE.TXT` files of future binary releases reproduce these notices (USAGE.md §6).
The `NOTICE.TXT` inside the 0.1.0 ZIP does not include them, and the published ZIP is
not changed. A proposed standalone `NOTICE.TXT` that does include them is in
[docs/release/v0.1.0/](docs/release/v0.1.0/). It has not been published.

## How W9xRunner applies the OWPL to binary releases

This section records the project's reading of the license (D-030). It is a technical
interpretation, not legal advice and not a guarantee of compliance.

The linked runtime object code is "Covered Code" (OWPL §1.3, §1.7(b)). The OWPL
contains no runtime or linker-output exception, and upstream has not stated one
(open-watcom-v2 discussion #382). `W9XRUN.EXE` is therefore a "Larger Work" (§4), and
publishing it is "Deploy" (§1.4). The conditions are applied as follows:

| Clause | Requirement | How 0.1.0 handles it |
|---|---|---|
| §4 | The OWPL requirements apply to the Covered Code inside the Larger Work | They apply only to the runtime portions. W9xRunner's own code stays MIT |
| §2.2(a) with §2.1 | Notices, license copy and acceptance statement for distributed *Source Code* | No OpenWatcom source is distributed. The full OWPL text, including its acceptance preamble, still ships as `OWPL.TXT` in the ZIP |
| §2.2(b)–(c) | Notices on changed files, and publication of the source of deployed *Modifications* | Not applicable: the runtime is unmodified. These would apply if runtime code were ever changed or replaced |
| §2.2(d) | A prominent notice, in the code itself and in related documentation, that the source is available under the OWPL, saying how and where | The notice is embedded in the executable ([runner/main.c](runner/main.c)) and printed by `W9XRUN.EXE -v`. It is also in `NOTICE.TXT`, `INSTALL.TXT` (through `-v`), the release notes and the README. The URL points to the repository root. The pinned revision is recorded here |
| §2.2(e) | Your own license for the object code must be no less protective, and must say that differing terms are offered by you alone | `NOTICE.TXT` states that the runtime portions are distributed under the OWPL, not MIT, and that any differing provisions are offered by the W9xRunner author alone |

**Unresolved interpretations.**
- **"Prominent" notice in the code itself (§2.2(d)).** The license does not define
  "prominent". In 0.1.0 the notice is embedded in the executable but printed only with
  `-v`, not at normal startup. The project takes this as a reasonable reading.
  Printing the notice at startup would be a more cautious reading. That needs a
  rebuild and new hardware validation, so it is deferred to a future release.
- **How specific the source location must be (§2.2(d)).** The license asks for
  information on "how and where" to obtain the source, without requiring a revision. The
  notice embedded in 0.1.0 names the repository, whose `master` branch moves. As a
  precaution, the pinned revision above, with its provenance qualification, is recorded
  in this file. It is also in the proposed release-note amendment.

The FSF does not consider the OWPL a free software license, but the OSI has approved it.
The OWPL places no restriction on the license of W9xRunner's own source code.

## Notice text

Binary releases carry this notice. It is embedded in `W9XRUN.EXE` 0.1.0:

> W9XRUN.EXE contains portions of the Open Watcom C runtime library, which are covered by
> the Sybase Open Watcom Public License version 1.0. The source code of these portions is
> available under that license from https://github.com/open-watcom/open-watcom-v2.
