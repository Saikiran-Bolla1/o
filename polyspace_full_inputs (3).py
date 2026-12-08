#!/usr/bin/env python3
r"""
polyspace_full_inputs.py
========================
Works out everything Polyspace needs from a FINISHED build
(EB tresos + Eclipse + HighTec GCC) and writes ready-to-use input files.

Requires: Python 3 only. This file is STANDALONE: it does not need collect_qac_files.py
or any output of the QAC scripts. It reads the build folders and the build log directly.
You can keep it in any folder.

--------------------------------------------------------------------------------
BEFORE YOU RUN
--------------------------------------------------------------------------------
 1. Run the tresos generation (so the *_Cfg.c / *_Lcfg.c / *_PBcfg.c files exist).
 2. Do a FULL build (clean + build) with the preprocessed output kept:
      - add  -save-temps  (keeps the .i files)   and/or  -MD -MF $(@:.o=.d)  (.d files)
        to the compiler flags. The .i files are the best source of information.
 3. Save the compile commands in a log file (needed for -I and -D):
      - Eclipse: Console view -> click inside -> Ctrl+A, Ctrl+C -> paste into build.log
        (turn on verbose make output, e.g. V=1, so full command lines are shown)
      - or on the command line:   make -n -B > build.log 2>&1

--------------------------------------------------------------------------------
WHICH FOLDERS TO GIVE (--build-dir / --extra-dir)
--------------------------------------------------------------------------------
 Give folders that contain BUILD RESULTS: the .i, .d (and .o) files.
 Do NOT give the tresos generated-source folder (output\generated\src / include):
 the generated *_Cfg.c / .h files are found automatically through the .i/.d files
 and the build log. That folder only has to still exist on disk.

   Situation                                           What to pass
   --------------------------------------------------  ---------------------------
   All .i/.d files are under one folder (e.g. Debug)   --build-dir only
   Application and tresos results are in 2 folders     --build-dir + --extra-dir
   One common parent holds both                        --build-dir with the parent
                                                        (old/unrelated builds below
                                                        it would be included too)

 How to find the folders (cmd, from the project root):
      dir /s /b *.i
      dir /s /b *.d
 Every folder printed is a build folder. If tresos files (e.g. Can_Cfg.i, Dio_Lcfg.i)
 appear in a second tree, add that tree with --extra-dir (can be repeated).
 Typical (not guaranteed) places: <project>\Debug, <project>\output\obj, <project>\output\bin.
 Paths may be absolute or relative; use quotes if they contain spaces.

--------------------------------------------------------------------------------
EXAMPLES
--------------------------------------------------------------------------------
 One build folder:
   python polyspace_full_inputs.py --build-dir "C:\proj\Debug" --log "C:\temp\build.log" --out ps_input

 Two build folders (application + tresos), with compiler info:
   python polyspace_full_inputs.py --build-dir "C:\proj\App\Debug" ^
          --extra-dir "C:\proj\tresos\output\obj" --log "C:\temp\build.log" ^
          --base-dir "C:\proj\App\Debug" --gcc tricore-gcc --cflags "-mcpu=tc27xx" ^
          --ps-target tricore --ps-compiler gnu4.9 --out ps_input

 Code Prover (needs all function bodies, so do not --exclude BSW sources):
   ... --mode codeprover

 Check only your own code, but keep vendor headers on the include path:
   ... --exclude plugins

--------------------------------------------------------------------------------
WHAT IT DOES
--------------------------------------------------------------------------------
 1. C files        .c files that were really compiled (.i markers, .d files, build log)
 2. Include paths  derived from the real  #include "x.h"  lines: for each include it finds
                   which header was used and which -I folder makes it resolvable.
                   Order follows the build log. Duplicate header names are reported.
 3. Defines        -D macros from the build log, PLUS a list of macros that are tested in
                   #if / #ifdef but defined nowhere (candidates for missing -D).
 4. Enums          every enum (tag, typedef name, constants, values)   -> enums.csv
 5. Globals        file-scope variables (heuristic)                    -> globals.csv
 6. Polyspace      polyspace_sources.txt, polyspace_options.txt, run_polyspace.bat / .sh

--------------------------------------------------------------------------------
OUTPUT FILES (in --out, default ps_input)  -  use a different folder than the QAC one
--------------------------------------------------------------------------------
 c_files.txt, h_files.txt              C files and headers really used
 polyspace_sources.txt                 sources for  -sources-list-file
 polyspace_options.txt                 -lang -target -compiler -I -D ...  for -options-file
 run_polyspace.bat / run_polyspace.sh  command that starts the analysis (no project file needed)
 compile_commands.json                 compilation database (sources + -I + -D) in the standard format
 make_project.bat / make_project.sh    runs polyspace-configure on that database, so POLYSPACE
                                       itself creates the project file (.psprjx) that you can open
                                       in the Polyspace GUI. (This script does not write the
                                       project file by hand: the format is version dependent.)
 include_dirs_final.txt                the -I paths written to the options file
 include_dirs_needed.csv               include folders really needed (flags ones missing in log)
 include_dirs_in_log_but_unused.txt    -I paths in the log that nothing needed
 include_dirs_system_skipped.txt       compiler system folders NOT written as -I
 include_name_conflicts.csv            same header name in several folders (first -I wins)
 includes_unresolved.csv               includes no used header matched (missing or compiled out)
 defines_from_build.txt                -D macros from the log
 compiler_predefined_macros.txt        macros the compiler predefines (needs --gcc)
 compiler_system_includes.txt          the compiler's own include folders (needs --gcc)
 compiler_environment.txt              data sizes, endianness, compiler version (needs --gcc)
 macros_tested_not_defined.csv         macros used in #if/#ifdef but defined nowhere
 enums.csv, globals.csv                enum constants and global variables
 report.txt                            counts and warnings (READ THIS FIRST)

--------------------------------------------------------------------------------
THINGS TO CHECK / LIMITS
--------------------------------------------------------------------------------
 - -target, -compiler and the Code Prover -main-generator options are DEFAULTS/GUESSES.
   Check the supported values for HighTec and your core in the Polyspace documentation
   (override with --ps-target / --ps-compiler / --extra-option).
 - Include paths are derived from files that exist on disk: run this on the machine that
   has the sources. Unreadable files are listed in report.txt.
 - Compiler system folders (path contains hightec, /lib/gcc/, ...) are not written as -I,
   because Polyspace uses its own library headers. Use --keep-system or --system-dir to change.
 - macros_tested_not_defined.csv only gives CANDIDATES; decide for each whether a -D is needed.
   Macros starting with __ are ignored by default (compiler predefined).
 - globals.csv is a heuristic; GCC-specific syntax can confuse it. --no-globals / --no-enums
   skip these parts (faster on big projects).
 - make_project.bat uses "polyspace-configure -output-platform-project ... -compilation-database ...".
   Check this syntax and that your Polyspace version supports it (see the polyspace-configure
   documentation). If not, use run_polyspace.bat instead, or create the project in the GUI and
   add polyspace_options.txt / polyspace_sources.txt.
 - Paths with spaces are written unquoted in the options file; add quotes if Polyspace complains.
 - Tested only on a small sample project, not on a real tresos/HighTec build.
"""
import argparse
import bisect
import csv
import os
import re
import sys
from collections import OrderedDict, defaultdict

