#!/usr/bin/env python3
"""Static inspection of the runner executable (ROADMAP M1).

    tools/inspect.py BUILD_DIR

BUILD_DIR holds W9XRUN.EXE, w9xrun.map and the runner's .obj files, as left by
`make runner`. WATCOM must point at the OpenWatcom installation. Reports:

  - file size, PE header fields, sections, stack and heap reserves;
  - imported DLLs and functions (objdump -p);
  - static data size (DGROUP, _BSS) and the largest static symbols (map);
  - an instruction scan of every linked module: the runner's own objects and
    each runtime library module named in the map, disassembled with wdis.

Everything here is static: it says what the executable contains, not what a
given CPU or Windows version will do with it. Exit status 1 if an instruction
newer than the i486 appears in any module, if an import other than the ones in
EXPECTED_IMPORTS (D-025) appears, or if a linked module could not be scanned.
"""
import os
import re
import subprocess
import sys
import tempfile

# D-025: any KERNEL32 function; from USER32 only CharUpperA (OpenWatcom runtime startup).
EXPECTED_IMPORTS = {"KERNEL32.DLL": None, "USER32.DLL": {"CharUpperA"}}

X87 = re.compile(r"^f")       # every x87 mnemonic starts with f; no integer one does
I486 = {"bswap", "cmpxchg", "xadd", "invd", "wbinvd", "invlpg"}
PENTIUM = {"cpuid", "rdtsc", "rdmsr", "wrmsr", "cmpxchg8b", "rsm", "rdpmc"}
P6 = {"ud2", "sysenter", "sysexit"}
PREFIXES = {"rep", "repe", "repz", "repne", "repnz", "lock"}
INSN = re.compile(r"^[0-9A-F]{4,8}  [0-9A-F]{2}(?: [0-9A-F]{2})*\s*\t+([a-z][a-z0-9.]*)(?:\s+(\S.*))?$")
SEGMENT = re.compile(r"^Segment: (\S+) .* ([0-9A-F]{8}) bytes$")


def run(*cmd):
    env = dict(os.environ, LC_ALL="C")
    return subprocess.run(cmd, check=True, capture_output=True, text=True, env=env).stdout


def classify(mnemonic, operands):
    m = mnemonic
    if m.startswith("cmov") or m.startswith("fcmov") or m in ("fcomi", "fcomip", "fucomi",
                                                                 "fucomip"):
        return "p6"
    if X87.match(m):
        return "x87"
    if re.search(r"\b(x?mm[0-9])\b", operands or "") or m in ("emms", "movd", "movq"):
        return "mmx/sse"
    if m in P6:
        return "p6"
    if m in PENTIUM:
        return "pentium"
    if m in I486:
        return "i486"
    return None


def scan(path):
    """Returns ({class: {mnemonic: count}}, instruction count, {segment: bytes})."""
    found, total, segs = {}, 0, {}
    for line in run("wdis", path).splitlines():
        sm = SEGMENT.match(line)
        if sm:
            segs[sm.group(1)] = segs.get(sm.group(1), 0) + int(sm.group(2), 16)
            continue
        m = INSN.match(line)
        if not m:
            continue
        mnem, ops = m.group(1), m.group(2) or ""
        if mnem in PREFIXES and ops:
            mnem, _, ops = ops.partition(" ")
        total += 1
        c = classify(mnem, ops)
        if c:
            found.setdefault(c, {}).setdefault(mnem, 0)
            found[c][mnem] += 1
    return found, total, segs


def parse_map(text):
    modules, symbols, sizes = [], [], {}
    module = None
    for line in text.splitlines():
        if line.startswith("Module: "):
            module = line[8:]
            modules.append(module)
            continue
        m = re.match(r"^([0-9a-f]{8})[*+ ]\s+(\S+)$", line)
        if m and module:
            symbols.append((int(m.group(1), 16), m.group(2), module))
        m = re.match(r"^(\S+)\s+(?:\S+\s+)*([0-9a-f]{8})\s+([0-9a-f]{8})$", line)
        if m and m.group(1) in ("_TEXT", "CONST", "CONST2", "_DATA", "_BSS", "DGROUP", ".idata"):
            sizes[m.group(1)] = (int(m.group(2), 16), int(m.group(3), 16))
    return modules, symbols, sizes


