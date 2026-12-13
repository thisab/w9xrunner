"""Protocol module: shared vectors, heartbeat, exit codes, C interoperability."""
import os
import subprocess
import tempfile
import unittest

import helpers
from helpers import proto, read_vectors


def text(b):
    return b.decode("latin-1")


class Vectors(unittest.TestCase):
    def test_names(self):
        fn = {"jobid": proto.valid_job_id, "file": proto.valid_file_name,
              "pattern": proto.valid_pattern, "rootid": proto.valid_root_id, "arg": proto.valid_arg,
              "rootdir": proto.valid_root_dir, "computer": proto.valid_computer_name}
        rows = read_vectors("names.txt")
        self.assertGreater(len(rows), 100)
        kinds = {text(k) for _, (k, _, _) in rows}
        self.assertTrue({"rootdir", "computer"} <= kinds)
        for n, (kind, expect, value) in rows:
            got = "\0" not in text(value) and fn[text(kind)](text(value))
            self.assertEqual(got, expect == b"1", "names.txt:%d %r" % (n, value))

    def test_match(self):
        for n, (expect, pat, name) in read_vectors("match.txt"):
            self.assertEqual(proto.match(text(pat), text(name)), expect == b"1", "match.txt:%d" % n)

    def test_cmdline(self):
        for n, f in read_vectors("cmdline.txt"):
            got = proto.build_cmdline("C:\\W\\run\\T.EXE", [text(a) for a in f[2:]])
            if f[0] == b"ok":
                self.assertEqual(got, text(f[1]), "cmdline.txt:%d" % n)
                # the CLI's length estimate from max_exe_path agrees with the real length
                self.assertEqual(proto.cmdline_length(len('"C:\\W\\run\\"'), "T.EXE",
                                                      [text(a) for a in f[2:]]), len(got))
            else:
                self.assertIsNone(got, "cmdline.txt:%d" % n)

    def test_ini(self):
        for n, (expect, nsec, nkeys, content) in read_vectors("ini.txt"):
            if expect == b"ok":
                s = proto.parse_ini(content)
                self.assertEqual(len(s), int(nsec), "ini.txt:%d" % n)
                self.assertEqual(sum(len(v) for v in s.values()), int(nkeys), "ini.txt:%d" % n)
            else:
                with self.assertRaises(proto.ProtocolError, msg="ini.txt:%d" % n):
                    proto.parse_ini(content)

    def test_job(self):
        for n, (expect, dirid, content) in read_vectors("job.txt"):
            if expect == b"ok":
                proto.parse_job(content, text(dirid))
            else:
                with self.assertRaises(proto.ProtocolError, msg="job.txt:%d" % n):
                    proto.parse_job(content, text(dirid))

    def test_marker(self):
        rows = read_vectors("marker.txt")
        self.assertGreaterEqual(len(rows), 30)
        for n, (expect, root_dir, computer, content) in rows:
            comp = None if computer == b"*" else text(computer)
            if expect == b"ok":
                proto.check_marker(content, helpers.ROOT_ID, text(root_dir), comp)
            else:
                with self.assertRaises(proto.MarkerError, msg="marker.txt:%d" % n):
                    proto.check_marker(content, helpers.ROOT_ID, text(root_dir), comp)

    def test_max_exe_path_worked_example(self):
        # PROTOCOL 6 / D-026: the documented example, byte for byte
        local, job_id, args = "C:\\W9XRUNNER", "20261206-031522-7f3a9c1e", ["-q", "a b", ""]
        max_exe_path = len(local) + len("\\work\\") + 24 + len("\\run\\") + 2
        self.assertEqual(max_exe_path, 49)
        line = proto.build_cmdline(local + "\\work\\" + job_id + "\\run\\TEST.EXE", args)
        self.assertEqual(line, '"C:\\W9XRUNNER\\work\\20261206-031522-7f3a9c1e\\run\\TEST.EXE" -q "a b" ""')
        self.assertEqual(len(line), 69)
        self.assertEqual(proto.cmdline_length(max_exe_path, "TEST.EXE", args), 69)

    def test_format_job_roundtrip(self):
        data = proto.format_job("20261206-031522-7f3a9c1e", "T.EXE", ["-q", "a b", ""], 60,
                                [("T.EXE", 10, 0xDEADBEEF), ("in.dat", 0, 0)], ["*.log"])
        job = proto.parse_job(data, "20261206-031522-7f3a9c1e")
        self.assertEqual(job["args"], ["-q", "a b", ""])
        self.assertEqual(job["files"][0], ("T.EXE", 10, 0xDEADBEEF))
        for bad in ([("T.EXE", 1, 0), ("t.exe", 1, 0)], [("T.EXE", 1, 0), ("JOB.INI", 1, 0)],
                    [("T.EXE", 16 * 1024 * 1024 + 1, 0)]):
            with self.assertRaises(proto.ProtocolError):
                proto.format_job("20261206-031522-7f3a9c1e", "T.EXE", [], 60, bad, [])


