"""End-to-end CLI tests against the simulated runner in temporary trees."""
import errno
import json
import os
import time
import unittest
from unittest import mock

import helpers
from helpers import RootCase, proto, w9xrun
from simrunner import SimRunner


def ok_exec(job):
    return {"state": "completed", "exit_code": 0, "stdout": b"hello\r\n", "stderr": b"warn\r\n",
            "files": {"out.log": b"log data", "skip.bin": b"not collected"}}


class Submit(RootCase):
    def test_publication_layout(self):
        exe = self.local_file("T.EXE", b"MZ fake exe")
        dat = self.local_file("input.dat", b"\x00\x01data")
        st, out, err = self.cli("submit", "--timeout", "30", "--file", dat, "--collect", "*.log",
                                exe, "--", "-q", "a b", "")
        self.assertEqual(st, 0, err)
        job_id = out.decode().strip()
        self.assertTrue(proto.valid_job_id(job_id))
        jd = self.rpath("jobs", job_id)
        self.assertEqual(sorted(os.listdir(jd)), ["T.EXE", "input.dat", "job.ini"])
        with open(os.path.join(jd, "job.ini"), "rb") as f:
            raw = f.read()
        self.assertIn(b"\r\n", raw)
        job = proto.parse_job(raw, job_id)
        self.assertEqual(job["args"], ["-q", "a b", ""])
        self.assertEqual(job["timeout_s"], 30)
        self.assertEqual(job["collect"], ["*.log"])
        self.assertEqual(job["files"][1], ("input.dat", 6, proto.crc32(b"\x00\x01data")))

    def test_usage_errors_write_nothing(self):
        exe = self.local_file("T.EXE", b"MZ")
        cases = [
            ("submit", exe, "-q"),                                  # argument without '--'
            ("submit", exe, "--", 'a"b'),                           # quote in argument
            ("submit", exe, "--", "a b\\"),                         # trailing backslash, quoted
            ("submit", "--collect", "../x", exe),
            ("submit", "--timeout", "0", exe),
            ("submit", "--timeout", "86401", exe),
            ("submit", "--file", self.local_file("t.exe", b"x"), exe),   # case collision
            ("submit", self.local_file("CON.EXE", b"MZ")),
            ("submit", self.local_file("a b.exe", b"MZ")),
            ("submit", "--file", os.path.join(self.base, "missing"), exe),
            ("submit", self.work),                                  # a directory
            ("status", "--", "x"),
            ("wait", "not-an-id"),
            ("frobnicate",),
            (),
        ]
        for argv in cases:
            st, out, err = self.cli(*argv)
            self.assertEqual(st, 105, (argv, err))
            self.assertEqual(os.listdir(self.rpath("jobs")), [], argv)

    def test_too_many_args_and_cmdline_limit(self):
        exe = self.local_file("T.EXE", b"MZ")
        st, _, _ = self.cli("submit", exe, "--", *(["x"] * 33))
        self.assertEqual(st, 105)
        SimRunner(self.root).heartbeat()            # max_exe_path=45 advertised
        st, _, err = self.cli("submit", exe, "--", "A" * 255, "B" * 255, "C" * 255, "D" * 255)
        self.assertEqual(st, 105)
        self.assertIn("command line", err)
        self.assertEqual(os.listdir(self.rpath("jobs")), [])

    def test_runner_with_other_major_version_refused(self):
        exe = self.local_file("T.EXE", b"MZ")
        hb = proto.format_heartbeat("0badcafe", 1, "idle").replace(b"protocol=1.0", b"protocol=2.0")
        with open(self.rpath("runner.ini"), "wb") as f:
            f.write(hb[:496] + b"crc32=%08x\r\n" % proto.crc32(hb[:496]))
        st, _, err = self.cli("submit", exe)
        self.assertEqual(st, 105)
        self.assertIn("protocol", err)

    def test_enospc_leaves_unpublished_submission(self):
        exe = self.local_file("T.EXE", b"MZ" * 1000)
        real = os.write

        def full(fd, data):
            raise OSError(errno.ENOSPC, "No space left on device")
        with mock.patch("os.write", full):
            st, _, err = self.cli("submit", exe)
        self.assertEqual(st, 105)
        self.assertIn("No space", err)
        (job_id,) = os.listdir(self.rpath("jobs"))
        self.assertNotIn("job.ini", os.listdir(self.rpath("jobs", job_id)))
        sim = SimRunner(self.root)
        self.assertIsNone(sim.poll_once())          # unpublished jobs are ignored
        self.assertEqual(sim.executed, [])
        self.assertIs(os.write, real)

    def test_fsync_unsupported_is_tolerated(self):
        exe = self.local_file("T.EXE", b"MZ")
        with mock.patch("os.fsync", side_effect=OSError(errno.EINVAL, "Invalid argument")):
            st, _, err = self.cli("submit", exe)
        self.assertEqual(st, 0, err)
        with mock.patch("os.fsync", side_effect=OSError(errno.EIO, "Input/output error")):
            st, _, err = self.cli("submit", exe)
        self.assertEqual(st, 105)