def main(argv):
    if len(argv) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    build = argv[1]
    exe = os.path.join(build, "W9XRUN.EXE")
    with open(os.path.join(build, "w9xrun.map"), encoding="latin-1") as f:
        modules, symbols, sizes = parse_map(f.read())
    problems = []

    # ------------------------------------------------------------ PE header
    pe = run("objdump", "-p", exe)
    print("== File")
    print("  %s: %d bytes" % (exe, os.path.getsize(exe)))
    for key in ("Magic", "MajorOperatingSystemVersion", "MinorOperatingSystemVersion",
                "MajorSubsystemVersion", "MinorSubsystemVersion", "Subsystem",
                "SizeOfStackReserve", "SizeOfStackCommit", "SizeOfHeapReserve",
                "SizeOfHeapCommit", "SizeOfImage", "DllCharacteristics"):
        m = re.search(r"^%s\s+(.*)$" % key, pe, re.M)
        if m:
            print("  %-28s %s" % (key, m.group(1).strip()))

    print("== Sections (objdump -h)")
    for line in run("objdump", "-h", exe).splitlines():
        m = re.match(r"^\s*\d+\s+(\S+)\s+([0-9a-f]{8})", line)
        if m:
            print("  %-10s %7d bytes" % (m.group(1), int(m.group(2), 16)))

    # ------------------------------------------------------------ imports
    print("== Imports")
    dll, imports = None, {}
    for line in pe.splitlines():
        m = re.match(r"^\s*DLL Name: (\S+)", line)
        if m:
            dll = m.group(1)
            imports[dll] = []
            continue
        m = re.match(r"^\s+[0-9a-f]+\s+(?:<none>\s+)?([0-9a-f]+)\s+(\w+)$", line)
        if dll and m:
            imports[dll].append(m.group(2))
    for d in sorted(imports):
        print("  %s (%d): %s" % (d, len(imports[d]), " ".join(sorted(imports[d]))))
        if d.upper() not in EXPECTED_IMPORTS:
            problems.append("unexpected import DLL " + d)
        elif EXPECTED_IMPORTS[d.upper()] is not None:
            for fn in sorted(set(imports[d]) - EXPECTED_IMPORTS[d.upper()]):
                problems.append("unexpected import %s!%s" % (d, fn))

    # ------------------------------------------------------------ static data
    print("== Static data (map)")
    for name in ("_TEXT", "CONST", "CONST2", "_DATA", "_BSS", "DGROUP"):
        if name in sizes:
            print("  %-8s %7d bytes" % (name, sizes[name][1]))

    # ------------------------------------------------------------ instructions
    print("== Instruction scan (wdis, per linked module)")
    watcom = os.environ.get("WATCOM")
    if not watcom:
        print("  WATCOM not set", file=sys.stderr)
        return 2
    totals, per_class, unscanned, nmods, own = 0, {}, [], 0, []
    with tempfile.TemporaryDirectory(prefix="w9x-inspect-") as tmp:
        extracted = {}                  # library path -> extraction directory
        for mod in modules:
            m = re.match(r"^(.*\.lib)\((.*)\)$", mod)
            if m:
                lib, member = m.group(1), m.group(2)
                if lib not in extracted:
                    extracted[lib] = os.path.join(tmp, str(len(extracted)))
                    os.mkdir(extracted[lib])
                    run("wlib", "-q", "-x", "-d=" + extracted[lib], lib)
                # wlib writes each member as its name before the first dot, cut to 8
                obj = os.path.join(extracted[lib], member.split(".")[0][:8] + ".o")
            else:
                obj = os.path.join(build, mod.split("(")[0])
            if not os.path.isfile(obj):
                unscanned.append(mod)
                continue
            found, n, segs = scan(obj)
            totals += n
            nmods += 1
            if not m:
                own.append((mod.split("(")[0], segs))
            for c, ms in found.items():
                for mn, k in ms.items():
                    per_class.setdefault(c, []).append((os.path.basename(mod), mn, k))
    print("  modules scanned: %d of %d, instructions: %d" % (nmods, len(modules), totals))
    print("  runner objects (bytes per segment, from wdis):")
    for name, segs in own:
        print("    %-10s " % name + "  ".join("%s=%d" % kv for kv in sorted(segs.items()) if kv[1]))
    for c in ("x87", "i486", "pentium", "p6", "mmx/sse"):
        hits = per_class.get(c, [])
        print("  %-8s %s" % (c, ", ".join("%s %s x%d" % h for h in hits) or "none"))
        if hits and c in ("pentium", "p6", "mmx/sse"):
            problems.append("%s instructions present" % c)
    for mod in unscanned:
        problems.append("module not scanned: " + mod)

    print("== Result")
    for p in problems:
        print("  PROBLEM: " + p)
    print("  %s" % ("no problems found by static inspection" if not problems else
                    "%d problem(s)" % len(problems)))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
