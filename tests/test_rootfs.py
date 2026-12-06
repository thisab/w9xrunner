"""Root, marker and mount validation; contained operations."""
import os
import unittest

import helpers
from helpers import RootCase, ROOT_ID
import rootfs
from rootfs import RootError

GVFS = ("3773 3721 0:93 / /run/user/1000/gvfs rw,nosuid,nodev,relatime shared:1490 - "
        "fuse.gvfsd-fuse gvfsd-fuse rw,user_id=1000,group_id=1000\n")
CIFS = ("40 30 0:50 / /mnt/smb/w9x\\040share rw,relatime shared:9 - cifs "
        "//fileserver/W9XRUNNER rw,vers=1.0\n")
ROOTFS = "1 0 8:1 / / rw,relatime shared:1 - ext4 /dev/sda1 rw\n"
GROOT = "/run/user/1000/gvfs/smb-share:server=fileserver,share=w9xrunner"


class Mounts(unittest.TestCase):
    def test_parse(self):
        m = rootfs.parse_mountinfo(ROOTFS + GVFS + CIFS)
        self.assertIn(("/mnt/smb/w9x share", "cifs", "//fileserver/W9XRUNNER"), m)
        self.assertIn(("/run/user/1000/gvfs", "fuse.gvfsd-fuse", "gvfsd-fuse"), m)

    def test_gvfs_ok(self):
        rootfs.check_mount(GROOT, "gvfs", [], ROOTFS + GVFS, uid=1000)
        rootfs.check_mount(GROOT, "gvfs", ["//FILESERVER/W9XRUNNER"], ROOTFS + GVFS, uid=1000)
        rootfs.check_mount(GROOT, "gvfs", ["//192.0.2.10/W9XRUNNER", "//fileserver/w9xrunner"],
                           ROOTFS + GVFS, uid=1000)

    def test_gvfs_refused(self):
        cases = [
            (GROOT, ["//fileserver/other"], ROOTFS + GVFS, 1000),               # wrong share
            (GROOT, [], ROOTFS, 1000),                                     # gvfs not mounted
            (GROOT, [], ROOTFS + GVFS, 1001),                              # other user
            ("/run/user/1000/gvfs/smb-share:server=fileserver", [], ROOTFS + GVFS, 1000),
            ("/run/user/1000/gvfs/sftp:host=x", [], ROOTFS + GVFS, 1000),
            (GROOT + "/jobs", [], ROOTFS + GVFS, 1000),                    # below the share
            ("/run/user/1000/gvfs", [], ROOTFS + GVFS, 1000),
            ("/home/user/w9x", [], ROOTFS + GVFS, 1000),
            ("/run/user/1000/gvfs/smb-share:server=fileserver,share=w9xrunner,share=x", [],
             ROOTFS + GVFS, 1000),
        ]
        for root, src, info, uid in cases:
            with self.assertRaises(RootError, msg=root):
                rootfs.check_mount(root, "gvfs", src, info, uid=uid)

    def test_cifs(self):
        rootfs.check_mount("/mnt/smb/w9x share", "cifs", ["//fileserver/w9xrunner"], ROOTFS + CIFS)
        for root, src, info in (("/mnt/smb/w9x share", ["//other/x"], ROOTFS + CIFS),
                                ("/mnt/smb/w9x share/jobs", [], ROOTFS + CIFS),
                                ("/mnt/smb/w9x share", [], ROOTFS),       # not mounted
                                ("/mnt/smb", [], ROOTFS + CIFS)):
            with self.assertRaises(RootError):
                rootfs.check_mount(root, "cifs", src, info)

    def test_unknown_mode(self):
        with self.assertRaises(RootError):
            rootfs.check_mount("/x", "nfs", [], ROOTFS)


class Root(RootCase):
    def open(self, root=None, root_id=ROOT_ID):
        return rootfs.open_root(root or self.root, root_id, "none")

    def test_valid(self):
        with self.open() as r:
            self.assertEqual(r.kind("jobs"), "dir")

    def test_marker_problems(self):
        marker = self.rpath(".w9xrunner-root")
        with self.assertRaises(RootError):
            self.open(root_id="0000000000-other")
        with open(marker, "rb") as f:
            good = f.read()
        for bad in (b"", b"[w9xrunner-root]\r\nformat=2\r\nroot_id=%s\r\n" % ROOT_ID.encode(),
                    b"[other]\r\nformat=1\r\nroot_id=%s\r\n" % ROOT_ID.encode(),
                    b"[w9xrunner-root]\r\nformat=1\r\n", b"\xff\xfe garbage"):
            with open(marker, "wb") as f:
                f.write(bad)
            with self.assertRaises(RootError, msg=bad):
                self.open()
        os.unlink(marker)
        with self.assertRaises(RootError):
            self.open()
        os.mkdir(marker)
        with self.assertRaises(RootError):
            self.open()
        os.rmdir(marker)
        os.symlink(os.path.join(self.sentinel, "letter.txt"), marker)
        with self.assertRaises(RootError):
            self.open()
        os.unlink(marker)
        with open(marker, "wb") as f:
            f.write(good)

    def test_missing_subdir_and_missing_root(self):
        os.rmdir(self.rpath("running"))
        with self.assertRaises(RootError):
            self.open()
        os.mkdir(self.rpath("running"))
        with self.assertRaises(RootError):
            self.open(root=os.path.join(self.base, "nonexistent"))
        with self.assertRaises(RootError):
            self.open(root="relative/path")
        with self.assertRaises(RootError):
            self.open(root_id="")

    def test_symlinked_root_refused(self):
        link = os.path.join(self.base, "link")
        os.symlink(self.root, link)
        with self.assertRaises(RootError):
            self.open(root=link)
        os.symlink(self.base, os.path.join(self.base, "up"))
        with self.assertRaises(RootError):
            self.open(root=os.path.join(self.base, "up", "root"))

    def test_symlinked_subdir_refused(self):
        os.rmdir(self.rpath("jobs"))
        os.symlink(self.sentinel, self.rpath("jobs"))
        with self.assertRaises(RootError):
            self.open()

    def test_contained_operations(self):
        os.symlink(os.path.join(self.sentinel, "letter.txt"), self.rpath("results", "evil"))
        os.symlink(self.sentinel, self.rpath("results", "evildir"))
        with self.open() as r, r.sub("results") as res:
            self.assertEqual(res.kind("evil"), "other")
            with self.assertRaises(OSError):
                res.read("evil", 100)
            with self.assertRaises(RootError):
                res.sub("evildir")
            with self.assertRaises(OSError):
                res.write_new("evil", [b"x"])
            for bad in ("..", ".", "", "a/b", "../root", "/etc"):
                with self.assertRaises(RootError):
                    res.kind(bad)
                with self.assertRaises(RootError):
                    res.sub(bad)
                with self.assertRaises(RootError):
                    res.unlink(bad)
            with self.assertRaises(RootError):
                res.read("../../sentinel/letter.txt", 100)


if __name__ == "__main__":
    unittest.main()
