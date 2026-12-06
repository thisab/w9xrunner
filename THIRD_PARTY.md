# Third-party components

W9xRunner's own code is MIT-licensed ([LICENSE](LICENSE)). The repository contains no
third-party source code. This file lists the third-party components used to build or
run W9xRunner, with their licenses and any redistribution obligations.

| Component | Version | License | Use | Category |
|---|---|---|---|---|
| OpenWatcom C/C++ v2 (compiler, linker, tools) | 2.0 beta (development snapshot) | Sybase Open Watcom Public License 1.0 (OSI-approved) | Builds `W9XRUN.EXE`. `wdump` and `wdis` provide the static inspection | build tool |
| OpenWatcom C runtime library and startup code (`clib3r`, `cstart`), plus the Win32 import libraries for `KERNEL32` and `USER32` | same | Sybase Open Watcom Public License 1.0 | **Linked statically into `W9XRUN.EXE`** | redistributed in the binary |
| Python standard library | 3.11 or later | PSF-2.0 | Runs the CLI. Not redistributed | runtime (host) |
| GCC | as installed | GPL-3.0-or-later WITH GCC-exception-3.1 | Host builds and tests of the portable C code. Their output is never distributed | build tool |
| Clang (sanitizer builds) | as installed | Apache-2.0 WITH LLVM-exception | Same as GCC | build tool |
| GNU make | as installed | GPL-3.0-or-later | Build driver | build tool |
| GNU binutils (`objdump`) | as installed | GPL-3.0-or-later | `make inspect`: PE headers, sections and imports | build tool |
| `KERNEL32.DLL` | part of Windows | Microsoft (system component) | Imported by the runner. Not redistributed | platform |
| `USER32.DLL` (`CharUpperA` only) | part of Windows | Microsoft (system component) | Imported by the OpenWatcom runtime startup (D-025). Not redistributed | platform |

## OpenWatcom runtime: redistribution requirements

The source of the runtime is in the OpenWatcom v2 project:
<https://github.com/open-watcom/open-watcom-v2>.

`W9XRUN.EXE` contains OpenWatcom runtime object code, which the OWPL calls "Covered
Code". The executable is therefore a "Larger Work" under OWPL §4. W9xRunner does not
modify the runtime. The following conditions apply whenever a built `W9XRUN.EXE` is
distributed to others, which OWPL §1.4 calls "Deploy". They come from OWPL §2.2 in the
copy of the license that ships with the installed toolchain:

- **§2.2(d):** when Covered Code is deployed in executable form only, a prominent notice
  must appear **in the code itself and in the related documentation**. The notice states
  that the source code of the Covered Code is available under the OWPL, and says how and
  where to obtain it. Plan:
  - the runner embeds such a notice;
  - the runner prints the notice when started with `-v`;
  - binary releases include this file and the README's notice.
- **§2.2(e):** if the object code is distributed under a license of our own (MIT for
  W9xRunner's code), that license must be no less protective of Sybase and the
  contributors than the OWPL. It must also state that any differing terms are offered by
  W9xRunner alone. Plan: binary releases include the full OWPL text next to the MIT
  license, and state that the OpenWatcom runtime parts are covered by the OWPL.
- **§2.2(b)–(c)** (notices on changed files, publishing source for deployed
  modifications) apply only to modified Covered Code. They would start to apply if the
  runtime were ever modified, which is not planned.

Notice to include in binary releases:

> W9XRUN.EXE contains portions of the Open Watcom C runtime library, which are covered by
> the Sybase Open Watcom Public License version 1.0. The source code of these portions is
> available under that license from https://github.com/open-watcom/open-watcom-v2.

The FSF does not consider the OWPL a free software license, but the OSI has approved it.
The OWPL places no restriction on the license of W9xRunner's own source code. **The
plan above is the project's reading of the license and is not legal advice. It is to
be reviewed before the first binary release.** No binaries are distributed until
then.
