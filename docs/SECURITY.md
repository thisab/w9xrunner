# W9xRunner security model

Status: design approved 2026-12-06. The safeguards below are implemented (M1). Physical results are in VALIDATION.md.
The safeguards for several roots in one share (M3, D-032 to D-034) are implemented and
host-tested, and not verified on hardware.

**W9xRunner is not a secure remote execution service, and it is not a sandbox.** It is a
development tool for a trusted operator on an isolated or trusted local network. Never
expose it to untrusted users or to the Internet.

Submitted executables run as ordinary processes of the Windows session that started the
runner. They inherit its permissions and every resource it can reach: all local drives,
mapped drives, UNC shares, the network, and the runner's own files. The runner's path
checks protect against the runner's own mistakes, never against a submitted program.
No test, including a comparison of directory listings, shows otherwise.

## 1. What is protected, and from what

| Asset | Threat | Protection |
|---|---|---|
| Other data on the SMB server, e.g. a personal-documents share on the same disk | A bug in the runner or the CLI that operates on the wrong path | Dedicated root, marker with `root_id`, path validation, ownership rules, no recursive deletion on the share (§3–4) |
| Files on the Linux workstation | A bug in the CLI. Hostile names in results | Mount and containment checks, operations relative to a directory descriptor, no following of symbolic links, results treated as untrusted input |
| Files on the test machine outside the local root | A bug in the runner | Contained local paths, deletion bounded to `work\<id>\` |
| Test results | Partial or corrupted data | Publication markers, size and CRC-32 checks |
| Another root's queue and results in the same share | A configuration mistake: a runner or a CLI command addressing the wrong root | One marker per root with its own `root_id` and `root_dir`, optional computer binding, explicit target selection, one validated path component (§3.4) |

What is **not** protected:

- **Anything from the submitted executable.** Write access to `jobs/` effectively grants
  arbitrary code execution on the test machine. Windows 9x offers no reliable isolation
  or sandboxing. A submitted program can read, change or delete anything on the test
  machine and on **every share the machine can reach**. The runner's path validation
  protects against mistakes in the runner, not against what submitted programs do.
- **Anything from others on the network.** With guest access to SMB1, anyone who can
  reach the share can read results, alter or plant jobs before they are claimed, plant
  results, or submit code for execution.
- **Integrity against an attacker.** CRC-32 detects accidental corruption only.

## 2. Network and SMB

- SMB1 and guest authentication are insecure by modern standards. They offer no strong
  authentication, no encryption and no signing that can be relied on. They are used only
  because Windows 95/98 require them.
- Keep the test machine, the SMB server and the workstation on an isolated or trusted
  network segment. IP-based restrictions (`hosts allow`/`hosts deny`) are useful but are
  not strong authentication.
- **Removing a drive mapping does not remove access.** If the test machine has a drive
  letter mapped to another share, disconnecting that letter does not stop a program from
  opening the same share through its UNC path (`\\server\share\...`, by name or by IP
  address) or mapping it again with `net use`. With guest access no credentials are
  needed. The only effective protection is on the **server**: deny the test machine's
  address on shares it must not reach, or stop exporting them to guests. **This
  server-side restriction is recommended before automated testing starts.** Applying it
  is the operator's job. W9xRunner never changes Samba, firewall rules, network settings,
  permissions or mounts.
- Recommended settings for the dedicated share: its own directory, containing no other
  data; `wide links = no`; `follow symlinks = no`; access limited to the test machine and
  the workstation. Whether these settings are actually in effect must be confirmed by the
  operator, because W9xRunner does not inspect the server's configuration.
- W9xRunner never asks for, reads or stores credentials. The operator manages the Linux
  mount.

## 3. Mandatory filesystem safeguards

### 3.1 Both components

1. **Dedicated root only.** Every share path is the configured operational root plus
   validated components, with no fallback directory. The operational root is the share
   itself, or one validated subdirectory of it (PROTOCOL §2.2).
2. **Marker check.** Each component refuses to operate if `.w9xrunner-root` is missing,
   invalid, carries an unexpected `root_id`, or has a `root_dir` that does not name its
   own directory (PROTOCOL §3). The runner also enforces an optional `computer` binding. The runner checks it at startup and at
   every poll. The CLI checks it at the start of every command. Neither ever creates or
   deletes the marker, the root or the `jobs/`, `running/` and `results/` directories.
3. **Validated names.** Each path component is one of three things:
   - a fixed protocol name;
   - a job identifier (PROTOCOL §4.1);
   - a job file name (§4.2).

   A nested root's directory name follows its own, narrower rule (PROTOCOL §2.2): 1–8
   characters, no dot, not a device name or a protocol directory name.

   Validation rejects:
   - absolute paths, drive letters, UNC paths, separators, `.` and `..`;
   - reserved device names;
   - names that could be short-name aliases (`~`);
   - leading or trailing dots, and other ambiguous forms;
   - characters outside `A–Z a–z 0–9 _ - .`;
   - case-insensitive collisions.
4. **Limited enumeration.** On the share, only the following are listed:
   - `jobs/`, `running/` and `results/`;
   - the contents of `jobs/<id>/` and `running/<id>/`;
   - `results/<id>/` and its `files/` and `job/` subdirectories;
   - for a nested root only, the share's top level, by name only, to find the root
     directory and detect case-insensitive duplicates. Nothing found there is read,
     opened or followed, except the configured root directory.

   Locally, only `work\` and `work\<id>\…` are listed. Nothing is ever walked from a
   drive root, and nothing outside the roots is ever listed.
5. **No broad wildcard deletion.** Files are deleted one at a time, each by an explicit
   name that was listed and validated first. Directories are removed with a
   non-recursive `rmdir`. There is no `rmtree`, `rm -r` or `DEL *.*`.
6. **Forbidden locations.** The runner refuses any `share_root`, operational root
   (`share_root\root_dir`) or `local_root` that starts with a prefix listed in `forbid`,
   and never opens such paths. On a machine that serves a nested root, the operator may
   list the other nested roots of the share in `forbid`. The real
   environment's forbidden shares and drives belong in the ignored `config.local.ini`.

### 3.2 CLI (Linux)

- The root, resolved with `os.path.realpath`, must equal the configured path, so no
  symbolic link may appear in it. With `mount_check=cifs`, `/proc/self/mountinfo` must
  list it as a mount point of type `cifs` or `smb3`. With `mount_check=gvfs`, its parent
  must be the current user's GVFS FUSE mount (`/run/user/<uid>/gvfs`, type
  `fuse.gvfsd-fuse`) and its name must have the form
  `smb-share:server=<server>,share=<share>[,...]`. If `mount_source` is set, the source
  (or `//<server>/<share>` for GVFS) must also match one of the accepted entries (host
  name or IP). A share that is not mounted therefore fails before the marker is even
  read.
