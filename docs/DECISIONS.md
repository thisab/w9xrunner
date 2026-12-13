# Decision log

Format: each entry has a date, a status, the decision, the alternatives considered and
the rationale. Status is **approved** when the reviewer has accepted the decision, and
**proposed** when it awaits review. The design as a whole was approved and frozen on
2026-12-06 (D-024).

---

## D-001 · 2026-12-06 · Independent repository · approved

**Decision.** W9xRunner has its own Git repository, which is neither inside nor
dependent on any other project. Its Git settings (branch `main`, origin, author) are
local to the repository.

**Alternatives.** A subdirectory or submodule of the first client project. A monorepo.

**Rationale.** The runner is reusable for any legacy Windows software. A nested
repository would mix histories.

## D-002 · 2026-12-06 · Files as the only transport · approved

**Decision.** The CLI and the runner communicate only through files on a dedicated SMB
share.

**Alternatives.** A Winsock agent, an HTTP deployment service, a serial link.

**Rationale.** SMB to the test machine already works, and a file protocol needs no
network code on 9x and no new listening service. The cost is polling latency, plus a
dependence on SMB rename semantics, which the hardware verification checks.

## D-003 · 2026-12-06 · Strict INI subset with dedicated parsers · approved

**Decision.** Every protocol and configuration file uses the INI subset of PROTOCOL §5,
parsed by small dedicated parsers. `GetPrivateProfileString`/`WritePrivateProfileString`
and `configparser` are not used. Protocol files have exactly one section. Configuration
files may have several, so a single `[cli]`/`[runner]` file serves both components.

**Alternatives.** The Win32 profile API together with `configparser`. JSON.

**Rationale.** On 9x the profile API caches files, trims whitespace and strips quotes,
silently accepts duplicate keys, and is limited to 64 KiB. `configparser` adds
interpolation, continuation lines and case folding. Two permissive parsers would
disagree on edge cases. A strict grammar can be tested identically on both sides from
shared vectors.

## D-004 · 2026-12-06 · Conservative long file names, flat job directories · approved (revised)

**Decision.** A job file name has 1 to 64 characters from `A–Z a–z 0–9 _ - .`, and must
also:
- start with a letter, a digit or `_`;
- not end with `.`;
- not contain `..`;
- not have a reserved device name before its first dot;
- not collide case-insensitively with another file name.

Case is preserved. Job directories are flat. Collect patterns are matched by the
runner's own code against long names, and never through Win32 wildcards.

**Alternatives.** 8.3 names only (the first proposal, rejected in review). The full
Win32 long-name character set. Nested input trees.

**Rationale.** Long names are needed for real build artifacts. The narrow character set
leaves out `~`, so no valid name can be a short-name alias. It also leaves out spaces and
quotes, so names need no quoting. Without trailing dots or `..`, the ambiguous forms that
Win32 silently rewrites cannot occur. Win32 `FindFirstFile` patterns also match short
names, so collection does its own matching.

## D-005 · 2026-12-06 · Job state carried by directory moves; the runner never deletes on the share · approved

**Decision.** A job moves `jobs/<id>` → `running/<id>` → `results/<id>/job`. The runner
never deletes on the share. Only the CLI's explicit `cleanup` does.

**Alternatives.** Copying the job and then deleting it. Status flags inside one
directory.

**Rationale.** A rename on the server is atomic, so each job is in exactly one place at a
time. Inputs stay next to their results. With no deletion code in the runner, a whole
class of mistakes is ruled out.

## D-006 · 2026-12-06 · Publication markers by temporary file and rename · approved

**Decision.** `job.ini` and `result.ini` are first written as `.tmp` files, then renamed
within the same directory. They are the only signals of completion.

**Alternatives.** Empty marker files. Waiting until file sizes stop changing.

**Rationale.** This is the cheapest completion signal SMB offers. Sizes and CRCs are
still checked after the marker appears.

## D-007 · 2026-12-06 · At-most-once execution without a local journal · approved (revised)

**Decision.** A job is executed only right after the runner itself moved it into
`running/`, and it is never moved back. Recovery runs at startup and after an ambiguous
claim. It publishes everything in `running/` and every result without a `result.ini` as
`interrupted`, and never executes any of them. The runner keeps no local journal. If
publication fails while the runner is still alive, it keeps the result in memory and
retries.

**Alternatives.**
- The local journal of revision 1, which recorded the phase and could resume
  publication of a finished job after a crash.
- A journal that stores the PID, to detect an orphaned process after a restart.
- Retrying interrupted jobs automatically. Rejected: a crashing job could crash the
  machine again.