import shutil
import subprocess
import types

# ---------------------------------------------------------------------------------------
# Helper functions (copied from collect_qac_files.py so that THIS FILE IS STANDALONE:
# it does not need any other script in the same folder).
# ---------------------------------------------------------------------------------------
# --------------------------------------------------------------------------- helpers
def norm(path):
    """Normalise a path: cygwin / msys style -> drive letter, forward slashes."""
    p = path.strip().strip('"')
    m = re.match(r"^/cygdrive/([a-zA-Z])/(.*)", p)
    if m:
        p = "%s:/%s" % (m.group(1).upper(), m.group(2))
    else:
        m = re.match(r"^/([a-zA-Z])/(.*)", p)      # msys: /c/work/...
        if m and os.name == "nt":
            p = "%s:/%s" % (m.group(1).upper(), m.group(2))
    p = os.path.normpath(p)
    return p.replace("\\", "/")


def key(path):
    """Key for de-duplication (case-insensitive on Windows)."""
    return os.path.normcase(path)


class OrderedSet(object):
    def __init__(self, keep_order=False):
        self._d = {}
        self._keep = keep_order

    def add(self, value):
        self._d.setdefault(key(value), value)

    def update(self, values):
        for v in values:
            self.add(v)

    def __iter__(self):
        if self._keep:                     # first-seen order (needed for -I paths)
            return iter(list(self._d.values()))
        return iter(sorted(self._d.values(), key=key))

    def __len__(self):
        return len(self._d)


