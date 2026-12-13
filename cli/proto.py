"""W9xRunner protocol 1.0: INI subset, names, job/result/heartbeat formats.

Mirrors runner/ini.c, names.c, job.c (docs/PROTOCOL.md). Standard library only.
"""
import re
import secrets
import time
import zlib

PROTOCOL = "1.0"
VERSION = "0.2.0"

INI_MAX_FILE = 8192
INI_MAX_LINE = 512
INI_MAX_VALUE = 255
MAX_NAME = 64
MAX_ARGS = 32
MAX_ARG = 255
MAX_CMDLINE = 1023
MAX_FILES = 64
MAX_FILE_SIZE = 16 * 1024 * 1024
MAX_JOB_SIZE = 64 * 1024 * 1024
MAX_COLLECT = 16
MAX_COLLECTED = 64
MAX_TIMEOUT = 86400
HEARTBEAT_MS = 2000

STATES = ("completed", "failed_to_start", "timed_out", "interrupted",
          "infrastructure_error", "rejected")


class ProtocolError(Exception):
    pass


class VersionError(ProtocolError):
    pass


class MarkerError(ProtocolError):
    pass


# ---------------------------------------------------------------- INI

_KEY = re.compile(r"[a-z][a-z0-9_]{0,31}\Z")
_SECTION = re.compile(r"[a-z0-9_-]{1,32}\Z")


def parse_ini(data):
    """Parses bytes; returns {section: {key: value}} in file order."""
    if len(data) > INI_MAX_FILE:
        raise ProtocolError("file too large")
    sections = {}
    current = None
    lines = data.split(b"\n")
    for n, raw in enumerate(lines, 1):
        last = n == len(lines)
        if last and raw == b"":
            break
        if raw.endswith(b"\r"):
            if last:
                raise ProtocolError("line %d: CR without LF" % n)
            raw = raw[:-1]
        if any(b < 0x20 or b > 0x7E for b in raw):
            raise ProtocolError("line %d: invalid byte" % n)
        if len(raw) > INI_MAX_LINE:
            raise ProtocolError("line %d: line too long" % n)
        s = raw.decode("ascii")
        if s == "" or s[0] == ";":
            continue
        if s[0] == " ":
            raise ProtocolError("line %d: leading space" % n)
        if s[0] == "[":
            if not s.endswith("]") or not _SECTION.match(s[1:-1]):
                raise ProtocolError("line %d: bad section header" % n)
            if s[1:-1] in sections:
                raise ProtocolError("line %d: duplicate section" % n)
            current = sections[s[1:-1]] = {}
            continue
        key, eq, value = s.partition("=")
        if not eq:
            raise ProtocolError("line %d: missing '='" % n)
        if current is None:
            raise ProtocolError("line %d: key before section" % n)
        if not _KEY.match(key):
            raise ProtocolError("line %d: bad key" % n)
        if len(value) > INI_MAX_VALUE:
            raise ProtocolError("line %d: value too long" % n)
        if key in current:
            raise ProtocolError("line %d: duplicate key" % n)
        current[key] = value
    return sections


def format_ini(section, items):
    """items: iterable of (key, value). Values are str or int."""
    out = ["[%s]" % section]
    for k, v in items:
        v = str(v)
        if not _KEY.match(k) or len(v) > INI_MAX_VALUE or any(not " " <= c <= "~" for c in v):
            raise ProtocolError("cannot format %s=%r" % (k, v))
        out.append("%s=%s" % (k, v))
    data = ("\r\n".join(out) + "\r\n").encode("ascii")
    if len(data) > INI_MAX_FILE:
        raise ProtocolError("file too large")
    return data


def single_section(sections, name):
    if list(sections) != [name]:
        raise ProtocolError("expected exactly one [%s] section" % name)
    return sections[name]


def parse_uint(s, maximum, minimum=0):
    if s is None or not re.fullmatch(r"0|[1-9][0-9]{0,9}", s):
        raise ProtocolError("invalid number %r" % s)
    v = int(s)
    if not minimum <= v <= maximum:
        raise ProtocolError("number out of range %r" % s)
    return v


def check_protocol(s):
    m = re.fullmatch(r"(0|[1-9][0-9]{0,4})\.(0|[1-9][0-9]{0,4})", s or "")
    if not m or int(m.group(1)) > 0xFFFF or int(m.group(2)) > 0xFFFF or m.group(1) != "1":
        raise VersionError("missing or unsupported protocol version %r" % s)