**Rationale.** The runner is single-threaded and handles one job at a time. When recovery
runs, no job is in progress, so everything found in `running/` is unambiguously left
over. A journal would add no safety, only the ability to rescue the result of a job that
finished just before a crash. That case is rare and is now reported as `interrupted`.
Removing the journal removes a file format, a write before every execution, and a
recovery path. The guarantee is **at most once**, not exactly once, and holds only under
the assumptions in PROTOCOL §10.1.

## D-008 · 2026-12-06 · Heartbeat rewritten in place with a CRC · approved (revised)

**Decision.** `runner.ini` is rewritten in place every 2000 ms, a fixed interval, as one
512-byte buffer that ends in a `crc32=` line covering every byte before it. Readers
reject a read whose CRC is missing or wrong and retry it. The CLI decides liveness from
changes to `seq`, timed on its own monotonic clock. The heartbeat interval is separate
from the wait slice (250 ms) and from the poll interval.

**Alternatives.**
- Comparing a `seq` at the start with a `seq_end` at the end (revision 1). This catches
  only some torn writes.
- Writing a temporary file and renaming it. That needs a delete followed by a rename,
  because `MoveFileEx` is documented as unsupported on 95/98 (confirmed on 98 SE: it
  returns `ERROR_CALL_NOT_IMPLEMENTED`, VALIDATION.md §4.2), and it
  leaves a moment with no file at all.
- Comparing timestamps across machines.
- A heartbeat interval set per job.

**Rationale.** Nothing guarantees that SMB writes are atomic. A CRC over the content
detects torn, mixed or partial reads whatever their cause. With an in-place write the
file never disappears. Clocks are never compared.

## D-009 · 2026-12-06 · Single-threaded runner · approved

**Decision.** One thread runs a loop with independent deadlines for the wait slice, the
poll and the heartbeat.

**Alternatives.** A separate thread for the heartbeat.

**Rationale.** This is the smallest and most predictable design. A blocked SMB call
shows up as a stale heartbeat instead of being hidden. The cost (late timeouts, a less
precise end time) is measured and reported (PROTOCOL §9.2).

## D-010 · 2026-12-06 · Process launch · approved

**Decision.** The runner starts the program with `CreateProcessA`, giving an explicit
application path and working directory, and no shell. stdin is an empty file, and stdout
and stderr are redirected to local files through inheritable handles. Only PE
executables are accepted.

**Alternatives.** `COMMAND.COM /C`. Pipes. 16-bit executables.

**Rationale.** A shell limits the command tail to 127 characters and hides the program's
exit code. Pipes can deadlock while the runner is blocked on SMB. Redirection of 16-bit
programs on 9x uses another mechanism, which is out of scope.

## D-011 · 2026-12-06 · Restricted arguments instead of general escaping · approved

