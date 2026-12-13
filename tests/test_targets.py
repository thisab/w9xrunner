"""Several operational roots in one share (M3, D-032 to D-034).

Every test works in a disposable tree:

    <tmp>/root/            the share; also the share-level root (an existing 0.1.0 install)
    <tmp>/root/PC2/        nested root, root_id RID2
    <tmp>/root/PC3/        nested root, root_id RID3
    <tmp>/sentinel/        must never change (checked by RootCase.tearDown)
    <tmp>/decoy/           a valid-looking root outside the share (link targets)

Tests named test_control_* are negative controls: they remove one safeguard and
show that the corresponding isolation test would then detect the failure.
"""
import json
import os
import shutil
import threading
import unittest
from unittest import mock

import helpers
from helpers import RootCase, ROOT_ID, proto, snapshot
import rootfs
from rootfs import RootError
from simrunner import SimRunner

RID1 = ROOT_ID                                   # share-level root
RID2 = "aaaaaaaa-0000-4000-8000-00000000pc02"
RID3 = "bbbbbbbb-0000-4000-8000-00000000pc03"
RID9 = "cccccccc-0000-4000-8000-00000000pc09"
INST = {"pc1": "11111111", "pc2": "22222222", "pc3": "33333333"}
DEFAULT_TARGETS = (("pc1", None, RID1), ("pc2", "PC2", RID2), ("pc3", "PC3", RID3))


def marker(root_id, root_dir=None, computer=None):
    lines = ["; W9xRunner root marker.", "[w9xrunner-root]", "format=1", "root_id=" + root_id]
    if root_dir is not None:
        lines.append("root_dir=" + root_dir)
    if computer is not None:
        lines.append("computer=" + computer)
    return ("\r\n".join(lines) + "\r\n").encode()


def ok_exec(job):
    return {"state": "completed", "exit_code": 0, "stdout": b"out", "files": {"r.log": b"log"}}