def parse_hex8(s):
    if s is None or not re.fullmatch(r"[0-9a-f]{8}", s):
        raise ProtocolError("invalid crc32 %r" % s)
    return int(s, 16)


def crc32(data, crc=0):
    return zlib.crc32(data, crc) & 0xFFFFFFFF


# ---------------------------------------------------------------- names

_JOB_ID = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{8}\Z")
_ROOT_ID = re.compile(r"[a-z0-9-]{8,64}\Z")
_SHAPE = re.compile(r"[A-Za-z0-9_.-]{1,64}\Z")
_PATTERN = re.compile(r"[A-Za-z0-9_.*?-]{1,64}\Z")
_RESERVED = {"con", "prn", "aux", "nul", "clock", "config", "emmxxxx0", "xmsxxxx0",
             "setverxx", "scsimgr", "ifs"} | {"com%d" % i for i in range(1, 10)} | \
            {"lpt%d" % i for i in range(1, 10)}


def valid_job_id(s):
    return isinstance(s, str) and bool(_JOB_ID.match(s))


def valid_root_id(s):
    return isinstance(s, str) and bool(_ROOT_ID.match(s))


def _dots_ok(s):
    return not s.endswith(".") and ".." not in s


def valid_file_name(s):
    return (isinstance(s, str) and bool(_SHAPE.match(s)) and _dots_ok(s)
            and (s[0].isalnum() or s[0] == "_")
            and s.split(".", 1)[0].lower() not in _RESERVED)


def valid_pattern(s):
    return isinstance(s, str) and bool(_PATTERN.match(s)) and _dots_ok(s)


_ROOT_DIR = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,7}\Z")
_PROTOCOL_DIRS = {"jobs", "running", "results"}
_COMPUTER = re.compile(r"[A-Za-z0-9!@#$%^&()_'{}.~-]{1,15}\Z")


def valid_root_dir(s):
    """PROTOCOL 2.2: nested root directory name (mirrors w9x_valid_root_dir)."""
    return (isinstance(s, str) and bool(_ROOT_DIR.match(s))
            and s.lower() not in _RESERVED and s.lower() not in _PROTOCOL_DIRS)


def valid_computer_name(s):
    """PROTOCOL 3: marker computer= value (mirrors w9x_valid_computer_name)."""
    return isinstance(s, str) and bool(_COMPUTER.match(s))


MARKER_SECTION = "w9xrunner-root"


def check_marker(data, root_id, root_dir="", computer=None):
    """PROTOCOL 3, mirrors w9x_marker_check. root_dir "" is the share-level root;
    computer None checks only the syntax of computer= (the CLI). Returns the
    marker section; raises MarkerError."""
    try:
        s = single_section(parse_ini(data), MARKER_SECTION)
    except ProtocolError as e:
        raise MarkerError("invalid root marker: %s" % e) from e
    if s.get("format") != "1":
        raise MarkerError("root marker has an unknown format")
    if s.get("root_id") != root_id:
        raise MarkerError("root marker root_id does not match the configuration")
    v = s.get("root_dir")
    if not root_dir:
        if v is not None:
            raise MarkerError("root marker belongs to a nested root (it has root_dir=%s)" % v)
    elif v is None or not valid_root_dir(v) or v.lower() != root_dir.lower():
        raise MarkerError("root marker root_dir %r does not name the root directory %s"
                          % (v, root_dir))
    v = s.get("computer")
    if v is not None:
        if not valid_computer_name(v):
            raise MarkerError("root marker has an invalid computer name")
        if computer is not None and computer == "":
            raise MarkerError("root marker is bound to a computer; this computer's name is unavailable")
        if computer is not None and v.lower() != computer.lower():
            raise MarkerError("root marker is bound to another computer")
    return s


def match(pattern, name):
    """Case-insensitive; '*' any run (dots included), '?' one character."""
    rx = "".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in pattern)
    return re.fullmatch(rx, name, re.IGNORECASE | re.ASCII | re.DOTALL) is not None


def valid_arg(a):
    if not isinstance(a, str) or len(a) > MAX_ARG:
        return False
    if any(not " " <= c <= "~" or c == '"' for c in a):
        return False
    return not (" " in a and a.endswith("\\"))


