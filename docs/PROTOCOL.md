# W9xRunner filesystem job protocol

Version **1.0**. Status: frozen 2026-12-06 (D-024); normal operation verified on Windows 98
SE (M2). **Revision 2026-12-13 (D-032, D-033):** several roots in one share (§2.2) and two
optional marker keys (§3). The job, result and heartbeat formats are unchanged, and every
file still carries `protocol=1.0`.

This document is normative. The runner and the CLI must agree with it. Any change to the
protocol is made here first, then in the shared test vectors (`vectors/`), then in code.
The key words MUST, MUST NOT, SHOULD and MAY have their usual RFC 2119 meaning.

Examples use placeholder names: server `fileserver` (or `192.0.2.10`), share
`W9XRUNNER`, Windows drive `W:`, Linux mount point `/mnt/smb/w9xrunner`.

## 1. Parties and terms

- **Share**: the dedicated shared directory, exported by an SMB server as its own share.
  The CLI sees it at a mount point that the operator mounts, and the runner sees it through
  a drive letter or a UNC path. The UNC path may name the server or give its IP address.
- **Root** (operational root): a directory that holds one marker, one heartbeat and one
  set of `jobs/`, `running/` and `results/`. It is either the share's own directory (the
  **share-level root**) or a direct subdirectory of it (a **nested root**, §2.2).
- **CLI**: the Linux command-line client (`w9xrun`).
- **Runner**: the native Win32 program (`W9XRUN.EXE`) on the test machine.
- **Job**: one execution of one executable with its input files.
- **Local root**: the runner's local directory on the test machine (default
  `C:\W9XRUNNER`).

Version 1.0 supports exactly one runner per root. One share MAY hold several roots, each
served by its own runner (§2.2). Several CLI processes MAY submit concurrently.

## 2. Root layout

```
<root>/
    .w9xrunner-root       marker (provisioned by hand)
    runner.ini            heartbeat (written by the runner only)
    jobs/                 submissions (written by the CLI)
    running/              claimed jobs (moved here by the runner)
    results/              results (written by the runner)
```

The operator creates the marker and the three subdirectories by hand
([SETUP.md](SETUP.md)). The runner and the CLI MUST NOT create, rename or delete any of
them, or the root itself. If any is missing, both refuse to operate. The runner MAY
create and rewrite `runner.ini`.

### 2.1 Ownership

| Path | Created by | Modified by | Deleted by |
|---|---|---|---|
| `.w9xrunner-root` | operator | nobody | nobody |
| `runner.ini` | runner | runner | nobody |
| `jobs/<id>/` | CLI | CLI until published, then moved by the runner | CLI `cleanup` (unpublished stale submissions only) |
| `running/<id>/` | moved in by the runner | nobody | moved out by the runner |
| `results/<id>/` | runner | runner until `result.ini` exists | CLI `cleanup` (collected results only) |

The runner never deletes anything on the share.

### 2.2 Several roots in one share

```
<share>/
    .w9xrunner-root       share-level root (optional), e.g. an existing installation
    runner.ini  jobs/  running/  results/
    PC2/                  a nested root
        .w9xrunner-root   marker with root_dir=PC2
        runner.ini  jobs/  running/  results/
```

- A nested root is a direct subdirectory of the share's directory. Roots are never nested
  more deeply, and a nested root never contains another root.
- Its directory name (the **root directory name**) has 1 to 8 characters from
  `A–Z a–z 0–9 _ -`, starts with a letter or a digit, and is not a reserved device name
  (§4.2) or `jobs`, `running` or `results`, compared case-insensitively. Such a name is a
  valid 8.3 name without an extension: it needs no long-name support, and it cannot be a
  short-name alias, because it contains no `~`.
- Every root has its own marker, with a `root_id` that no other root of the share uses.
  The roots of a share are independent. Each has its own queue, heartbeat, results and
  runner, and nothing in one root refers to another.
- A component that operates a nested root MAY list the share's top level, by name only,
  to find the root directory. Neither component reads or lists anything else above or
  beside its own root. The share-level root's runner and CLI never list the share's top
  level, so nested roots do not affect them.
