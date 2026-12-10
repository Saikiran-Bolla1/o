#!/usr/bin/env python3
r"""
polyspace_comments_to_annotations.py
====================================
Moves Polyspace review comments from a HIGHER Polyspace version to a LOWER version
by writing them into the SOURCE CODE as Polyspace annotations.

Why: a lower Polyspace version cannot open or import results made by a higher version
("backward compatible, not forward compatible"). Annotations are plain comments in the
.c files, so any version reads them and fills Status / Severity / Comment on the next
analysis.

Needs only Python 3.

--------------------------------------------------------------------------------
STEPS
--------------------------------------------------------------------------------
 1. In the HIGHER version, export the results with their review information:
      polyspace-results-export -format csv -results-dir <results folder> -output-name export.tsv
    (or in the user interface: Results List -> export to a text file). The file has
    columns such as Family, Check, File, Line, Status, Severity, Comment.
    (Despite the name, "csv" gives tab separated text. This script detects tab or comma.)

 2. Do a DRY RUN first (the default: nothing is changed):
      python polyspace_comments_to_annotations.py --export export.tsv --src-root "C:\proj\src"
    Look at  annotation_report.csv  (what would be written, what was skipped and why).

 3. If it looks right, make a copy of your sources (or use version control) and run:
      python polyspace_comments_to_annotations.py --export export.tsv --src-root "C:\proj\src" --apply
    Each changed file gets a backup copy  <name>.c.psbak  next to it.

 4. Run the analysis in the LOWER version. Annotated results get their Status, Severity
    and Comment filled in.

--------------------------------------------------------------------------------
IMPORTANT - CHECK THESE (I could not test them with your Polyspace versions)
--------------------------------------------------------------------------------
 a) ANNOTATION SYNTAX. Default (current syntax):
        /* polyspace Family:Check [Status:Severity] "Comment" */
    Example from the documentation:
        var++; /* polyspace DEFECT:INT_OVFL [Justified:Low] "Overflow taken into account." */
    OLD Polyspace versions (about R2017a and older) used another format. If your LOWER
    version is old, change it with --template, e.g. (verify in YOUR version's manual!):
        --template "polyspace<{family}:{check}:{severity}:{status}> {comment}"

 b) FAMILY NAMES. The export shows display names ("MISRA C:2012"); annotations need
    identifiers (e.g. MISRA-C3, DEFECT, RTE). Built-in guesses are in FAMILY_MAP below.
    Add or fix with  --family-map "MISRA C:2012=MISRA-C3"  (repeatable).

 c) CHECK NAMES. For coding rules the number is used ("Rule 14.9" -> 14.9). For defects and
    run-time checks the export shows a long name ("Integer overflow") but the annotation
    needs the identifier (INT_OVFL). Give a mapping file with  --check-map checks.csv
    (two columns: display name, identifier; comma or tab separated). Results whose check
    cannot be mapped are NOT annotated; they are listed in annotation_report.csv.

 d) SAME SOURCE. Line numbers come from the export, so the source files must be exactly
    the ones that were analysed in the higher version.

 e) Results that are still "Unreviewed" and have no comment are skipped (use
    --include-unreviewed to keep them).

--------------------------------------------------------------------------------
OPTIONS
--------------------------------------------------------------------------------
 --export FILE        exported results (TSV/CSV)                         (required)
 --src-root DIR       folder(s) containing the sources (repeatable)      (required)
 --apply              really edit the files (default: dry run)
 --template TEXT      annotation text, placeholders {family} {check} {status} {severity} {comment}
 --family-map A=B     display family -> annotation family (repeatable)
 --check-map FILE     display check name -> identifier (CSV/TSV)
 --col-file/--col-line/--col-family/--col-check/--col-status/--col-severity/--col-comment NAME
                      use if your export has other column titles
 --report FILE        report file (default annotation_report.csv)
 --encoding NAME      source encoding (default latin-1: keeps every byte unchanged)
"""
# =============================================================================
# SETTINGS  -  EDIT THIS BLOCK, then just run the script (no arguments needed):
#     python polyspace_comments_to_annotations.py
# If you DO pass command-line arguments, the block is ignored.
# Use r"..." for Windows paths. Lists: add several entries. True/False for switches.
# Empty ("" or []) = not used.
# =============================================================================
CONFIG = {
    "export": r"C:\path\to\export.tsv",        # file exported from the HIGHER version
    "src-root": [r"C:\path\to\sources"],         # folder(s) with the .c files
    "apply": False,                               # False = dry run (nothing changed); True = write files
    "check-map": "",                              # optional: CSV "display name,identifier"
    "family-map": [],                             # e.g. ["MISRA C:2012=MISRA-C3"]
    "template": "",                               # "" = default annotation format
    "include-unreviewed": False,
    "report": "annotation_report.csv",
    "encoding": "latin-1",
}
# =============================================================================

import argparse
import csv
import os
import re
import sys
from collections import OrderedDict, defaultdict

