"""Shared test helpers. Every test works in a disposable temporary tree:

    <tmp>/root/      a provisioned W9xRunner root (marker, jobs, running, results)
    <tmp>/sentinel/  files next to the root that must never change
    <tmp>/store/     the CLI's local result store
    <tmp>/config.ini [cli] section with mount_check=none

W9XRUN_CONFIG always points at the temporary config, so a test can never fall
back to config.local.ini or the real share.
"""
import io
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "cli"))
sys.path.insert(0, HERE)

import proto     # noqa: E402
import w9xrun    # noqa: E402

VECTORS = os.path.join(REPO, "vectors")
ROOT_ID = "3f2a9c1e-0000-4000-8000-00000000test"
w9xrun.POLL_S = 0.02


def decode(tok):
    if tok == "\\-":
        return b""
    out, i = bytearray(), 0
    while i < len(tok):
        if tok.startswith("\\x", i):
            out.append(int(tok[i + 2:i + 4], 16))
            i += 4
        else:
            out.append(ord(tok[i]))
            i += 1
    return bytes(out)


def read_vectors(name):
    rows = []
    with open(os.path.join(VECTORS, name), encoding="ascii") as f:
        for n, line in enumerate(f, 1):
            if line.startswith("#") or not line.strip():
                continue
            rows.append((n, [decode(t) for t in line.rstrip("\n").split(" ")]))
    return rows


def snapshot(path):
    snap = {}
    for dirpath, dirs, files in os.walk(path):
        for name in dirs + files:
            p = os.path.join(dirpath, name)
            st = os.lstat(p)
            data = None
            if os.path.isfile(p) and not os.path.islink(p):
                with open(p, "rb") as f:
                    data = f.read()
            snap[os.path.relpath(p, path)] = (st.st_mode, st.st_mtime_ns, data)
    return snap


class RootCase(unittest.TestCase):
    ENV = ("W9XRUN_CONFIG", "W9XRUN_ROOT", "W9XRUN_ROOT_ID", "W9XRUN_MOUNT_CHECK",
           "W9XRUN_MOUNT_SOURCE", "W9XRUN_STORE")

    def setUp(self):
        self.base = tempfile.mkdtemp(prefix="w9xrun-test-")
        self.root = os.path.join(self.base, "root")
        self.store = os.path.join(self.base, "store")
        self.sentinel = os.path.join(self.base, "sentinel")
        os.makedirs(os.path.join(self.sentinel, "docs"))
        for name, data in (("letter.txt", b"personal"), ("docs/notes.txt", b"keep me")):
            with open(os.path.join(self.sentinel, name), "wb") as f:
                f.write(data)
        os.mkdir(self.root)
        with open(os.path.join(self.root, ".w9xrunner-root"), "wb") as f:
            f.write(b"; marker\r\n[w9xrunner-root]\r\nformat=1\r\nroot_id=%s\r\n" % ROOT_ID.encode())
        for d in ("jobs", "running", "results"):
            os.mkdir(os.path.join(self.root, d))
        self.config = os.path.join(self.base, "config.ini")
        with open(self.config, "wb") as f:
            f.write(proto.format_ini("cli", [("root", self.root), ("root_id", ROOT_ID),
                                             ("mount_check", "none"), ("store", self.store)]))
        self.saved_env = {k: os.environ.pop(k, None) for k in self.ENV}
        os.environ["W9XRUN_CONFIG"] = self.config
        self.before = snapshot(self.sentinel)
        self.work = os.path.join(self.base, "local")
        os.mkdir(self.work)

    def tearDown(self):
        self.assertEqual(snapshot(self.sentinel), self.before, "sentinel tree changed")
        self.assertTrue(os.path.isfile(os.path.join(self.root, ".w9xrunner-root")))
        for k, v in self.saved_env.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
        shutil.rmtree(self.base)

    def local_file(self, name, data):
        p = os.path.join(self.work, name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def cli(self, *argv):
        """Runs w9xrun.main; returns (status, stdout bytes, stderr text)."""
        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        err = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        old = sys.stdout, sys.stderr
        sys.stdout, sys.stderr = out, err
        try:
            status = w9xrun.main(list(argv))
        finally:
            sys.stdout, sys.stderr = old
        out.flush()
        err.flush()
        return status, out.buffer.getvalue(), err.buffer.getvalue().decode()

    def rpath(self, *parts):
        return os.path.join(self.root, *parts)