def write_list(path, items):
    with open(path, "w") as f:
        for i in items:
            f.write(i + "\n")


# --------------------------------------------------------------------------- 1. .d files
def parse_d_file(filename):
    """Return list of files mentioned as prerequisites in a make dependency file."""
    with open(filename, "r", errors="replace") as f:
        text = f.read()
    text = re.sub(r"\\\r?\n", " ", text)           # join continuation lines
    files = []
    for line in text.splitlines():
        line = re.sub(r"^\S+?:(?=\s|$)", "", line.strip())  # drop 'target:'
        if not line:
            continue
        for tok in re.split(r"(?<!\\)\s+", line):
            tok = tok.replace("\\ ", " ").strip()
            if re.search(r"\.(c|h|inc|hpp|cpp|s)$", tok, re.I):
                files.append(tok)
    return files


def collect_from_d_files(build_dir):
    used = OrderedSet()
    count = 0
    for root, _dirs, names in os.walk(build_dir):
        for n in names:
            if n.lower().endswith(".d"):
                count += 1
                for f in parse_d_file(os.path.join(root, n)):
                    used.add(norm(f))
    print("  parsed %d .d files, %d unique files" % (count, len(used)))
    return used


# --------------------------------------------------------------------------- 1b. .i files
RE_MARKER = re.compile(r'^#\s*(?:line\s+)?\d+\s+"([^"]+)"')


def parse_i_file(filename):
    """Return files named in the line markers of a preprocessed (.i) file."""
    seen = set()
    with open(filename, "r", errors="replace") as f:
        for line in f:
            if not line.startswith("#"):
                continue
            m = RE_MARKER.match(line)
            if not m:
                continue
            p = m.group(1).replace("\\\\", "\\")
            if p.startswith("<"):                 # <built-in>, <command-line>
                continue
            seen.add(p)
    return seen


def collect_from_i_files(build_dir):
    used = OrderedSet()
    count = 0
    for root, _dirs, names in os.walk(build_dir):
        for n in names:
            if n.lower().endswith(".i"):
                count += 1
                for p in parse_i_file(os.path.join(root, n)):
                    used.add(norm(p))
    print("  parsed %d .i files, %d unique files" % (count, len(used)))
    return used


# --------------------------------------------------------------------------- 2. build log
RE_INC = re.compile(r'(?:^|\s)-I\s*("([^"]+)"|\'([^\']+)\'|(\S+))')
RE_DEF = re.compile(r'(?:^|\s)-D\s*("([^"]*)"|\'([^\']*)\'|(\S+))')
RE_SRC = re.compile(r'(?:^|\s)("([^"]+\.c)"|(\S+\.c))(?=\s|$)', re.I)


def parse_build_log(logfile):
    incs, defs, srcs = OrderedSet(keep_order=True), set(), OrderedSet()
    with open(logfile, "r", errors="replace") as f:
        for line in f:
            if " -c " not in line and " -I" not in line:
                continue                          # not a compile command
            for m in RE_INC.finditer(line):
                incs.add(norm(m.group(2) or m.group(3) or m.group(4)))
            for m in RE_DEF.finditer(line):
                defs.add(m.group(2) or m.group(3) or m.group(4))
            if " -c " in line:
                for m in RE_SRC.finditer(line):
                    srcs.add(norm(m.group(2) or m.group(3)))
    print("  log: %d include paths, %d defines, %d .c files"
          % (len(incs), len(defs), len(srcs)))
    return incs, sorted(defs), srcs


# --------------------------------------------------------------------------- 3. compiler
def run(cmd):
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         universal_newlines=True)
    out, err = p.communicate()
    return out, err


def compiler_info(compiler, cflags):
    """Return (system include dirs, predefined macros as 'NAME=VALUE')."""
    flags = cflags.split() if cflags else []
    sysinc, macros = [], []
    try:
        _out, err = run([compiler] + flags + ["-E", "-v", "-x", "c", os.devnull])
        take = False
        for line in err.splitlines():
            if "search starts here" in line:
                take = True
            elif line.startswith("End of search list"):
                take = False
            elif take and line.startswith(" "):
                sysinc.append(norm(line.strip()))
        out, _err = run([compiler] + flags + ["-dM", "-E", "-x", "c", os.devnull])
        for line in out.splitlines():
            m = re.match(r"#define\s+(\S+(?:\([^)]*\))?)\s*(.*)", line)
            if m:
                macros.append("%s=%s" % (m.group(1), m.group(2)) if m.group(2)
                              else m.group(1))
    except OSError as e:
        print("  WARNING: cannot run compiler '%s': %s" % (compiler, e))
    print("  compiler: %d system include dirs, %d predefined macros"
          % (len(sysinc), len(macros)))
    return sysinc, macros



