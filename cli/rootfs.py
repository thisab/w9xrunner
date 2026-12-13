"""Root, mount and marker checks, and operations contained in the root.

SECURITY.md 3.1-3.2: the share must resolve to itself (no symbolic links), be
the expected mount (cifs or gvfs), and the operational root must hold a valid
marker. A nested root (PROTOCOL 2.2) is one validated component opened from
the share's directory descriptor. Inside the root, every operation is
relative to an open directory descriptor, with O_NOFOLLOW, on validated
single path components.
"""
import errno
import os
import stat

import proto

MARKER = ".w9xrunner-root"
SUBDIRS = ("jobs", "running", "results")
_O_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)


class RootError(Exception):
    pass


# ---------------------------------------------------------------- mounts

def _unescape(s):
    """mountinfo escapes space, tab, newline and backslash as \\ooo."""
    out, i = [], 0
    while i < len(s):
        if s[i] == "\\" and i + 4 <= len(s) and s[i + 1:i + 4].isdigit():
            out.append(chr(int(s[i + 1:i + 4], 8)))
            i += 4
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


def parse_mountinfo(text):
    """Returns a list of (mount_point, fstype, source)."""
    mounts = []
    for line in text.splitlines():
        parts = line.split(" ")
        try:
            sep = parts.index("-")
        except ValueError:
            continue
        if sep < 6 or len(parts) < sep + 3:
            continue
        mounts.append((_unescape(parts[4]), parts[sep + 1], _unescape(parts[sep + 2])))
    return mounts


def _covering_mount(path, mounts):
    best = None
    for mp, fstype, source in mounts:
        if path == mp or path.startswith(mp.rstrip("/") + "/"):
            if best is None or len(mp) > len(best[0]):
                best = (mp, fstype, source)
    return best


def _source_ok(source, accepted):
    if not accepted:
        return True
    norm = source.lower().rstrip("/")
    return any(norm == a.strip().lower().rstrip("/") for a in accepted if a.strip())


def parse_gvfs_name(name):
    """smb-share:server=S,share=X[,...] -> (S, X) or None."""
    if not name.startswith("smb-share:"):
        return None
    fields = {}
    for part in name[len("smb-share:"):].split(","):
        k, eq, v = part.partition("=")
        if not eq or not k or k in fields:
            return None
        fields[k] = v
    if not fields.get("server") or not fields.get("share"):
        return None
    return fields["server"], fields["share"]


def check_mount(root, mode, accepted_sources, mountinfo_text=None, uid=None):
    """Raises RootError unless root is the expected mounted share."""
    if mode == "none":
        return
    if mountinfo_text is None:
        with open("/proc/self/mountinfo", encoding="utf-8", errors="replace") as f:
            mountinfo_text = f.read()
    mounts = parse_mountinfo(mountinfo_text)
    m = _covering_mount(root, mounts)
    if mode == "cifs":
        if m is None or m[0] != root or m[1] not in ("cifs", "smb3"):
            raise RootError("%s is not a cifs/smb3 mount point" % root)
        if not _source_ok(m[2], accepted_sources):
            raise RootError("mount source %s is not one of mount_source" % m[2])
        return
    if mode == "gvfs":
        uid = os.getuid() if uid is None else uid
        gvfs = "/run/user/%d/gvfs" % uid
        parent, name = os.path.split(root)
        if parent != gvfs or m is None or m[0] != gvfs or m[1] != "fuse.gvfsd-fuse":
            raise RootError("%s is not a share directory in the GVFS mount %s "
                            "(is the share mounted?)" % (root, gvfs))
        sv = parse_gvfs_name(name)
        if sv is None:
            raise RootError("%s is not an smb-share: GVFS directory" % name)
        if not _source_ok("//%s/%s" % sv, accepted_sources):
            raise RootError("GVFS share //%s/%s is not one of mount_source" % sv)
        return
    raise RootError("unknown mount_check %r" % mode)


# ---------------------------------------------------------------- contained ops

def check_component(name):
    if (not isinstance(name, str) or name in ("", ".", "..") or "/" in name
            or "\0" in name or len(name) > 255):
        raise RootError("invalid path component %r" % name)
    return name


class Dir:
    """An open directory inside the root. All names are single components."""

    def __init__(self, fd, label):
        self.fd = fd
        self.label = label
        self.marker = None      # the [w9xrunner-root] section, set by open_root

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def sub(self, name):
        check_component(name)
        try:
            fd = os.open(name, _O_DIR, dir_fd=self.fd)
        except OSError as e:
            raise RootError("%s/%s: %s" % (self.label, name, e.strerror)) from e
        return Dir(fd, self.label + "/" + name)

    def listdir(self):
        return os.listdir(self.fd)

    def lstat(self, name):
        """Returns os.stat_result or None if missing."""
        check_component(name)
        try:
            return os.stat(name, dir_fd=self.fd, follow_symlinks=False)
        except FileNotFoundError:
            return None

    def kind(self, name):
        st = self.lstat(name)
        if st is None:
            return None
        if stat.S_ISREG(st.st_mode):
            return "file"
        if stat.S_ISDIR(st.st_mode):
            return "dir"
        return "other"

    def read(self, name, limit):
        check_component(name)
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=self.fd)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise RootError("%s/%s is not a regular file" % (self.label, name))
            chunks, total = [], 0
            while True:
                b = os.read(fd, 65536)
                if not b:
                    break
                total += len(b)
                if total > limit:
                    raise RootError("%s/%s is larger than %d bytes" % (self.label, name, limit))
                chunks.append(b)
            return b"".join(chunks)
        finally:
            os.close(fd)

    def write_new(self, name, chunks):
        """Creates name exclusively, writes, flushes; returns (size, crc)."""
        check_component(name)
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644,
                     dir_fd=self.fd)
        size, crc = 0, 0
        try:
            for b in chunks:
                view = memoryview(b)
                while view:
                    n = os.write(fd, view)
                    view = view[n:]
                size += len(b)
                crc = proto.crc32(b, crc)
            fsync_tolerant(fd)
        finally:
            os.close(fd)
        return size, crc

    def mkdir(self, name):
        check_component(name)
        os.mkdir(name, 0o755, dir_fd=self.fd)

    def rename(self, old, new):
        check_component(old)
        check_component(new)
        os.rename(old, new, src_dir_fd=self.fd, dst_dir_fd=self.fd)

    def unlink(self, name):
        check_component(name)
        os.unlink(name, dir_fd=self.fd)

    def rmdir(self, name):
        check_component(name)
        os.rmdir(name, dir_fd=self.fd)