def build_cmdline(exe_path, args):
    """Returns the command line the runner builds, or None if invalid."""
    if '"' in exe_path or not all(valid_arg(a) for a in args):
        return None
    parts = ['"%s"' % exe_path]
    for a in args:
        parts.append('"%s"' % a if a == "" or " " in a else a)
    s = " ".join(parts)
    return s if len(s) <= MAX_CMDLINE else None


def cmdline_length(exe_prefix_len, exe_name, args):
    """Length of the runner's command line given max_exe_path (PROTOCOL 11)."""
    n = exe_prefix_len + len(exe_name)
    for a in args:
        n += 1 + len(a) + (2 if a == "" or " " in a else 0)
    return n


def new_job_id():
    return time.strftime("%Y%m%d-%H%M%S", time.gmtime()) + "-" + secrets.token_hex(4)


# ---------------------------------------------------------------- job.ini

def format_job(job_id, exe, args, timeout_s, files, collect):
    """files: list of (name, size, crc). Validates everything first."""
    if not valid_job_id(job_id):
        raise ProtocolError("invalid job id")
    if not 1 <= timeout_s <= MAX_TIMEOUT:
        raise ProtocolError("timeout must be 1-%d seconds" % MAX_TIMEOUT)
    if len(args) > MAX_ARGS:
        raise ProtocolError("at most %d arguments" % MAX_ARGS)
    for a in args:
        if not valid_arg(a):
            raise ProtocolError("invalid argument %r (PROTOCOL 6.1)" % a)
    if not 1 <= len(files) <= MAX_FILES:
        raise ProtocolError("1-%d files per job" % MAX_FILES)
    seen = {"job.ini", "job.tmp"}
    total = 0
    for name, size, _ in files:
        if not valid_file_name(name):
            raise ProtocolError("invalid file name %r (PROTOCOL 4.2)" % name)
        if name.lower() in seen:
            raise ProtocolError("file name collision %r (case-insensitive)" % name)
        seen.add(name.lower())
        if size > MAX_FILE_SIZE:
            raise ProtocolError("%s is larger than 16 MiB" % name)
        total += size
    if total > MAX_JOB_SIZE:
        raise ProtocolError("job larger than 64 MiB")
    if exe.lower() not in seen - {"job.ini", "job.tmp"}:
        raise ProtocolError("executable not in the file list")
    if len(collect) > MAX_COLLECT:
        raise ProtocolError("at most %d collect patterns" % MAX_COLLECT)
    for p in collect:
        if not valid_pattern(p):
            raise ProtocolError("invalid collect pattern %r" % p)
    items = [("protocol", PROTOCOL), ("job_id", job_id), ("executable", exe),
             ("argc", len(args))]
    items += [("arg%d" % (i + 1), a) for i, a in enumerate(args)]
    items += [("timeout_s", timeout_s), ("file_count", len(files))]
    for i, (name, size, crc) in enumerate(files, 1):
        items += [("file%d" % i, name), ("file%d_size" % i, size),
                  ("file%d_crc32" % i, "%08x" % crc)]
    items.append(("collect_count", len(collect)))
    items += [("collect%d" % (i + 1), p) for i, p in enumerate(collect)]
    return format_ini("job", items)


def parse_job(data, dir_id):
    """Validates job.ini like runner/job.c; returns a dict."""
    s = single_section(parse_ini(data), "job")
    check_protocol(s.get("protocol"))
    if not valid_job_id(s.get("job_id")) or s["job_id"] != dir_id:
        raise ProtocolError("job_id missing or different from the directory name")
    argc = parse_uint(s.get("argc"), MAX_ARGS)
    args = []
    for i in range(1, argc + 1):
        a = s.get("arg%d" % i)
        if a is None or not valid_arg(a):
            raise ProtocolError("argument missing or invalid")
        args.append(a)
    timeout = parse_uint(s.get("timeout_s"), MAX_TIMEOUT, 1)
    nfiles = parse_uint(s.get("file_count"), MAX_FILES, 1)
    files, seen, total = [], {"job.ini", "job.tmp"}, 0
    for i in range(1, nfiles + 1):
        name = s.get("file%d" % i)
        if name is None or not valid_file_name(name) or name.lower() in seen:
            raise ProtocolError("file name missing, invalid or colliding")
        seen.add(name.lower())
        size = parse_uint(s.get("file%d_size" % i), MAX_FILE_SIZE)
        total += size
        if total > MAX_JOB_SIZE:
            raise ProtocolError("job larger than 64 MiB")
        files.append((name, size, parse_hex8(s.get("file%d_crc32" % i))))
    exe = s.get("executable")
    if exe is None or exe.lower() not in {f[0].lower() for f in files}:
        raise ProtocolError("executable missing or not in the file list")
    ncollect = parse_uint(s.get("collect_count"), MAX_COLLECT)
    collect = []
    for i in range(1, ncollect + 1):
        p = s.get("collect%d" % i)
        if p is None or not valid_pattern(p):
            raise ProtocolError("collect pattern missing or invalid")
        collect.append(p)
    return {"job_id": dir_id, "executable": exe, "args": args, "timeout_s": timeout,
            "files": files, "collect": collect}


