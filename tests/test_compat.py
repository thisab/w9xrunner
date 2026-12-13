"""Compatibility with 0.1.0 installations (M3, D-032), and mutation controls.

- The 0.1.0 runner's configuration and root checks, compiled on the host from
  the baseline commit (runner/main.c lines 22-43 and 171-360 of BASELINE) with
  file-system stubs. This is the baseline C logic, not the Win32 executable:
  hardware test P5 checks the executable itself.
- The 0.1.0 CLI, run from the baseline commit against the new layout.
- Mutation controls: the shared-vector tests must fail when a validation rule
  of the marker or of a name is removed, in C and in Python.

Skipped when git, the baseline commit or gcc is unavailable. Everything runs in
temporary directories.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

import helpers
from helpers import proto, read_vectors

BASELINE = "40ad42b"
REPO = helpers.REPO
RID1 = helpers.ROOT_ID
RID2 = "aaaaaaaa-0000-4000-8000-00000000pc02"


def git_show(path):
    p = subprocess.run(["git", "-C", REPO, "show", "%s:%s" % (BASELINE, path)],
                       capture_output=True)
    if p.returncode != 0:
        raise unittest.SkipTest("baseline %s not available: %s" % (BASELINE, p.stderr.decode()[:200]))
    return p.stdout


def marker(root_id, root_dir=None):
    s = "[w9xrunner-root]\r\nformat=1\r\nroot_id=%s\r\n" % root_id
    if root_dir:
        s += "root_dir=%s\r\n" % root_dir
    return s.encode()


def make_share(base):
    share = os.path.join(base, "share")
    for d in (share, os.path.join(share, "PC2")):
        os.makedirs(d)
        for sub in ("jobs", "running", "results"):
            os.mkdir(os.path.join(d, sub))
    with open(os.path.join(share, ".w9xrunner-root"), "wb") as f:
        f.write(marker(RID1))
    with open(os.path.join(share, "PC2", ".w9xrunner-root"), "wb") as f:
        f.write(marker(RID2, "PC2"))
    return share


HARNESS = r"""
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include "w9x.h"
typedef unsigned long DWORD;
#define PATHMAX 260
static char map_c[1024], map_t[1024];

/* "C:\a\b" -> <map_c>/a/b, "T:\a" -> <map_t>/a */
static void host(char *out, const char *p)
{
    size_t i, n;
    strcpy(out, (p[0] == 'C' || p[0] == 'c') ? map_c : map_t);
    n = strlen(out);
    for (i = 2; p[i] != '\0'; i++)
        out[n++] = p[i] == '\\' ? '/' : p[i];
    out[n] = '\0';
}
static int fs_join(char *out, const char *a, const char *b)
{
    size_t la = strlen(a), lb = strlen(b);
    if (la + 1 + lb >= PATHMAX)
        return -1;
    memcpy(out, a, la);
    out[la] = '\\';
    memcpy(out + la + 1, b, lb + 1);
    return 0;
}
static int fs_read_small(const char *p, char *buf, unsigned long cap, unsigned long *len)
{
    char h[2048];
    FILE *f;
    host(h, p);
    if ((f = fopen(h, "rb")) == NULL)
        return -1;
    *len = (unsigned long)fread(buf, 1, cap + 1, f);
    fclose(f);
    return *len > cap ? -2 : 0;
}
static int fs_is_dir(const char *p)
{
    char h[2048];
    struct stat st;
    host(h, p);
    return stat(h, &st) == 0 && S_ISDIR(st.st_mode);
}
static void log3(const char *a, const char *b, const char *c) { printf("log: %s%s%s\n", a, b, c); }

#include "legacy_part.c"