- If the share's top level holds the root directory name more than once, compared
  case-insensitively, or holds it as something other than a directory, that root is
  unusable and both components refuse to operate it.
- The operator provisions each nested root by hand, like the share-level root (§2).
  Neither component creates, renames or deletes a root.

## 3. Root marker

The marker file `<root>/.w9xrunner-root` uses the INI format of §5:

```
; W9xRunner root marker. Created by hand. Do not delete.
[w9xrunner-root]
format=1
root_id=<id>
root_dir=<name>        nested roots only
computer=<name>        optional
```

| Key | Required | Value |
|---|---|---|
| `format` | yes | `1` |
| `root_id` | yes | `^[a-z0-9-]{8,64}$`. A UUID is recommended |
| `root_dir` | in a nested root; absent in the share-level root | The root directory name (§2.2), equal to the directory's name compared case-insensitively |
| `computer` | no | The name of the only computer whose runner may operate this root: 1 to 15 characters from `A–Z a–z 0–9` and ``! @ # $ % ^ & ( ) - _ ' { } . ~`` |

The CLI and the runner are each configured with the expected `root_id`, and for a nested
root with the root directory name. Each MUST refuse to operate if:
- the marker is missing or unparsable, or has an unknown `format`;
- it holds a different `root_id`;
- in a nested root, its `root_dir` is missing or names another directory;
- in the share-level root, it has a `root_dir`;
- `root_dir` or `computer` is present but empty or invalid.

So a marker copied into another directory, or copied between the two kinds of root, is
refused (D-032). Neither component creates the marker.

**Computer binding** (D-033). If `computer` is present, the runner compares it with the
name that `GetComputerNameA` returns, ASCII case-insensitively, and refuses to operate the
root if they differ or if the name cannot be read. The CLI checks only the syntax. The
binding protects against configuration mistakes, such as a configuration copied to the
wrong machine. It is not authentication: computer names are not unique, not protected and
easy to change.

The marker stays `format=1`. Readers ignore unknown keys (§5), so 0.1.0 components ignore
`root_dir` and `computer`. A 0.1.0 runner or CLI cannot be configured with a nested root,
so it never operates one. On a share-level marker it ignores `computer`: the binding is
enforced only by runners of version 0.2.0 or later.

The marker's name begins with a dot and is not a valid 8.3 name. Windows 95/98 can reach
it only through long file names on the network redirector. **This is to be verified on
the hardware.** If it fails, the marker is renamed to an 8.3 name in a revision of this
draft, before 1.0 is frozen.

## 4. Names

### 4.1 Job identifier

```
^[0-9]{8}-[0-9]{6}-[0-9a-f]{8}$        e.g. 20261206-031522-7f3a9c1e
```

The format is the UTC date, the UTC time, then 32 random bits from `secrets`. Identifiers
sort in submission order, and the runner takes jobs in ascending order. Entries in
`jobs/`, `running/` or `results/` whose names do not match are never touched by the
runner. `status` lists them as unknown.

### 4.2 Job file names

This rule covers the executable, the input files and the collected files. A valid name:

- has 1 to 64 characters, all from `A–Z a–z 0–9 _ - .`;
- starts with a letter, a digit or `_`, so not with `.` or `-`;
- does not end with `.`, because Win32 silently removes trailing dots;
- does not contain `..`;
- does not have a reserved DOS device name as its part before the first dot. The check is
  case-insensitive and covers `CON`, `PRN`, `AUX`, `NUL`, `COM1`–`COM9`, `LPT1`–`LPT9`,
  `CLOCK`, `CONFIG`, `EMMXXXX0`, `XMSXXXX0`, `SETVERXX`, `SCSIMGR` and `IFS`. So `CON`,
  `con.txt` and `Com1.a.b` are all rejected;
- cannot be a short-name alias, because the character set excludes `~`. A valid name
  therefore never matches the generated 8.3 alias of another file;
- does not collide, compared case-insensitively, with another file of the same job or
  with a protocol name (`job.ini`, `job.tmp`).

