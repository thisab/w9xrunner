# Manual provisioning

Status: carried out by the operator on the validation setup (2026-12-06, VALIDATION.md
§4). W9xRunner never performs any of these steps itself. All of them are the operator's responsibility.
Placeholder values: server `fileserver` (or `192.0.2.10`), share `W9XRUNNER`, Windows
drive `W:`, Linux path `/mnt/smb/w9xrunner` (a CIFS mount) or
`/run/user/1000/gvfs/smb-share:server=fileserver,share=w9xrunner` (a GVFS mount).

## 1. SMB server

1. Create an **empty directory** for the share. Use it for nothing else.
2. Export it as a separate share, for example `W9XRUNNER`. Windows 95/98 need SMB1 and
   usually guest access. **Required** for Windows 9x clients (D-027):
   - `oplocks = no` and `level2 oplocks = no`, on this share only. Otherwise Windows 9x
     keeps closed files open on the server under batch oplocks, and the runner cannot
     move the job directory at publication.

   Recommended:
   - `wide links = no` and `follow symlinks = no`;
   - access limited to the workstation and the test machine;
   - file ownership and modes that let **both** clients read, rename and delete each
     other's files (for example, both mapped to the same account). The CLI must be able
     to delete files the runner created, and the runner must be able to rename
     directories the CLI created.
   Example share section (adapt the path and the access rules):

   ```ini
   [W9XRUNNER]
      path = /srv/w9xrunner
      read only = no
      oplocks = no
      level2 oplocks = no
      wide links = no
      follow symlinks = no
   ```

   After changing oplock settings, disconnect and reconnect both clients. On Windows
   9x, that means restarting the machine, or at least closing every program that uses
   the share.
3. Recommended **before** automated testing: on every other share of the same server,
   deny access from the test machine on the server side (SECURITY §2). Removing a drive
   mapping on Windows is not enough.

## 2. Root marker and directories

Mount the share on Linux, or work on the server directly. Then, **inside the dedicated
share only** (set `ROOT` to the share's directory as Linux sees it):

```sh
ROOT=/mnt/smb/w9xrunner                      # example; for GVFS, the smb-share: directory
python3 -c 'import uuid; print(uuid.uuid4())'    # note this value: it is the root_id
printf '; W9xRunner root marker. Created by hand. Do not delete.\r\n[w9xrunner-root]\r\nformat=1\r\nroot_id=%s\r\n' \
    '<root_id from above>' > "$ROOT/.w9xrunner-root"
mkdir "$ROOT/jobs" "$ROOT/running" "$ROOT/results"
```

Check that the directory holds exactly `.w9xrunner-root`, `jobs`, `running` and
`results`. Before running these commands, confirm that `$ROOT` is the dedicated share
and not another one: use `findmnt "$ROOT"` for a CIFS mount, or check the `server=` and
`share=` parts of the GVFS directory name.

### 2.1 A nested root for another machine (PROTOCOL §2.2, D-032)

Each additional runner gets its own root in a subdirectory of the same share. Nothing
in an existing root changes. Pick a root directory name: 1–8 characters from
`A–Z a–z 0–9 _ -`, starting with a letter or a digit, not `jobs`, `running` or `results`
(uppercase, such as `PC2`, is recommended). Generate a **new** `root_id`, and never
reuse another root's. Then, inside the dedicated share only:

```sh
ROOT=/mnt/smb/w9xrunner                      # the share's directory, as in section 2
DIR=PC2                                      # the root directory name
python3 -c 'import uuid; print(uuid.uuid4())'    # a new root_id for this root
mkdir "$ROOT/$DIR" "$ROOT/$DIR/jobs" "$ROOT/$DIR/running" "$ROOT/$DIR/results"
printf '; W9xRunner root marker. Created by hand. Do not delete.\r\n[w9xrunner-root]\r\nformat=1\r\nroot_id=%s\r\nroot_dir=%s\r\n' \
    '<new root_id>' "$DIR" > "$ROOT/$DIR/.w9xrunner-root"
```

To bind the root to one machine (D-033), add `computer=<name>` as a further line of the
marker. Use the name shown on the 9x machine under Control Panel → Network →
Identification. This guards against a configuration copied to the wrong machine. It is
not an access control.

Check that `$ROOT/$DIR` holds exactly `.w9xrunner-root`, `jobs`, `running` and `results`,
and that no other entry of `$ROOT` has the same name in another case.

## 3. Windows test machine

1. Map the share to a drive (`net use W: \\fileserver\W9XRUNNER`, or with the server's
   IP), or plan to use the UNC path.
2. Check that the marker is visible under its long name. At a command prompt,
   `dir /a W:\` should list `.w9xrunner-root` in the long-name column, and
   `type W:\.w9xrunner-root` should print its content. **Windows 95/98 support for this
   name is to be verified during hardware verification** (PROTOCOL §3).
3. Create `C:\W9XRUNNER`, then copy `W9XRUN.EXE` and a `config.ini` into it.
   `config.ini` holds the `[runner]` section of `config.example.ini`, with `share_root`,
   `root_id` and `forbid` filled in. For a nested root, also set `root_dir`, and set
   `root_id` to that root's own value. Each machine gets its own `config.ini`. Never copy
   one machine's file to another.
4. Start the runner by hand from a command prompt: `C:\W9XRUNNER\W9XRUN.EXE`. There is
   no installer and no automatic startup. Instructions for the StartUp folder may be
   added after hardware verification.

## 4. Linux workstation

1. Mount the share yourself, either with `gio mount smb://fileserver/W9XRUNNER` (GVFS;
   the share then appears under `/run/user/<uid>/gvfs/`) or with `mount -t cifs`.
   W9xRunner never mounts it.
2. Copy `config.example.ini` to `config.local.ini`, which git ignores, and fill in the
   `[cli]` section: `root`, `root_id`, `mount_check` (`gvfs` or `cifs`), and
   `mount_source` with the host name and/or IP form actually used to mount the share.
3. Run `w9xrun status`. It should report the marker as valid and the runner as alive.
4. With several roots, move `root_id` from `[cli]` into one `[target-<name>]` section per
   root (USAGE §2), then check each with `w9xrun --target <name> status`.