- A nested root is opened from the share's directory descriptor, never by a path
  string. The CLI requires:
  - a valid root directory name;
  - exactly one entry in the share's top level with that name, compared
    case-insensitively and spelled exactly as configured;
  - a directory, not a link, according to `lstat`;
  - an `openat` with `O_NOFOLLOW | O_DIRECTORY`;
  - the same `st_dev` as the share, so nothing mounted over the name is entered.

  The share's descriptor is then closed. Only the nested root's descriptor stays open,
  so sibling roots cannot be reached by any later operation.
- Inside the root, every operation goes through a descriptor relative to the root's
  directory, opened with `O_NOFOLLOW` and `O_DIRECTORY`. Every entry is checked with
  `lstat`, and anything that is not a plain file or directory is rejected.
- Results are untrusted input. Their names are validated and their sizes bounded before
  copying, and local paths are built only from validated components.
- Remote stdout and stderr are printed raw and may contain terminal escape sequences.
  Use `--json` with the stored files when that matters.
- Targets: once targets are configured, there is no default target and no `root_id`
  outside the target sections. Duplicate `root_id` values, duplicate `root_dir` values
  (case-insensitive) and unknown keys in a target section are refused. The local store
  of a nested root is `<store>/roots/<root_id>/` (D-034), and a store inside the share
  is refused. A result already in the store is reused only after the comparison in §4:
  the same files as the share's result, byte for byte (D-035). If a store override mixes
  roots and a job ID collides, `wait` then refuses the copy, unless both copies are
  identical. The comparison shows that the two copies are equal. It does not show where
  they came from.