class MultiRootCase(RootCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(setattr, helpers.w9xrun.HeartbeatWatch, "STALE_S",
                        helpers.w9xrun.HeartbeatWatch.STALE_S)
        helpers.w9xrun.HeartbeatWatch.STALE_S = 0.3
        self.share = self.root
        self.make_root(self.share, "PC2", RID2)
        self.make_root(self.share, "PC3", RID3)
        self.write_targets(DEFAULT_TARGETS)
        self.exe = self.local_file("T.EXE", b"MZ")

    # ---------------------------------------------------------------- fixture
    def make_root(self, parent, name, root_id, root_dir="same", computer=None):
        d = os.path.join(parent, name)
        os.mkdir(d)
        for sub in ("jobs", "running", "results"):
            os.mkdir(os.path.join(d, sub))
        with open(os.path.join(d, ".w9xrunner-root"), "wb") as f:
            f.write(marker(root_id, name if root_dir == "same" else root_dir, computer))
        return d

    def write_targets(self, targets, cli_extra=(), raw=None):
        """targets: (name, root_dir or None, root_id); raw: extra INI text."""
        items = [("root", self.share), ("mount_check", "none"), ("store", self.store)]
        data = proto.format_ini("cli", items + list(cli_extra))
        for name, rdir, rid in targets:
            keys = [("root_id", rid)] + ([("root_dir", rdir)] if rdir is not None else [])
            data += proto.format_ini("target-" + name, keys)
        if raw:
            data += raw
        with open(self.config, "wb") as f:
            f.write(data)

    def sp(self, *parts):
        return os.path.join(self.share, *parts)

    def submit(self, target, *args):
        st, out, err = self.cli("--target", target, "submit", self.exe, *(("--",) + args if args else ()))
        self.assertEqual(st, 0, err)
        return out.decode().strip()

    def wait_json(self, target, job_id, timeout="5"):
        st, out, err = self.cli("--target", target, "--json", "wait", job_id, "--timeout", timeout)
        return st, json.loads(out) if out else None, err

    def jobs_in(self, *root):
        return sorted(os.listdir(os.path.join(self.share, *root, "jobs")))

    def siblings_snapshot(self, exclude):
        """Snapshot of the share without the subtree `exclude` ("" = without nested roots)."""
        snap = snapshot(self.share)
        if exclude == "":
            return {k: v for k, v in snap.items()
                    if not (k.startswith("PC") and (k[3:4] in ("", os.sep)))}
        return {k: v for k, v in snap.items() if k != exclude and not k.startswith(exclude + os.sep)}


# ==================================================================== legacy
class Legacy(RootCase):
    """No [target-*] section: 0.1.0 behaviour, even with nested roots present."""

    def setUp(self):
        super().setUp()
        MultiRootCase.make_root(self, self.root, "PC2", RID2)

    def test_target_option_refused_without_targets(self):
        exe = self.local_file("T.EXE", b"MZ")
        for argv, env in ((("--target", "pc2", "submit", exe), None), (("submit", exe), "pc2")):
            if env:
                os.environ["W9XRUN_TARGET"] = env
            try:
                st, _, err = self.cli(*argv)
            finally:
                os.environ.pop("W9XRUN_TARGET", None)
            self.assertEqual(st, 105)
            self.assertIn("no [target-*] section", err)
        self.assertEqual(os.listdir(self.rpath("jobs")), [])
        self.assertEqual(os.listdir(self.rpath("PC2", "jobs")), [])

    def test_single_root_unchanged(self):
        exe = self.local_file("T.EXE", b"MZ")
        before = snapshot(self.rpath("PC2"))
        sim = SimRunner(self.root, ok_exec)
        sim.need_recovery = False
        job_id = self.cli("submit", "--collect", "*.log", exe)[1].decode().strip()
        self.assertEqual(os.listdir(self.rpath("jobs")), [job_id])
        sim.poll_once()
        st, out, err = self.cli("--json", "wait", job_id, "--timeout", "5")
        self.assertEqual(st, 0, err)
        info = json.loads(out)
        self.assertEqual((info["target"], info["root_id"]), (None, ROOT_ID))
        self.assertEqual(info["store"], os.path.join(self.store, job_id))     # flat, as 0.1.0
        st, out, err = self.cli("wait", job_id, "--timeout", "5")
        self.assertTrue(err.startswith("w9xrun: " + job_id + " completed"), err)   # no prefix
        st, out, _ = self.cli("--json", "status")
        s = json.loads(out)
        self.assertEqual((s["target"], s["root_dir"], s["operational_root"]), (None, None, self.root))
        self.assertNotIn("PC2", json.dumps(s["entries"]))
        st, out, _ = self.cli("status")
        self.assertTrue(out.decode().startswith("root: %s (valid)\n" % self.root))
        st, out, _ = self.cli("cleanup", "--apply")
        self.assertIn(b"deleted results/" + job_id.encode(), out)
        self.assertEqual(snapshot(self.rpath("PC2")), before)

    def test_nested_marker_at_share_level_refused(self):
        with open(self.rpath(".w9xrunner-root"), "wb") as f:
            f.write(marker(ROOT_ID, "PC2"))
        st, _, err = self.cli("status")
        self.assertEqual(st, 105)
        self.assertIn("belongs to a nested root", err)


# ==================================================================== configuration
class Configuration(MultiRootCase):
    def assert_refused(self, argv, needle, env=None):
        before = snapshot(self.share)
        saved = {}
        for k, v in (env or {}).items():
            saved[k] = os.environ.get(k)
            os.environ[k] = v
        try:
            st, _, err = self.cli(*argv)
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None)
                if v is not None:
                    os.environ[k] = v
        self.assertEqual(st, 105, err)
        self.assertIn(needle, err)
        self.assertEqual(snapshot(self.share), before, "a refused command changed the share")

    def test_target_required_and_known(self):
        self.assert_refused(("submit", self.exe), "a target is required")
        self.assert_refused(("status",), "configured: pc1, pc2, pc3")
        self.assert_refused(("--target", "pc9", "submit", self.exe), "unknown target 'pc9'")
        self.assert_refused(("--target", "PC2", "submit", self.exe), "unknown target 'PC2'")
        self.assert_refused(("submit", self.exe), "unknown target", env={"W9XRUN_TARGET": "nope"})

    def test_target_from_environment(self):
        os.environ["W9XRUN_TARGET"] = "pc2"
        try:
            st, out, err = self.cli("submit", self.exe)
        finally:
            os.environ.pop("W9XRUN_TARGET")
        self.assertEqual(st, 0, err)
        self.assertEqual(self.jobs_in("PC2"), [out.decode().strip()])
        self.assertEqual(self.jobs_in(), [])
        self.assertEqual(self.jobs_in("PC3"), [])

    def test_no_root_id_outside_targets(self):
        self.write_targets(DEFAULT_TARGETS, cli_extra=[("root_id", RID1)])
        self.assert_refused(("--target", "pc2", "status"), "root_id must not be in [cli]")
        self.write_targets(DEFAULT_TARGETS)
        self.assert_refused(("--root-id", RID2, "--target", "pc2", "status"), "cannot be used with targets")
        self.assert_refused(("--target", "pc2", "status"), "cannot be used with targets",
                            env={"W9XRUN_ROOT_ID": RID2})

    def test_duplicate_identifiers(self):
        cases = [
            ((("a", "PC2", RID2), ("b", "PC3", RID2)), "same root_id"),
            ((("a", "PC2", RID2), ("b", "pc2", RID3)), "same root_dir"),
            ((("a", "PC2", RID2), ("b", "PC2", RID3)), "same root_dir"),
            ((("a", None, RID1), ("b", None, RID2)), "already addresses the share-level root"),
            ((("a", None, RID1), ("b", "PC2", RID1)), "same root_id"),
        ]
        for targets, needle in cases:
            self.write_targets(targets)
            self.assert_refused(("--target", "a", "status"), needle)

    def test_invalid_target_sections(self):
        bad_dirs = ["..", "../sentinel", "a/b", "/etc", ".", "PC.2", "PC2.", "JOBS", "results", "con",
                    "COM1", "123456789", "PC 2", "PC~1", "_PC2", "-PC2", "C:", "PC\\2", ""]
        for rdir in bad_dirs:
            self.write_targets((("a", rdir, RID2),))
            self.assert_refused(("--target", "a", "status"), "invalid root_dir")
        self.write_targets((), raw=b"[target-a]\r\nroot_id=%s\r\nrootdir=PC2\r\n" % RID2.encode())
        self.assert_refused(("--target", "a", "status"), "unknown key rootdir")
        self.write_targets((), raw=b"[target-a]\r\nroot_dir=PC2\r\n")
        self.assert_refused(("--target", "a", "status"), "root_id missing or invalid")
        self.write_targets((), raw=b"[target-a]\r\nroot_id=BAD\r\nroot_dir=PC2\r\n")
        self.assert_refused(("--target", "a", "status"), "root_id missing or invalid")
        self.write_targets((), raw=b"[target-]\r\nroot_id=%s\r\n" % RID2.encode())
        self.assert_refused(("--target", "", "status"), "a target name has")
        self.write_targets((), raw=b"[target-ABC]\r\nroot_id=%s\r\n" % RID2.encode())
        self.assert_refused(("--target", "ABC", "status"), "bad section header")
        # [target-<name>] is a section name (at most 32 characters), so 25 is the limit
        long_name = "x" * 26
        self.write_targets((), raw=("[target-%s]\r\nroot_id=%s\r\n" % (long_name, RID2)).encode())
        self.assert_refused(("--target", long_name, "status"), "bad section header")
        self.write_targets((("x" * 25, "PC2", RID2),))
        self.assertEqual(self.cli("--target", "x" * 25, "status")[0], 0)

    def test_store_inside_share_refused(self):
        self.write_targets(DEFAULT_TARGETS)
        self.assert_refused(("--store", self.sp("store"), "--target", "pc2", "submit", self.exe),
                            "lies inside the share")
        self.assert_refused(("--store", self.sp("PC3"), "--target", "pc2", "status"),
                            "lies inside the share")
        self.assertFalse(os.path.exists(self.sp("store")))