**Decision.** No argument may contain `"`. An argument that needs quotes must not end
with `\`. The runner quotes an argument only if it is empty or contains a space.

**Alternatives.** Implementing the Microsoft runtime's escaping rules in full. Passing a
raw command line.

**Rationale.** The Microsoft and OpenWatcom runtimes handle quotes and backslashes
differently. Under these restrictions both should produce the same `argv`, which the hardware verification checks
verifies with echo programs built for each runtime.

## D-012 · 2026-12-06 · Timing: QPC with fallback, integer arithmetic · approved

**Decision.** The runner uses `QueryPerformanceCounter` when `QueryPerformanceFrequency`
succeeds, and `GetTickCount` otherwise, and records which one it used. Durations are
computed with the compiler's 64-bit integers, which use no FPU.

**Alternatives.** `GetTickCount` only. `RDTSC`, which needs a Pentium. Floating point. A
portable helper for 64-bit arithmetic (revision 1, dropped as unnecessary).

**Rationale.** QPC is expected even on a 486 through the PIT, which is to be verified.
The conversion is a few lines of code in the Win32 file.

## D-013 · 2026-12-06 · Result states and local exit codes · approved

**Decision.** The result states are:
- `completed`;
- `failed_to_start`;
- `timed_out`;
- `interrupted`;
- `infrastructure_error`;
- `rejected`.

For `run` and `wait`, a remote code of 0–99 becomes the same local exit status. Every
remote code from 100 to 4294967295 becomes 100. Codes 101–106 are fixed codes for the
other outcomes (DESIGN §8.1). The complete 32-bit code is always kept in `result.ini`,
the summary line and the JSON output (unsigned, hex, signed).

**Alternatives.** Passing the low 8 bits through. Folding `rejected` into
`infrastructure_error`.

**Rationale.** Passing the low 8 bits through would turn 256 into 0, so a failing run
would look like success. Fixed codes let scripts tell test failures apart from
infrastructure failures.

## D-014 · 2026-12-06 · CLI: Python standard library, contained operations · approved

**Decision.** The CLI requires Python 3.11+ with the standard library only. All its
operations on the share are made relative to a directory file descriptor, with
`O_NOFOLLOW`, after a mount check in `/proc/self/mountinfo`. That check verifies the
filesystem type (a CIFS mount, or a GVFS FUSE mount, D-023) and, optionally, the source,
which may be given as a host name or an IP address.

**Alternatives.** Path strings with checks made beforehand. Third-party SMB libraries.

**Rationale.** There is nothing to install, symbolic links swapped in mid-operation cannot
escape the root, and credentials are never handled.

## D-015 · 2026-12-06 · Provisioning by hand; marker identified by `root_id` · approved

**Decision.** The operator creates the marker (with a `root_id`) and the three
subdirectories by hand, following `docs/SETUP.md`. Neither component creates them, and
there is no `init` command.

**Alternatives.** An `init` command. A marker with no content.

**Rationale.** An unmounted mount point, or a drive letter mapped to the wrong share,
must never be turned into a root by accident. The marker's long name is to be verified on
9x (PROTOCOL §3).

## D-016 · 2026-12-06 · Cleanup by explicit, verified deletion · approved

**Decision.** `cleanup` deletes only with `--apply`, and only two kinds of item: results
that were collected and still match their local copy, and abandoned unpublished
submissions. Its traversal is fixed in depth, files are deleted one by one by name, and
directories are removed with a non-recursive `rmdir`.

**Alternatives.** Deleting automatically after collection. `shutil.rmtree`.

**Rationale.** Personal data may live on the same server, so deletion must stay narrow
and require positive identification of each item.

## D-017 · 2026-12-06 · Size and CRC-32 on transferred files · approved

**Decision.** Every input and output file carries its size and CRC-32, which are checked
after each copy. The same CRC also protects the heartbeat.

**Alternatives.** Checking sizes only. SHA-256.

**Rationale.** This detects accidental corruption at a cost of about 30 lines of C plus
`zlib.crc32`. It is not a security measure.

## D-018 · 2026-12-06 · Build and portability strategy · approved

**Decision.** GNU make with OpenWatcom v2 (`wcc386 -bt=nt -3r -fpc`, `wlink system nt`).
The runtime is linked statically, and `KERNEL32.DLL` is the only import (amended by
D-025: plus `USER32.DLL!CharUpperA` from the runtime startup). The parsing and
validation code is portable C89, tested on Linux with GCC and with Clang under sanitizers.
The C and Python tests share the same vectors. Redistribution of the runtime follows
`THIRD_PARTY.md`.

**Alternatives.** MinGW. Separate test suites for C and Python.

**Rationale.** The toolchain is already installed and known to produce binaries that run
on 98. `-3r` targets the 386, which covers what Windows 95 supports. Shared vectors keep
the two implementations in agreement.

## D-019 · 2026-12-06 · Agent configuration stays local · approved (revised)

**Decision.** `AGENTS.md` holds the complete agent instructions, and `CLAUDE.md` only
imports it. Neither file is tracked, and neither is `.claude/`. They are listed in
`.git/info/exclude`, not in `.gitignore`.

**Alternatives.** Tracking both files (the previous revision). Two independent copies.

**Rationale.** Agent configuration is local to the maintainer's checkout, the same rule
the maintainer applies in other projects. A single file still keeps the two from
diverging.

## D-020 · 2026-12-06 · Lab details kept out of tracked files · approved

**Decision.** Tracked files contain no laboratory IP addresses, host names, share paths
or personal paths. They use generic placeholders instead (`fileserver`, `192.0.2.10`
from the RFC 5737 documentation range, `W:`, `/mnt/smb/w9xrunner`). The real environment,
including its off-limits locations, is recorded in `config.local.ini`, which git ignores.
`config.example.ini` is the tracked template.

**Alternatives.** Lab details in `AGENTS.md`. A separate ignored notes file.

**Rationale.** The repository is public. Placing the environment next to its own
`forbid` entries keeps it in one local file that both the tools and agents read.

## D-021 · 2026-12-06 · Manual runner startup · approved

**Decision.** The runner is started by hand. There is no installer and no automatic
startup. Instructions for the StartUp folder may be documented after hardware verification.

**Rationale.** It is the minimal option, and nothing changes on the test machine without
the operator.

## D-022 · 2026-12-06 · Complexity review (revision 2) · approved

**Decision.** Revision 2 drops the following from revision 1:
- the local journal (D-007);
- resumed publication after a crash;
- the named mutex, so a lock file alone prevents a second runner on the same machine;
- the continuous conflict read-back, replaced by a single check at startup;
- the configurable heartbeat interval;
- the portable 64-bit helper (D-012);
- the `--sanitize` option.

It also merges the runner into seven source files and the CLI into three modules. The
estimate drops from 4 600–6 600 lines to 2 700–3 600 lines, of which about 1 800–2 350
are production code.

**Rationale.** Each removed item either added no safety, or covered a rare case that the
conservative `interrupted` outcome already handles. Path validation, containment,
markers, CRCs, publication markers and the cleanup rules are all kept unchanged.

## D-023 · 2026-12-06 · GVFS mounts accepted by the CLI · approved

**Decision.** `mount_check` gains a `gvfs` mode. The root must be an
`smb-share:server=…,share=…` directory directly inside the current user's GVFS FUSE
mount (`/run/user/<uid>/gvfs`, type `fuse.gvfsd-fuse`). `mount_source` is compared with
`//<server>/<share>` from that name.