Long names are used as they are, and their case is preserved. All comparisons are
case-insensitive. Job directories are flat, and a name never contains a separator. This
excludes absolute paths, drive letters, UNC paths and traversal by construction.

Protocol-defined names (`job.ini`, `result.ini`, `stdout.txt` and so on) are written in
the case shown here and matched case-insensitively. A directory holding two entries whose
names differ only in case is malformed.

### 4.3 Collect patterns

A collect pattern follows the rules of §4.2, with two differences: the wildcards `*` (any
sequence, dots included) and `?` (one character) are also allowed, and the rule about the
first character does not apply. The runner lists the top level of the working directory
with the pattern `*` and does its own case-insensitive matching against the long names.
It never passes the pattern to `FindFirstFileA`, because Win32 wildcard matching also
matches short aliases. An entry whose name fails §4.2 is never collected, and is counted
in `collect_skipped`. Subdirectories are never collected.

## 5. INI format

Each protocol file has exactly one section, named in this document. Configuration files
(DESIGN §3) use the same grammar but MAY hold several sections. Both ends use small
dedicated parsers (DECISIONS D-003).

- **Encoding:** ASCII bytes 0x20–0x7E, CR and LF only. There is no BOM, and tab, other
  control bytes and bytes ≥ 0x80 are not allowed.
- **Line endings:** writers emit CRLF. Readers accept CRLF or LF. A CR on its own is
  invalid.
- **Size:** at most 8192 bytes per file and 512 bytes per line, not counting the
  terminator.
- **Lines:** a line is empty, a comment (first byte `;`), a section header `[name]`, or
  `key=value`. Leading spaces are not allowed.
- **Keys:** `^[a-z][a-z0-9_]{0,31}$`. A duplicate key in a section is invalid. A key line
  before the first section header is invalid.
- **Values:** everything after the first `=`, verbatim, at most 255 bytes, possibly empty.
  There is no trimming, quoting, escaping or continuation. Where a field holds a list, the
  separator is `;`.
- **Integers:** unsigned decimal with no sign and no leading zeros, within the stated
  range. **Booleans:** `0` or `1`.
- **Unknown keys:** ignored when the major version matches.
- **Version:** `protocol=MAJOR.MINOR`. A reader rejects any other major version.

## 6. Job specification: `jobs/<id>/job.ini`

Section `[job]`.

| Key | Required | Value |
|---|---|---|
| `protocol` | yes | `1.0` |
| `job_id` | yes | Equal to the directory name |
| `executable` | yes | One of the listed files |
| `argc` | yes | 0–32 |
| `arg1`…`argN` | if `argc` > 0 | See §6.1 |
| `timeout_s` | yes | 1–86400 |
| `file_count` | yes | 1–64 (the executable included, `job.ini` excluded) |
| `file1`…`fileN` | yes | Job file names (§4.2) |
| `file1_size`… | yes | Bytes. At most 16 MiB per file and 64 MiB in total |
| `file1_crc32`… | yes | The CRC-32 (zlib polynomial), as 8 lowercase hex digits |
| `collect_count` | yes | 0–16 |
| `collect1`…`collectN` | if `collect_count` > 0 | Patterns (§4.3) |

The job directory MUST contain exactly `job.ini` and the listed files. An extra entry, a
missing file, or a size or CRC mismatch means the job is rejected.

### 6.1 Arguments and the command line