### 3.3 Runner (Windows)

- `share_root` is a drive root or a UNC share root, and must not be under a `forbid`
  prefix. `root_dir`, if set, is one validated name, and the operational root it forms
  must not be under a `forbid` prefix either. `local_root` is `X:\NAME`, never a drive
  root and never UNC.
- Every path is checked against `MAX_PATH` before use. Old work directories are deleted
  only under `work\<valid-id>\`, with recursion bounded at depth 8.

### 3.4 Several roots in one share

The roots of one share (PROTOCOL §2.2) are isolated **operationally**:
- every runner works only in its configured root;
- every CLI command works in exactly one selected root;
- recovery and `cleanup` never leave that root;
- the CLI's store keeps every root's collected results apart.

This protects against configuration mistakes and against bugs in W9xRunner. It is **not
security isolation**. A program submitted to one root runs with the Windows user's
access to the whole share, and can read, plant or delete jobs and results in every other
root through the same drive letter or UNC path. Isolating them would need separate
shares or server-side permissions per machine, which W9xRunner does not configure.

Two machines configured with the same root are **not reliably detected**. The startup
heartbeat check is best-effort (PROTOCOL §11). There is no lock on the share, so mutual
exclusion is not guaranteed. The safeguards against this mistake are a distinct
`root_id` per root and the optional computer binding (D-033). The computer binding is not
authentication: a computer name is neither unique nor protected.

## 4. Cleanup rules

`w9xrun cleanup` lists by default. With `--apply` it may delete only the following:

- **A collected result.** A `results/<id>/` qualifies when:
  - `<id>` is a valid identifier;
  - its `result.ini` holds the same `job_id`;
  - a local `<store>/<id>/collected.ok` exists;
  - the share's result and `collected.ok` list the same set of files;
  - each file still matches its size and CRC-32 in `collected.ok`, and equals its local
    copy byte for byte, when it is deleted.

  `wait` applies the same comparison before it reuses a stored result (D-035).

  The traversal is fixed: `results/<id>/` itself, then `files/` and `job/`, and never
  deeper. Anything unexpected leaves the whole result intact, for example an extra
  subdirectory, a link or an invalid name.
- **An abandoned submission.** A `jobs/<id>/` qualifies when `<id>` is a valid
  identifier, there is **no** `job.ini`, and every entry is more than one hour old.

`cleanup` never touches any of these:
- `running/`;
- results without `result.ini`;
- results that were not collected;
- unknown names;
- the marker or the root.

## 5. Residual risks

- **Driver device names.** Drivers loaded at boot can register other device names that
  behave like files. The reserved list covers the standard names and a few common ones.
  A collision affects only the job's own I/O.
- **Short-name generation.** Valid names never contain `~`, so they cannot be aliases.
  If the test machine disables numeric tails in its file-system settings, generated
  aliases look different. This has no effect on the share, where only long names are
  used.
- **CIFS and symbolic links.** The CLI rejects entries that `lstat` reports as links.
  It cannot see links that Samba resolves on the server. That relies on the server
  settings in §2, which are not yet confirmed.
- **Marker placement.** A share-level marker copied into another share's top level,
  with the correct `root_id`, would be accepted. A marker copied into another nested
  root's directory, or between a nested and a share-level root, is refused, because of
  `root_dir` (D-032).
- **Same root on two machines.** It is detected only on a best-effort basis (§3.4).
  `computer` narrows the risk only when it is set.
- **Programs and sibling roots.** A submitted program can reach every root of the share
  (§3.4).
- **Orphaned processes.** Child processes of a timed-out job, and jobs left running by a
  killed runner, may keep running and affect later jobs.
- **OS hangs.** A complete hang cannot be recovered remotely.
- **No privilege separation.** Jobs run with full access to the test machine. They can
  tamper with the runner, its configuration or its log.
- **Toolchain.** The runner contains the OpenWatcom runtime ([THIRD_PARTY.md](../THIRD_PARTY.md)).
  The CLI uses only the Python standard library.