**Alternatives.** Requiring a static CIFS mount. Disabling the check for GVFS.

**Rationale.** The maintainer mounts the share with `gio mount`. With GVFS there is no
mount point per share, so the CIFS check cannot apply. The GVFS check still guarantees
that an unmounted share or a wrong share is refused before the marker is read. Whether
rename, `fsync`, `O_NOFOLLOW`, `lstat` and mtime behave as the protocol needs through
GVFS is part of the hardware verification.

## D-024 · 2026-12-06 · Design frozen; one implementation milestone · approved

**Decision.** The design is frozen as documented. The roadmap is reduced to two steps:
one implementation milestone (runner, CLI and their tests), then the hardware
verification list on the Windows 98 machine. No new features or document expansion
until a hardware run shows a concrete need. The safety rules stay exactly as designed.

**Rationale.** The remaining open points can only be settled on the hardware.

## D-025 · 2026-12-06 · OpenWatcom runtime import of `USER32.DLL!CharUpperA` · approved

**Decision.** `W9XRUN.EXE` imports `KERNEL32.DLL` and, from the OpenWatcom runtime
startup only, `USER32.DLL!CharUpperA`. The runtime startup code is not replaced.
`make inspect` accepts exactly this set: any `KERNEL32.DLL` function, and `CharUpperA`
as the only `USER32.DLL` function. Any other DLL or `USER32` function fails the
inspection. Amends D-018.

**Evidence.** The M1 link map shows that the import comes from the runtime module
`mbcupper.c`, which the startup's environment and multibyte initialization
(`setenvp.c`, `putenv.c`, `mbinit.c`) pull in. The runner's own code does not call it.

**Alternatives.** A custom startup without the multibyte code, which would mean
maintaining modified runtime code (OWPL §2.2(b)–(c)). Linking a stub `CharUpperA`.

**Rationale.** `USER32.DLL` and `CharUpperA` are part of every Windows 95/98
installation. Replacing runtime startup code adds risk and license obligations for no
practical gain. Whether every import resolves on the real systems is checked on the
hardware (ROADMAP M2).

## D-026 · 2026-12-06 · Definition of `max_exe_path` · approved

**Decision.** `max_exe_path` in `runner.ini` is the length of the quoted local
executable path without the executable's name. The CLI adds the name and the
arguments, and the limit of 1023 bytes excludes the terminating NUL (PROTOCOL §6, with
a worked example). This is an editorial clarification. It changes no behaviour of the
protocol 1.0 implementation.

