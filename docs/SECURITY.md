# W9xRunner security model

Status: design approved 2026-12-06. The safeguards below are implemented (M1). Physical results are in VALIDATION.md.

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

1. **Dedicated root only.** Every share path is the configured root plus validated
   components, with no fallback directory.
2. **Marker check.** Each component refuses to operate if `.w9xrunner-root` is missing,
   invalid, or carries an unexpected `root_id`. The runner checks it at startup and at
   every poll. The CLI checks it at the start of every command. Neither ever creates or
   deletes the marker, the root or the `jobs/`, `running/` and `results/` directories.
3. **Validated names.** Each path component is one of three things:
   - a fixed protocol name;
   - a job identifier (PROTOCOL §4.1);
   - a job file name (§4.2).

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
   - `results/<id>/` and its `files/` and `job/` subdirectories.

   Locally, only `work\` and `work\<id>\…` are listed. Nothing is ever walked from a
   drive root, and nothing outside the roots is ever listed.
5. **No broad wildcard deletion.** Files are deleted one at a time, each by an explicit
   name that was listed and validated first. Directories are removed with a
   non-recursive `rmdir`. There is no `rmtree`, `rm -r` or `DEL *.*`.
6. **Forbidden locations.** The runner refuses any `share_root` or `local_root` that
   starts with a prefix listed in `forbid`, and never opens such paths. The real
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
- Inside the root, every operation goes through a descriptor relative to the root's
  directory, opened with `O_NOFOLLOW` and `O_DIRECTORY`. Every entry is checked with
  `lstat`, and anything that is not a plain file or directory is rejected.
- Results are untrusted input. Their names are validated and their sizes bounded before
  copying, and local paths are built only from validated components.
- Remote stdout and stderr are printed raw and may contain terminal escape sequences.
  Use `--json` with the stored files when that matters.

### 3.3 Runner (Windows)

- `share_root` is a drive root or a UNC share root, and must not be under a `forbid`
  prefix. `local_root` is `X:\NAME`, never a drive root and never UNC.
- Every path is checked against `MAX_PATH` before use. Old work directories are deleted
  only under `work\<valid-id>\`, with recursion bounded at depth 8.

## 4. Cleanup rules

`w9xrun cleanup` lists by default. With `--apply` it may delete only the following:

- **A collected result.** A `results/<id>/` qualifies when:
  - `<id>` is a valid identifier;
  - its `result.ini` holds the same `job_id`;
  - a local `<store>/<id>/collected.ok` exists;
  - each file still matches its local copy in size and CRC-32 when it is deleted.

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
- **Marker placement.** A marker copied into the wrong directory, with the correct
  `root_id`, would be accepted.
- **Orphaned processes.** Child processes of a timed-out job, and jobs left running by a
  killed runner, may keep running and affect later jobs.
- **OS hangs.** A complete hang cannot be recovered remotely.
- **No privilege separation.** Jobs run with full access to the test machine. They can
  tamper with the runner, its configuration or its log.
- **Toolchain.** The runner contains the OpenWatcom runtime ([THIRD_PARTY.md](../THIRD_PARTY.md)).
  The CLI uses only the Python standard library.