class RunAndWait(RootCase):
    def setUp(self):
        super().setUp()
        self.results = {}
        self.sim = SimRunner(self.root, self.execute)
        self.sim.start()

    def tearDown(self):
        self.sim.stop()
        super().tearDown()

    def execute(self, job):
        f = self.results.get(job["args"][0] if job["args"] else "", ok_exec)
        return f(job)

    def test_run_success_prints_outputs(self):
        exe = self.local_file("T.EXE", b"MZ")
        st, out, err = self.cli("run", "--collect", "*.log", exe)
        self.assertEqual(st, 0, err)
        self.assertEqual(out, b"hello\r\n")
        self.assertIn("warn", err)
        self.assertIn("completed, exit code 0 (0x00000000)", err)
        (job_id,) = os.listdir(self.store)
        final = os.path.join(self.store, job_id)
        with open(os.path.join(final, "files", "out.log"), "rb") as f:
            self.assertEqual(f.read(), b"log data")
        self.assertFalse(os.path.exists(os.path.join(final, "files", "skip.bin")))
        self.assertTrue(os.path.isfile(os.path.join(final, "collected.ok")))
        self.assertTrue(os.path.isfile(os.path.join(final, "job", "T.EXE")))
        self.assertEqual(self.sim.executed, [job_id])

    def test_exit_code_mapping_and_json(self):
        codes = {"a": 7, "b": 99, "c": 100, "d": 256, "e": 0xC0000005}
        for arg, code in codes.items():
            self.results[arg] = lambda job, c=code: {"state": "completed", "exit_code": c}
        exe = self.local_file("T.EXE", b"MZ")
        for arg, code in codes.items():
            st, out, err = self.cli("--json", "run", exe, "--", arg)
            info = json.loads(out)
            self.assertEqual(st, code if code <= 99 else 100)
            self.assertEqual(info["exit_code"], code)
            self.assertEqual(info["local_exit_status"], st)
            self.assertEqual(info["exit_code_hex"], "0x%08X" % code)
        self.assertEqual(info["exit_code_signed"], -1073741819)

    def test_states(self):
        for arg, state, status in (("t", "timed_out", 102), ("f", "failed_to_start", 101),
                                   ("i", "infrastructure_error", 104)):
            self.results[arg] = lambda job, s=state: {"state": s, "error_stage": "x",
                                                      "error_detail": "simulated"}
        exe = self.local_file("T.EXE", b"MZ")
        for arg, state, status in (("t", "timed_out", 102), ("f", "failed_to_start", 101),
                                   ("i", "infrastructure_error", 104)):
            st, out, err = self.cli("--json", "run", exe, "--", arg)
            info = json.loads(out)
            self.assertEqual((st, info["state"], info["exit_code"]), (status, state, None), err)

    def test_rejected_by_runner(self):
        exe = self.local_file("T.EXE", b"MZ")
        st, out, _ = self.cli("submit", exe)
        job_id = out.decode().strip()
        self.sim.stop()
        # corrupt an input after publication: the runner must reject, not execute
        with open(self.rpath("jobs", job_id, "T.EXE"), "wb") as f:
            f.write(b"MZ tampered")
        self.sim.poll_once()
        st, out, err = self.cli("--json", "wait", job_id, "--timeout", "5")
        info = json.loads(out)
        self.assertEqual((st, info["state"]), (104, "rejected"))
        self.assertIn("crc32", info["error_detail"])
        self.assertEqual(self.sim.executed, [])