cq = types.SimpleNamespace(norm=norm, key=key, OrderedSet=OrderedSet,
                           parse_d_file=parse_d_file, parse_build_log=parse_build_log,
                           compiler_info=compiler_info)
# ---------------------------------------------------------------------------------------

RE_MARKER = re.compile(r'^#\s*(?:line\s+)?\d+\s+"([^"]+)"')
RE_INCL = re.compile(r'^[ \t]*#[ \t]*include[ \t]*([<"])([^>"\n]+)[>"]', re.M)
RE_COND = re.compile(r'^[ \t]*#[ \t]*(?:if|ifdef|ifndef|elif)\b(.*)$', re.M)
RE_DEFINE = re.compile(r'^[ \t]*#[ \t]*define[ \t]+([A-Za-z_]\w*)', re.M)
RE_IDENT = re.compile(r'(?<![\w.])[A-Za-z_]\w*')
COND_WORDS = {"defined", "if", "ifdef", "ifndef", "elif", "sizeof", "true", "false",
              "__has_include", "__has_attribute", "__has_builtin"}
HDR_EXT = (".h", ".hpp", ".inc")


def read_text(path):
    try:
        with open(path, "r", errors="replace") as f:
            return f.read()
    except (IOError, OSError):
        return None


# ----------------------------------------------------------------------- .i handling
def read_i_chunks(path):
    """Return (chunks [(file, text)], main source file, set of ALL files seen)."""
    chunks, cur, buf, main, allf = [], None, [], None, set()
    with open(path, "r", errors="replace") as f:
        for line in f:
            if line.startswith("#"):
                m = RE_MARKER.match(line)
                if m:
                    p = m.group(1).replace("\\\\", "\\")
                    if p.startswith("<"):
                        continue
                    if buf and cur is not None:
                        chunks.append((cur, "".join(buf)))
                    buf = []
                    cur = cq.norm(p)
                    allf.add(cur)
                    if main is None and cur.lower().endswith(".c"):
                        main = cur
                continue
            buf.append(line)
    if buf and cur is not None:
        chunks.append((cur, "".join(buf)))
    return chunks, main, allf


def parse_enums(text):
    """Yield (tag, typedef_name, [(name, expr, value)]) for all enums in text."""
    for m in re.finditer(r'\benum\s*([A-Za-z_]\w*)?\s*\{([^{}]*)\}', text):
        tag = m.group(1) or ""
        tname = ""
        if "typedef" in text[max(0, m.start() - 14):m.start()]:
            t = re.match(r'\s*([A-Za-z_]\w*)\s*[;,]', text[m.end():m.end() + 80])
            if t:
                tname = t.group(1)
        members, nxt = [], 0
        for raw in m.group(2).split(","):
            raw = raw.strip()
            if not raw:
                continue
            if "=" in raw:
                name, expr = [x.strip() for x in raw.split("=", 1)]
                try:
                    nxt = int(re.sub(r'[uUlL]+$', '', expr), 0)
                    val = nxt
                except ValueError:
                    val = None
                    nxt = None
            else:
                name, expr = raw, ""
                val = nxt
            members.append((name, expr, val))
            nxt = (val + 1) if val is not None else None
        yield tag, tname, members


def split_top_commas(s):
    out, depth, cur = [], 0, []
    for ch in s:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == "," and depth == 0:
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    out.append("".join(cur))
    return out


def classify_decl(stmt):
    """Return list of (name, storage, decl_text) for a file-scope statement."""
    s = re.sub(r'__attribute__\s*\(\(.*?\)\)', ' ', stmt)
    s = re.sub(r'\b__extension__\b', ' ', s)
    s = " ".join(s.split())
    if not s or s.startswith(("typedef", "_Static_assert", "#")):
        return []
    toks = s.split()
    if toks[0] in ("struct", "union", "enum") and len(toks) <= 2:
        return []                               # tag declaration only
    head = s.split("=", 1)[0]
    if "(" in head and not re.search(r'\(\s*\*', head):
        return []                               # function prototype
    storage = "extern" if re.match(r'(extern)\b', s) else \
        ("static" if re.search(r'\bstatic\b', head) else "definition")
    res = []
    for part in split_top_commas(head):
        part = re.sub(r'\[[^\]]*\]', ' ', part)
        fp = re.search(r'\(\s*\*+\s*([A-Za-z_]\w*)', part)
        if fp:
            name = fp.group(1)
        else:
            ids = re.findall(r'[A-Za-z_]\w*', part)
            if not ids:
                continue
            name = ids[-1]
        if name in ("struct", "union", "enum", "const", "volatile", "static", "extern"):
            continue
        res.append((name, storage, s[:140]))
    return res