**Rationale.** The earlier wording ("the length of the quoted local path to the
executable") could be read as including the name. The implementation and the shared
vectors use the definition above.

## D-027 · 2026-12-06 · Oplocks disabled on the dedicated share · approved

**Decision.** The dedicated W9xRunner share is configured on the Samba server with
`oplocks = no` and `level2 oplocks = no`. This is **required** for the validated Windows
98 SE SMB1 configuration. It applies to the dedicated share only. The filesystem
protocol and the publication mechanism stay unchanged.

**Evidence** (VALIDATION.md §4.1):
- The first hardware job failed at publication, and the job directory was never moved.
- `smbstatus` showed two persistent SMB1 BATCH oplocks on the job's files, after the
  runner had closed its handles.
- With oplocks disabled and the client reconnected, the restarted runner recovered the
  job as `interrupted`, and a new job completed and was published.

**Alternatives.**
- Retrying the move until the client gives up its cached handles: the timing depends
  on the client, and there is no bound.
- Changing the publication to copying instead of a directory move: a protocol change,
  not justified by one server setting.
- Client-side redirector settings on Windows 98: one more step on every test machine,
  and not verified.
- `veto oplock files` for selected names only: every file in a job directory is
  affected.

**Rationale.** A Windows 9x client holding a batch oplock keeps a closed file open on
the server. Samba then refuses to rename the directory that contains it. Without
oplocks, the client closes its server handles when the runner does. The cost is the
loss of client-side caching on a share that carries only small job files.

## D-028 · 2026-12-06 · Reduced M2 acceptance scope · approved

**Decision.** M2 acceptance covers normal operation on the Windows 98 SE machine:
- publication, execution and collection;
- arguments, outputs and exit codes, timeouts, the heartbeat and crash handling;
- long names over SMB and GVFS;
- the SplitWeb end-to-end run.

The infrastructure-failure tests (killed runner H11, network loss H12, second runner H13,
publication retry H-PUB) and the listing comparison H19 become optional. They stay
documented and in the driver, marked as not executed, and no validation is claimed for
them. No recovery mechanism, safety check, diagnostic or automated test is removed.

**Rationale.** W9xRunner is an internal development tool for SplitWeb, not a
high-availability service. The physical results, the host tests and sanitizers, and the
successful SplitWeb integration give sufficient confidence for that use. The priority is
to resume SplitWeb development. A listing comparison (H19) cannot establish
containment, and W9xRunner does not provide containment: submitted programs run with the
Windows user's full permissions (SECURITY.md).

**Alternatives.** Running every planned infrastructure-failure test before closing M2.

## D-029 · 2026-12-06 · Exit-code field presence follows the job state · approved

**Context.** The first H10 run on Windows 98 SE (VALIDATION.md §4.4) recorded both crash
tests as failed. The CLI reported local status 105, `invalid number ''`, for both jobs.
The cause was two defects:
- **Serialization (runner).** `result.ini` was formatted with 0xFFFFFFFF as the
  "unset" value of `exit_code`, and an unset value was written empty. 0xFFFFFFFF is a
  valid Win32 exit code. Both crashed programs ended with it, so their completed
  results got `exit_code=` (empty), against PROTOCOL §9.1. The CLI correctly rejected
  them, and the results could not be collected.
- **Reporting (driver).** `hwtests/m2.py` recorded only selected fields of the CLI's
  output, so the CLI's error message was lost. It also judged a CLI failure as a runner
  failure.

**Decision.**
- The runner writes `exit_code` as a number whenever `state=completed`, and empty
  otherwise. The job state decides whether the field is present; no value of the
  32-bit exit-code domain is reserved. The protocol is unchanged: this is what §9.1
  already requires.
- A host test covers 0xFFFFFFFF for a completed job, and an empty field for a timed-out
  job.
- The driver records the CLI's error and the job id. A run with no result metadata is
  recorded as `error`, not as a runner failure.
- H10 acceptance no longer requires specific NT exception codes. Each crash must give a
  completed job with a valid nonzero 32-bit exit code, recorded as observed, a published
  and collected result, no blocking dialog or manual action, and an idle runner
  afterwards. Which component chose the exit code is outside W9xRunner's scope.
- H04-MAX checks exit code 4294967295 without a crash (`T_EXIT`), independently of
  crash handling.
- The original failed records are kept unchanged. The two uncollectable published
  results and the empty local temporary directories are left as they are.

**Alternatives.**
- Accepting an empty `exit_code` for completed jobs in the CLI. That would hide a
  protocol violation and lose the exit code.
- A separate "has exit code" flag. That would be redundant, since the state already
  says it.

**Outcome (2026-12-06).** Rerun on the Windows 98 SE machine with the corrected build
(VALIDATION.md §4.5): H04-MAX and H10 pass. Both crashing programs ended with exit code
0xFFFFFFFF, which was published and collected.

## D-030 · 2026-12-09 · OpenWatcom runtime licensing of binary releases · approved

**Decision.** The licensing review of release 0.1.0 is accepted as a reasonable
technical interpretation, not as a definitive legal determination.
- The statically linked OpenWatcom runtime is Covered Code under the Sybase Open Watcom
  Public License 1.0, and `W9XRUN.EXE` is a Larger Work (OWPL §4). No runtime exception
  is assumed. W9xRunner's own code stays MIT.
- Binary releases carry four things:
  - the §2.2(d) notice, embedded in the executable and in the related documentation;
  - the full OWPL text;
  - a `NOTICE.TXT` with the §2.2(e) statement and the runtime copyright notices;
  - the OpenWatcom upstream source revision, pinned and stated with its provenance.
- The runtime stays unmodified, so OWPL §2.2(b)–(c) do not apply.
- For every binary release, the following are kept locally: the exact toolchain
  archive with its SHA-256, the compiler and linker banners, the release link map, and
  an upstream source archive of the inferred revision. The procedure is USAGE.md §6.
- The 0.1.0 revision, `863c45c6e5a507a5466c38fbbb7cf1171b23c5f8`, is recorded as
  inferred from upstream CI evidence, not independently confirmed (THIRD_PARTY.md).
- Whether a notice printed only with `-v` is "prominent" under §2.2(d) remains
  unresolved, and is documented as such. The validated 0.1.0 executable is not rebuilt
  for it. A startup notice may be considered for a future release.
- Documentation avoids categorical claims of guaranteed legal compliance.
- The published 0.1.0 release is not changed by this decision. The proposed release
  note amendment and the additional assets are kept in `docs/release/v0.1.0/` until the
  maintainer decides to publish them.

**Alternatives.**
- Treating compiler output as exempt from runtime conditions. Rejected: the OWPL states
  no such exception, and upstream discussion #382 leaves the question open.
- Rebuilding 0.1.0 with a startup notice. Rejected: it would invalidate the
  hardware-validated executable.
- Referring only to the repository root or the rolling `Current-build` tag. Both move,
  so neither identifies the source of the linked runtime.
- Hosting a copy of the OpenWatcom source with the release. Not required for unmodified
  Covered Code (§2.2(c) applies to Modifications). The local archive keeps the source
  available to the maintainer.

**Rationale.** The runtime object code inside the executable is Covered Code whether or
not a compiler produced it. The measures above meet the explicit §2.2(d) and §2.2(e)
conditions with documentation alone. They also record enough evidence to identify the
exact runtime source later, which upstream's rolling tags would otherwise lose.

## D-031 · 2026-12-09 · Toolchain provenance policy for binary releases · approved

**Decision.** Every binary release states the provenance level of its OpenWatcom
toolchain, using the wording of USAGE.md §6:
- **reproduced:** confirmed by an independent rebuild;
- **dated-release match:** the toolchain archive is byte-identical to an asset of a
  dated upstream release whose tag points to the commit. Stated as "inferred from CI
  evidence, not independently confirmed";
- **rolling only:** not sufficient for a release.

The toolchain archive is preserved, with its SHA-256, before the release build. The
evidence stays outside Git, in `archive/v<version>/`, with an independent backup.
Release 0.1.0 is at the dated-release match level (upstream `2026-12-05-Build`, commit
`863c45c`). Licensing documents referenced from published releases use immutable,
commit-pinned URLs.

**Alternatives.**
- Recording only the version banner. It does not identify a revision.
- Referring to the rolling `Current-build` tag, which moves daily.
- Committing the toolchain and source archives to Git: about 220 MB of third-party
  binaries in the repository.

**Rationale.** Upstream publishes daily builds under moving tags. A byte-identical
match with a dated release ties the toolchain to a commit at low cost. Naming the level
explicitly keeps strong evidence apart from a reproduced build.

## D-032 · 2026-12-13 · Several runners in one share through nested roots · approved

**Context.** Two physical Windows 98 machines need to run W9xRunner at the same time,
and both reach the same existing SMB share. Both runners would use the share's own
directory as their root. The second runner sees the first one's heartbeat advance and
exits (PROTOCOL §11). That is the correct outcome, because PROTOCOL 1.0 relies on one
runner per root. Recovery publishes everything in `running/` as `interrupted`, so a
second runner on the same root would report the first runner's job in progress as
interrupted and move it away (D-007). This is the concrete need that D-024 requires
before the frozen design is extended.

**Decision.**
- A share may hold several **roots**. Each is a complete protocol 1.0 root: marker,
  `root_id`, `runner.ini`, `jobs/`, `running/` and `results/`. A root is either the
  share's own directory (the **share-level root**) or a direct subdirectory of it (a
  **nested root**, PROTOCOL §2.2). One runner serves each root.