An argument has 0–255 printable ASCII bytes and contains no `"`. An argument that is
empty or contains a space must not end with `\`. The runner builds the command line as:

```
"<local path to executable>" arg1 arg2 ...
```

It quotes an argument only when that argument is empty or contains a space. With these
restrictions, the Microsoft and OpenWatcom C runtimes should produce the same `argv`
(**to be verified on the hardware**). The whole command line MUST NOT exceed 1023 bytes.
The CLI checks this using `max_exe_path` from `runner.ini`, and the runner checks it
again.

`max_exe_path` is the length of the quoted local path to the executable **without the
executable's name**: the opening quote, the directory path up to and including the last
`\`, and the closing quote. The runner computes it from its local root. The 1023-byte
limit counts every byte of the command line except the terminating NUL, so the
runner's buffer is 1024 bytes. Worked example, with local root `C:\W9XRUNNER`, job
`20261206-031522-7f3a9c1e`, executable `TEST.EXE` and arguments `-q`, `a b` and the empty
argument:

```
"C:\W9XRUNNER\work\20261206-031522-7f3a9c1e\run\TEST.EXE" -q "a b" ""
```

| Part | Bytes |
|---|---|
| `"` + `C:\W9XRUNNER` (12) + `\work\` (6) + job ID (24) + `\run\` (5) + `"` | 49 = `max_exe_path` |
| `TEST.EXE` | 8 → 57 |
| ` -q`: separator and unquoted argument | 3 → 60 |
| ` "a b"`: separator and argument quoted because it contains a space | 6 → 66 |
| ` ""`: separator and empty argument, always quoted | 3 → 69 |
| Command line length checked against 1023 | **69** |
| Terminating NUL (not counted in the limit) | 1 → 70 bytes of buffer |

So the CLI computes `max_exe_path + len(name) + Σ (1 + len(arg) + 2 if the argument is
quoted)` and refuses the job if the result exceeds 1023.

## 7. Job publication (CLI)

1. Create `jobs/<id>/`. This fails if the directory exists.
2. Write each listed file, then flush it with `fsync`.
3. Write `job.tmp`, then flush it with `fsync`.

If the filesystem does not support `fsync` (`EINVAL`, `ENOTSUP` or `ENOSYS`, which is
possible through GVFS), the CLI relies on a successful `close` instead. Any other error
aborts the submission.
4. Rename `job.tmp` to `job.ini`. From this moment the job is **published**.

The runner ignores a job directory that has no `job.ini`. `cleanup` removes unpublished
submissions that are more than one hour old.

The design assumes, **to be verified on the hardware**, that a rename within one
directory over SMB becomes a single `rename(2)` on the server. Other clients then see the
old name or the new one, never a partial file. Directory caching on the 9x redirector
may delay when the runner sees a job, but does not affect correctness.

## 8. Claim and execution (runner)

The runner handles one job at a time. A job reaches step 6 only if the runner itself
moved it into `running/` in step 2 of the same cycle.

1. **Select.** List `jobs/`. Take the smallest valid identifier whose directory holds a
   `job.ini`.
2. **Claim.** Call `MoveFileA("jobs\<id>", "running\<id>")`.
   - If the call succeeds, the job is claimed.
   - If it fails, check the attributes of both paths:
     - only `running\<id>` exists: the job is claimed (the move succeeded but the reply
       was lost);
     - only `jobs\<id>` exists: the job is not claimed, and the runner retries at the
       next poll;
     - any other outcome: the claim is **ambiguous**. The job is not executed, and the
       runner enters recovery (§10) before trying any further claim.
3. **Validate** `running\<id>\job.ini` and the directory under §4–6. If validation fails,
   the runner publishes `rejected` without executing anything.
4. **Deploy.** Copy every file into `<local>\work\<id>\run\`, checking each size and
   CRC-32. Create an empty `<local>\work\<id>\stdin.txt`.
5. **Check.** The executable must begin with `MZ` and carry a `PE\0\0` signature.
   Otherwise the job ends as `failed_to_start`.
6. **Execute** with `CreateProcessA`, under these conditions:
   - an explicit application path and working directory `run\`;
   - no shell;
   - stdin from `stdin.txt`, and stdout and stderr redirected to
     `<local>\work\<id>\stdout.txt` and `stderr.txt`.
7. **Wait.** Call `WaitForSingleObject` in slices of 250 ms, and enforce `timeout_s`.
   The heartbeat follows its own 2-second schedule (§11). It is published between slices
   when due, never once per slice. On timeout the runner calls `TerminateProcess`, then
   keeps waiting until the handle is signalled.
8. **Collect and publish** (§9).

A claimed job is never moved back to `jobs/`, and the runner never executes anything it
finds in `running/` at startup. Under the assumptions in §10.1, **a job is executed at
most once**.

## 9. Results: `results/<id>/`

```
results/<id>/
    stdout.txt  stderr.txt   process output (each truncated at 16 MiB)
    files/                   collected files
    job/                     the job directory, moved from running/<id>
    result.tmp               temporary
    result.ini               completion marker, written last
