#!/usr/bin/env python3
r"""
polyspace_compare_and_import.py
===============================
COMPARES Polyspace results of a HIGHER version with results of a LOWER version and copies the
review comments (Status / Severity / Comment) from the higher results to the matching findings
of the lower version.

A lower version cannot open results of a higher version, so the comments are moved through the
SOURCE CODE: for every finding that exists in BOTH analyses and has a review comment in the
higher one (and none in the lower one), a Polyspace annotation is written into the .c file.
When you re-run the analysis in the LOWER version, it reads the annotations and shows the
comments. Nothing is written for findings that exist only in the higher version.

Needs only Python 3.

--------------------------------------------------------------------------------
STEPS
--------------------------------------------------------------------------------
 1. Analyse the SAME source code in both versions (same files, same options).
 2. Get the two exports. EASIEST: set "results-dir-high/low" and "export-tool-high/low" in the
    CONFIG block and this script runs polyspace-results-export for you (one tool per version,
    both writing a TSV into the report folder). If your LOWER version is too old to have that
    tool, export it from the user interface and set "export-low" to that file.
    By hand, each version with its OWN tool:
      higher:  polyspace-results-export -format csv -results-dir <high results> -output-name high.tsv
      lower :  polyspace-results-export -format csv -results-dir <low  results> -output-name low.tsv
    (or export from the user interface).
 3. Edit the CONFIG block below (paths of high.tsv, low.tsv and the source folder).
 4. Run it. The DEFAULT is a DRY RUN: nothing in your sources is changed. Open the files in
    the report folder:
        comparison.csv       every finding: matched / only in higher / only in lower, with both
                             statuses and comments, and what would be done
        summary.txt          counts
 5. If it looks right, make a copy of the sources (or use version control), set
    "apply": True and run again. Changed files get a backup  <name>.psbak .
 6. Re-run the analysis in the LOWER version. The comments appear on the matched findings.

--------------------------------------------------------------------------------
HOW FINDINGS ARE MATCHED
--------------------------------------------------------------------------------
 strict   same file name + same line + same family + same check
 loose    same file name + same line + same family, check names differ (e.g. renamed between
          versions). Only if "loose-match": True. The comparison file marks them.
 nearest  same file + family + check, line differs by at most "line-tolerance" lines (when
          the code was edited a little). Only if "line-tolerance" > 0.
 Findings the lower version reports that the higher did not (or the other way round) are
 listed as "only in lower" / "only in higher": versions find different things.

 If the lower finding already has its own review comment/status that differs, it is NOT
 touched: it is reported as "conflict".

--------------------------------------------------------------------------------
CHECK THESE (I could not test them with your Polyspace versions)
--------------------------------------------------------------------------------
 a) Annotation syntax of your LOWER version (default: current syntax
      /* polyspace Family:Check [Status:Severity] "Comment" */ ).
    Very old versions use another format: set "template" (see the manual of your version).
 b) Family names (display name -> annotation name, e.g. "MISRA C:2012" -> MISRA-C3): built-in
    guesses in FAMILY_MAP; fix with "family-map".
 c) Check names: rule numbers work directly ("Rule 14.9" -> 14.9). Defect / run-time check
    names need their identifier (INT_OVFL ...): give "check-map" (CSV: display name,identifier).
    The names of the LOWER export are used, because the lower version must understand them.
 d) Column titles of the export: detected automatically; override with the "col-..." entries.
"""
import argparse
import csv
import os
import re
import sys
from collections import OrderedDict, defaultdict

# =============================================================================
# SETTINGS  -  EDIT THIS BLOCK, then just run the script (no arguments needed):
#     python polyspace_compare_and_import.py
# If you DO pass command-line arguments, the block is ignored.
# Use r"..." for Windows paths. Lists: add several entries. True/False for switches.
# =============================================================================
CONFIG = {
    # --- WAY A: let this script run the export itself (needs the results folders) ---------
    "results-dir-high": r"C:\path\to\high_results",   # folder with the HIGHER results (.psbf / .pscp)
    "results-dir-low": r"C:\path\to\low_results",     # folder with the LOWER results
    "export-tool-high": r"C:\Program Files\Polyspace\R20xx\polyspace\bin\polyspace-results-export.exe",
    "export-tool-low": r"C:\Program Files\Polyspace\R20yy\polyspace\bin\polyspace-results-export.exe",
    # --- WAY B: you already have the TSV files (then set the four lines above to "") -------
    "export-high": "",                            # e.g. r"C:\path\to\high.tsv"
    "export-low": "",                             # e.g. r"C:\path\to\low.tsv"
    "src-root": [r"C:\path\to\sources"],           # folder(s) with the .c files
    "apply": False,                               # False = dry run; True = write annotations
    "report-dir": "compare_out",                  # comparison.csv and summary.txt go here
    "loose-match": True,                          # allow match when only the check name differs
    "line-tolerance": 0,                          # e.g. 3 = allow the line to move by 3
    "check-map": "",                              # optional CSV "display name,identifier"
    "family-map": [],                             # e.g. ["MISRA C:2012=MISRA-C3"]
    "template": "",                               # "" = default annotation format
    "encoding": "latin-1",
}
# =============================================================================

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