def scan_globals(text):
    res, depth, parts, seg = [], 0, [], 0
    for m in re.finditer(r'[{};]', text):
        c, p = m.group(), m.start()
        if c == "{":
            if depth == 0:
                parts.append(text[seg:p])
            depth += 1
        elif c == "}":
            if depth == 0:                       # unbalanced chunk: resync
                parts, seg = [], p + 1
                continue
            depth -= 1
            if depth == 0:
                seg = p + 1
                if "".join(parts).rstrip().endswith(")"):   # function body
                    parts = []
        elif depth == 0:                         # ';'
            parts.append(text[seg:p])
            res.extend(classify_decl("".join(parts)))
            parts, seg = [], p + 1
    return res


# ----------------------------------------------------------------------- includes
def derive_includes(headers, texts, log_incs):
    hset = set(cq.key(h) for h in headers)
    by_base = defaultdict(list)
    for h in headers:
        by_base[os.path.basename(h).lower()].append(h)
    needed = defaultdict(set)          # dir -> include names
    conflicts = defaultdict(set)       # name -> dirs
    unresolved = defaultdict(set)      # include name -> includers
    for includer, text in texts.items():
        idir = os.path.dirname(includer)
        for kind, name in RE_INCL.findall(text):
            n = name.strip().replace("\\", "/")
            if n.startswith(("./", "../")) or "/../" in n:
                p = cq.norm(os.path.join(idir, n))
                if cq.key(p) not in hset:
                    unresolved[name].add(includer)
                continue
            base = n.rsplit("/", 1)[-1].lower()
            cands = [h for h in by_base.get(base, []) if h.lower().endswith("/" + n.lower())]
            if not cands:
                unresolved[name].add(includer)
                continue
            cdirs = set(c[:-len(n) - 1] for c in cands)
            if kind == '"' and idir in cdirs:
                continue                           # resolved next to the includer
            for d in cdirs:
                needed[d].add(name)
            if len(cdirs) > 1:
                conflicts[name] |= cdirs
    return needed, conflicts, unresolved