```

Publication order:

1. Create `results/<id>/` and `files/`. If they exist from an earlier attempt, reuse them.
2. Copy stdout, stderr and the collected files.
3. Move `running/<id>` to `results/<id>/job`.
4. Write `result.tmp`, then rename it to `result.ini`.

If a step fails because the share is unavailable, the runner keeps the result in memory.
It retries the whole publication with backoff (2 s, doubling up to 60 s) until it
succeeds. Steps 1–4 are idempotent. Until then it claims no new jobs.

The CLI MUST treat a `results/<id>/` without `result.ini` as incomplete, and MUST NOT
collect it or delete it.

### 9.1 `result.ini`

Section `[result]`.

| Key | Value |
|---|---|
| `protocol` | `1.0` |
| `runner_version` | e.g. `0.1.0` |
| `runner_instance` | 8 hex digits |
| `job_id` | The job identifier |
| `state` | `completed`, `failed_to_start`, `timed_out`, `interrupted`, `infrastructure_error` or `rejected` |
| `exit_code` | If `state=completed`: the complete Win32 exit code as unsigned decimal, 0–4294967295. Empty otherwise |
| `error_stage` | Empty, or `validate`, `deploy`, `start`, `wait`, `collect` or `recover` |
| `error_code` | Empty, or a `GetLastError()` value in decimal |
| `error_detail` | Empty, or short ASCII text |
| `timing_source` | `qpc` or `tick` |
| `timer_hz` | The QPC frequency, or `1000` |
| `deploy_ms`, `exec_ms`, `collect_ms`, `total_ms` | Durations (DESIGN §5). Empty if not reached |
| `exec_ticks` | `exec_ms` in raw timer units |
| `exec_end_uncertainty_ms` | §9.2 |
| `start_local`, `end_local` | The runner's wall clock, `YYYY-MM-DDTHH:MM:SS`. Informational only |
| `stdout_size`, `stdout_crc32`, `stdout_truncated` | The stdout file as published |
| `stderr_size`, `stderr_crc32`, `stderr_truncated` | The same for stderr |
| `collected_count`, `collected1`…, `collected1_size`…, `collected1_crc32`… | The collected files. At most 64 files, 64 MiB in total |
| `collect_truncated` | `1` if a collection limit was reached |
| `collect_skipped` | The number of matching entries that had invalid names |

The states are:

- `completed`: the process exited by itself. A nonzero exit code means a failing test,
  not an infrastructure failure. A crash reported by Windows as an exception code (e.g.
  3221225477 = 0xC0000005) is also `completed`.
- `failed_to_start`: the PE check failed or `CreateProcessA` failed.
- `timed_out`: the runner terminated the process.
- `interrupted`: the runner found the job claimed but unfinished (§10). It is never
  executed again.
- `infrastructure_error`: deployment or local I/O failed (disk full, copy failure).
- `rejected`: validation failed. Nothing was executed.

### 9.2 Precision of the end time

`exec_end_uncertainty_ms` is 0 when the end of the process was observed inside a wait
slice. If the process ended while the runner was publishing the heartbeat, the field
gives the duration of that publication instead.

## 10. Recovery (runner)

Recovery runs at startup, before any claim, and after an ambiguous claim. Before it
starts, the share must be reachable and the marker valid. It does the following:

1. Each valid `running/<id>` is published as `interrupted` under §9: any local
   stdout and stderr in `work\<id>\` are included, and the job moves to
   `results/<id>/job`.
2. Each valid `results/<id>/` without `result.ini` gets a `result.ini` with
   `state=interrupted`.
3. Nothing found during recovery is ever executed.

No local journal is needed. Because the runner is single-threaded, at the moment
recovery runs it has no job in progress. Everything in `running/` therefore belongs to an
earlier, unfinished cycle (DECISIONS D-007).

### 10.1 What is and is not guaranteed

The at-most-once property holds as long as:
- a single runner uses the root. Several roots in one share each have their own runner
  (§2.2); the startup check of §11 is best-effort and is not mutual exclusion;
- the server performs each rename atomically;
- nobody moves directories by hand.

It does **not** guarantee the following:
- **Exactly-once execution.** A job can end as `interrupted` without having run, for
  example after an ambiguous claim, a crash or a power loss.
- **That an interrupted job did not run**, or how far it got. It may have run partly, or
  to completion.
- **That a process orphaned by a killed runner has stopped.** Such a process, or any
  child of a timed-out job, may still be running when the next job starts.
- **Recovery of results** that existed only in memory when the machine crashed or lost
  power.

## 11. Heartbeat: `runner.ini`

Section `[runner]`. Keys, in this order:

| Key | Value |
|---|---|
| `protocol` | `1.0` |
| `runner_version` | e.g. `0.1.0` |
| `instance` | 8 lowercase hex digits, new at each start |
| `seq` | 0–4294967295. Incremented at each publication, wrapping around |
| `state` | `starting`, `idle`, `busy`, `publishing`, `recovering`, `error` or `stopping` |
| `job_id` | The current job, or empty |
| `heartbeat_ms` | `2000` |
| `max_exe_path` | The length of the quoted local path to the executable, without the executable's name (§6) |
| `local_time` | The runner's wall clock. Informational only |
| `detail` | Short text when `state=error`, at most 120 bytes, so the record always fits in 512 bytes |
| `crc32` | The **last** line: the CRC-32 of every byte of the file before this line |

The interval is fixed at 2000 ms. The runner writes the whole file in place as one
buffer of fixed length (512 bytes, padded with a comment line before `crc32`).
**The protocol does not assume the write is atomic.** A reader MUST reject a read if
`crc32` is missing or wrong, or if the file does not parse. It retries up to 3 times,
200 ms apart, and then reports the heartbeat as unreadable.

**Liveness without synchronized clocks.** The CLI never compares `local_time` with its
own clock. It reads `seq` repeatedly and times the reads with its own monotonic clock.
The runner is **alive** if `seq` changes within 8 seconds (3 intervals plus 2 seconds).
Otherwise it is **stale**. A stale runner may be dead or hung, or simply blocked in a slow
SMB call.

**Second runner.** At startup the runner reads the heartbeat of its own root over 5
seconds. If a valid heartbeat from another `instance` advances during that time, the
runner exits without claiming anything. Runners of other roots in the same share are not
seen and do not matter.

This check is **best-effort, not mutual exclusion**. It misses a runner that starts within
the same 5 seconds, and a runner whose heartbeat is held up, for example by a slow SMB
call. The protocol has no lock on the share. If two runners do operate one root, the
atomic claim still prevents them from executing the same job, but the assumptions of
§10.1 no longer hold. The recovery of one runner reports a job that the other is running
as `interrupted` and moves it away, and the real result can then no longer be published.
Separate roots, distinct `root_id` values and the optional computer binding (§3) are the
safeguards against such configuration mistakes (D-032).

## 12. Limits

| Item | Limit |
|---|---|
| INI file / line / value | 8192 / 512 / 255 bytes |
| Job file name | 64 characters |
| Arguments | 32, of at most 255 bytes each |
| Command line | 1023 bytes, including the quoted executable path |
| Files per job / file size / job total | 64 / 16 MiB / 64 MiB |
| Collect patterns / collected files / collected total | 16 / 64 / 64 MiB |
| stdout and stderr | 16 MiB each (truncated, with a flag) |
| Timeout | 1–86400 s |

## 13. Versioning

Optional keys may be added in a minor version. Any other change needs a new major
version. The runner rejects jobs with another major version, and gives them the state
`rejected`. The CLI refuses to submit if the major version in `runner.ini` differs from
its own.