def run_export(tool, results_dir, out_file, side):
    """Run polyspace-results-export of one Polyspace version and write a TSV file."""
    import subprocess
    cmd = [tool, "-format", "csv", "-results-dir", results_dir, "-output-name", out_file]
    print("Exporting %s results: %s" % (side.upper(), " ".join(cmd)))
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True)
    except OSError as e:
        sys.exit("ERROR: cannot start '%s' (%s).\n"
                 "  - Give the full path of polyspace-results-export of the %s version in CONFIG\n"
                 "    (folder: <Polyspace install>\\polyspace\\bin).\n"
                 "  - If that version is too old to have this tool, export from the user interface\n"
                 "    and set 'export-%s' to that file instead." % (tool, e, side.upper(), side))
    if p.returncode != 0 or not os.path.isfile(out_file):
        sys.exit("ERROR: export of the %s results failed (exit code %s).\n%s\n%s"
                 % (side.upper(), p.returncode, p.stdout.strip(), p.stderr.strip()))
    print("  -> %s" % out_file)


def load_rows(path, overrides):
    table = read_table(path)
    if len(table) < 2:
        sys.exit("ERROR: %s has no data rows." % path)
    cols = find_columns(table[0], overrides)
    miss = [f for f in ("file", "line", "check") if f not in cols]
    if miss:
        sys.exit("ERROR: %s: cannot find column(s) %s. Header: %s"
                 % (path, ", ".join(miss), table[0]))

    def g(r, f):
        i = cols.get(f)
        return r[i].strip() if i is not None and i < len(r) else ""
    rows = []
    for r in table[1:]:
        if not any(x.strip() for x in r):
            continue
        chk = g(r, "check")
        d = dict(file=g(r, "file"), line=int(g(r, "line")) if g(r, "line").isdigit() else None,
                 fam=g(r, "family"), chk=chk, status=g(r, "status"), sev=g(r, "severity"),
                 com=g(r, "comment"))
        d["base"] = os.path.basename(d["file"].replace("\\", "/")).lower()
        d["famkey"] = key(d["fam"])
        d["chkkey"] = key(re.sub(r"(?i)^(rule|directive|dir)\s+", "", chk))
        d["reviewed"] = bool(d["com"]) or key(d["status"]) not in ("", "unreviewed", "new")
        rows.append(d)
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--export-high")
    ap.add_argument("--export-low")
    ap.add_argument("--results-dir-high")
    ap.add_argument("--results-dir-low")
    ap.add_argument("--export-tool-high", default="polyspace-results-export")
    ap.add_argument("--export-tool-low", default="polyspace-results-export")
    ap.add_argument("--src-root", action="append", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--report-dir", default="compare_out")
    ap.add_argument("--loose-match", action="store_true")
    ap.add_argument("--line-tolerance", type=int, default=0)
    ap.add_argument("--check-map")
    ap.add_argument("--family-map", action="append", default=[])
    ap.add_argument("--template",
                    default='polyspace {family}:{check} [{status}:{severity}] "{comment}"')
    ap.add_argument("--encoding", default="latin-1")
    for f in ALIASES:
        ap.add_argument("--col-" + f, dest="col_" + f)
    a = ap.parse_args(fix_args(sys.argv[1:] or argv_from_config(), ap))
    if not a.template:
        a.template = 'polyspace {family}:{check} [{status}:{severity}] "{comment}"'

    os.makedirs(a.report_dir, exist_ok=True)
    for side in ("high", "low"):
        exp = getattr(a, "export_" + side)
        rdir = getattr(a, "results_dir_" + side)
        if not exp and rdir:
            exp = os.path.join(a.report_dir, side + ".tsv")
            run_export(getattr(a, "export_tool_" + side), rdir, exp, side)
            setattr(a, "export_" + side, exp)
        if not exp:
            sys.exit("ERROR: for the %s version give either 'export-%s' (a TSV file) or "
                     "'results-dir-%s' (the results folder)." % (side.upper(), side, side))
        if not os.path.isfile(exp):
            sys.exit("ERROR: export file not found: %s" % exp)

    fam_map = dict(FAMILY_MAP)
    for item in a.family_map:
        if "=" in item:
            k, v = item.split("=", 1)
            fam_map[key(k)] = v.strip()
    check_map = load_check_map(a.check_map)
    overrides = {f: getattr(a, "col_" + f) for f in ALIASES}
    high = load_rows(a.export_high, overrides)
    low = load_rows(a.export_low, overrides)
    print("Higher version: %d findings (%d reviewed).  Lower version: %d findings (%d reviewed)."
          % (len(high), sum(h["reviewed"] for h in high), len(low), sum(l["reviewed"] for l in low)))

    # ---------------------------------------------------------- matching
    by_strict, by_loose, by_check = defaultdict(list), defaultdict(list), defaultdict(list)
    for i, l in enumerate(low):
        by_strict[(l["base"], l["line"], l["famkey"], l["chkkey"])].append(i)
        by_loose[(l["base"], l["line"], l["famkey"])].append(i)
        by_check[(l["base"], l["famkey"], l["chkkey"])].append(i)
    used = set()
    pairs = []                      # (high_idx, low_idx or None, match_type)
    for hi, h in enumerate(high):
        cand, mtype = [], ""
        cand = [i for i in by_strict.get((h["base"], h["line"], h["famkey"], h["chkkey"]), [])
                if i not in used]
        mtype = "strict"
        if not cand and a.loose_match:
            cand = [i for i in by_loose.get((h["base"], h["line"], h["famkey"]), [])
                    if i not in used]
            mtype = "loose (check name differs)"
        if not cand and a.line_tolerance > 0 and h["line"] is not None:
            near = [i for i in by_check.get((h["base"], h["famkey"], h["chkkey"]), [])
                    if i not in used and low[i]["line"] is not None
                    and abs(low[i]["line"] - h["line"]) <= a.line_tolerance]
            near.sort(key=lambda i: abs(low[i]["line"] - h["line"]))
            cand = near[:1]
            mtype = "nearest line"
        if cand:
            used.add(cand[0])
            pairs.append((hi, cand[0], mtype))
        else:
            pairs.append((hi, None, "only in higher"))
    only_low = [i for i in range(len(low)) if i not in used]

    # ---------------------------------------------------------- decide actions
    index = build_index(a.src_root)
    todo = defaultdict(lambda: defaultdict(list))
    rows_of = defaultdict(list)
    out = []                        # comparison rows
    counts = defaultdict(int)

    def same_review(h, l):
        return (key(h["status"]), key(h["sev"]), key(h["com"])) == \
               (key(l["status"]), key(l["sev"]), key(l["com"]))

    for hi, li, mtype in pairs:
        h = high[hi]
        l = low[li] if li is not None else None
        row = [mtype, h["file"], h["line"], l["line"] if l else "", h["fam"], h["chk"],
               l["chk"] if l else "", h["status"], l["status"] if l else "", h["sev"],
               l["sev"] if l else "", h["com"], l["com"] if l else "", "", ""]
        if l is None:
            row[-2:] = ["none", "finding not present in the lower version results"
                        if h["reviewed"] else "not reviewed, not in lower"]
            counts["only in higher"] += 1
        else:
            counts["matched"] += 1
            if not h["reviewed"]:
                row[-2:] = ["none", "higher finding has no review information"]
            elif l["reviewed"]:
                if same_review(h, l):
                    row[-2:] = ["none", "already identical in lower version"]
                    counts["already identical"] += 1
                else:
                    row[-2:] = ["conflict", "lower version already has different review info"]
                    counts["conflict"] += 1
            else:
                path, why = resolve_file(l["file"], index)
                fam = fam_map.get(l["famkey"]) or fam_map.get(h["famkey"])
                chk = re.sub(r"(?i)^(rule|directive|dir)\s+", "", l["chk"]).strip()
                if not re.match(r"^[A-Za-z0-9_.\-]+$", chk):
                    chk = check_map.get(key(l["chk"]), "")
                if not path:
                    row[-2:] = ["skipped", why]
                elif l["line"] is None:
                    row[-2:] = ["skipped", "no line number"]
                elif not fam:
                    row[-2:] = ["skipped", "family '%s' not mapped (use family-map)" % l["fam"]]
                elif not chk:
                    row[-2:] = ["skipped", "check '%s' has no identifier (use check-map)" % l["chk"]]
                else:
                    text = a.template.format(family=fam, check=chk, status=h["status"],
                                             severity=h["sev"], comment=clean_text(h["com"]))
                    text = re.sub(r"\[\s*:\s*\]", "", text).replace(' ""', "")
                    text = re.sub(r"\[([^\]:]*):\]", r"[\1]", text)
                    todo[path][l["line"]].append(text.strip())
                    row[-2:] = ["annotate", ""]
                    rows_of[(path, l["line"])].append(row)
        out.append(row)
    for li in only_low:
        l = low[li]
        counts["only in lower"] += 1
        out.append(["only in lower", l["file"], "", l["line"], l["fam"], "", l["chk"], "",
                    l["status"], "", l["sev"], "", l["com"], "none",
                    "new in lower version: needs its own review" if not l["reviewed"] else ""])

    # ---------------------------------------------------------- write annotations
    changed_files = n_written = 0
    for path, lines_map in todo.items():
        with open(path, "r", encoding=a.encoding, newline="") as f:
            lines = f.read().splitlines(True)
        changed = False
        for ln, texts in sorted(lines_map.items()):
            reason = None
            if ln < 1 or ln > len(lines):
                reason = "line number outside the file (different source version?)"
            else:
                raw = lines[ln - 1]
                eol = raw[len(raw.rstrip("\r\n")):]
                body = raw[:len(raw) - len(eol)]
                if "polyspace" in body.lower():
                    reason = "line already contains a polyspace comment"
                elif body.rstrip().endswith("\\"):
                    reason = "line ends with a backslash (macro): annotate by hand"
            if reason:
                for rr in rows_of[(path, ln)]:
                    rr[-2:] = ["skipped", reason]
                continue
            ann = "/* " + " ".join(texts) + " */"
            pos = code_comment_pos(body)
            lines[ln - 1] = (body[:pos].rstrip() + " " + ann + " " + body[pos:] + eol) if pos >= 0 \
                else body.rstrip() + " " + ann + eol
            changed = True
            n_written += 1
        if changed:
            changed_files += 1
            if a.apply:
                bak = path + ".psbak"
                if not os.path.exists(bak):
                    with open(path, "r", encoding=a.encoding, newline="") as s_, \
                            open(bak, "w", encoding=a.encoding, newline="") as d_:
                        d_.write(s_.read())
                with open(path, "w", encoding=a.encoding, newline="") as f:
                    f.write("".join(lines))

    # ---------------------------------------------------------- reports
    os.makedirs(a.report_dir, exist_ok=True)
    with open(os.path.join(a.report_dir, "comparison.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["match", "file", "line_higher", "line_lower", "family", "check_higher",
                    "check_lower", "status_higher", "status_lower", "severity_higher",
                    "severity_lower", "comment_higher", "comment_lower", "action", "reason"])
        w.writerows(out)
    n_ann = sum(1 for r in out if r[-2] == "annotate")
    n_skip = sum(1 for r in out if r[-2] == "skipped")
    summary = [
        "Higher version findings      : %d  (reviewed: %d)" % (len(high), sum(h["reviewed"] for h in high)),
        "Lower version findings       : %d  (reviewed: %d)" % (len(low), sum(l["reviewed"] for l in low)),
        "Matched in both              : %d" % counts["matched"],
        "  already identical          : %d" % counts["already identical"],
        "  conflict (lower has other) : %d" % counts["conflict"],
        "Only in higher version       : %d" % counts["only in higher"],
        "Only in lower version        : %d  (new findings, review them in the lower version)"
        % counts["only in lower"],
        "Comments to import           : %d  -> annotation lines written: %d in %d files%s"
        % (n_ann, n_written, changed_files, "" if a.apply else "  (DRY RUN, nothing changed)"),
        "Could not import (skipped)   : %d  (see 'reason' in comparison.csv)" % n_skip,
    ]
    with open(os.path.join(a.report_dir, "summary.txt"), "w") as f:
        f.write("\n".join(summary) + "\n")
    print("\n".join(summary))
    print("Reports in %s" % os.path.abspath(a.report_dir))
    if not a.apply:
        print("Check comparison.csv, then set apply = True to write the annotations.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