def fix_args(argv, parser):
    """Allow option values that start with '-' (e.g. --cflags "-mcpu=tc27xx")."""
    known = parser._option_string_actions
    out, i = [], 0
    while i < len(argv):
        t = argv[i]
        if (t in known and known[t].nargs != 0 and i + 1 < len(argv)
                and argv[i + 1].startswith("-") and argv[i + 1] not in known):
            out.append(t + "=" + argv[i + 1])
            i += 2
        else:
            out.append(t)
            i += 1
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--build-dir", help="folder searched for *.d and *.i files")
    ap.add_argument("--extra-dir", action="append", default=[], help="more folders (repeatable)")
    ap.add_argument("--log", help="build log (make -n -B or Eclipse console)")
    ap.add_argument("--base-dir", help="build dir, to make relative -I paths in the log absolute")
    ap.add_argument("--gcc", help="real compiler, e.g. tricore-gcc (reads predefined macros)")
    ap.add_argument("--cflags", default="", help='target flags, e.g. "-mcpu=tc27xx"')
    ap.add_argument("--out", default="ps_input")
    ap.add_argument("--mode", choices=["bugfinder", "codeprover"], default="bugfinder")
    ap.add_argument("--ps-target", default="tricore")
    ap.add_argument("--ps-compiler", default="gnu4.9")
    ap.add_argument("--lang", default="C")
    ap.add_argument("--results-dir", default="polyspace_results")
    ap.add_argument("--project-name", default="ecu_project",
                    help="name of the Polyspace project created by make_project.bat")
    ap.add_argument("--exclude", action="append", default=[],
                    help="drop .c files containing this text from the sources list (repeatable)")
    ap.add_argument("--system-dir", action="append",
                    default=["hightec", "/lib/gcc/", "tricore-elf", "powerpc-eabi", "arm-none-eabi"],
                    help="include dirs containing this text are treated as compiler "
                         "system dirs and are NOT written as -I (Polyspace has its own)")
    ap.add_argument("--keep-system", action="store_true", help="write system dirs as -I too")
    ap.add_argument("--minimal-includes", action="store_true",
                    help="only -I dirs really needed; default = all log -I paths + needed ones")
    ap.add_argument("--ignore-prefix", action="append", default=["__"],
                    help="ignore tested-but-undefined macros starting with this (default __)")
    ap.add_argument("--extra-option", action="append", default=[])
    ap.add_argument("--core-only", action="store_true",
                    help="write ONLY c_files.txt, macros.txt and include_paths.txt (nothing else)")
    ap.add_argument("--no-enums", action="store_true")
    ap.add_argument("--no-globals", action="store_true")
    a = ap.parse_args(fix_args(sys.argv[1:], ap))
    if not (a.build_dir or a.log):
        ap.error("give --build-dir and/or --log")
    os.makedirs(a.out, exist_ok=True)
    if a.core_only:
        a.no_enums = a.no_globals = True        # not needed, saves time

    # ---------------------------------------------------------- 1. gather files
    used, sources, i_files = cq.OrderedSet(), cq.OrderedSet(), []
    for root_dir in ([a.build_dir] if a.build_dir else []) + a.extra_dir:
        for root, _d, names in os.walk(root_dir):
            for n in names:
                p = os.path.join(root, n)
                low = n.lower()
                if low.endswith(".d"):
                    fl = cq.parse_d_file(p)
                    used.update(cq.norm(x) for x in fl)
                    first = next((x for x in fl if x.lower().endswith(".c")), None)
                    if first:
                        sources.add(cq.norm(first))
                elif low.endswith(".i"):
                    i_files.append(p)
    if not i_files and not len(used):
        print("WARNING: no .i or .d files found under the given folders.\n"
              "         Check --build-dir / --extra-dir (see the notes at the top of this file)\n"
              "         and make sure the build kept the .i files (-save-temps) or wrote .d files.")
    log_incs, log_defs, log_srcs = [], [], []
    if a.log:
        li, log_defs, ls = cq.parse_build_log(a.log)
        log_incs = list(li)
        if a.base_dir:
            log_incs = [cq.norm(x if os.path.isabs(x) or re.match(r"^[A-Za-z]:", x)
                                else os.path.join(a.base_dir, x)) for x in log_incs]
        for s_ in ls:
            if a.base_dir and not (os.path.isabs(s_) or re.match(r"^[A-Za-z]:", s_)):
                s_ = cq.norm(os.path.join(a.base_dir, s_))     # relative to build dir
            sources.add(s_)
            used.add(s_)

    # parse .i once: chunks for enums/globals, headers, main sources
    enum_db, glob_db, seen_chunks = OrderedDict(), OrderedDict(), set()
    print("Parsing %d .i files ..." % len(i_files))
    for ip in i_files:
        chunks, main_src, allf = read_i_chunks(ip)
        used.update(allf)
        if main_src:
            sources.add(main_src)
        for f, text in chunks:
            used.add(f)
            ck = (f, hash(text))
            if ck in seen_chunks:
                continue
            seen_chunks.add(ck)
            if not a.no_enums and "enum" in text:
                for tag, tname, members in parse_enums(text):
                    k = (tag, tname, tuple(m[0] for m in members))
                    if k not in enum_db:
                        enum_db[k] = (f, members)
            if not a.no_globals:
                for name, storage, decl in scan_globals(text):
                    glob_db.setdefault((name, storage, f), decl)

    all_used = list(used)
    headers = [f for f in all_used if f.lower().endswith(HDR_EXT)]
    c_files = sorted(set(s for s in sources), key=cq.key) if len(sources) else \
        sorted([f for f in all_used if f.lower().endswith(".c")], key=cq.key)
    print("  %d C files, %d headers" % (len(c_files), len(headers)))

    # ---------------------------------------------------------- 2. includes
    texts = {}
    for f in list(c_files) + headers:
        t = read_text(f)
        if t is not None:
            texts[f] = t
    not_on_disk = [f for f in list(c_files) + headers if f not in texts]
    needed, conflicts, unresolved = derive_includes(headers, texts, log_incs)

    ordered = []
    needed_keys = {cq.key(d): d for d in needed}
    log_keys = set(cq.key(d) for d in log_incs)
    if a.minimal_includes:
        for d in log_incs:
            if cq.key(d) in needed_keys:
                ordered.append(d)
    else:
        ordered.extend(log_incs)
    have = set(cq.key(d) for d in ordered)
    ordered += sorted([d for k, d in needed_keys.items() if k not in have], key=cq.key)
    seen, inc_all = set(), []
    for d in ordered:
        if cq.key(d) not in seen:
            seen.add(cq.key(d))
            inc_all.append(d)
    system_dirs = [] if a.keep_system else [d for d in inc_all
                                           if any(s.lower() in d.lower() for s in a.system_dir)]
    inc_final = [d for d in inc_all if d not in system_dirs]
    unused_log = [d for d in log_incs if cq.key(d) not in needed_keys]

    # ---------------------------------------------------------- 3. macros
    comp_macros, comp_sysinc = [], []
    if a.gcc:
        comp_sysinc, comp_macros = cq.compiler_info(a.gcc, a.cflags)
    defined = set(re.split(r"[=(]", m, maxsplit=1)[0] for m in log_defs)
    defined |= set(re.split(r"[=(]", m, maxsplit=1)[0] for m in comp_macros)
    for t in texts.values():
        defined.update(RE_DEFINE.findall(t))
    tested = defaultdict(list)
    for f, t in texts.items():
        for line in RE_COND.findall(t):
            line = re.sub(r'/\*.*?\*/|//.*', '', line)
            for ident in set(RE_IDENT.findall(line)):
                if ident in COND_WORDS or ident in defined:
                    continue
                if any(ident.startswith(p) for p in a.ignore_prefix):
                    continue
                tested[ident].append(f)
    undefined_macros = sorted(tested)

    # ---------------------------------------------------------- 4. write outputs
    def wl(name, items):
        with open(os.path.join(a.out, name), "w") as fh:
            for i in items:
                fh.write(i + "\n")

    if a.core_only:
        kept_core = [c for c in c_files if not any(e.lower() in c.lower() for e in a.exclude)]
        wl("c_files.txt", kept_core)
        wl("macros.txt", log_defs)
        wl("include_paths.txt", inc_final)
        print("Core only: %d C files, %d macros, %d include paths -> %s"
              % (len(kept_core), len(log_defs), len(inc_final), os.path.abspath(a.out)))
        return 0

    wl("c_files.txt", c_files)
    wl("h_files.txt", sorted(headers, key=cq.key))
    wl("include_dirs_final.txt", inc_final)
    wl("include_dirs_system_skipped.txt", system_dirs)
    wl("include_dirs_in_log_but_unused.txt", unused_log)
    with open(os.path.join(a.out, "include_dirs_needed.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["include_dir", "in_build_log", "example_includes"])
        for d in sorted(needed, key=cq.key):
            w.writerow([d, "yes" if cq.key(d) in log_keys else "NO - add it",
                        " ".join(sorted(needed[d])[:5])])
    with open(os.path.join(a.out, "include_name_conflicts.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["header_name", "found_in_dirs (first on -I wins)"])
        for n in sorted(conflicts):
            w.writerow([n, " | ".join(sorted(conflicts[n]))])
    with open(os.path.join(a.out, "includes_unresolved.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["include_name", "included_by (first 3)"])
        for n in sorted(unresolved):
            w.writerow([n, " | ".join(sorted(unresolved[n])[:3])])
    wl("defines_from_build.txt", log_defs)
    if a.gcc:
        wl("compiler_predefined_macros.txt", sorted(comp_macros))
        wl("compiler_system_includes.txt", comp_sysinc)
        env_re = re.compile(r"^(__SIZEOF_|__CHAR_BIT__|__CHAR_UNSIGNED__|__BYTE_ORDER__|"
                            r"__ORDER_|__INT\w*_WIDTH__|__LONG\w*_WIDTH__|__PTRDIFF_WIDTH__|"
                            r"__SIZE_WIDTH__|__GNUC__|__GNUC_MINOR__|__VERSION__|__TRICORE|"
                            r"__PPC|__arm__|__ARM)")
        wl("compiler_environment.txt", ["# target data sizes / endianness / compiler version",
                                        "# (from: %s %s -dM -E)" % (a.gcc, a.cflags)]
           + [m for m in sorted(comp_macros) if env_re.match(m)])
    with open(os.path.join(a.out, "macros_tested_not_defined.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["macro", "used_in_files", "example_file"])
        for m in undefined_macros:
            w.writerow([m, len(set(tested[m])), sorted(set(tested[m]))[0]])
    with open(os.path.join(a.out, "enums.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["enum_tag", "typedef_name", "constant", "expression", "value", "file"])
        for (tag, tname, _k), (f, members) in enum_db.items():
            for name, expr, val in members:
                w.writerow([tag, tname, name, expr, "" if val is None else val, f])
    with open(os.path.join(a.out, "globals.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["name", "kind", "file", "declaration"])
        for (name, storage, f), decl in sorted(glob_db.items(), key=lambda x: (x[0][0], x[0][1])):
            w.writerow([name, storage, f, decl])

    kept = [c for c in c_files if not any(e.lower() in c.lower() for e in a.exclude)]
    wl("polyspace_sources.txt", kept)
    with open(os.path.join(a.out, "polyspace_options.txt"), "w") as fh:
        fh.write("-lang %s\n-target %s\n-compiler %s\n-results-dir %s\n"
                 % (a.lang, a.ps_target, a.ps_compiler, a.results_dir))
        if a.mode == "codeprover":
            fh.write("-main-generator\n-main-generator-calls unused\n"
                     "-main-generator-writes-variables public\n")
        for o in a.extra_option:
            fh.write(o + "\n")
        for d in inc_final:
            fh.write("-I %s\n" % d)
        for d in log_defs:
            fh.write("-D %s\n" % d)
    cmd = "polyspace-bug-finder" if a.mode == "bugfinder" else "polyspace-code-prover"
    run = '%s -options-file "%s" -sources-list-file "%s"' % (
        cmd, os.path.abspath(os.path.join(a.out, "polyspace_options.txt")),
        os.path.abspath(os.path.join(a.out, "polyspace_sources.txt")))
    with open(os.path.join(a.out, "run_polyspace.bat"), "w") as fh:
        fh.write("@echo off\n%s\n" % run)
    with open(os.path.join(a.out, "run_polyspace.sh"), "w") as fh:
        fh.write("#!/bin/sh\n%s\n" % run)

    # ---- compilation database -> lets polyspace-configure build the project file itself
    import json
    cc = a.gcc if a.gcc else "gcc"
    base_args = [cc] + (a.cflags.split() if a.cflags else []) + ["-c"]
    base_args += ["-I" + d for d in inc_final] + ["-D" + d for d in log_defs]
    cdb = [{"directory": a.base_dir or os.getcwd(), "file": c,
            "arguments": base_args + [c]} for c in kept]
    with open(os.path.join(a.out, "compile_commands.json"), "w") as fh:
        json.dump(cdb, fh, indent=1)
    pcmd = ('polyspace-configure -output-platform-project "%s" -compilation-database "%s"'
            % (os.path.abspath(os.path.join(a.out, a.project_name)),
               os.path.abspath(os.path.join(a.out, "compile_commands.json"))))
    with open(os.path.join(a.out, "make_project.bat"), "w") as fh:
        fh.write("@echo off\nREM Creates the Polyspace project file from compile_commands.json\n"
                 "%s\n" % pcmd)
    with open(os.path.join(a.out, "make_project.sh"), "w") as fh:
        fh.write("#!/bin/sh\n# Creates the Polyspace project file from compile_commands.json\n"
                 "%s\n" % pcmd)

    rep = [
        "C files compiled              : %d (in polyspace_sources.txt: %d)" % (len(c_files), len(kept)),
        "Headers used                  : %d" % len(headers),
        "Include dirs written (-I)     : %d" % len(inc_final),
        "  needed but NOT in build log : %d  (see include_dirs_needed.csv)"
        % len([d for d in needed if cq.key(d) not in log_keys]),
        "  in log but not needed       : %d" % len(unused_log),
        "  skipped as compiler system  : %d" % len(system_dirs),
        "Header names in several dirs  : %d  (include_name_conflicts.csv)" % len(conflicts),
        "Includes not resolved         : %d  (includes_unresolved.csv)" % len(unresolved),
        "Defines from build (-D)       : %d" % len(log_defs),
        "Macros tested but undefined   : %d  (macros_tested_not_defined.csv)" % len(undefined_macros),
        "Enums found                   : %d  (enums.csv)" % len(enum_db),
        "Global variables found        : %d  (globals.csv, heuristic)" % len(glob_db),
        "Files not readable on disk    : %d" % len(not_on_disk),
    ]
    wl("report.txt", rep + [""] + ["not on disk: " + f for f in not_on_disk])
    print("\n".join(rep))
    print("\nRun: " + run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
