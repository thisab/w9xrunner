"""w9xrun: Linux CLI for W9xRunner (docs/DESIGN.md section 8).

    w9xrun [global options] submit [--timeout S] [--file F]... [--collect P]... EXE [-- ARG...]
    w9xrun [global options] wait JOB_ID [--timeout S]
    w9xrun [global options] run [--timeout S] [--wait-timeout S] [--file F]... [--collect P]... EXE [-- ARG...]
    w9xrun [global options] status
    w9xrun [global options] cleanup [--apply]

Global options: --config F, --root DIR, --root-id ID, --mount-check cifs|gvfs|none,
--mount-source LIST, --store DIR, --target NAME, --json.

With [target-<name>] sections in the configuration, every command needs
--target (or W9XRUN_TARGET): there is no default target (D-032).
"""
import argparse
import json
import os
import re
import secrets
import stat
import sys
import time

import proto
import rootfs
from rootfs import RootError

DEFAULT_TIMEOUT = 300
ABANDONED_AFTER_S = 3600
POLL_S = 1.0
LOCAL_ERROR = proto.EXIT_LOCAL_ERROR


class UsageError(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(message)


# ---------------------------------------------------------------- configuration

def _config_candidates(explicit):
    if explicit:
        return [explicit], True
    env = os.environ.get("W9XRUN_CONFIG")
    if env:
        return [env], True
    here = os.path.dirname(os.path.abspath(sys.argv[0] or __file__))
    return [os.path.join(here, "config.local.ini"),
            os.path.expanduser("~/.config/w9xrunner/config.ini")], False


TARGET_PREFIX = "target-"
TARGET_KEYS = ("root_id", "root_dir")
_TARGET_NAME = re.compile(r"[a-z0-9_-]{1,25}\Z")


def parse_targets(sections, path):
    """[target-<name>] sections (D-032) -> {name: {"root_id", "root_dir"}}.
    Refuses unknown keys, duplicate root_id, duplicate root_dir (case-insensitive)
    and more than one target for the share-level root."""
    targets, ids, dirs, top = {}, {}, {}, None
    for sec, keys in sections.items():
        if not sec.startswith(TARGET_PREFIX):
            continue
        name = sec[len(TARGET_PREFIX):]
        where = "%s: [%s]" % (path, sec)
        if not _TARGET_NAME.match(name):
            raise UsageError("%s: a target name has 1-25 characters from a-z 0-9 _ -" % where)
        unknown = sorted(set(keys) - set(TARGET_KEYS))
        if unknown:
            raise UsageError("%s: unknown key %s (allowed: root_id, root_dir)" % (where, unknown[0]))
        rid, rdir = keys.get("root_id"), keys.get("root_dir")
        if not proto.valid_root_id(rid or ""):
            raise UsageError("%s: root_id missing or invalid" % where)
        if rdir is not None and not proto.valid_root_dir(rdir):
            raise UsageError("%s: invalid root_dir %r (PROTOCOL 2.2: 1-8 characters from "
                             "A-Z a-z 0-9 _ -, no device name, not jobs, running or results)"
                             % (where, rdir))
        if rid in ids:
            raise UsageError("%s: same root_id as [%s]; every root has its own" % (where, ids[rid]))
        ids[rid] = sec
        if rdir is None:
            if top is not None:
                raise UsageError("%s: [%s] already addresses the share-level root (no root_dir)"
                                 % (where, top))
            top = sec
        else:
            if rdir.lower() in dirs:
                raise UsageError("%s: same root_dir as [%s] (compared case-insensitively)"
                                 % (where, dirs[rdir.lower()]))
            dirs[rdir.lower()] = sec
        targets[name] = {"root_id": rid, "root_dir": rdir}
    return targets


def load_config(ns):
    paths, required = _config_candidates(ns.config)
    cfg, sections, source = {}, {}, "configuration"
    for p in paths:
        if os.path.isfile(p):
            with open(p, "rb") as f:
                try:
                    sections = proto.parse_ini(f.read())
                except proto.ProtocolError as e:
                    raise UsageError("%s: %s" % (p, e)) from e
            cfg = dict(sections.get("cli", {}))
            source = p
            break
        if required:
            raise UsageError("configuration file %s not found" % p)
    targets = parse_targets(sections, source)
    if targets:
        if "root_id" in cfg:
            raise UsageError("%s: root_id must not be in [cli] once [target-*] sections exist; "
                             "move it to its target section" % source)
        if ns.root_id is not None or os.environ.get("W9XRUN_ROOT_ID"):
            raise UsageError("--root-id and W9XRUN_ROOT_ID cannot be used with targets; "
                             "select a target with --target")
    for key, opt, env in (("root", ns.root, "W9XRUN_ROOT"), ("root_id", ns.root_id, "W9XRUN_ROOT_ID"),
                          ("mount_check", ns.mount_check, "W9XRUN_MOUNT_CHECK"),
                          ("mount_source", ns.mount_source, "W9XRUN_MOUNT_SOURCE"),
                          ("store", ns.store, "W9XRUN_STORE")):
        if opt is not None:
            cfg[key] = opt
        elif os.environ.get(env):
            cfg[key] = os.environ[env]
    target = ns.target if ns.target is not None else (os.environ.get("W9XRUN_TARGET") or None)
    if targets:
        if not target:
            raise UsageError("a target is required: --target NAME or W9XRUN_TARGET "
                             "(configured: %s)" % ", ".join(sorted(targets)))
        if target not in targets:
            raise UsageError("unknown target %r (configured: %s)" % (target, ", ".join(sorted(targets))))
        cfg.update(targets[target])
    elif target:
        raise UsageError("target %r selected, but no [target-*] section is configured" % target)
    else:
        cfg["root_dir"] = None
    cfg["target"] = target if targets else None
    cfg.setdefault("mount_check", "cifs")
    cfg.setdefault("store", os.path.expanduser("~/.local/state/w9xrunner/results"))
    if cfg["mount_check"] not in ("cifs", "gvfs", "none"):
        raise UsageError("mount_check must be cifs, gvfs or none")
    # D-034: the share-level root keeps the flat 0.1.0 store; a nested root's
    # namespace is its immutable root_id, never the target alias.
    cfg["store_base"] = os.path.abspath(os.path.expanduser(cfg["store"]))
    cfg["store"] = cfg["store_base"]
    if cfg["root_dir"] is not None and proto.valid_root_id(cfg.get("root_id", "")):
        cfg["store"] = os.path.join(cfg["store_base"], "roots", cfg["root_id"])
    return cfg


def check_store(cfg):
    """D-034: the local store must not lie inside the share."""
    root = cfg.get("root", "")
    if not root or not os.path.isabs(root):
        return
    share = os.path.realpath(root.rstrip("/") or "/")
    store = os.path.realpath(cfg["store_base"])
    if store == share or store.startswith(share.rstrip("/") + "/"):
        raise RootError("the local store %s lies inside the share %s; set store to a local "
                        "directory" % (cfg["store_base"], root))


def open_root(cfg):
    sources = [s for s in cfg.get("mount_source", "").split(";") if s.strip()]
    check_store(cfg)
    return rootfs.open_root(cfg.get("root", ""), cfg.get("root_id", ""), cfg["mount_check"], sources,
                            root_dir=cfg.get("root_dir"))


# ---------------------------------------------------------------- heartbeat

def read_heartbeat(root):
    """Returns the [runner] section, None if missing; raises if unreadable."""
    last = None
    for attempt in range(3):
        if root.kind("runner.ini") is None:
            return None
        try:
            return proto.parse_heartbeat(root.read("runner.ini", proto.INI_MAX_FILE))
        except proto.VersionError:
            raise
        except (proto.ProtocolError, RootError, OSError) as e:
            last = e
            time.sleep(0.2)
    raise proto.ProtocolError("runner.ini unreadable: %s" % last)


class HeartbeatWatch:
    """Liveness from seq changes on the local monotonic clock (PROTOCOL 11)."""
    STALE_S = 3 * proto.HEARTBEAT_MS / 1000 + 2

    def __init__(self):
        self.seq = None
        self.changed = time.monotonic()
        self.state = "unknown"

    def observe(self, root):
        try:
            hb = read_heartbeat(root)
        except proto.ProtocolError:
            self.state = "unreadable"
            return self.state
        if hb is None:
            self.state = "missing"
            return self.state
        now = time.monotonic()
        if self.seq is not None and hb.get("seq") != self.seq:
            self.changed = now
            self.state = "alive"
        elif self.seq is not None and now - self.changed >= self.STALE_S:
            self.state = "stale"
        self.seq = hb.get("seq")
        self.info = hb
        return self.state


# ---------------------------------------------------------------- submit

def _read_local(path):
    st = os.stat(path)
    if not stat.S_ISREG(st.st_mode):
        raise UsageError("%s is not a regular file" % path)
    if st.st_size > proto.MAX_FILE_SIZE:
        raise UsageError("%s is larger than 16 MiB" % path)
    with open(path, "rb") as f:
        data = f.read(proto.MAX_FILE_SIZE + 1)
    if len(data) > proto.MAX_FILE_SIZE:
        raise UsageError("%s is larger than 16 MiB" % path)
    return data


def submit(cfg, exe, args, files, timeout, collect):
    paths = [exe] + list(files)
    names = [os.path.basename(p) for p in paths]
    for n in names:
        if not proto.valid_file_name(n):
            raise UsageError("invalid job file name %r (PROTOCOL 4.2: letters, digits, _ - ., "
                             "max 64, no reserved device names)" % n)
    for a in args:
        if not proto.valid_arg(a):
            raise UsageError("invalid argument %r (PROTOCOL 6.1: printable ASCII, no '\"', "
                             "no trailing '\\' when it contains a space)" % a)
    data = [_read_local(p) for p in paths]
    # validate everything (names, collisions, sizes, patterns) before writing
    proto.format_job("00000000-000000-00000000", names[0], args, timeout,
                     [(n, len(d), proto.crc32(d)) for n, d in zip(names, data)], collect)
    with open_root(cfg) as root:
        hb = None
        try:
            hb = read_heartbeat(root)
        except proto.VersionError as e:
            raise UsageError("runner speaks another protocol: %s" % e) from e
        except proto.ProtocolError:
            pass
        if hb is not None and hb.get("max_exe_path", "").isdigit():
            n = proto.cmdline_length(int(hb["max_exe_path"]), names[0], args)
            if n > proto.MAX_CMDLINE:
                raise UsageError("command line would be %d bytes; the limit is %d" % (n, proto.MAX_CMDLINE))
        with root.sub("jobs") as jobs:
            for _ in range(5):
                job_id = proto.new_job_id()
                try:
                    jobs.mkdir(job_id)
                    break
                except FileExistsError:
                    continue
            else:
                raise RootError("could not create a unique job directory")
            with jobs.sub(job_id) as jd:
                listed = []
                for n, d in zip(names, data):
                    size, crc = jd.write_new(n, [d])
                    listed.append((n, size, crc))
                ini = proto.format_job(job_id, names[0], args, timeout, listed, collect)
                jd.write_new("job.tmp", [ini])
                jd.rename("job.tmp", "job.ini")
    return job_id


# ---------------------------------------------------------------- collect

def _store_dir(cfg):
    store = os.path.abspath(cfg["store"])
    os.makedirs(store, exist_ok=True)
    return store


def _write_local(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def _verify(label, data, expected):
    if expected is not None and (len(data), proto.crc32(data)) != expected:
        raise RootError("%s: size or crc32 does not match result.ini" % label)


def check_collected(root, final, job_id):
    """D-035: an existing store copy is reused only if it passes the comparison
    cleanup uses (compare_collected): the same files as the share's result,
    byte for byte. Otherwise nothing is returned and nothing is changed."""
    with root.sub("results") as results, results.sub(job_id) as rd:
        _, why = compare_collected(rd, final, job_id)
    if why:
        raise RootError("%s does not match the share's result of job %s (%s); it may belong to "
                        "another root's job with the same id (check the store setting), or the "
                        "result changed after collection" % (final, job_id, why))


def collect(cfg, root, job_id):
    """Copies results/<id> to <store>/<id> after verification (DESIGN 8)."""
    store = _store_dir(cfg)
    final = os.path.join(store, job_id)
    if os.path.isfile(os.path.join(final, "collected.ok")):
        check_collected(root, final, job_id)
        return final
    tmp = os.path.join(store, ".%s.tmp-%s" % (job_id, secrets.token_hex(4)))
    os.mkdir(tmp)
    os.mkdir(os.path.join(tmp, "files"))
    entries = []

    def keep(rel, data):
        _write_local(os.path.join(tmp, *rel.split("/")), data)
        entries.append((rel, len(data), proto.crc32(data)))

    with root.sub("results") as results, results.sub(job_id) as rd:
        raw = rd.read("result.ini", proto.INI_MAX_FILE)
        r = proto.parse_result(raw, job_id)
        keep("result.ini", raw)
        for name, expected in r["outputs"].items():
            data = rd.read(name, proto.MAX_FILE_SIZE) if rd.kind(name) == "file" else b""
            _verify(name, data, expected)
            keep(name, data)
        if r["collected"]:
            with rd.sub("files") as fd:
                for name, size, crc in r["collected"]:
                    data = fd.read(name, proto.MAX_JOB_SIZE)
                    _verify("files/" + name, data, (size, crc))
                    keep("files/" + name, data)
        if rd.kind("job") == "dir":
            os.mkdir(os.path.join(tmp, "job"))
            with rd.sub("job") as jd:
                listed = {}
                if jd.kind("job.ini") == "file":
                    raw_job = jd.read("job.ini", proto.INI_MAX_FILE)
                    keep("job/job.ini", raw_job)
                    # A rejected job's inputs are evidence of why it was rejected:
                    # copied as they are. Otherwise the runner validated them before
                    # execution, and a mismatch now means they were changed.
                    if r["state"] != "rejected":
                        listed = {n.lower(): (s, c) for n, s, c in proto.parse_job(raw_job, job_id)["files"]}
                for name in sorted(jd.listdir()):
                    if name.lower() == "job.ini":
                        continue
                    if not proto.valid_file_name(name) or jd.kind(name) != "file":
                        continue         # left on the share; cleanup will refuse it
                    data = jd.read(name, proto.MAX_FILE_SIZE)
                    _verify("job/" + name, data, listed.get(name.lower()))
                    keep("job/" + name, data)
    items = [("count", len(entries))]
    for i, (rel, size, crc) in enumerate(entries, 1):
        items += [("path%d" % i, rel), ("size%d" % i, size), ("crc%d" % i, "%08x" % crc)]
    _write_local(os.path.join(tmp, "collected.ok"), proto.format_ini("collected", items))
    os.rename(tmp, final)
    return final


def load_collected(final):
    with open(os.path.join(final, "collected.ok"), "rb") as f:
        s = proto.single_section(proto.parse_ini(f.read()), "collected")
    n = proto.parse_uint(s.get("count"), 10000)
    out = {}
    for i in range(1, n + 1):
        out[s["path%d" % i]] = (proto.parse_uint(s.get("size%d" % i), 0xFFFFFFFF),
                                proto.parse_hex8(s.get("crc%d" % i)))
    return out


# ---------------------------------------------------------------- wait / run

def wait(cfg, job_id, timeout, progress):
    if not proto.valid_job_id(job_id):
        raise UsageError("invalid job id %r" % job_id)
    deadline = None if timeout is None else time.monotonic() + timeout
    watch = HeartbeatWatch()
    missing = 0
    reported = None
    with open_root(cfg) as root:
        while True:
            with root.sub("results") as results:
                if results.kind(job_id) == "dir":
                    with results.sub(job_id) as rd:
                        if rd.kind("result.ini") == "file":
                            return collect(cfg, root, job_id)
            found = False
            for d in ("jobs", "running", "results"):      # in the order a job moves
                with root.sub(d) as sd:
                    found = found or sd.kind(job_id) == "dir"
            missing = 0 if found else missing + 1
            if missing >= 3:
                raise UsageError("job %s not found in jobs/, running/ or results/ of %s"
                                 % (job_id, root.label))
            state = watch.observe(root)
            if progress and state != reported and state in ("stale", "unreadable", "missing"):
                sys.stderr.write("w9xrun: runner heartbeat is %s; still waiting\n" % state)
                reported = state
            elif state == "alive":
                reported = state
            if deadline is not None and time.monotonic() >= deadline:
                return None
            time.sleep(POLL_S)


def summarize(job_id, final, cfg=None):
    with open(os.path.join(final, "result.ini"), "rb") as f:
        r = proto.parse_result(f.read(), job_id)
    info = {"job_id": job_id, "state": r["state"]}
    info.update(target_info(cfg))
    info.update(proto.exit_code_forms(r["exit_code"]))
    info["timed_out"] = r["state"] == "timed_out"
    for k in ("error_stage", "error_code", "error_detail", "timing_source", "timer_hz",
              "deploy_ms", "exec_ms", "exec_ticks", "exec_end_uncertainty_ms", "collect_ms",
              "total_ms", "start_local", "end_local", "stdout_truncated", "stderr_truncated",
              "collect_truncated", "collect_skipped", "runner_version", "runner_instance"):
        v = r.get(k, "")
        info[k] = int(v) if v.isdigit() and k not in ("start_local", "end_local", "runner_version") else (v or None)
    info["store"] = final
    info["stdout_path"] = os.path.join(final, "stdout.txt")
    info["stderr_path"] = os.path.join(final, "stderr.txt")
    info["collected"] = [os.path.join(final, "files", n) for n, _, _ in r["collected"]]
    info["local_exit_status"] = proto.local_exit_status(r["state"], r["exit_code"])
    return info


def target_info(cfg):
    cfg = cfg or {}
    return {"target": cfg.get("target"), "root_id": cfg.get("root_id")}


def summary_line(info):
    s = "w9xrun: %s%s %s" % (info["target"] + ": " if info.get("target") else "",
                             info["job_id"], info["state"])
    if info["exit_code"] is not None:
        s += ", exit code %d (%s)" % (info["exit_code"], info["exit_code_hex"])
    if info.get("exec_ms") is not None:
        s += ", exec %d ms" % info["exec_ms"]
    if info.get("error_detail"):
        s += ", %s: %s" % (info.get("error_stage") or "error", info["error_detail"])
    return s + ", local status %d" % info["local_exit_status"]


# ---------------------------------------------------------------- status

def status(cfg, observe_s=10.0):
    out = {"root": cfg.get("root"), "root_ok": False, "root_dir": cfg.get("root_dir"),
           "store": cfg["store"]}
    out.update(target_info(cfg))
    with open_root(cfg) as root:
        out["root_ok"] = True
        out["operational_root"] = root.label
        out["marker_computer"] = (root.marker or {}).get("computer")
        watch = HeartbeatWatch()
        start = time.monotonic()
        while True:
            state = watch.observe(root)
            if state in ("alive", "stale", "missing", "unreadable"):
                break
            if time.monotonic() - start >= observe_s:
                state = "stale"
                break
            time.sleep(POLL_S / 2)
        out["runner"] = {"liveness": state}
        info = getattr(watch, "info", None) or {}
        for k in ("instance", "seq", "state", "job_id", "runner_version", "detail"):
            out["runner"][k] = info.get(k)
        lists = {}
        store = os.path.abspath(cfg["store"])
        for sub in rootfs.SUBDIRS:
            with root.sub(sub) as d:
                for name in sorted(d.listdir()):
                    if not proto.valid_job_id(name) or d.kind(name) != "dir":
                        cat = "unknown"
                    elif sub == "jobs":
                        with d.sub(name) as jd:
                            cat = "pending" if jd.kind("job.ini") == "file" else "unpublished"
                    elif sub == "running":
                        cat = "running"
                    else:
                        with d.sub(name) as rd:
                            if rd.kind("result.ini") != "file":
                                cat = "incomplete"
                            elif os.path.isfile(os.path.join(store, name, "collected.ok")):
                                cat = "collected"
                            else:
                                cat = "complete"
                    lists.setdefault(cat, []).append(sub + "/" + name)
        out["entries"] = lists
    return out


# ---------------------------------------------------------------- cleanup

def _share_files(rd):
    """Fixed traversal of results/<id> (SECURITY 4). None if anything is unexpected."""
    found = {}
    for name in rd.listdir():
        k = rd.kind(name)
        if k == "file":
            found[name] = None
        elif k == "dir" and name in ("files", "job"):
            with rd.sub(name) as sd:
                for sub in sd.listdir():
                    if sd.kind(sub) != "file":
                        return None
                    found[name + "/" + sub] = None
        else:
            return None
    return found


def compare_collected(rd, final, job_id):
    """Compares the share's results/<id> (open as rd) with the store copy
    `final` (SECURITY 4, D-035). Returns (sorted paths, None) when both hold
    the same set of files, every share file matches its size and CRC-32 in
    collected.ok, and every local file equals the share's byte for byte; else
    (None, reason). It establishes equality at the time of reading, nothing
    about where either copy came from."""
    expected = load_collected(final)
    found = _share_files(rd)
    if found is None or set(found) != set(expected):
        return None, "share content differs from the collected copy"
    try:
        proto.parse_result(rd.read("result.ini", proto.INI_MAX_FILE), job_id)
    except proto.ProtocolError as e:
        return None, "invalid result.ini: %s" % e
    for rel, (size, crc) in expected.items():
        parts = rel.split("/")
        if len(parts) == 2:
            with rd.sub(parts[0]) as sd:
                data = sd.read(parts[1], proto.MAX_JOB_SIZE)
        else:
            data = rd.read(rel, proto.MAX_JOB_SIZE)
        local = os.path.join(final, *parts)
        if not os.path.isfile(local) or os.path.islink(local):
            return None, "local copy missing: %s" % rel
        with open(local, "rb") as f:
            ldata = f.read()
        if (len(data), proto.crc32(data)) != (size, crc) or ldata != data:
            return None, "verification failed: %s" % rel
    return sorted(expected), None


def _plan_result(root, store, job_id):
    with root.sub("results") as results, results.sub(job_id) as rd:
        if rd.kind("result.ini") != "file":
            return None, "incomplete (no result.ini)"
        final = os.path.join(store, job_id)
        if not os.path.isfile(os.path.join(final, "collected.ok")):
            return None, "not collected"
        return compare_collected(rd, final, job_id)


def _plan_abandoned(root, job_id, now):
    with root.sub("jobs") as jobs, jobs.sub(job_id) as jd:
        names = jd.listdir()
        if any(n.lower() == "job.ini" for n in names):
            return None, "published"
        if now - jobs.lstat(job_id).st_mtime < ABANDONED_AFTER_S:
            return None, "younger than one hour"
        for n in names:
            st = jd.lstat(n)
            if (st is None or not stat.S_ISREG(st.st_mode) or
                    not (proto.valid_file_name(n) or n == "job.tmp")):
                return None, "unexpected entry %r" % n
            if now - st.st_mtime < ABANDONED_AFTER_S:
                return None, "younger than one hour"
        return sorted(names), None


def cleanup(cfg, apply):
    store = os.path.abspath(cfg["store"])
    report = {"deleted" if apply else "would_delete": [], "kept": []}
    report.update(target_info(cfg))
    target = report["deleted" if apply else "would_delete"]
    now = time.time()
    with open_root(cfg) as root:
        with root.sub("results") as results:
            names = sorted(results.listdir())
        for job_id in names:
            with root.sub("results") as results:
                if not proto.valid_job_id(job_id) or results.kind(job_id) != "dir":
                    continue
            files, why = _plan_result(root, store, job_id)
            if files is None:
                report["kept"].append({"entry": "results/" + job_id, "reason": why})
                continue
            if apply:
                with root.sub("results") as results:
                    with results.sub(job_id) as rd:
                        for rel in files:
                            parts = rel.split("/")
                            if len(parts) == 2:
                                with rd.sub(parts[0]) as sd:
                                    sd.unlink(parts[1])
                            else:
                                rd.unlink(rel)
                        for sub in ("files", "job"):
                            if rd.kind(sub) == "dir":
                                rd.rmdir(sub)
                    results.rmdir(job_id)
            target.append("results/" + job_id)
        with root.sub("jobs") as jobs:
            names = sorted(jobs.listdir())
        for job_id in names:
            with root.sub("jobs") as jobs:
                if not proto.valid_job_id(job_id) or jobs.kind(job_id) != "dir":
                    continue
            files, why = _plan_abandoned(root, job_id, now)
            if files is None:
                if why != "published":
                    report["kept"].append({"entry": "jobs/" + job_id, "reason": why})
                continue
            if apply:
                with root.sub("jobs") as jobs:
                    with jobs.sub(job_id) as jd:
                        for n in files:
                            jd.unlink(n)
                    jobs.rmdir(job_id)
            target.append("jobs/" + job_id)
    return report


# ---------------------------------------------------------------- main

def _parser():
    p = Parser(prog="w9xrun", description="W9xRunner Linux CLI")
    p.add_argument("--config")
    p.add_argument("--root")
    p.add_argument("--root-id")
    p.add_argument("--mount-check", choices=("cifs", "gvfs", "none"))
    p.add_argument("--mount-source")
    p.add_argument("--store")
    p.add_argument("--target", help="target name ([target-<name>] section)")
    p.add_argument("--json", action="store_true")
    sub = p.add_subparsers(dest="command", parser_class=Parser)
    for name in ("submit", "run"):
        s = sub.add_parser(name)
        s.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="remote timeout, seconds")
        s.add_argument("--file", action="append", default=[], help="input file (repeatable)")
        s.add_argument("--collect", action="append", default=[], help="output pattern (repeatable)")
        if name == "run":
            s.add_argument("--wait-timeout", type=float, help="local wait limit, seconds")
        s.add_argument("exe")
    w = sub.add_parser("wait")
    w.add_argument("job_id")
    w.add_argument("--timeout", type=float, help="local wait limit, seconds")
    sub.add_parser("status")
    c = sub.add_parser("cleanup")
    c.add_argument("--apply", action="store_true")
    return p


def split_argv(argv):
    """Everything after the first '--' goes to the executable (DESIGN 8)."""
    if "--" in argv:
        i = argv.index("--")
        return argv[:i], argv[i + 1:], True
    return argv, [], False


def _emit(as_json, obj, text):
    if as_json:
        sys.stdout.write(json.dumps(obj, indent=2, sort_keys=True) + "\n")
    elif text:
        sys.stdout.write(text + "\n")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    as_json = "--json" in split_argv(argv)[0]
    try:
        head, exe_args, has_sep = split_argv(argv)
        ns = _parser().parse_args(head)
        if ns.command is None:
            raise UsageError("a command is required: submit, wait, run, status or cleanup")
        if has_sep and ns.command not in ("submit", "run"):
            raise UsageError("'--' is only valid with submit and run")
        cfg = load_config(ns)
        if ns.command in ("submit", "run"):
            job_id = submit(cfg, ns.exe, exe_args, ns.file, ns.timeout, ns.collect)
            if ns.command == "submit":
                _emit(as_json, dict(target_info(cfg), job_id=job_id), job_id)
                return 0
            limit = ns.wait_timeout if ns.wait_timeout is not None else ns.timeout + 600
            final = wait(cfg, job_id, limit, progress=not as_json)
        elif ns.command == "wait":
            job_id = ns.job_id
            final = wait(cfg, job_id, ns.timeout, progress=not as_json)
        elif ns.command == "status":
            st = status(cfg)
            rn = st["runner"]
            # 0.1.0 printed the configured root; a nested root prints the opened one
            head = "root: %s (valid)" % (st["root"] if st["root_dir"] is None else st["operational_root"])
            if st["target"]:
                head = "target: %s, %s" % (st["target"], head)
            if st["marker_computer"]:
                head += ", bound to computer %s" % st["marker_computer"]
            text = [head, "runner: %s" % rn["liveness"]]
            if rn["instance"]:
                text[-1] += " (instance %s, seq %s, state %s%s%s)" % (
                    rn["instance"], rn["seq"], rn["state"],
                    ", job " + rn["job_id"] if rn["job_id"] else "",
                    ", " + rn["detail"] if rn["detail"] else "")
            for cat in ("pending", "running", "incomplete", "complete", "collected", "unpublished", "unknown"):
                for e in st["entries"].get(cat, []):
                    text.append("%-11s %s" % (cat, e))
            _emit(as_json, st, "\n".join(text))
            return 0
        else:
            rep = cleanup(cfg, ns.apply)
            verb = "deleted" if ns.apply else "would delete"
            lines = ["%s %s" % (verb, e) for e in rep["deleted" if ns.apply else "would_delete"]]
            lines += ["kept %s: %s" % (k["entry"], k["reason"]) for k in rep["kept"]]
            if not ns.apply and rep["would_delete"]:
                lines.append("(dry run; use cleanup --apply to delete)")
            _emit(as_json, rep, "\n".join(lines) or "nothing to clean up")
            return 0

        if final is None:
            _emit(as_json, dict(target_info(cfg), job_id=job_id, state="waiting",
                                local_exit_status=proto.EXIT_WAIT_TIMEOUT),
                  None)
            sys.stderr.write("w9xrun: %s not finished within the local wait limit\n" % job_id)
            return proto.EXIT_WAIT_TIMEOUT
        info = summarize(job_id, final, cfg)
        if as_json:
            _emit(True, info, None)
        else:
            if ns.command == "run":
                sys.stdout.flush()
                with open(info["stdout_path"], "rb") as f:
                    sys.stdout.buffer.write(f.read())
                sys.stdout.buffer.flush()
                with open(info["stderr_path"], "rb") as f:
                    sys.stderr.buffer.write(f.read())
                sys.stderr.buffer.flush()
            sys.stderr.write(summary_line(info) + "\n")
        return info["local_exit_status"]
    except (UsageError, RootError, proto.ProtocolError, OSError) as e:
        msg = str(e) if not isinstance(e, OSError) or not e.filename else "%s: %s" % (e.filename, e.strerror)
        if as_json:
            _emit(True, {"error": msg, "local_exit_status": LOCAL_ERROR}, None)
        sys.stderr.write("w9xrun: %s\n" % msg)
        return LOCAL_ERROR


if __name__ == "__main__":
    sys.exit(main())