- The root directory name has 1–8 characters from `A–Z a–z 0–9 _ -`, starts with a
  letter or a digit, and is not a reserved device name or `jobs`, `running` or `results`.
- The marker of a nested root carries `root_dir=<name>`, and the marker of the
  share-level root carries none. Both components check this, so a marker copied into
  another directory, or between the two kinds of root, is refused. Every root has its
  own `root_id`.
- The runner gains an optional `root_dir` key. Without it, it behaves exactly as 0.1.0.
  `forbid` is checked against the share, the operational root and the local root.
- The CLI gains `[target-<name>]` sections, each holding a `root_id` and an optional
  `root_dir`. Without them, it behaves exactly as 0.1.0. With them, every command needs
  `--target` (or `W9XRUN_TARGET`): there is no default target. A `root_id` in `[cli]` or
  on the command line is then refused. Targets may not share a `root_id` or a
  `root_dir` (case-insensitive), and at most one may address the share-level root.
- The CLI keeps the mount and `realpath` checks on the share. It then opens the
  nested root through the share's directory descriptor, after finding exactly one entry
  with that name (case-insensitive) at the share's top level. The entry must be spelled
  exactly as configured, must be a directory and not a link, and must be on the same
  filesystem as the share.
- The runner lists the share's top level, by name only, when it first validates the
  root, and again after any failed validation. It refuses the root unless exactly one
  entry has the root directory name.
