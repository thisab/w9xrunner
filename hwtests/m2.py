#!/usr/bin/env python3
"""M2 hardware verification driver (docs/VALIDATION.md).

    python3 hwtests/m2.py --setup-confirmed [--only H01,H03] [--list]
                          [--target NAME] [--sw-test PATH] [--sw-reference PATH]

With several roots in one share (M3), --target selects the operational root
and is passed to every w9xrun call; every record carries it.

Runs the hardware tests against the real runner, **only through the w9xrun
CLI** (status, run, submit, wait). It never reads, lists or writes the share
by any other means and never calls `cleanup`. Manual tests print
instructions and record the operator's observations.

Every outcome is appended to build/m2/results-<UTC time>.jsonl with
"level": "hardware". Host simulations and static assessments are recorded
elsewhere (docs/VALIDATION.md) and never in this file.

Prerequisites: the share provisioned by the operator, config.local.ini with
the real root_id, W9XRUN.EXE running on the test machine, and
`make hwtests` done (build/hw/T_*.EXE).
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
HW = os.path.join(REPO, "build", "hw")
W9XRUN = os.path.join(REPO, "w9xrun")
ALLOWED = ("status", "run", "submit", "wait")
TARGET = None           # --target NAME, passed to every w9xrun call (M3)
SW_TEST_SHA256 = "d64b46ee72ac6a91e079393a1a4daadc32e1290106d7482cf4ca12aa72e68a69"
SW_TEST_RESULT = "RESULT: 30168 passed, 0 failed"     # SplitWeb BENCHMARKS, 2026-12-05


class Log:
    def __init__(self):
        os.makedirs(os.path.join(REPO, "build", "m2"), exist_ok=True)
        self.path = os.path.join(REPO, "build", "m2",
                                 time.strftime("results-%Y%m%d-%H%M%S.jsonl", time.gmtime()))
        self.summary = []

    def record(self, test, verdict, observed, expected=None, note=None):
        rec = {"level": "hardware", "test": test, "verdict": verdict, "target": TARGET,
               "time_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "expected": expected, "observed": observed, "note": note}
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, sort_keys=True) + "\n")
        self.summary.append((test, verdict))
        print("  [%s] %s" % (verdict, test))


def cli(*argv, timeout=None):
    """Runs ./w9xrun --json ARGV. Returns (status, json or None, wall seconds)."""
    assert argv[0] in ALLOWED, "m2.py uses only " + ", ".join(ALLOWED)
    t0 = time.monotonic()
    head = ["--json"] + (["--target", TARGET] if TARGET else [])
    p = subprocess.run([sys.executable, W9XRUN] + head + list(argv), capture_output=True,
                       text=True, timeout=timeout)
    wall = time.monotonic() - t0
    try:
        out = json.loads(p.stdout) if p.stdout.strip() else None
    except ValueError:
        out = {"unparsed_stdout": p.stdout[-2000:]}
    if p.stderr.strip():
        out = dict(out or {}, cli_stderr=p.stderr[-2000:])
    return p.returncode, out, wall


def exe(name):
    path = os.path.join(HW, name)
    if not os.path.isfile(path):
        sys.exit("missing %s: run make hwtests WATCOM=..." % path)
    return path


def local_text(info, key):
    path = (info or {}).get(key)
    if not path:
        return ""
    with open(path, "rb") as f:          # the CLI's local result store, not the share
        return f.read().decode("latin-1")


def run(log, test, prog, args=(), timeout=60, files=(), collect=(), wait=None):
    argv = ["run", "--timeout", str(timeout)]
    if wait is not None:
        argv += ["--wait-timeout", str(wait)]
    for f in files:
        argv += ["--file", f]
    for c in collect:
        argv += ["--collect", c]
    argv.append(prog)
    if args:
        argv += ["--"] + list(args)
    st, info, wall = cli(*argv)
    if info is not None:
        info["wall_s"] = round(wall, 2)
    return st, info or {}


def ask(question):
    return input("  >>> " + question + " ").strip()


def manual(log, test, steps, questions):
    print("\n== %s (manual)" % test)
    for s in steps:
        print("  - " + s)
    answers = {q: ask(q) for q in questions}
    verdict = ask("Verdict (pass/fail/inconclusive)?").lower() or "inconclusive"
    log.record(test, verdict, answers)


def check(log, test, cond, observed, expected):
    log.record(test, "pass" if cond else "fail", observed, expected)
    return cond


# ---------------------------------------------------------------- tests

def h01_status(log, a):
    st, info, _ = cli("status")
    r = (info or {}).get("runner") or {}
    return check(log, "H01 status: marker valid, runner alive", st == 0 and info.get("root_ok")
                 and r.get("liveness") == "alive", info, "root_ok, liveness alive")


def h02_probe(log, a):
    st, info = run(log, "H02", exe("T_PROBE.EXE"))
    out = local_text(info, "stdout_path")
    ok = st == 0 and info.get("state") == "completed"
    check(log, "H02 OpenWatcom imports resolve (T_PROBE started and exited 0)", ok,
          {"status": st, "state": info.get("state")}, "completed, exit 0")
    log.record("H02 probe output (GetCommandLineW, GetModuleFileNameW, MoveFileExA, timers, "
               "listing end code, error mode)", "observed", out)
    return ok


def h03_output(log, a):
    st, info = run(log, "H03", exe("T_OUT.EXE"), ["basic", "5"], collect=["*.log", "*.bin"])
    out, err = local_text(info, "stdout_path"), local_text(info, "stderr_path")
    names = sorted(os.path.basename(p) for p in info.get("collected", []))
    data = b""
    for p in info.get("collected", []):
        if os.path.basename(p) == "data.bin":
            with open(p, "rb") as f:
                data = f.read()
    ok = (st == 3 and info.get("exit_code") == 3
          and all("out line %d" % i in out for i in range(1, 6)) and "stdin bytes: 0" in out
          and all("err line %d" % i in err for i in range(1, 6))
          and names == ["Mixed_Case.Name.log", "OUT1.LOG", "data.bin"]
          and data == bytes(range(256)) and info.get("collect_skipped") == 1)
    return check(log, "H03 stdout, stderr, empty stdin, collected files and case", ok,
                 {"status": st, "stdout": out, "stderr": err, "collected": names,
                  "collect_skipped": info.get("collect_skipped"), "wall_s": info.get("wall_s"),
                  "total_ms": info.get("total_ms")},
                 "exit 3, 5+5 lines, collected Mixed_Case.Name.log OUT1.LOG data.bin, 1 skipped")


def h04_exit_codes(log, a):
    ok = True
    for code in (0, 1, 99, 100, 255, 256, 0xC0000005):
        st, info = run(log, "H04", exe("T_EXIT.EXE"), ["0x%X" % code])
        want = code if code <= 99 else 100
        ok &= check(log, "H04 exit code %d (0x%08X)" % (code, code),
                    st == want and info.get("exit_code") == code,
                    {"status": st, "exit_code": info.get("exit_code"), "state": info.get("state")},
                    {"status": want, "exit_code": code})
    return ok


def h04_max(log, a):
    """The whole exit-code domain, without a crash: 0xFFFFFFFF is a valid exit
    code and must not be confused with an empty field (D-029)."""
    code = 0xFFFFFFFF
    st, info = run(log, "H04-MAX", exe("T_EXIT.EXE"), ["4294967295"])
    store = info.get("store")
    collected = bool(store) and os.path.isfile(os.path.join(store, "collected.ok"))
    return check(log, "H04-MAX exit code 4294967295 (0xFFFFFFFF) without a crash",
                 st == 100 and info.get("state") == "completed" and info.get("exit_code") == code
                 and collected,
                 {"status": st, "state": info.get("state"), "exit_code": info.get("exit_code"),
                  "collected": collected, "cli_error": info.get("error"),
                  "job_id": info.get("job_id")},
                 {"status": 100, "state": "completed", "exit_code": code, "collected": True})


ARG_CASES = [["plain"], ["a b"], [""], ["-q", "--long=x", "/flag"], ["back\\slash"],
             ["trail\\"], ["a\\ b"], ["%PATH%", "^&|<>"], ["'single'", "multi  space"],
             ["x", "", "y", ""]]


def parse_args_output(out):
    argv = []
    for line in out.splitlines():
        if line.startswith("argv["):
            argv.append(line[line.index("=[") + 2:line.rindex("] len=")])
    return argv


def h05_args(log, a):
    ok = True
    for args in ARG_CASES:
        st, info = run(log, "H05", exe("T_ARGS.EXE"), args)
        out = local_text(info, "stdout_path")
        got = parse_args_output(out)
        ok &= check(log, "H05 argv %r" % (args,), st == 0 and got == args,
                    {"argv": got, "stdout": out}, args)
    return ok


def h06_cmdline_limit(log, a):
    prefix = len(a.local_root) + len("\\work\\") + 24 + len("\\run\\") + 2   # PROTOCOL 6
    room = 1023 - prefix - len("T_ARGS.EXE")
    n = 4
    size = room // n - 1
    args = ["%c" % (65 + i) * size for i in range(n)]
    extra = room - n * (size + 1)
    if extra:
        args[-1] += "Z" * extra
    st, info = run(log, "H06", exe("T_ARGS.EXE"), args)
    out = local_text(info, "stdout_path")
    ok = check(log, "H06 command line of exactly 1023 bytes", st == 0 and
               "cmdline_len=1023" in out and parse_args_output(out) == args,
               {"status": st, "stdout_head": out[:200]}, "cmdline_len=1023, argv intact")
    st, info = run(log, "H06", exe("T_ARGS.EXE"), args[:-1] + [args[-1] + "Z"])
    ok &= check(log, "H06 1024 bytes refused locally by the CLI", st == 105,
                {"status": st, "info": info}, "local status 105, nothing submitted")
    return ok


def h07_patterns(log, a):
    st, info = run(log, "H07", exe("T_OUT.EXE"), ["basic", "1"], collect=["?ut1.*", "MIXED*"])
    names = sorted(os.path.basename(p) for p in info.get("collected", []))
    return check(log, "H07 collect patterns (? and *, case-insensitive)",
                 names == ["Mixed_Case.Name.log", "OUT1.LOG"], names,
                 ["Mixed_Case.Name.log", "OUT1.LOG"])


def h08_timeouts(log, a):
    ok = True
    for mode in ("busy", "block"):
        st, info = run(log, "H08", exe("T_SPIN.EXE"), [mode], timeout=10, wait=300)
        ok &= check(log, "H08 timeout, %s process" % mode, st == 102 and
                    info.get("state") == "timed_out",
                    {"status": st, "exec_ms": info.get("exec_ms"),
                     "exec_end_uncertainty_ms": info.get("exec_end_uncertainty_ms"),
                     "wall_s": info.get("wall_s")}, "timed_out (102), exec_ms about 10000")
    return ok


def h09_heartbeat(log, a):
    st, info, _ = cli("submit", "--timeout", "120", exe("T_SPIN.EXE"), "--", "sleep", "40")
    job = (info or {}).get("job_id")
    samples = []
    t0 = time.monotonic()
    while time.monotonic() - t0 < 50:
        _, s, wall = cli("status")
        r = (s or {}).get("runner") or {}
        samples.append({"t": round(time.monotonic() - t0, 1), "liveness": r.get("liveness"),
                        "state": r.get("state"), "seq": r.get("seq"), "job_id": r.get("job_id"),
                        "status_wall_s": round(wall, 1)})
        time.sleep(3)
    st, res, _ = cli("wait", job, "--timeout", "300")
    busy = [s for s in samples if s["state"] == "busy"]
    ok = (st == 0 and busy and all(s["liveness"] == "alive" for s in busy)
          and all(s["job_id"] == job for s in busy))
    return check(log, "H09 heartbeat alive and busy during a 40 s job", ok,
                 {"samples": samples, "final_status": st}, "alive, busy, job_id set")


def h10_crash(log, a):
    """Crash handling (acceptance revised 2026-12-06): the crashing program runs
    and ends, the job is completed with a valid nonzero 32-bit exit code (any
    value; the actual codes are recorded, not compared with NT exception codes),
    the result is published and collected, nothing blocks or needs manual action,
    and the runner is idle afterwards. An inherited SetErrorMode is not proof
    that no dialog appears: the operator watches the screen."""
    st, info = run(log, "H10", exe("T_CRASH.EXE"), ["errmode"])
    log.record("H10 error mode inherited by the job", "observed",
               local_text(info, "stdout_path").strip())
    ok = True
    for mode in ("null", "div"):
        ask("Watch the test machine's screen. Press Enter to submit the '%s' crash." % mode)
        st, info = run(log, "H10", exe("T_CRASH.EXE"), [mode], timeout=30, wait=300)
        print("  result: state %s, exit code %s" % (info.get("state"), info.get("exit_code_hex")))
        if info.get("error"):
            print("  CLI error (status %s): %s" % (st, info["error"]))
        blocked = ask("Did a blocking error dialog appear, or was any manual action needed "
                      "for this crash? Answer 'no', or 'yes: <what happened>'.")
        seen = ask("Anything else shown on the 98 screen (title and text), or 'none'?")
        code = info.get("exit_code")
        store = info.get("store")
        collected = bool(store) and os.path.isfile(os.path.join(store, "collected.ok"))
        observed = {"status": st, "state": info.get("state"), "exit_code": code,
                    "exit_code_hex": info.get("exit_code_hex"), "exec_ms": info.get("exec_ms"),
                    "collected": collected, "blocking_or_manual": blocked, "screen": seen,
                    "cli_error": info.get("error"), "job_id": info.get("job_id")}
        expected = {"state": "completed", "exit_code": "1-4294967295 (any)",
                    "status": "exit code if <= 99, else 100",
                    "collected": True, "blocking_or_manual": "no"}
        title = "H10 crash %s: completed, nonzero exit code, collected, nothing blocked" % mode
        if info.get("state") is None:
            # no result metadata: the CLI failed, so the runner is not judged here
            log.record(title, "error", observed, expected)
            ok = False
            continue
        code_ok = isinstance(code, int) and 0 < code <= 0xFFFFFFFF
        ok &= check(log, title,
                    info.get("state") == "completed" and code_ok and collected
                    and st == (code if code <= 99 else 100)
                    and blocked.lower().startswith("no"),
                    observed, expected)
    st, info, _ = cli("status")
    rn = (info or {}).get("runner") or {}
    ok &= check(log, "H10 runner idle and responsive after the crashes",
                st == 0 and rn.get("liveness") == "alive" and rn.get("state") == "idle",
                {"status": st, "liveness": rn.get("liveness"), "state": rn.get("state")},
                {"status": 0, "liveness": "alive", "state": "idle"})
    print("\n== H10 observations (recorded, not part of the verdict)")
    print("  - Check C:\\WINDOWS\\DRWATSON for new .WLG files, and the runner console.")
    log.record("H10 traces after the crashes", "observed",
               {"Dr. Watson logs or other traces": ask("New Dr. Watson logs or other traces "
                                                       "(list them, or 'none')?"),
                "runner console": ask("Runner console after the crashes (anything unusual, "
                                      "or 'normal')?")})
    return ok


def h11_interrupted(log, a):
    st, info, _ = cli("submit", "--timeout", "300", exe("T_SPIN.EXE"), "--", "sleep", "90")
    job = (info or {}).get("job_id")
    print("\n== H11 interrupted job (manual). Job %s submitted (90 s sleep)." % job)
    print("  - Wait until the runner console shows the job as claimed or started.")
    print("  - Kill the runner: Ctrl+Alt+Del, select W9xRunner/W9XRUN, End Task.")
    print("  - Wait 100 s (T_SPIN may keep running and finishes by itself).")
    print("  - Start C:\\W9XRUNNER\\W9XRUN.EXE again.")
    ask("Press Enter when the runner has been restarted.")
    st, res, _ = cli("wait", job, "--timeout", "120")
    ok = check(log, "H11 killed runner: job reported interrupted, not rerun",
               st == 103 and (res or {}).get("state") == "interrupted",
               {"status": st, "result": res}, "interrupted (103)")
    manual(log, "H11 no rerun", ["Check C:\\W9XRUNNER\\runner.log for this job id."],
           ["Does the log show the job started only once?"])
    return ok


def h_pub(log, a):
    print("\n== H-PUB publication retry with a skipped collected file (Win32-only fixes)")
    print("  The job writes 60 files of 512 KB after a locked A_LOCK.LOG, then exits.")
    print("  This script polls `status`; when it prints UNPLUG NOW, unplug the test")
    print("  machine's network cable, wait 30 s, plug it back in.")
    ask("Press Enter to submit.")
    st, info, _ = cli("submit", "--timeout", "300", "--collect", "*.LOG",
                      exe("T_HOLD.EXE"), "--", "60", "512", "300")
    job = (info or {}).get("job_id")
    t0 = time.monotonic()
    while time.monotonic() - t0 < 300:
        _, s, _ = cli("status")
        if "results/" + job in ((s or {}).get("entries") or {}).get("incomplete", []):
            print("\a  UNPLUG NOW")
            break
        time.sleep(1)
    ask("Press Enter after the cable is back in.")
    st, res, _ = cli("wait", job, "--timeout", "600")
    names = [os.path.basename(p) for p in (res or {}).get("collected", [])]
    ok = check(log, "H-PUB result after publication retry",
               st == 0 and len(names) == 60 and len(set(n.lower() for n in names)) == 60
               and "A_LOCK.LOG" not in names and (res or {}).get("error_stage") == "collect"
               and "A_LOCK.LOG" in ((res or {}).get("error_detail") or ""),
               {"status": st, "collected": len(names), "unique": len(set(names)),
                "error_stage": (res or {}).get("error_stage"),
                "error_detail": (res or {}).get("error_detail")},
               "60 unique BIGnnn.LOG, A_LOCK.LOG not collected, error_stage=collect")
    manual(log, "H-PUB retry observed", ["Open C:\\W9XRUNNER\\runner.log."],
           ["Does it show 'publication failed, retrying' for this job, then 'published'?"])
    return ok


def h18_names(log, a):
    tmp = os.path.join(REPO, "build", "m2", "inputs")
    os.makedirs(tmp, exist_ok=True)
    inputs = {"Long_Input_Name.With.Dots.txt": b"long\r\n", "UPPER.DAT": b"U", "lower.dat": b"l"}
    paths = []
    for n, d in inputs.items():
        p = os.path.join(tmp, n)
        with open(p, "wb") as f:
            f.write(d)
        paths.append(p)
    st, info = run(log, "H18", exe("T_OUT.EXE"), ["list"], files=paths,
                   collect=["Returned_Long_Name.Output.log"])
    out = local_text(info, "stdout_path")
    listed = {l.split(" ")[0] for l in out.splitlines() if " " in l}
    names = [os.path.basename(p) for p in info.get("collected", [])]
    return check(log, "H18 long names and case over SMB1/GVFS, both directions",
                 st == 0 and set(inputs) <= listed and
                 names == ["Returned_Long_Name.Output.log"] and "GetLastError=18" in out,
                 {"listing": out, "collected": names, "wall_s": info.get("wall_s"),
                  "total_ms": info.get("total_ms")},
                 "inputs listed with case, output collected, listing ends with 18")


def h20_sw_test(log, a):
    if not a.sw_test:
        log.record("H20 SplitWeb SW_TEST.EXE end to end", "skipped", "no --sw-test given")
        return True
    with open(a.sw_test, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    if digest != SW_TEST_SHA256:
        log.record("H20 SW_TEST.EXE hash", "fail", digest, SW_TEST_SHA256)
        return False
    st, info = run(log, "H20", a.sw_test, [], timeout=600, wait=1200)
    out = local_text(info, "stdout_path")
    ok = check(log, "H20 SW_TEST.EXE through W9xRunner", st == 0 and SW_TEST_RESULT in out
               and local_text(info, "stderr_path") == "",
               {"status": st, "exec_ms": info.get("exec_ms"), "tail": out[-300:]},
               SW_TEST_RESULT + ", exit 0, empty stderr")
    if a.sw_reference:
        ref = subprocess.run([a.sw_reference], capture_output=True, text=True).stdout
        # lines that differ by design between platforms (SplitWeb BENCHMARKS)
        expected = ("platform:", "time:", "  sizeof(sw_decoder)")
        a = out.replace("\r\n", "\n").splitlines()
        b = ref.splitlines()
        differ = [{"line": i + 1, "windows": x, "linux": y}
                  for i, (x, y) in enumerate(zip(a, b)) if x != y]
        ok &= check(log, "H20 output identical to the Linux build except platform, "
                    "sizeof(sw_decoder) and time",
                    len(a) == len(b) and all(d["windows"].startswith(expected) for d in differ),
                    {"remote_lines": len(a), "reference_lines": len(b), "differing": differ},
                    "only the platform:, sizeof(sw_decoder) and time: lines differ")
    return ok


def h12_network(log, a):
    manual(log, "H12 network loss while idle",
           ["Unplug the test machine's cable for 60 s, then plug it back in.",
            "Then run ./w9xrun status on Linux."],
           ["What did the runner console/log show while unplugged?",
            "Did status report the runner alive again after reconnecting?"])
    st, info, _ = cli("submit", "--timeout", "300", exe("T_SPIN.EXE"), "--", "sleep", "60")
    job = (info or {}).get("job_id")
    print("  Job %s submitted (60 s sleep)." % job)
    ask("When the runner shows it running, unplug for 30 s, replug, then press Enter.")
    st, res, _ = cli("wait", job, "--timeout", "600")
    check(log, "H12 network loss during execution: result still published",
          st == 0 and (res or {}).get("state") == "completed",
          {"status": st, "result": res}, "completed, exit 0")


def h13_second(log, a):
    manual(log, "H13 second runner",
           ["With the runner running, open a second MS-DOS Prompt and run "
            "C:\\W9XRUNNER\\W9XRUN.EXE again (same local root).",
            "Then create C:\\W9XRUN2, copy W9XRUN.EXE and config.ini into it, and run "
            "C:\\W9XRUN2\\W9XRUN.EXE C:\\W9XRUN2 (same share root).",
            "Afterwards delete C:\\W9XRUN2 by hand."],
           ["Same local root: message and exit (expected: 'another runner is already using "
            "this local root')?",
            "Same share root: message and exit (expected: log 'another runner is active', "
            "errorlevel 3)?"])


def h17_resources(log, a):
    manual(log, "H17 resource use",
           ["With the runner idle for 5 minutes, observe System Monitor (if installed) or "
            "the responsiveness of the machine.",
            "Note the CPU and installed RAM (Control Panel, System, General)."],
           ["CPU and RAM?", "Idle CPU use of the runner (or 'not measurable')?",
            "Any memory figure available?"])


def h19_containment(log, a):
    manual(log, "H19 containment on the test machine",
           ["Before the first test: dir /a C:\\ > C:\\W9XRUNNER\\BEFORE.TXT",
            "After the last test: dir /a C:\\ > C:\\W9XRUNNER\\AFTER.TXT, then compare.",
            "Check that nothing appeared outside C:\\W9XRUNNER and the share."],
           ["Differences in C:\\ outside C:\\W9XRUNNER?",
            "Anything unexpected in C:\\W9XRUNNER\\runner.log?"])


AUTOMATED = [("H01", h01_status), ("H02", h02_probe), ("H03", h03_output),
             ("H04", h04_exit_codes), ("H04-MAX", h04_max), ("H05", h05_args),
             ("H06", h06_cmdline_limit), ("H07", h07_patterns), ("H08", h08_timeouts), ("H09", h09_heartbeat),
             ("H10", h10_crash), ("H18", h18_names), ("H11", h11_interrupted),
             ("H-PUB", h_pub), ("H12", h12_network), ("H13", h13_second),
             ("H17", h17_resources), ("H19", h19_containment), ("H20", h20_sw_test)]


# Optional tests (D-028): never part of a default run; only with --only.
OPTIONAL = {"H11", "H12", "H13", "H-PUB", "H19"}


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--setup-confirmed", action="store_true",
                   help="required: the operator confirms provisioning and deployment")
    p.add_argument("--only", help="comma-separated test ids")
    p.add_argument("--list", action="store_true")
    p.add_argument("--local-root", default="C:\\W9XRUNNER")
    p.add_argument("--target", help="w9xrun target ([target-<name>] section), for several roots")
    p.add_argument("--sw-test", help="SplitWeb's SW_TEST.EXE (read only)")
    p.add_argument("--sw-reference", help="Linux build of sw_test, for the output comparison")
    a = p.parse_args()
    global TARGET
    TARGET = a.target
    if a.list:
        for tid, fn in AUTOMATED:
            print(tid, fn.__name__, "(optional)" if tid in OPTIONAL else "")
        return 0
    if not a.setup_confirmed:
        sys.exit("refusing to run: pass --setup-confirmed once the share is provisioned "
                 "and the runner is deployed (docs/VALIDATION.md)")
    only = set(a.only.split(",")) if a.only else None
    log = Log()
    print("recording to", log.path, "(target %s)" % TARGET if TARGET else "")
    for tid, fn in AUTOMATED:
        if only and tid not in only:
            continue
        if not only and tid in OPTIONAL:
            continue            # optional (D-028): run only when named with --only
        if tid == "H20" and not only and any(v == "fail" for _, v in log.summary):
            log.record("H20 SplitWeb SW_TEST.EXE end to end", "skipped",
                       "basic tests failed; H20 runs only after they pass")
            continue
        print("\n== " + tid)
        try:
            fn(log, a)
        except (subprocess.TimeoutExpired, OSError, KeyError, TypeError) as e:
            log.record(tid, "error", repr(e))
    print("\nsummary:")
    for t, v in log.summary:
        print("  %-12s %s" % (v, t))
    return 1 if any(v in ("fail", "error") for _, v in log.summary) else 0


if __name__ == "__main__":
    sys.exit(main())