class Waiting(RootCase):
    def test_wait_timeout_and_unknown(self):
        exe = self.local_file("T.EXE", b"MZ")
        st, out, _ = self.cli("submit", exe)
        job_id = out.decode().strip()
        t0 = time.monotonic()
        st, _, err = self.cli("wait", job_id, "--timeout", "0.3")
        self.assertEqual(st, 106)
        self.assertLess(time.monotonic() - t0, 5)
        self.assertIn("heartbeat is missing", err)
        self.assertTrue(os.path.isfile(self.rpath("jobs", job_id, "job.ini")))   # untouched
        st, _, err = self.cli("wait", "20200101-000000-00000000", "--timeout", "5")
        self.assertEqual(st, 105)
        self.assertIn("not found", err)

    def test_partial_result_not_collected(self):
        job_id = "20261206-000000-0000abcd"
        os.makedirs(self.rpath("results", job_id, "files"))
        with open(self.rpath("results", job_id, "result.tmp"), "wb") as f:
            f.write(b"[result]\r\nstate=completed\r\n")
        st, _, _ = self.cli("wait", job_id, "--timeout", "0.2")
        self.assertEqual(st, 106)
        self.assertEqual(os.listdir(self.store) if os.path.isdir(self.store) else [], [])

    def test_corrupted_result_detected(self):
        sim = SimRunner(self.root)
        exe = self.local_file("T.EXE", b"MZ")
        st, out, _ = self.cli("submit", exe)
        job_id = out.decode().strip()
        sim.poll_once()
        with open(self.rpath("results", job_id, "stdout.txt"), "wb") as f:
            f.write(b"tampered")
        st, _, err = self.cli("wait", job_id, "--timeout", "2")
        self.assertEqual(st, 105)
        self.assertIn("does not match", err)
        self.assertFalse(any(not n.startswith(".") for n in os.listdir(self.store)))

    def test_changed_input_of_completed_job_detected(self):
        sim = SimRunner(self.root)
        exe = self.local_file("T.EXE", b"MZ")
        job_id = self.cli("submit", exe)[1].decode().strip()
        sim.poll_once()
        with open(self.rpath("results", job_id, "job", "T.EXE"), "wb") as f:
            f.write(b"XX")
        st, _, err = self.cli("wait", job_id, "--timeout", "2")
        self.assertEqual(st, 105)
        self.assertIn("job/T.EXE", err)

    def test_read_error_during_collection(self):
        sim = SimRunner(self.root)
        exe = self.local_file("T.EXE", b"MZ")
        st, out, _ = self.cli("submit", exe)
        job_id = out.decode().strip()
        sim.poll_once()
        real = os.read
        calls = {"n": 0}

        def flaky(fd, n):
            calls["n"] += 1
            if calls["n"] == 3:
                raise OSError(errno.EIO, "Input/output error")
            return real(fd, n)
        with mock.patch("os.read", flaky):
            st, _, err = self.cli("wait", job_id, "--timeout", "2")
        self.assertEqual(st, 105)
        self.assertTrue(os.path.isfile(self.rpath("results", job_id, "result.ini")))   # kept
        st, _, err = self.cli("wait", job_id, "--timeout", "2")      # retry succeeds
        self.assertEqual(st, 0, err)

    def test_marker_disappears(self):
        exe = self.local_file("T.EXE", b"MZ")
        os.rename(self.rpath(".w9xrunner-root"), os.path.join(self.base, "marker.bak"))
        st, _, err = self.cli("submit", exe)
        self.assertEqual(st, 105)
        self.assertIn("not a W9xRunner root", err)
        os.rename(os.path.join(self.base, "marker.bak"), self.rpath(".w9xrunner-root"))