# ==================================================================== opening a root
class Opening(MultiRootCase):
    def open(self, root_dir, root_id=RID2):
        return rootfs.open_root(self.share, root_id, "none", root_dir=root_dir)

    def test_nested_open_holds_only_the_nested_root(self):
        with self.open("PC2") as d:
            self.assertEqual(d.label, self.sp("PC2"))
            self.assertEqual(d.marker["root_dir"], "PC2")
            self.assertEqual(sorted(d.listdir()), [".w9xrunner-root", "jobs", "results", "running"])
            for bad in ("..", "../PC3", "PC3", "/etc"):
                with self.assertRaises(RootError):
                    d.sub(bad)

    def test_traversal_and_invalid_names_refused_by_api(self):
        for rdir in ("..", "../sentinel", "a/b", "/etc", "", "PC2/../PC3", "PC.2", "JOBS"):
            with self.assertRaises(RootError, msg=rdir):
                self.open(rdir)

    def test_missing_and_wrong_identifiers(self):
        with self.assertRaisesRegex(RootError, "missing"):
            self.open("PC4")
        with self.assertRaisesRegex(RootError, "root_id does not match"):
            self.open("PC2", RID3)
        with self.assertRaisesRegex(RootError, "PC2.*does not name the root directory PC3"):
            with open(self.sp("PC3", ".w9xrunner-root"), "wb") as f:
                f.write(marker(RID3, "PC2"))
            self.open("PC3", RID3)

    def test_marker_copied_with_its_tree_refused(self):
        shutil.copytree(self.sp("PC2"), self.sp("PC4"))          # marker still says PC2
        self.write_targets((("pc4", "PC4", RID2),))
        st, _, err = self.cli("--target", "pc4", "submit", self.exe)
        self.assertEqual(st, 105)
        self.assertIn("does not name the root directory PC4", err)
        self.assertEqual(self.jobs_in("PC4"), [])

    def test_share_level_marker_in_nested_root_refused(self):
        self.make_root(self.share, "PC5", RID9, root_dir=None)
        self.write_targets((("pc5", "PC5", RID9),))
        st, _, err = self.cli("--target", "pc5", "status")
        self.assertEqual(st, 105)
        self.assertIn("does not name the root directory PC5", err)

    def test_case_insensitive_duplicates_on_the_share(self):
        os.mkdir(self.sp("pc2"))
        st, _, err = self.cli("--target", "pc2", "submit", self.exe)
        self.assertEqual(st, 105)
        self.assertIn("more than once", err)
        self.assertEqual(self.jobs_in("PC2"), [])
        os.rmdir(self.sp("pc2"))
        self.make_root(self.share, "KPC", RID9)
        os.mkdir(self.sp("KPC"))                     # KELVIN SIGN folds to k
        with self.assertRaisesRegex(RootError, "more than once"):
            self.open("KPC", RID9)

    def test_spelling_must_match_exactly(self):
        self.write_targets((("a", "pc3", RID3),))
        st, _, err = self.cli("--target", "a", "status")
        self.assertEqual(st, 105)
        self.assertIn("is spelled PC3", err)

    def test_not_a_directory(self):
        with open(self.sp("PC4"), "wb") as f:
            f.write(b"file")
        with self.assertRaisesRegex(RootError, "not a directory"):
            self.open("PC4")

    def make_decoy_link(self):
        decoy = self.make_root(self.base, "decoy", RID9, root_dir="PC6")
        os.symlink(decoy, self.sp("PC6"))
        return decoy

    def test_symlinked_root_dir_refused(self):
        decoy = self.make_decoy_link()
        with self.assertRaisesRegex(RootError, "not a directory"):
            self.open("PC6", RID9)
        # the lstat check raced: O_NOFOLLOW still refuses the link
        real_kind = rootfs.Dir.kind
        with mock.patch.object(rootfs.Dir, "kind",
                               lambda d, n: "dir" if n == "PC6" else real_kind(d, n)):
            with self.assertRaises(RootError):
                self.open("PC6", RID9)
        self.assertEqual(os.listdir(os.path.join(decoy, "jobs")), [])

    def test_control_symlink_escapes_without_safeguards(self):
        decoy = self.make_decoy_link()
        real_kind = rootfs.Dir.kind
        with mock.patch.object(rootfs.Dir, "kind",
                               lambda d, n: "dir" if n == "PC6" else real_kind(d, n)), \
                mock.patch.object(rootfs, "_O_DIR", rootfs._O_DIR & ~os.O_NOFOLLOW):
            with self.open("PC6", RID9) as d, d.sub("jobs") as jobs:
                jobs.mkdir("escaped")
        self.assertEqual(os.listdir(os.path.join(decoy, "jobs")), ["escaped"],
                         "control: without lstat and O_NOFOLLOW the link is followed")

    def test_other_filesystem_refused(self):
        real = os.fstat
        def fake(fd):
            st = real(fd)
            return mock.Mock(st_dev=st.st_dev + fd, st_mode=st.st_mode)
        with mock.patch.object(rootfs.os, "fstat", fake):
            with self.assertRaisesRegex(RootError, "another filesystem"):
                self.open("PC2")

    def test_control_duplicates_accepted_without_lookup(self):
        os.mkdir(self.sp("pc2"))
        with mock.patch.object(rootfs, "find_root_dir", lambda share, rdir: None):
            with self.open("PC2") as d:
                self.assertEqual(d.marker["root_dir"], "PC2",
                                 "control: the duplicate goes unnoticed without find_root_dir")

    def test_control_copied_marker_accepted_without_root_dir_check(self):
        shutil.copytree(self.sp("PC2"), self.sp("PC4"))
        real = proto.check_marker
        with mock.patch.object(proto, "check_marker",
                               lambda data, rid, rdir="", comp=None: real(data, rid, "PC2", comp)):
            with self.open("PC4") as d:
                self.assertEqual(d.label, self.sp("PC4"),
                                 "control: a copied tree is accepted without the root_dir check")