def fsync_tolerant(fd):
    """PROTOCOL 7: fsync, unless the filesystem does not support it."""
    try:
        os.fsync(fd)
    except OSError as e:
        if e.errno not in (errno.EINVAL, errno.ENOTSUP, errno.ENOSYS, errno.EOPNOTSUPP):
            raise


def crc_of(chunks):
    size, crc = 0, 0
    for b in chunks:
        size += len(b)
        crc = proto.crc32(b, crc)
    return size, crc


# ---------------------------------------------------------------- root

def open_root(root, root_id, mount_check="cifs", mount_source=(), mountinfo_text=None,
              uid=None, root_dir=None):
    """Validates the share root and the operational root (SECURITY 3.1-3.2) and
    returns an open Dir of the operational root: the share itself, or the nested
    root root_dir directly inside it (PROTOCOL 2.2)."""
    if not root or not os.path.isabs(root):
        raise RootError("root must be an absolute path (set root in the configuration)")
    if not proto.valid_root_id(root_id or ""):
        raise RootError("root_id missing or invalid (set root_id in the configuration)")
    root = root.rstrip("/") or "/"
    real = os.path.realpath(root)
    if real != root:
        raise RootError("%s resolves to %s: symbolic links are not allowed" % (root, real))
    check_mount(root, mount_check, mount_source, mountinfo_text, uid)
    try:
        fd = os.open(root, _O_DIR)
    except OSError as e:
        raise RootError("cannot open %s: %s" % (root, e.strerror)) from e
    share = Dir(fd, root)
    d = None
    try:
        d = share if root_dir is None else open_nested(share, root_dir)
        d.marker = check_marker(d, root_id, root_dir)
        for sub in SUBDIRS:
            if d.kind(sub) != "dir":
                raise RootError("%s/%s missing (provision it by hand, docs/SETUP.md)" % (d.label, sub))
    except BaseException:
        if d is not None and d is not share:
            d.close()
        share.close()
        raise
    if d is not share:
        share.close()           # siblings of a nested root stay out of reach
    return d


def open_nested(share, root_dir):
    """PROTOCOL 2.2, SECURITY 3.2: exactly one entry of the share's top level
    named root_dir (case-insensitive), spelled exactly so, a real directory
    on the share's own filesystem, opened without following links."""
    if not proto.valid_root_dir(root_dir):
        raise RootError("invalid root_dir %r (PROTOCOL 2.2: 1-8 characters from A-Z a-z 0-9 _ -, "
                        "no device name, not jobs, running or results)" % (root_dir,))
    find_root_dir(share, root_dir)
    if share.kind(root_dir) != "dir":
        raise RootError("%s/%s is not a directory (symbolic links are refused)" % (share.label, root_dir))
    d = share.sub(root_dir)
    try:
        if os.fstat(d.fd).st_dev != os.fstat(share.fd).st_dev:
            raise RootError("%s is on another filesystem than the share" % d.label)
    except BaseException:
        d.close()
        raise
    return d


def find_root_dir(share, root_dir):
    """The share's top level must hold root_dir exactly once, compared
    case-insensitively (casefold, a superset of the 9x ASCII comparison), and
    spelled exactly as configured. Names only: nothing else is opened."""
    want = root_dir.casefold()
    found = sorted(n for n in share.listdir() if n.casefold() == want)
    if not found:
        raise RootError("%s/%s missing (provision it by hand, docs/SETUP.md)" % (share.label, root_dir))
    if len(found) > 1:
        raise RootError("%s holds %s more than once, compared case-insensitively: %s"
                        % (share.label, root_dir, ", ".join(found)))
    if found[0] != root_dir:
        raise RootError("%s/%s is spelled %s on the share; root_dir must match it exactly"
                        % (share.label, root_dir, found[0]))


def check_marker(d, root_id, root_dir=None):
    """PROTOCOL 3 (proto.check_marker); returns the marker section."""
    if d.kind(MARKER) != "file":
        raise RootError("%s/%s missing: not a W9xRunner root" % (d.label, MARKER))
    try:
        data = d.read(MARKER, proto.INI_MAX_FILE)
    except RootError as e:
        raise RootError("invalid root marker: %s" % e) from e
    try:
        return proto.check_marker(data, root_id, root_dir or "")
    except proto.ProtocolError as e:
        raise RootError(str(e)) from e