# display family (lower case, no spaces/punctuation) -> annotation family. VERIFY!
FAMILY_MAP = {
    "defects": "DEFECT", "defect": "DEFECT", "bugfinderdefects": "DEFECT",
    "runtimecheck": "RTE", "runtimechecks": "RTE", "rte": "RTE",
    "misrac2012": "MISRA-C3", "misrac3": "MISRA-C3",
    "misrac2004": "MISRA-C", "misrac": "MISRA-C",
    "codemetrics": "CODE-METRICS",
}

ALIASES = OrderedDict([
    ("file", ["file", "filename", "sourcefile", "path"]),
    ("line", ["line", "linenumber"]),
    ("family", ["family"]),
    ("check", ["checkid", "resultname", "id", "check", "checkname", "rule", "defect", "name"]),
    ("status", ["status"]),
    ("severity", ["severity"]),
    ("comment", ["comment", "comments"]),
])


def key(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def read_table(path):
    with open(path, "r", encoding="utf-8-sig", errors="replace", newline="") as f:
        sample = f.read(8192)
        f.seek(0)
        delim = "\t" if sample.count("\t") >= sample.count(",") else ","
        return list(csv.reader(f, delimiter=delim))


def find_columns(header, overrides):
    idx = {}
    hk = [key(h) for h in header]
    for field, names in ALIASES.items():
        if overrides.get(field):
            want = key(overrides[field])
            if want in hk:
                idx[field] = hk.index(want)
            continue
        for n in names:
            if n in hk:
                idx[field] = hk.index(n)
                break
    return idx


def load_check_map(path):
    m = {}
    if not path:
        return m
    for row in read_table(path):
        if len(row) >= 2 and row[0].strip():
            m[key(row[0])] = row[1].strip()
    return m


def clean_text(s):
    s = re.sub(r"\s+", " ", s or "").strip()
    s = s.replace("*/", "* /").replace('"', "'")
    return s


def code_comment_pos(line):
    """Index of a '//' comment that is outside string/char literals, else -1."""
    q = None
    i = 0
    while i < len(line):
        c = line[i]
        if q:
            if c == "\\":
                i += 1
            elif c == q:
                q = None
        elif c in "\"'":
            q = c
        elif c == "/" and line[i:i + 2] == "//":
            return i
        i += 1
    return -1


def build_index(roots):
    idx = defaultdict(list)
    for r in roots:
        for root, _d, names in os.walk(r):
            for n in names:
                if n.lower().endswith((".c", ".h", ".cpp", ".hpp", ".cc")):
                    idx[n.lower()].append(os.path.join(root, n))
    return idx


def resolve_file(name, index):
    name = name.strip().strip('"')
    if os.path.isfile(name):
        return name, ""
    base = os.path.basename(name.replace("\\", "/")).lower()
    cands = index.get(base, [])
    if len(cands) == 1:
        return cands[0], ""
    if not cands:
        return None, "file not found under --src-root"
    parts = name.replace("\\", "/").lower().split("/")
    best = [c for c in cands if c.replace("\\", "/").lower().endswith("/".join(parts[-3:]))]
    if len(best) == 1:
        return best[0], ""
    return None, "ambiguous file name (%d matches)" % len(cands)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--export", required=True)
    ap.add_argument("--src-root", action="append", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--template",
                    default='polyspace {family}:{check} [{status}:{severity}] "{comment}"')
    ap.add_argument("--family-map", action="append", default=[])
    ap.add_argument("--check-map")
    ap.add_argument("--include-unreviewed", action="store_true")
    ap.add_argument("--report", default="annotation_report.csv")
    ap.add_argument("--encoding", default="latin-1")
    for f in ALIASES:
        ap.add_argument("--col-" + f, dest="col_" + f)
    a = ap.parse_args(fix_args(sys.argv[1:] or argv_from_config(), ap))

    fam_map = dict(FAMILY_MAP)
    for item in a.family_map:
        if "=" in item:
            k, v = item.split("=", 1)
            fam_map[key(k)] = v.strip()
    check_map = load_check_map(a.check_map)

    rows = read_table(a.export)
    if len(rows) < 2:
        sys.exit("ERROR: export file has no data rows.")
    overrides = {f: getattr(a, "col_" + f) for f in ALIASES}
    cols = find_columns(rows[0], overrides)
    missing = [f for f in ("file", "line", "check") if f not in cols]
    if missing:
        sys.exit("ERROR: cannot find column(s) %s. Header is: %s\n"
                 "Use --col-file / --col-line / --col-check ... to name them."
                 % (", ".join(missing), rows[0]))
    print("Columns used: " + ", ".join("%s=%r" % (f, rows[0][i]) for f, i in cols.items()))

    index = build_index(a.src_root)
    report = []          # (file, line, family, check, status, severity, comment, action, reason)
    todo = defaultdict(lambda: defaultdict(list))   # path -> line -> [annotation texts]
    rows_of = defaultdict(list)                     # (path, line) -> report rows

    def get(r, f):
        i = cols.get(f)
        return r[i].strip() if i is not None and i < len(r) else ""

    for r in rows[1:]:
        if not any(x.strip() for x in r):
            continue
        fname, line_s = get(r, "file"), get(r, "line")
        fam_raw, chk_raw = get(r, "family"), get(r, "check")
        status, sev, com = get(r, "status"), get(r, "severity"), get(r, "comment")
        rec = [fname, line_s, fam_raw, chk_raw, status, sev, com]

        if not a.include_unreviewed and not com and \
                key(status) in ("", "unreviewed", "new", "tobeinvestigated0"):
            report.append(rec + ["skipped", "unreviewed and no comment"])
            continue
        if not line_s.isdigit():
            report.append(rec + ["skipped", "no line number"])
            continue
        path, why = resolve_file(fname, index)
        if not path:
            report.append(rec + ["skipped", why])
            continue
        family = fam_map.get(key(fam_raw)) if fam_raw else None
        if not family:
            report.append(rec + ["skipped", "family '%s' not mapped (use --family-map)" % fam_raw])
            continue
        chk = re.sub(r"(?i)^(rule|directive|dir)\s+", "", chk_raw).strip()
        if not re.match(r"^[A-Za-z0-9_.\-]+$", chk):
            chk = check_map.get(key(chk_raw), "")
            if not chk:
                report.append(rec + ["skipped", "check '%s' has no identifier (use --check-map)"
                                     % chk_raw])
                continue
        text = a.template.format(family=family, check=chk, status=status,
                                 severity=sev, comment=clean_text(com))
        text = text.replace("[:]", "").replace(" \"\"", "")      # drop empty parts
        text = re.sub(r"\[\s*:\s*\]", "", text)
        text = re.sub(r"\[([^\]:]*):\]", r"[\1]", text)           # [Status:] -> [Status]
        todo[path][int(line_s)].append(text.strip())
        rec = rec + ["annotate", ""]
        rows_of[(path, int(line_s))].append(rec)
        report.append(rec)

    changed_files = 0
    n_written = 0
    for path, lines_map in todo.items():
        with open(path, "r", encoding=a.encoding, newline="") as f:
            lines = f.read().splitlines(True)
        changed = False
        for ln, texts in sorted(lines_map.items()):
            if ln < 1 or ln > len(lines):
                for rr in rows_of[(path, ln)]:
                    rr[-2:] = ["skipped", "line number outside the file (different source version?)"]
                continue
            raw = lines[ln - 1]
            eol = raw[len(raw.rstrip("\r\n")):]
            body = raw[:len(raw) - len(eol)]
            if "polyspace" in body.lower():
                for rr in rows_of[(path, ln)]:
                    rr[-2:] = ["skipped", "line already contains a polyspace comment"]
                continue
            if body.rstrip().endswith("\\"):
                for rr in rows_of[(path, ln)]:
                    rr[-2:] = ["skipped", "line ends with a backslash (macro): annotate by hand"]
                continue
            ann = "/* " + " ".join(texts) + " */"
            pos = code_comment_pos(body)
            if pos >= 0:
                new = body[:pos].rstrip() + " " + ann + " " + body[pos:] + eol
            else:
                new = body.rstrip() + " " + ann + eol
            lines[ln - 1] = new
            changed = True
            n_written += 1
        if changed:
            changed_files += 1
            if a.apply:
                bak = path + ".psbak"
                if not os.path.exists(bak):
                    with open(bak, "w", encoding=a.encoding, newline="") as f:
                        with open(path, "r", encoding=a.encoding, newline="") as src:
                            f.write(src.read())
                with open(path, "w", encoding=a.encoding, newline="") as f:
                    f.write("".join(lines))

    with open(a.report, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["file", "line", "family", "check", "status", "severity", "comment",
                    "action", "reason"])
        w.writerows(report)

    skipped = sum(1 for r in report if r[-2] == "skipped")
    print("%s: %d annotation lines in %d files; %d result rows skipped. Report: %s"
          % ("APPLIED" if a.apply else "DRY RUN (nothing changed)", n_written,
             changed_files, skipped, os.path.abspath(a.report)))
    if not a.apply:
        print("Check the report, then add --apply to write the annotations.")
    return 0


def argv_from_config():
    """Turn the CONFIG block at the top of this file into command-line arguments."""
    argv = []
    for k, v in CONFIG.items():
        if v in (None, "", [], False):
            continue
        if any("path\\to" in str(x).lower() or "path/to" in str(x).lower()
               for x in (v if isinstance(v, list) else [v])):
            sys.exit("Please edit the CONFIG block at the top of %s and set your own paths."
                     % os.path.basename(__file__))
        if v is True:
            argv.append("--" + k)
        else:
            for item in (v if isinstance(v, list) else [v]):
                argv.append("--%s=%s" % (k, item))
    return argv


def fix_args(argv, parser):
    """Allow option values that start with '-'."""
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


if __name__ == "__main__":
    sys.exit(main())