# ==================================================================== routing and isolation
class Routing(MultiRootCase):
    def runners(self, execute=None):
        roots = {"pc1": self.share, "pc2": self.sp("PC2"), "pc3": self.sp("PC3")}
        self.executed = {}
        lock = threading.Lock()

        def make(target):
            def ex(job):
                with lock:
                    self.executed.setdefault(INST[target], []).append(job["args"][0])
                return {"state": "completed", "exit_code": 0,
                        "stdout": ("%s:%s" % (INST[target], job["args"][0])).encode()}
            return ex
        return {t: SimRunner(r, execute or make(t), INST[t]) for t, r in roots.items()}

    def test_concurrent_runners_route_jobs_to_their_own_root(self):
        sims = self.runners()
        for s in sims.values():
            s.start(interval=0.005)
        jobs = []
        try:
            for i in range(5):
                for t in ("pc2", "pc1", "pc3"):
                    jobs.append((t, self.submit(t, "%s-%d" % (t, i))))
            for t, job_id in jobs:
                st, info, err = self.wait_json(t, job_id)
                self.assertEqual(st, 0, err)
                # str(): summarize() turns an all-digit instance into a number (0.1.0 behaviour)
                self.assertEqual((info["target"], str(info["runner_instance"])), (t, INST[t]))
                with open(info["stdout_path"], "rb") as f:
                    self.assertEqual(f.read().split(b":")[0], INST[t].encode())
        finally:
            for s in sims.values():
                s.stop()
        for t in ("pc1", "pc2", "pc3"):
            self.assertEqual(sorted(self.executed[INST[t]]), ["%s-%d" % (t, i) for i in range(5)])
        flat = sorted(n for n in os.listdir(self.store) if proto.valid_job_id(n))
        self.assertEqual(flat, sorted(j for t, j in jobs if t == "pc1"))
        for t, rid in (("pc2", RID2), ("pc3", RID3)):
            self.assertEqual(sorted(os.listdir(os.path.join(self.store, "roots", rid))),
                             sorted(j for tt, j in jobs if tt == t))

    def test_control_misrouted_runner_is_detected(self):
        """A runner pointed at another machine's root executes that root's jobs:
        the routing assertions above would catch it through runner_instance."""
        job_id = self.submit("pc2", "x")
        wrong = SimRunner(self.sp("PC2"), ok_exec, INST["pc3"])
        wrong.need_recovery = False
        wrong.poll_once()
        st, info, _ = self.wait_json("pc2", job_id)
        self.assertNotEqual(str(info["runner_instance"]), INST["pc2"])

    def test_heartbeats_are_independent(self):
        sims = self.runners()
        sims["pc3"].start(interval=0.05)
        try:
            st, out, err = self.cli("--target", "pc3", "--json", "status")
            s = json.loads(out)
            self.assertEqual((s["runner"]["liveness"], s["runner"]["instance"]), ("alive", INST["pc3"]))
            self.assertEqual(s["operational_root"], self.sp("PC3"))
            st, out, err = self.cli("--target", "pc2", "--json", "status")
            self.assertEqual(json.loads(out)["runner"]["liveness"], "missing")
            st, out, err = self.cli("--target", "pc1", "--json", "status")
            self.assertEqual(json.loads(out)["runner"]["liveness"], "missing")
        finally:
            sims["pc3"].stop()
        self.assertFalse(os.path.exists(self.sp("runner.ini")))
        self.assertFalse(os.path.exists(self.sp("PC2", "runner.ini")))

    def test_recovery_stays_in_its_root(self):
        j1, j2, j3 = self.submit("pc1", "a"), self.submit("pc2", "b"), self.submit("pc3", "c")
        gate, started = threading.Event(), threading.Event()

        def slow(job):
            started.set()
            gate.wait(10)
            return {"state": "completed", "exit_code": 7}
        sim3 = SimRunner(self.sp("PC3"), slow, INST["pc3"])
        sim3.need_recovery = False
        t = threading.Thread(target=sim3.poll_once)
        t.start()
        try:
            self.assertTrue(started.wait(5))
            sim2 = SimRunner(self.sp("PC2"), ok_exec, INST["pc2"])
            sim2.need_recovery = False
            sim2.crash_after = "claim"
            with self.assertRaises(SystemExit):
                sim2.poll_once()
            restarted = SimRunner(self.sp("PC2"), ok_exec, "2222bbbb")
            restarted.poll_once()                         # recovery of PC2 only
            self.assertEqual(restarted.executed, [])
            self.assertTrue(os.path.isdir(self.sp("PC3", "running", j3)), "PC3's job was touched")
            self.assertFalse(os.path.exists(self.sp("PC3", "results", j3)))
            self.assertEqual(self.jobs_in(), [j1])
        finally:
            gate.set()
            t.join(10)
        st, info, _ = self.wait_json("pc2", j2)
        self.assertEqual((st, info["state"]), (103, "interrupted"))
        st, info, _ = self.wait_json("pc3", j3)
        self.assertEqual((st, info["state"], info["exit_code"]), (7, "completed", 7))

    def test_control_same_root_recovery_takes_over(self):
        """Why one runner per root matters (PROTOCOL 11): a second runner on the
        same root reports the job in progress as interrupted."""
        j3 = self.submit("pc3", "c")
        gate, started = threading.Event(), threading.Event()

        def slow(job):
            started.set()
            gate.wait(10)
            return {"state": "completed", "exit_code": 0}
        sim3 = SimRunner(self.sp("PC3"), slow, INST["pc3"])
        sim3.need_recovery = False
        t = threading.Thread(target=sim3.poll_once)
        t.start()
        try:
            self.assertTrue(started.wait(5))
            SimRunner(self.sp("PC3"), ok_exec, "3333bbbb").recover()
            self.assertFalse(os.path.isdir(self.sp("PC3", "running", j3)),
                             "control: the same-root runner moved the job in progress")
        finally:
            gate.set()
            t.join(10)

    def test_cleanup_is_per_target(self):
        ids = {}
        for t, root in (("pc2", self.sp("PC2")), ("pc3", self.sp("PC3")), ("pc1", self.share)):
            sim = SimRunner(root, ok_exec, INST[t])
            sim.need_recovery = False
            ids[t] = self.cli("--target", t, "submit", "--collect", "*.log", self.exe)[1].decode().strip()
            sim.poll_once()
            self.assertEqual(self.wait_json(t, ids[t])[0], 0)
        others = self.siblings_snapshot("PC2")
        st, out, err = self.cli("--target", "pc2", "--json", "cleanup")
        rep = json.loads(out)
        self.assertEqual((rep["target"], rep["would_delete"]), ("pc2", ["results/" + ids["pc2"]]))
        st, out, err = self.cli("--target", "pc2", "cleanup", "--apply")
        self.assertEqual(st, 0, err)
        self.assertFalse(os.path.exists(self.sp("PC2", "results", ids["pc2"])))
        self.assertEqual(self.siblings_snapshot("PC2"), others, "cleanup of pc2 touched another root")
        self.assertTrue(os.path.isfile(os.path.join(self.store, "roots", RID3, ids["pc3"], "collected.ok")))
        st, out, _ = self.cli("--target", "pc3", "--json", "cleanup")
        self.assertEqual(json.loads(out)["would_delete"], ["results/" + ids["pc3"]])

    def test_sibling_roots_preserved_through_a_full_lifecycle(self):
        before = self.siblings_snapshot("PC2")
        sim = SimRunner(self.sp("PC2"), ok_exec, INST["pc2"])
        sim.start(interval=0.01)
        try:
            st, out, err = self.cli("--target", "pc2", "run", "--collect", "*.log", self.exe, "--", "x")
            self.assertEqual(st, 0, err)
            self.assertTrue(err.splitlines()[-1].startswith("w9xrun: pc2: "), err)
            st, out, err = self.cli("--target", "pc2", "status")
            self.assertTrue(out.decode().startswith("target: pc2, root: %s (valid)" % self.sp("PC2")))
            self.assertEqual(self.cli("--target", "pc2", "cleanup", "--apply")[0], 0)
        finally:
            sim.stop()
        self.assertEqual(self.siblings_snapshot("PC2"), before)

    def test_control_sibling_snapshot_detects_a_change(self):
        before = self.siblings_snapshot("PC2")
        with open(self.sp("PC3", "jobs", "planted"), "wb") as f:
            f.write(b"x")
        self.assertNotEqual(self.siblings_snapshot("PC2"), before)
        os.unlink(self.sp("PC3", "jobs", "planted"))