int main(int argc, char **argv)
{
    if (argc != 3)
        return 9;
    strcpy(map_c, argv[1]);
    strcpy(map_t, argv[2]);
    if (set_local_root("C:\\W9XRUNNER") != 0) { puts("local_fail"); return 2; }
    if (load_config() != 0) { puts("config_fail"); return 3; }
    printf("share %s\n", g_share);
    if (check_root() != 0) { printf("root_fail %s\n", g_detail); return 4; }
    puts("root_ok");
    return 0;
}
"""


@unittest.skipUnless(shutil.which("gcc") and shutil.which("git"), "needs gcc and git")
class LegacyRunnerLogic(unittest.TestCase):
    """The 0.1.0 runner given a 0.2.0 configuration fails closed (D-032)."""

    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.mkdtemp(prefix="w9xrun-legacy-")
        main = git_show("runner/main.c").decode("ascii").split("\n")
        part = main[21:43] + main[170:360]                  # lines 22-43, 171-360
        text = "\n".join(part)
        assert "static int load_config(void)" in text and "static int check_root(void)" in text
        assert part[-1] == "}" and main[21].startswith("/* configuration */")
        with open(os.path.join(cls.build, "legacy_part.c"), "w") as f:
            f.write(text + "\n")
        for name in ("w9x.h", "ini.c", "names.c", "crc32.c", "job.c"):
            with open(os.path.join(cls.build, name), "wb") as f:
                f.write(git_show("runner/" + name))
        with open(os.path.join(cls.build, "harness.c"), "w") as f:
            f.write(HARNESS)
        cls.exe = os.path.join(cls.build, "legacy_runner")
        src = [os.path.join(cls.build, n) for n in ("harness.c", "ini.c", "names.c", "crc32.c", "job.c")]
        subprocess.run(["gcc", "-w", "-O1", "-o", cls.exe] + src, check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build)

    def setUp(self):
        self.base = tempfile.mkdtemp(prefix="w9xrun-legacy-case-")
        self.share = make_share(self.base)
        self.local = os.path.join(self.base, "c")
        os.makedirs(os.path.join(self.local, "W9XRUNNER"))

    def tearDown(self):
        shutil.rmtree(self.base)

    def run_legacy(self, items):
        with open(os.path.join(self.local, "W9XRUNNER", "config.ini"), "wb") as f:
            f.write(proto.format_ini("runner", items))
        p = subprocess.run([self.exe, self.local, self.share], capture_output=True, text=True)
        return p.returncode, p.stdout

    def test_new_config_refused_by_root_id(self):
        rc, out = self.run_legacy([("share_root", "T:\\"), ("root_dir", "PC2"), ("root_id", RID2)])
        self.assertEqual(rc, 4, out)
        self.assertIn("share T:\n", out)                     # root_dir ignored
        self.assertIn("root_fail root marker has a different root_id", out)

    def test_nested_share_root_refused(self):
        for share_root in ("T:\\PC2", "T:\\PC2\\"):
            rc, out = self.run_legacy([("share_root", share_root), ("root_id", RID2)])
            self.assertEqual(rc, 3, out)
            self.assertIn("share_root missing or not a drive or UNC share root", out)

    def test_control_harness_accepts_the_legacy_root(self):
        rc, out = self.run_legacy([("share_root", "T:\\"), ("root_id", RID1)])
        self.assertEqual((rc, out.strip().splitlines()[-1]), (0, "root_ok"))

    def test_control_reused_root_id_would_be_accepted(self):
        """Why every root needs its own root_id: with the share-level marker
        carrying the nested root's id, a 0.1.0 runner with the new config would
        operate the share-level root."""
        with open(os.path.join(self.share, ".w9xrunner-root"), "wb") as f:
            f.write(marker(RID2))
        rc, out = self.run_legacy([("share_root", "T:\\"), ("root_dir", "PC2"), ("root_id", RID2)])
        self.assertEqual(rc, 0, out)


@unittest.skipUnless(shutil.which("git"), "needs git")
class LegacyCli(unittest.TestCase):
    """The 0.1.0 CLI against a 0.2.0 configuration and layout."""

    def setUp(self):
        self.base = tempfile.mkdtemp(prefix="w9xrun-legacy-cli-")
        self.old = os.path.join(self.base, "oldcli")
        os.mkdir(self.old)
        for name in ("proto.py", "rootfs.py", "w9xrun.py"):
            with open(os.path.join(self.old, name), "wb") as f:
                f.write(git_show("cli/" + name))
        self.share = make_share(self.base)
        self.store = os.path.join(self.base, "store")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("W9XRUN_")}

    def tearDown(self):
        shutil.rmtree(self.base)

    def old_cli(self, config, *argv):
        cfg = os.path.join(self.base, "config.ini")
        with open(cfg, "wb") as f:
            f.write(config)
        # -E -s, not -I: the old modules are imported from the script's directory
        p = subprocess.run([sys.executable, "-E", "-s", os.path.join(self.old, "w9xrun.py"),
                            "--config", cfg] + list(argv), capture_output=True, text=True,
                           env=self.env, timeout=60)
        return p.returncode, p.stdout, p.stderr

    def test_target_config_refused(self):
        cfg = proto.format_ini("cli", [("root", self.share), ("mount_check", "none"),
                                       ("store", self.store)])
        cfg += proto.format_ini("target-pc2", [("root_id", RID2), ("root_dir", "PC2")])
        before = helpers.snapshot(self.share)
        exe = os.path.join(self.base, "T.EXE")
        with open(exe, "wb") as f:
            f.write(b"MZ")
        rc, out, err = self.old_cli(cfg, "submit", exe)
        self.assertEqual(rc, 105, err)
        self.assertIn("root_id missing", err)
        self.assertEqual(helpers.snapshot(self.share), before)

    def test_nested_path_refused_by_mount_checks(self):
        code = (
            "import rootfs\n"
            "G = '3773 3721 0:93 / /run/user/1000/gvfs rw - fuse.gvfsd-fuse gvfsd-fuse rw\\n'\n"
            "C = '40 30 0:50 / /mnt/smb/w9x rw - cifs //fileserver/W9XRUNNER rw\\n'\n"
            "share = '/run/user/1000/gvfs/smb-share:server=fileserver,share=w9xrunner'\n"
            "for root, mode, info in ((share + '/PC2', 'gvfs', G), ('/mnt/smb/w9x/PC2', 'cifs', C)):\n"
            "    try:\n"
            "        rootfs.check_mount(root, mode, [], info, uid=1000)\n"
            "        print('accepted', root)\n"
            "    except rootfs.RootError:\n"
            "        print('refused', root)\n"
            "rootfs.check_mount(share, 'gvfs', [], G, uid=1000)\n"
            "print('share ok')\n")
        p = subprocess.run([sys.executable, "-E", "-s", "-c", code], cwd=self.old,
                           capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.split("\n")[:3],
                         ["refused /run/user/1000/gvfs/smb-share:server=fileserver,share=w9xrunner/PC2",
                          "refused /mnt/smb/w9x/PC2", "share ok"])

    def test_legacy_config_on_share_level_root_unaffected(self):
        cfg = proto.format_ini("cli", [("root", self.share), ("root_id", RID1),
                                       ("mount_check", "none"), ("store", self.store)])
        nested = helpers.snapshot(os.path.join(self.share, "PC2"))
        rc, out, err = self.old_cli(cfg, "--json", "status")
        self.assertEqual(rc, 0, err)
        self.assertNotIn("PC2", out)
        rc, out, err = self.old_cli(cfg, "cleanup", "--apply")
        self.assertEqual(rc, 0, err)
        self.assertEqual(helpers.snapshot(os.path.join(self.share, "PC2")), nested)

    # ------------------------------------------------ output compatibility
    def new_cli(self, config, *argv):
        cfg = os.path.join(self.base, "config.ini")
        with open(cfg, "wb") as f:
            f.write(config)
        p = subprocess.run([sys.executable, "-E", "-s", os.path.join(REPO, "cli", "w9xrun.py"),
                            "--config", cfg] + list(argv), capture_output=True, text=True,
                           env=self.env, timeout=60)
        return p.returncode, p.stdout, p.stderr

    # Keys 0.2.0 adds to the JSON of a legacy configuration (USAGE "Targets").
    ADDED = {"target", "root_id"}
    ADDED_STATUS = ADDED | {"root_dir", "store", "operational_root", "marker_computer"}

    def both(self, cfg, *argv):
        """Runs argv with the 0.1.0 and the 0.2.0 CLI; returns both results."""
        return self.old_cli(cfg, *argv), self.new_cli(cfg, *argv)

    def assert_compatible(self, old, new, added, ids=()):
        """Every 0.1.0 key is kept with the same value (job ids normalized);
        the 0.2.0 output adds exactly `added`, with legacy values."""
        def norm(v):
            v = json.dumps(v, sort_keys=True)
            for job_id in ids:              # the two CLIs ran different jobs
                v = v.replace(job_id, "<job>")
            return json.loads(v)
        self.assertLessEqual(set(old), set(new))
        self.assertEqual(set(new) - set(old), added)
        self.assertEqual(norm({k: new[k] for k in old}), norm(old))
        if "target" in added:
            self.assertIsNone(new["target"])
            self.assertEqual(new["root_id"], RID1)

    def test_legacy_output_compatible(self):
        """0.1.0 and 0.2.0 CLI, legacy configuration, the same share-level root
        and store: JSON and text output of every command."""
        from simrunner import SimRunner
        cfg = proto.format_ini("cli", [("root", self.share + "/"), ("root_id", RID1),
                                       ("mount_check", "none"), ("store", self.store)])
        exe = os.path.join(self.base, "T.EXE")
        with open(exe, "wb") as f:
            f.write(b"MZ")
        sim = SimRunner(self.share, lambda job: {"state": "completed", "exit_code": 3,
                                                  "stdout": b"out", "files": {"r.log": b"x"}})
        sim.need_recovery = False
        sim.heartbeat()
        ids = []
        # submit, then wait for a result
        (ro, oo, eo), (rn, on, en) = self.both(cfg, "--json", "submit", "--collect", "*.log", exe)
        self.assertEqual((ro, rn), (0, 0), eo + en)
        old_sub, new_sub = json.loads(oo), json.loads(on)
        ids += [old_sub["job_id"], new_sub["job_id"]]
        self.assert_compatible(old_sub, new_sub, self.ADDED, ids)
        sim.poll_once()
        sim.poll_once()
        outs = [self.old_cli(cfg, "--json", "wait", ids[0], "--timeout", "5"),
                self.new_cli(cfg, "--json", "wait", ids[1], "--timeout", "5")]
        self.assertEqual([o[0] for o in outs], [3, 3], outs)
        self.assert_compatible(json.loads(outs[0][1]), json.loads(outs[1][1]), self.ADDED, ids)
        # text summary of wait: identical but for the job id
        outs = [self.old_cli(cfg, "wait", ids[0]), self.new_cli(cfg, "wait", ids[1])]
        self.assertEqual(outs[0][2].replace(ids[0], "<id>"), outs[1][2].replace(ids[1], "<id>"))
        self.assertIn("exit code 3", outs[1][2])
        # wait timeout: a queued job, no runner polling
        for cli in (self.old_cli, self.new_cli):
            ids.append(cli(cfg, "submit", exe)[1].strip())
        outs = [self.old_cli(cfg, "--json", "wait", ids[2], "--timeout", "0.2"),
                self.new_cli(cfg, "--json", "wait", ids[3], "--timeout", "0.2")]
        self.assertEqual([o[0] for o in outs], [proto.EXIT_WAIT_TIMEOUT] * 2, outs)
        self.assert_compatible(json.loads(outs[0][1]), json.loads(outs[1][1]), self.ADDED, ids)
        # status: JSON and text, with a live heartbeat (heartbeats only: the
        # queued jobs stay queued)
        beating = threading.Event()

        def beat():
            while not beating.wait(0.05):
                sim.heartbeat()
        t = threading.Thread(target=beat, daemon=True)
        t.start()
        self.addCleanup(t.join, 5)
        self.addCleanup(beating.set)
        (ro, oo, eo), (rn, on, en) = self.both(cfg, "--json", "status")
        self.assertEqual((ro, rn), (0, 0), eo + en)
        old_st, new_st = json.loads(oo), json.loads(on)
        for st in (old_st, new_st):
            st["runner"]["seq"] = None          # the heartbeat may advance in between
        self.assert_compatible(old_st, new_st, self.ADDED_STATUS, ids)
        self.assertEqual((new_st["root_dir"], new_st["marker_computer"]), (None, None))
        self.assertEqual(new_st["store"], self.store)
        self.assertEqual(new_st["runner"]["liveness"], "alive")
        self.assertEqual(sorted(new_st["entries"]["pending"]), sorted("jobs/" + j for j in ids[2:]))
        (ro, oo, _), (rn, on, _) = self.both(cfg, "status")
        beating.set()
        strip_seq = lambda t: [l.split(", seq")[0] for l in t.splitlines()]
        self.assertEqual(strip_seq(oo), strip_seq(on))
        self.assertTrue(oo.startswith("root: %s/ (valid)" % self.share), oo)
        # cleanup: dry run, JSON and text
        (ro, oo, _), (rn, on, _) = self.both(cfg, "--json", "cleanup")
        self.assert_compatible(json.loads(oo), json.loads(on), self.ADDED, ids)
        (ro, oo, _), (rn, on, _) = self.both(cfg, "cleanup")
        self.assertEqual(oo, on)
        # errors: same status, same JSON keys, no target keys
        bad = cfg.replace(RID1.encode(), RID2.encode())
        (ro, oo, eo), (rn, on, en) = self.both(bad, "--json", "status")
        self.assertEqual((ro, json.loads(oo)), (rn, json.loads(on)))
        self.assertEqual(eo, en)

    def test_control_comparison_detects_a_changed_key(self):
        with self.assertRaises(AssertionError):
            self.assert_compatible({"job_id": "a", "state": "completed"},
                                   {"job_id": "a", "state": "done", "target": None,
                                    "root_id": RID1}, self.ADDED)
        with self.assertRaises(AssertionError):
            self.assert_compatible({"job_id": "a"}, {"target": None, "root_id": RID1}, self.ADDED)
        with self.assertRaises(AssertionError):
            self.assert_compatible({"job_id": "a"}, {"job_id": "a", "target": None,
                                                     "root_id": RID1, "extra": 1}, self.ADDED)


@unittest.skipUnless(shutil.which("gcc"), "needs gcc")
class CMutationControls(unittest.TestCase):
    """Removing a rule from the portable C code must make test_core fail."""

    MUTATIONS = [
        ("job.c", "|| !w9x_eq_ci(v, root_dir)) {", ") {"),                       # root_dir binding
        ("job.c", "        if (v != NULL)\n            FAIL(\"root marker belongs",
         "        if (0)\n            FAIL(\"root marker belongs"),                   # share-level root_dir
        ("job.c", "computer != NULL && !w9x_eq_ci(v, computer)", "0"),                # computer binding
        ("job.c", "if (!w9x_valid_computer_name(v))", "if (0)"),                     # computer syntax
        ("names.c", "if (w9x_eq_ci(s, \"jobs\") ||", "if (0 ||"),                   # protocol names
        ("names.c", "n > W9X_MAX_ROOT_DIR", "n > 64"),                               # 8.3 length
        ("names.c", "    return !reserved_base(s);\n}\n\n/* PROTOCOL 3",
         "    return 1;\n}\n\n/* PROTOCOL 3"),                                       # device names
    ]

    def build_and_run(self, mutate=None):
        with tempfile.TemporaryDirectory(prefix="w9xrun-mutant-") as d:
            for name in ("w9x.h", "ini.c", "names.c", "crc32.c", "job.c"):
                shutil.copy(os.path.join(REPO, "runner", name), d)
            os.mkdir(os.path.join(d, "tests"))             # test_core.c includes "../w9x.h"
            shutil.copy(os.path.join(REPO, "runner", "tests", "test_core.c"), os.path.join(d, "tests"))
            if mutate:
                path = os.path.join(d, mutate[0])
                with open(path) as f:
                    src = f.read()
                self.assertEqual(src.count(mutate[1]), 1, "mutation does not apply: %r" % (mutate[1],))
                with open(path, "w") as f:
                    f.write(src.replace(mutate[1], mutate[2]))
            exe = os.path.join(d, "t")
            src = [os.path.join(d, n) for n in ("ini.c", "names.c", "crc32.c", "job.c",
                                                 os.path.join("tests", "test_core.c"))]
            subprocess.run(["gcc", "-std=c89", "-w", "-O1", "-o", exe] + src, check=True)
            return subprocess.run([exe, helpers.VECTORS], capture_output=True, text=True).returncode

    def test_unmutated_passes(self):
        self.assertEqual(self.build_and_run(), 0)

    def test_each_mutation_is_detected(self):
        for m in self.MUTATIONS:
            with self.subTest(mutation=m[1][:50]):
                self.assertNotEqual(self.build_and_run(m), 0, "vectors miss: %r" % (m[1],))


class PythonMutationControls(unittest.TestCase):
    """Removing a rule from proto must make the shared-vector checks fail."""

    def mismatches(self):
        bad = 0
        for _, (kind, expect, value) in read_vectors("names.txt"):
            fn = {"rootdir": proto.valid_root_dir, "computer": proto.valid_computer_name}.get(kind.decode())
            if fn is not None and fn(value.decode("latin-1")) != (expect == b"1"):
                bad += 1
        for _, (expect, root_dir, computer, content) in read_vectors("marker.txt"):
            comp = None if computer == b"*" else computer.decode()
            try:
                proto.check_marker(content, RID1, root_dir.decode(), comp)
                ok = True
            except proto.MarkerError:
                ok = False
            bad += ok != (expect == b"ok")
        return bad

    def test_unmutated(self):
        self.assertEqual(self.mismatches(), 0)

    def test_mutations(self):
        from unittest import mock
        real_check = proto.check_marker
        mutants = {
            "root_dir ignored": mock.patch.object(
                proto, "check_marker", lambda d, r, rd="", c=None: real_check(d, r, "", c)
                if b"root_dir=" not in d else real_check(d.replace(b"root_dir=", b"x_ignored="), r, "", c)),
            "computer ignored": mock.patch.object(
                proto, "check_marker", lambda d, r, rd="", c=None: real_check(d, r, rd, None)),
            "any root_dir name": mock.patch.object(proto, "valid_root_dir", lambda s: True),
            "any computer name": mock.patch.object(proto, "valid_computer_name", lambda s: True),
        }
        for name, patch in mutants.items():
            with self.subTest(name), patch:
                self.assertGreater(self.mismatches(), 0, name)


if __name__ == "__main__":
    unittest.main()