- The job, result and heartbeat formats stay at protocol 1.0. The software version
  becomes 0.2.0. The milestone is M3 (ROADMAP).
- **Exclusivity is not extended.** The startup heartbeat check (PROTOCOL §11) stays
  best-effort, and two machines configured with the same root are not reliably detected.
  The safeguards against that mistake are distinct roots, distinct `root_id` values and
  the optional computer binding (D-033). The protocol has no lock on the share, and none
  is added.
- **Operational isolation, not security isolation.** Roots are kept apart from each
  other's runner and CLI mistakes. A submitted program can still reach every root of the
  share, through the same drive letter or UNC path (SECURITY §1, §3.4).

**Alternatives.**
- One shared root with a `runner=` key in `job.ini`. A 0.1.0 runner ignores unknown
  keys and would execute jobs meant for another machine, so this needs protocol 2.0. It
  also needs ownership rules for recovery and wider changes to cleanup and status.
- Queues per runner inside one root (`jobs/<runner>/`, `runner-<name>.ini`). This means
  nested job directories, wider enumeration, and one `root_id` for every runner.
- A shared pool that any runner claims from. It has no explicit target, and recovery
  takes over other runners' jobs.
- Mapping a drive letter on 9x straight to the subdirectory, with the runner unchanged.
  The 9x redirector maps share roots, and GVFS exposes whole shares, so the CLI would
  need changing anyway.
- One share per runner, or a lock on the share. Both were excluded by the requirements:
  no new shares or infrastructure, and no distributed-locking redesign.

**Rationale.** Every root keeps the single-runner premise that at-most-once execution and
journal-free recovery rely on (D-007), so the protocol's reasoning is unchanged. The
change is confined to how a root is located and verified. A 0.1.0 runner cannot be
configured with a nested root: `share_root` accepts no subdirectory. Given a new
`config.ini`, it ignores `root_dir` and then refuses the share-level marker because the
`root_id` differs. That is why every root needs its own `root_id`.

## D-033 · 2026-12-13 · Optional computer binding in the marker · approved

**Decision.** A marker may carry `computer=<name>`: 1–15 characters from `A–Z a–z 0–9`
and ``! @ # $ % ^ & ( ) - _ ' { } . ~``. The runner reads its computer name once at
startup with `GetComputerNameA` (KERNEL32, Windows 95 and later). It refuses the root if
the marker names a different computer, compared ASCII case-insensitively, or if the name
cannot be read. Markers without the key are not bound. The CLI checks only the syntax,
and shows the value in `status`. The heartbeat and result formats are not extended to
advertise the computer name.

**Alternatives.** No binding, which leaves a configuration copied to the wrong machine
undetected. Advertising the name in `runner.ini` and `result.ini`, which changes formats
that are to stay at 1.0. Binding to a volume serial number or a MAC address, which is
harder to read on 9x and harder for the operator to look up.

**Rationale.** The binding is the only check that ties a root to a physical machine. It
guards against misconfiguration only. A computer name is not unique, not protected, and
any user of the machine can change it. It is not authentication and not a machine
identity. Whether `GetComputerNameA` returns the configured name on Windows 95/98 is to
be verified on the hardware.

## D-034 · 2026-12-13 · Local result store namespaced by `root_id` · approved