# ==================================================================== computer binding
class ComputerBinding(MultiRootCase):
    def bind(self, name):
        with open(self.sp("PC2", ".w9xrunner-root"), "wb") as f:
            f.write(marker(RID2, "PC2", name))

    def test_cli_shows_binding_and_checks_syntax(self):
        self.bind("LAB-PC2")
        st, out, err = self.cli("--target", "pc2", "--json", "status")
        self.assertEqual(json.loads(out)["marker_computer"], "LAB-PC2", err)
        st, out, err = self.cli("--target", "pc2", "status")
        self.assertIn("bound to computer LAB-PC2", out.decode().splitlines()[0])
        for bad in ("", "PC 2", "ABCDEFGHIJKLMNOP", "PC*2"):
            self.bind(bad)
            st, _, err = self.cli("--target", "pc2", "status")
            self.assertEqual(st, 105, bad)
            self.assertIn("invalid computer name", err)

    def test_runner_refuses_another_computer(self):
        """Models the runner's check_root through proto.check_marker, whose C twin
        w9x_marker_check is checked against the same vectors (marker.txt)."""
        self.bind("PC2")
        job_id = self.submit("pc2", "x")
        wrong = SimRunner(self.sp("PC2"), ok_exec, INST["pc2"], marker=(RID2, "PC2", "PC3"))
        self.assertIsNone(wrong.poll_once())
        self.assertIn("another computer", wrong.refused)
        unknown = SimRunner(self.sp("PC2"), ok_exec, INST["pc2"], marker=(RID2, "PC2", ""))
        self.assertIsNone(unknown.poll_once())
        self.assertIn("unavailable", unknown.refused)
        self.assertEqual(self.jobs_in("PC2"), [job_id])               # nothing claimed
        right = SimRunner(self.sp("PC2"), ok_exec, INST["pc2"], marker=(RID2, "PC2", "pc2"))
        self.assertEqual(right.poll_once(), job_id)

    def test_unbound_marker_accepts_any_computer(self):
        job_id = self.submit("pc2", "x")
        sim = SimRunner(self.sp("PC2"), ok_exec, INST["pc2"], marker=(RID2, "PC2", "ANYTHING"))
        self.assertEqual(sim.poll_once(), job_id)

    def test_control_binding_ignored_without_check(self):
        self.bind("PC2")
        job_id = self.submit("pc2", "x")
        lax = SimRunner(self.sp("PC2"), ok_exec, INST["pc2"], marker=(RID2, "PC2", None))
        self.assertEqual(lax.poll_once(), job_id, "control: without the comparison any computer claims")