# ---------------------------------------------------------------- result.ini

def parse_result(data, job_id):
    s = single_section(parse_ini(data), "result")
    check_protocol(s.get("protocol"))
    if s.get("job_id") != job_id:
        raise ProtocolError("result.ini job_id does not match")
    if s.get("state") not in STATES:
        raise ProtocolError("invalid state %r" % s.get("state"))
    r = dict(s)
    r["exit_code"] = (parse_uint(s.get("exit_code"), 0xFFFFFFFF)
                      if s["state"] == "completed" else None)
    outputs = {}
    for name in ("stdout", "stderr"):
        outputs[name + ".txt"] = (parse_uint(s.get(name + "_size"), 0xFFFFFFFF),
                                  parse_hex8(s.get(name + "_crc32")))
    n = parse_uint(s.get("collected_count"), MAX_COLLECTED)
    collected = []
    for i in range(1, n + 1):
        name = s.get("collected%d" % i)
        if name is None or not valid_file_name(name):
            raise ProtocolError("invalid collected file name")
        collected.append((name, parse_uint(s.get("collected%d_size" % i), 0xFFFFFFFF),
                          parse_hex8(s.get("collected%d_crc32" % i))))
    r["outputs"] = outputs
    r["collected"] = collected
    return r


# ---------------------------------------------------------------- heartbeat

def parse_heartbeat(data):
    """Validates the trailing crc32 line (PROTOCOL 11); returns the section."""
    if not 16 <= len(data) <= INI_MAX_FILE:
        raise ProtocolError("heartbeat has an invalid length")
    body = data
    if body.endswith(b"\n"):
        body = body[:-1]
    if body.endswith(b"\r"):
        body = body[:-1]
    pos = body.rfind(b"\n") + 1
    last = body[pos:]
    if len(last) != 14 or not last.startswith(b"crc32="):
        raise ProtocolError("heartbeat has no crc32 line")
    if parse_hex8(last[6:].decode("ascii", "replace")) != crc32(data[:pos]):
        raise ProtocolError("heartbeat crc32 mismatch")
    s = single_section(parse_ini(data), "runner")
    check_protocol(s.get("protocol"))
    return s


def format_heartbeat(instance, seq, state, job_id="", max_exe_path=45,
                     local_time="2026-12-06T00:00:00", detail=""):
    """Python twin of w9x_format_heartbeat (used by the simulated runner)."""
    body = format_ini("runner", [
        ("protocol", PROTOCOL), ("runner_version", VERSION), ("instance", instance),
        ("seq", seq), ("state", state), ("job_id", job_id), ("heartbeat_ms", HEARTBEAT_MS),
        ("max_exe_path", max_exe_path), ("local_time", local_time),
        ("detail", detail[:120])])
    pad = 512 - 16 - len(body)
    body += b";" + b" " * (pad - 3) + b"\r\n"
    return body + b"crc32=%08x\r\n" % crc32(body)


# ---------------------------------------------------------------- exit codes

EXIT_CODES = {"failed_to_start": 101, "timed_out": 102, "interrupted": 103,
              "infrastructure_error": 104, "rejected": 104}
EXIT_LOCAL_ERROR = 105
EXIT_WAIT_TIMEOUT = 106


def local_exit_status(state, exit_code):
    """DESIGN 8.1: remote 0-99 passed through, >= 100 -> 100, others fixed."""
    if state == "completed":
        return exit_code if exit_code <= 99 else 100
    return EXIT_CODES[state]


def exit_code_forms(code):
    if code is None:
        return {"exit_code": None, "exit_code_hex": None, "exit_code_signed": None}
    return {"exit_code": code, "exit_code_hex": "0x%08X" % code,
            "exit_code_signed": code - (1 << 32) if code >= 1 << 31 else code}