class Recovery(RootCase):
    def submit(self):
        exe = self.local_file("T.EXE", b"MZ")
        st, out, _ = self.cli("submit", exe)
        return out.decode().strip()

    def test_crash_after_claim_is_interrupted_never_rerun(self):
        job_id = self.submit()
        sim = SimRunner(self.root)
        sim.need_recovery = False
        sim.crash_after = "claim"
        with self.assertRaises(SystemExit):
            sim.poll_once()
        self.assertTrue(os.path.isdir(self.rpath("running", job_id)))
        restarted = SimRunner(self.root, instance="2222aaaa")
        restarted.poll_once()
        self.assertEqual(restarted.executed, [])
        st, out, _ = self.cli("--json", "wait", job_id, "--timeout", "2")
        self.assertEqual((st, json.loads(out)["state"]), (103, "interrupted"))
        restarted.poll_once()
        self.assertEqual(restarted.executed, [])

    def test_crash_during_publication(self):
        job_id = self.submit()
        sim = SimRunner(self.root)
        sim.crash_after = "publish_partial"
        with self.assertRaises(SystemExit):
            sim.poll_once()
        self.assertEqual(sim.executed, [job_id])
        st, _, _ = self.cli("wait", job_id, "--timeout", "0.2")      # incomplete: not collected
        self.assertEqual(st, 106)
        restarted = SimRunner(self.root, instance="2222aaaa")
        restarted.poll_once()
        st, out, _ = self.cli("--json", "wait", job_id, "--timeout", "2")
        self.assertEqual((st, json.loads(out)["state"]), (103, "interrupted"))
        self.assertEqual(restarted.executed, [])


class Status(RootCase):
    def test_status_lists_and_liveness(self):
        sim = SimRunner(self.root)
        exe = self.local_file("T.EXE", b"MZ")
        ids = [self.cli("submit", exe)[1].decode().strip() for _ in range(2)]
        sim.need_recovery = False
        sim.poll_once()                         # first job done
        os.mkdir(self.rpath("jobs", "garbage"))
        os.mkdir(self.rpath("jobs", "20261206-000000-0000dead"))     # unpublished
        sim.start(interval=0.05)
        try:
            st, out, err = self.cli("--json", "status")
        finally:
            sim.stop()
        self.assertEqual(st, 0, err)
        s = json.loads(out)
        self.assertEqual(s["runner"]["liveness"], "alive")
        e = s["entries"]
        self.assertIn("jobs/garbage", e["unknown"])
        self.assertIn("jobs/20261206-000000-0000dead", e["unpublished"])
        self.assertIn("results/" + ids[0], e["complete"])

    def test_stale_and_unreadable(self):
        SimRunner(self.root).heartbeat()
        w9xrun.HeartbeatWatch.STALE_S = 0.2
        try:
            st, out, _ = self.cli("--json", "status")
            self.assertEqual(json.loads(out)["runner"]["liveness"], "stale")
            with open(self.rpath("runner.ini"), "r+b") as f:     # torn write
                f.seek(100)
                f.write(b"XXXX")
            st, out, _ = self.cli("--json", "status")
            self.assertEqual(json.loads(out)["runner"]["liveness"], "unreadable")
        finally:
            w9xrun.HeartbeatWatch.STALE_S = 3 * proto.HEARTBEAT_MS / 1000 + 2