# ==================================================================== local store
class Store(MultiRootCase):
    def collect(self, target, root, execute=ok_exec):
        sim = SimRunner(root, execute, INST[target])
        sim.need_recovery = False
        job_id = self.cli("--target", target, "submit", "--collect", "*.log", self.exe)[1].decode().strip()
        sim.poll_once()
        st, info, err = self.wait_json(target, job_id)
        self.assertEqual(st, 0, err)
        return job_id, info

    def test_migration_from_single_root_keeps_collected_results(self):
        legacy = proto.format_ini("cli", [("root", self.share), ("root_id", RID1),
                                          ("mount_check", "none"), ("store", self.store)])
        with open(self.config, "wb") as f:
            f.write(legacy)
        sim = SimRunner(self.share, ok_exec)
        sim.need_recovery = False
        job_id = self.cli("submit", "--collect", "*.log", self.exe)[1].decode().strip()
        sim.poll_once()
        self.assertEqual(self.cli("wait", job_id, "--timeout", "5")[0], 0)
        self.assertTrue(os.path.isfile(os.path.join(self.store, job_id, "collected.ok")))
        self.write_targets(DEFAULT_TARGETS)                       # switch to targets
        st, out, _ = self.cli("--target", "pc1", "--json", "status")
        self.assertIn("results/" + job_id, json.loads(out)["entries"]["collected"])
        st, info, _ = self.wait_json("pc1", job_id)
        self.assertEqual(info["store"], os.path.join(self.store, job_id))
        st, out, _ = self.cli("--target", "pc1", "cleanup", "--apply")
        self.assertIn(b"deleted results/" + job_id.encode(), out)

    def test_target_rename_keeps_collected_results(self):
        job_id, info = self.collect("pc2", self.sp("PC2"))
        self.assertEqual(info["store"], os.path.join(self.store, "roots", RID2, job_id))
        self.write_targets((("pc1", None, RID1), ("lab-two", "PC2", RID2)))
        st, out, _ = self.cli("--target", "lab-two", "--json", "status")
        self.assertIn("results/" + job_id, json.loads(out)["entries"]["collected"])
        st, out, _ = self.cli("--target", "lab-two", "--json", "cleanup")
        self.assertEqual(json.loads(out)["would_delete"], ["results/" + job_id])

    def test_namespaces_are_disjoint(self):
        j2, _ = self.collect("pc2", self.sp("PC2"))
        j1, _ = self.collect("pc1", self.share)
        self.assertEqual(sorted(os.listdir(self.store)), sorted([j1, "roots"]))
        st, out, _ = self.cli("--target", "pc1", "--json", "cleanup", "--apply")
        self.assertEqual(json.loads(out)["deleted"], ["results/" + j1])
        self.assertTrue(os.path.isfile(os.path.join(self.store, "roots", RID2, j2, "collected.ok")))
        self.assertTrue(os.path.isdir(self.sp("PC2", "results", j2)))

    def test_reprovisioned_root_does_not_see_old_results(self):
        j2, _ = self.collect("pc2", self.sp("PC2"))
        with open(self.sp("PC2", ".w9xrunner-root"), "wb") as f:
            f.write(marker(RID9, "PC2"))
        self.write_targets((("pc2", "PC2", RID9),))
        st, out, _ = self.cli("--target", "pc2", "--json", "status")
        self.assertIn("results/" + j2, json.loads(out)["entries"]["complete"])   # not "collected"
        st, out, _ = self.cli("--target", "pc2", "--json", "cleanup", "--apply")
        self.assertEqual(json.loads(out)["deleted"], [])

    # D-035: a store override that points into another root's namespace.
    def colliding_job(self):
        """pc2's job collected into its namespace, and a pc1 result with the
        same job id (a job-id collision, forced)."""
        j2, info2 = self.collect("pc2", self.sp("PC2"))
        sim1 = SimRunner(self.share, ok_exec, INST["pc1"])
        sim1.publish(j2, {"state": "completed", "exit_code": 7}, b"pc1 output")
        return j2, info2

    def test_store_override_into_other_namespace_refused(self):
        j2, _ = self.colliding_job()
        ns2 = os.path.join(self.store, "roots", RID2)
        before = snapshot(ns2)
        st, out, err = self.cli("--target", "pc1", "--store", ns2, "--json", "wait", j2, "--timeout", "5")
        self.assertEqual(st, helpers.w9xrun.LOCAL_ERROR, err)
        self.assertIn("does not match the share's result of job " + j2, err)
        self.assertEqual(snapshot(ns2), before)
        # the right store still works for both targets
        st, info, err = self.wait_json("pc2", j2)
        self.assertEqual((st, str(info["runner_instance"])), (0, INST["pc2"]), err)
        st, info, err = self.wait_json("pc1", j2)
        self.assertEqual((st, info["exit_code"], str(info["runner_instance"])), (7, 7, INST["pc1"]), err)
        self.assertEqual(info["store"], os.path.join(self.store, j2))

    def test_control_without_store_check_returns_other_roots_result(self):
        j2, _ = self.colliding_job()
        ns2 = os.path.join(self.store, "roots", RID2)
        with mock.patch.object(helpers.w9xrun, "check_collected", lambda *a: None):
            st, out, err = self.cli("--target", "pc1", "--store", ns2, "--json", "wait", j2, "--timeout", "5")
        info = json.loads(out)
        # pc1's job (exit code 7) would be reported with pc2's result
        self.assertEqual((st, info["exit_code"], str(info["runner_instance"])), (0, 0, INST["pc2"]))

    def test_store_copy_reused_when_identical(self):
        j2, info = self.collect("pc2", self.sp("PC2"))
        ns2 = os.path.join(self.store, "roots", RID2)
        before = snapshot(ns2)
        st, again, err = self.wait_json("pc2", j2)
        self.assertEqual(st, 0, err)
        self.assertEqual(again, info)
        self.assertEqual(snapshot(ns2), before)

    def test_incomplete_store_copy_refused(self):
        j2, _ = self.collect("pc2", self.sp("PC2"))
        os.unlink(os.path.join(self.store, "roots", RID2, j2, "result.ini"))
        st, _, err = self.wait_json("pc2", j2)
        self.assertEqual(st, helpers.w9xrun.LOCAL_ERROR)
        self.assertIn("local copy missing: result.ini", err)

    # Identical result.ini files do not imply identical artifacts: result.ini
    # covers stdout, stderr and files/ by size and CRC-32 only, and job/ not at all.
    def assert_refused_with_same_result_ini(self, j2, reason):
        ns2 = os.path.join(self.store, "roots", RID2)
        with open(self.sp("PC2", "results", j2, "result.ini"), "rb") as f:
            shared = f.read()
        with open(os.path.join(ns2, j2, "result.ini"), "rb") as f:
            self.assertEqual(f.read(), shared)          # a result.ini-only check would accept
        before = snapshot(ns2), snapshot(self.sp("PC2"))
        st, _, err = self.wait_json("pc2", j2)
        self.assertEqual(st, helpers.w9xrun.LOCAL_ERROR, err)
        self.assertIn(reason, err)
        self.assertEqual((snapshot(ns2), snapshot(self.sp("PC2"))), before)

    def test_same_result_ini_crc_collision_in_stdout_refused(self):
        j2, _ = self.collect("pc2", self.sp("PC2"),
                             lambda job: dict(ok_exec(job), stdout=b"remote program output\r\n"))
        out = self.sp("PC2", "results", j2, "stdout.txt")
        with open(out, "rb") as f:
            data = f.read()
        forged = self.crc_twin(data)                     # same size and CRC-32, other bytes
        self.assertEqual((len(forged), proto.crc32(forged)), (len(data), proto.crc32(data)))
        with open(out, "wb") as f:
            f.write(forged)
        self.assert_refused_with_same_result_ini(j2, "verification failed: stdout.txt")

    def test_same_result_ini_different_returned_input_refused(self):
        j2, _ = self.collect("pc2", self.sp("PC2"))
        with open(self.sp("PC2", "results", j2, "job", "T.EXE"), "wb") as f:
            f.write(b"MX")
        self.assert_refused_with_same_result_ini(j2, "verification failed: job/T.EXE")

    def test_same_result_ini_extra_share_file_refused(self):
        j2, _ = self.collect("pc2", self.sp("PC2"))
        with open(self.sp("PC2", "results", j2, "files", "extra.log"), "wb") as f:
            f.write(b"x")
        self.assert_refused_with_same_result_ini(j2, "share content differs from the collected copy")

    def test_changed_store_copy_refused(self):
        j2, _ = self.collect("pc2", self.sp("PC2"))
        with open(os.path.join(self.store, "roots", RID2, j2, "files", "r.log"), "wb") as f:
            f.write(b"LOG")
        self.assert_refused_with_same_result_ini(j2, "verification failed: files/r.log")

    @staticmethod
    def crc_twin(data):
        """Other bytes with the same length and CRC-32. CRC-32 is affine over
        GF(2): flip bit 0 of byte 0, then XOR bytes 1-4 with a mask solved
        (32x32 linear system) to restore the CRC."""
        import zlib
        base = bytearray(data)
        base[0] ^= 1

        def crc_with(mask):
            b = bytearray(base)
            for k in range(4):
                b[1 + k] ^= (mask >> (8 * k)) & 0xFF
            return zlib.crc32(bytes(b)), bytes(b)

        def reduce(v, m, basis):
            for bv, bm in basis:             # descending, distinct leading bits
                if v ^ bv < v:
                    v, m = v ^ bv, m ^ bm
            return v, m

        c0 = crc_with(0)[0]
        basis = []
        for j in range(32):
            v, m = reduce(crc_with(1 << j)[0] ^ c0, 1 << j, basis)
            if v:
                basis = sorted(basis + [(v, m)], reverse=True)
        rest, mask = reduce(c0 ^ zlib.crc32(data), 0, basis)
        assert rest == 0
        return crc_with(mask)[1]


if __name__ == "__main__":
    unittest.main()