class Heartbeat(unittest.TestCase):
    def test_roundtrip_and_tamper(self):
        hb = proto.format_heartbeat("0badcafe", 4294967295, "busy", "20261206-031522-7f3a9c1e")
        self.assertEqual(len(hb), 512)
        self.assertEqual(proto.parse_heartbeat(hb)["seq"], "4294967295")
        for i in (0, 40, 300, 495, 500, 510):
            bad = bytearray(hb)
            bad[i] ^= 0x01
            with self.assertRaises(proto.ProtocolError, msg="byte %d" % i):
                proto.parse_heartbeat(bytes(bad))

    def test_torn_and_mixed_reads(self):
        old = proto.format_heartbeat("0badcafe", 7, "idle")
        new = proto.format_heartbeat("0badcafe", 8, "busy", "20261206-031522-7f3a9c1e")
        for cut in (1, 16, 100, 256, 496, 511):
            with self.assertRaises(proto.ProtocolError, msg="torn at %d" % cut):
                proto.parse_heartbeat(new[:cut])
            mixed = new[:cut] + old[cut:]
            if mixed not in (old, new):
                with self.assertRaises(proto.ProtocolError, msg="mixed at %d" % cut):
                    proto.parse_heartbeat(mixed)

    def test_other_major_version(self):
        hb = proto.format_heartbeat("0badcafe", 1, "idle").replace(b"protocol=1.0", b"protocol=2.0")
        body = hb[:496]
        hb = body + b"crc32=%08x\r\n" % proto.crc32(body)
        with self.assertRaises(proto.VersionError):
            proto.parse_heartbeat(hb)


class ExitCodes(unittest.TestCase):
    def test_mapping(self):
        cases = [(0, 0), (1, 1), (99, 99), (100, 100), (255, 100), (256, 100),
                 (0xC0000005, 100), (0xFFFFFFFF, 100)]
        for code, status in cases:
            self.assertEqual(proto.local_exit_status("completed", code), status, code)
        self.assertEqual(proto.local_exit_status("failed_to_start", None), 101)
        self.assertEqual(proto.local_exit_status("timed_out", None), 102)
        self.assertEqual(proto.local_exit_status("interrupted", None), 103)
        self.assertEqual(proto.local_exit_status("infrastructure_error", None), 104)
        self.assertEqual(proto.local_exit_status("rejected", None), 104)

    def test_forms(self):
        f = proto.exit_code_forms(0xC0000005)
        self.assertEqual(f, {"exit_code": 3221225477, "exit_code_hex": "0xC0000005",
                             "exit_code_signed": -1073741819})
        self.assertEqual(proto.exit_code_forms(3)["exit_code_signed"], 3)


@unittest.skipUnless(os.environ.get("W9X_TEST_CORE"), "set W9X_TEST_CORE to the C test binary")
class CInterop(unittest.TestCase):
    """The C formatter's output must parse with the Python reader."""

    def test_c_outputs_parse(self):
        with tempfile.TemporaryDirectory() as d:
            subprocess.run([os.environ["W9X_TEST_CORE"], "--emit", d], check=True)
            with open(os.path.join(d, "runner.ini"), "rb") as f:
                hb = f.read()
            self.assertEqual(len(hb), 512)
            s = proto.parse_heartbeat(hb)
            self.assertEqual((s["instance"], s["seq"], s["state"]), ("0badcafe", "7", "idle"))
            py = proto.format_heartbeat("0badcafe", 7, "idle", "", 45, "2026-12-06T03:15:22", "")
            self.assertEqual(hb, py, "C and Python heartbeat encodings differ")
            with open(os.path.join(d, "result.ini"), "rb") as f:
                r = proto.parse_result(f.read(), "20261206-031522-7f3a9c1e")
            self.assertEqual((r["state"], r["exit_code"], r["exec_ms"]), ("completed", 3, "3456"))
            self.assertEqual(r["deploy_ms"], "12")
            self.assertEqual(r["collect_ms"], "")


if __name__ == "__main__":
    unittest.main()
