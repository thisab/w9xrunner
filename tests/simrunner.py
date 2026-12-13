"""Simulated runner: a Python test double of the runner side of PROTOCOL.md
sections 8-11, operating on a temporary root. "Execution" calls a Python
function instead of starting a process. Used only by the host tests."""
import os
import threading
import time

import proto


class SimRunner:
    def __init__(self, root, execute=None, instance="5151ab1e", marker=None):
        """marker: optional (root_id, root_dir, computer). If given, every poll
        first checks the root marker like the runner's check_root (PROTOCOL 3,
        proto.check_marker) and claims nothing when it fails."""
        self.root = root
        self.marker = marker
        self.refused = None         # last marker failure, if any
        self.execute = execute or (lambda job: {"state": "completed", "exit_code": 0})
        self.instance = instance
        self.seq = 0
        self.executed = []          # job ids actually executed
        self.need_recovery = True
        self.crash_after = None     # "claim" or "publish_partial": simulate a crash
        self._stop = threading.Event()
        self._thread = None

    # -------------------------------------------------------------- helpers
    def p(self, *parts):
        return os.path.join(self.root, *parts)

    def heartbeat(self, state="idle", job_id=""):
        self.seq = (self.seq + 1) & 0xFFFFFFFF
        data = proto.format_heartbeat(self.instance, self.seq, state, job_id)
        mode = "r+b" if os.path.exists(self.p("runner.ini")) else "wb"
        with open(self.p("runner.ini"), mode) as f:      # in place, like the runner
            f.write(data)

    # -------------------------------------------------------------- protocol
    def publish(self, job_id, result, stdout=b"", stderr=b"", files=None):
        res = self.p("results", job_id)
        os.makedirs(os.path.join(res, "files"), exist_ok=True)
        for name, data in (("stdout.txt", stdout), ("stderr.txt", stderr)):
            with open(os.path.join(res, name), "wb") as f:
                f.write(data)
        collected = []
        for name, data in (files or {}).items():
            with open(os.path.join(res, "files", name), "wb") as f:
                f.write(data)
            collected.append((name, len(data), proto.crc32(data)))
        if os.path.isdir(self.p("running", job_id)):
            os.rename(self.p("running", job_id), os.path.join(res, "job"))
        if self.crash_after == "publish_partial":
            raise SystemExit("simulated crash during publication")
        items = [("protocol", proto.PROTOCOL), ("runner_version", proto.VERSION),
                 ("runner_instance", self.instance), ("job_id", job_id),
                 ("state", result["state"]),
                 ("exit_code", result.get("exit_code", "") if result["state"] == "completed" else ""),
                 ("timed_out", 1 if result["state"] == "timed_out" else 0),
                 ("error_stage", result.get("error_stage", "")), ("error_code", ""),
                 ("error_detail", result.get("error_detail", "")),
                 ("timing_source", "qpc"), ("timer_hz", 1193182), ("deploy_ms", 5),
                 ("exec_ms", 42), ("exec_ticks", 50113), ("exec_end_uncertainty_ms", 0),
                 ("collect_ms", 3), ("total_ms", 50), ("start_local", "2026-12-06T00:00:00"),
                 ("end_local", "2026-12-06T00:00:01"),
                 ("stdout_size", len(stdout)), ("stdout_crc32", "%08x" % proto.crc32(stdout)),
                 ("stdout_truncated", 0),
                 ("stderr_size", len(stderr)), ("stderr_crc32", "%08x" % proto.crc32(stderr)),
                 ("stderr_truncated", 0), ("collected_count", len(collected))]
        for i, (n, s, c) in enumerate(collected, 1):
            items += [("collected%d" % i, n), ("collected%d_size" % i, s),
                      ("collected%d_crc32" % i, "%08x" % c)]
        items += [("collect_truncated", 0), ("collect_skipped", 0)]
        with open(os.path.join(res, "result.tmp"), "wb") as f:
            f.write(proto.format_ini("result", items))
        os.rename(os.path.join(res, "result.tmp"), os.path.join(res, "result.ini"))

    def recover(self):
        for job_id in sorted(os.listdir(self.p("running"))):
            if proto.valid_job_id(job_id):
                self.publish(job_id, {"state": "interrupted", "error_stage": "recover",
                                      "error_detail": "found unfinished"})
        for job_id in sorted(os.listdir(self.p("results"))):
            if proto.valid_job_id(job_id) and not os.path.exists(self.p("results", job_id, "result.ini")):
                self.publish(job_id, {"state": "interrupted", "error_stage": "recover",
                                      "error_detail": "found unfinished"})
        self.need_recovery = False

    def poll_once(self):
        """Returns the processed job id or None."""
        if self.marker is not None:
            root_id, root_dir, computer = self.marker
            try:
                with open(self.p(".w9xrunner-root"), "rb") as f:
                    proto.check_marker(f.read(), root_id, root_dir, computer)
            except (OSError, proto.ProtocolError) as e:
                self.refused = str(e)
                return None
            self.refused = None
        if self.need_recovery:
            self.recover()
        ids = sorted(j for j in os.listdir(self.p("jobs"))
                     if proto.valid_job_id(j) and os.path.isfile(self.p("jobs", j, "job.ini")))
        if not ids:
            self.heartbeat()
            return None
        job_id = ids[0]
        os.rename(self.p("jobs", job_id), self.p("running", job_id))      # claim
        self.heartbeat("busy", job_id)
        if self.crash_after == "claim":
            raise SystemExit("simulated crash after claim")
        d = self.p("running", job_id)
        try:
            with open(os.path.join(d, "job.ini"), "rb") as f:
                job = proto.parse_job(f.read(), job_id)
            listed = {n.lower(): (n, s, c) for n, s, c in job["files"]}
            present = [e for e in os.listdir(d) if e.lower() != "job.ini"]
            if sorted(e.lower() for e in present) != sorted(listed):
                raise proto.ProtocolError("job directory does not match the file list")
            for e in present:
                with open(os.path.join(d, e), "rb") as f:
                    data = f.read()
                _, size, crc = listed[e.lower()]
                if (len(data), proto.crc32(data)) != (size, crc):
                    raise proto.ProtocolError("size or crc32 mismatch: " + e)
        except proto.ProtocolError as e:
            self.publish(job_id, {"state": "rejected", "error_stage": "validate",
                                  "error_detail": str(e)[:200]})
            return job_id
        self.executed.append(job_id)
        out = self.execute(job)
        files = {n: b for n, b in out.get("files", {}).items()
                 if any(proto.match(p, n) for p in job["collect"])}
        self.publish(job_id, out, out.get("stdout", b""), out.get("stderr", b""), files)
        self.heartbeat()
        return job_id

    # -------------------------------------------------------------- background
    def start(self, interval=0.02):
        def loop():
            while not self._stop.is_set():
                self.poll_once()
                time.sleep(interval)
        self._thread = threading.Thread(target=loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(5)