class Cleanup(RootCase):
    def finished_job(self, collect=True):
        sim = SimRunner(self.root, ok_exec)
        sim.need_recovery = False
        exe = self.local_file("T.EXE", b"MZ")
        job_id = self.cli("submit", "--collect", "*.log", exe)[1].decode().strip()
        sim.poll_once()
        if collect:
            self.assertEqual(self.cli("wait", job_id, "--timeout", "2")[0], 0)
        return job_id

    def test_dry_run_then_apply(self):
        job_id = self.finished_job()
        st, out, _ = self.cli("cleanup")
        self.assertEqual(st, 0)
        self.assertIn(b"would delete results/" + job_id.encode(), out)
        self.assertTrue(os.path.isdir(self.rpath("results", job_id)))
        st, out, _ = self.cli("cleanup", "--apply")
        self.assertIn(b"deleted results/" + job_id.encode(), out)
        self.assertFalse(os.path.exists(self.rpath("results", job_id)))
        self.assertEqual(sorted(os.listdir(self.root)),
                         [".w9xrunner-root", "jobs", "results", "runner.ini", "running"])
        self.assertTrue(os.path.isfile(os.path.join(self.store, job_id, "files", "out.log")))

    def test_refuses_uncollected_incomplete_unexpected(self):
        uncollected = self.finished_job(collect=False)
        extra = self.finished_job()
        with open(self.rpath("results", extra, "files", "planted.txt"), "wb") as f:
            f.write(b"x")
        tampered = self.finished_job()
        with open(self.rpath("results", tampered, "job", "T.EXE"), "wb") as f:
            f.write(b"MZ")                     # same size, same content: still verified
        changed = self.finished_job()
        with open(self.rpath("results", changed, "stdout.txt"), "wb") as f:
            f.write(b"HELLO\r\n")
        linked = self.finished_job()
        os.symlink(self.sentinel, self.rpath("results", linked, "files", "link"))
        nested = self.finished_job()
        os.mkdir(self.rpath("results", nested, "files", "sub"))
        incomplete = "20261206-000000-00000bad"
        os.makedirs(self.rpath("results", incomplete))
        unknown = self.rpath("results", "notes")
        os.mkdir(unknown)
        running = "20261206-000000-0000beef"
        os.mkdir(self.rpath("running", running))
        st, out, _ = self.cli("--json", "cleanup", "--apply")
        rep = json.loads(out)
        self.assertEqual(rep["deleted"], ["results/" + tampered])
        kept = {k["entry"] for k in rep["kept"]}
        for j in (uncollected, extra, changed, linked, nested, incomplete):
            self.assertIn("results/" + j, kept)
            self.assertTrue(os.path.isdir(self.rpath("results", j)))
        self.assertTrue(os.path.isdir(unknown))
        self.assertTrue(os.path.isdir(self.rpath("running", running)))

    def test_abandoned_submissions(self):
        old = time.time() - 7200
        def make(name, files, age=old, ini=False):
            d = self.rpath("jobs", name)
            os.mkdir(d)
            for f in files + (["job.ini"] if ini else []):
                with open(os.path.join(d, f), "wb") as fh:
                    fh.write(b"x")
                os.utime(os.path.join(d, f), (age, age))
            os.utime(d, (age, age))
        make("20261206-000000-00000001", ["T.EXE", "job.tmp"])            # abandoned
        make("20261206-000000-00000002", ["T.EXE"], age=time.time())      # too young
        make("20261206-000000-00000003", ["T.EXE"], ini=True)             # published
        make("20261206-000000-00000004", ["T.EXE", "bad name"])           # unexpected
        make("not-a-job", ["T.EXE"])
        st, out, _ = self.cli("--json", "cleanup", "--apply")
        rep = json.loads(out)
        self.assertEqual(rep["deleted"], ["jobs/20261206-000000-00000001"])
        self.assertEqual(sorted(os.listdir(self.rpath("jobs"))),
                         ["20261206-000000-00000002", "20261206-000000-00000003",
                          "20261206-000000-00000004", "not-a-job"])


class Containment(RootCase):
    def test_root_symlink_and_mount_check(self):
        link = os.path.join(self.base, "rootlink")
        os.symlink(self.root, link)
        exe = self.local_file("T.EXE", b"MZ")
        st, _, err = self.cli("--root", link, "submit", exe)
        self.assertEqual(st, 105)
        self.assertIn("symbolic links", err)
        st, _, err = self.cli("--mount-check", "cifs", "submit", exe)
        self.assertEqual(st, 105)
        self.assertIn("not a cifs", err)
        st, _, err = self.cli("--mount-check", "gvfs", "submit", exe)
        self.assertEqual(st, 105)
        self.assertIn("GVFS", err)
        self.assertEqual(os.listdir(self.rpath("jobs")), [])

    def test_hostile_result_names_ignored(self):
        sim = SimRunner(self.root)
        exe = self.local_file("T.EXE", b"MZ")
        job_id = self.cli("submit", exe)[1].decode().strip()
        sim.poll_once()
        # a hostile result.ini naming a traversal path is rejected before any copy
        p = self.rpath("results", job_id, "result.ini")
        with open(p, "rb") as f:
            raw = f.read()
        raw = raw.replace(b"collected_count=0", b"collected_count=1\r\ncollected1=../../sentinel/x"
                          b"\r\ncollected1_size=1\r\ncollected1_crc32=00000000")
        with open(p, "wb") as f:
            f.write(raw)
        st, _, err = self.cli("wait", job_id, "--timeout", "2")
        self.assertEqual(st, 105)
        self.assertIn("invalid collected file name", err)


if __name__ == "__main__":
    unittest.main()