**Decision.**
- The share-level root keeps the flat 0.1.0 store layout, `<store>/<job_id>/`, whether it
  is addressed with the single-root configuration or as a target.
- A nested root's results go to `<store>/roots/<root_id>/<job_id>/`.
- The target alias plays no part in the store path.
- The CLI refuses a store directory that lies inside the share.

**Alternatives.**
- `<store>/<target>/`. Renaming a target would hide collected results, and `cleanup`
  would then keep them on the share as "not collected".
- Namespacing the share-level root as well. That would hide the results collected by
  0.1.0, or need a second lookup location in `wait`, `status` and `cleanup`.
- A `store=` key per target. It would allow two targets to share one store by mistake.

**Rationale.** `root_id` is fixed when a root is provisioned and is unique among the
configured targets. Directories in one store are therefore disjoint by construction.
`roots` is not a valid job identifier, so the nested namespaces cannot collide with the
flat entries of the share-level root, and the flat-layout code never touches them.
Renaming a target alias keeps its results reachable. Reprovisioning a root with a new
`root_id` starts a new namespace, and the old local results stay where they are.

## D-035 · 2026-12-13 · An existing store copy must match the share's result · approved

Approved by the reviewer on 2026-12-13 as a collision-detection improvement, with the
`result.ini` comparison. The wider comparison below replaced it on the same day, after
review: the reviewer asked whether identical `result.ini` files imply identical
artifacts. The revision awaits review.

**Decision.** Before `wait` (or `run`) reuses a result already in the local store, the CLI
compares it with the share's `results/<id>/`, using the comparison `cleanup` uses
before deleting (`compare_collected`, SECURITY §4):
- the share's result and `collected.ok` list the same set of files, and the share's
  traversal finds nothing unexpected;
- the share's `result.ini` parses and names the job;
- every share file matches its size and CRC-32 in `collected.ok`;
- every local file equals the share's file byte for byte.

When every condition holds, the copy is reused. Otherwise the CLI stops with a local error
(status 105), gives the reason, and changes nothing in the store or on the share. The
check applies with and without targets.

**What the comparison establishes.** At the time it reads them, the store copy and the
share's result hold the same files with the same bytes. It does **not** establish:
- where either copy came from. Anyone who can write both the share and the store can
  make them agree;
- that nothing changes during or after the check;
- integrity against deliberate changes made to the share and to `collected.ok` together.
  CRC-32 detects accidental damage only; the byte comparison is what links the two
  copies.

**Why not `result.ini` alone (the first version).** Identical `result.ini` files do not
imply identical artifacts:
- `result.ini` covers `stdout.txt`, `stderr.txt` and `files/` only through sizes and
  CRC-32 values. CRC-32 is not collision-resistant: other bytes with the same size and
  CRC are easy to construct;
- it does not cover the returned inputs in `job/`, or extra files;
- it says nothing about the store copy, which may have changed after collection.

As a collision detector, it was sufficient in practice. A second job with the same ID
would almost always differ in `runner_instance` (32 random bits per runner start), in
the timing values or in the local timestamps. But that is a probability, not a
guarantee.

**Alternatives.**
- No check (0.1.0 behaviour). The store directory is chosen by job ID alone. A store
  override that points into another root's namespace (for example `--target pc1 --store
  <store>/roots/<root_id of pc2>`), or two roots sharing one flat store, would then return
  another root's result for a colliding job ID.
- `result.ini` alone (the first version above). One small read, but it compares less
  than the store copy holds.
- A binding file in each store namespace that names its `root_id`. It would also detect
  mixing without a collision, but it adds a new local file format and changes the store
  layout that D-034 fixed.
- A `store=` key per target. Rejected in D-034.

**Rationale.** With one store base, D-034 makes the namespaces disjoint by construction.
Only an explicit override can mix them, and a wrong result then also needs two jobs with
the same ID: the same UTC second and the same 32 random bits. Reusing `cleanup`'s
comparison gives `wait` and `cleanup` one definition of "the store copy matches the
share", stated above together with its limits.

**Cost and behaviour.** Reusing a stored result now reads the whole result from the
share again: up to the sizes of the collected result, as `cleanup` does, but only when a
stored copy already exists. A first collection is unchanged. `wait` refuses a stored
result in these cases, where the first version returned it:
- the share's result changed after collection;
- an extra file appeared in it;
- a `cleanup --apply` was interrupted after deleting part of it.

The local copy stays readable in the store in every case. `status` still classifies a
result as `collected` from the presence of `collected.ok` alone; it is informative and
deletes nothing.
