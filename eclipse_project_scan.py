#!/usr/bin/env python3
r"""
eclipse_project_scan.py
=======================
Reads an Eclipse CDT project (Eclipse 3.7 / CDT 8.x style) and writes:

    c_files.txt        the .c files of the project (source folders minus exclusions,
                       plus linked folders/files from .project)
    macros.txt         the macros   (Symbols / "Defined symbols (-D)")
    include_paths.txt  the include paths   (Include paths (-I))
    report.txt         chosen configuration, unresolved variables, missing files/folders

It reads only the project SETTINGS (.cproject and .project). It does NOT know what was
really compiled. Use it as a cross-check, or when you have no build log / .i files.
For the most accurate result use polyspace_full_inputs.py (build output + build log).

Needs only Python 3. Keep this file in any folder.

--------------------------------------------------------------------------------
HOW TO USE
--------------------------------------------------------------------------------
 1. Find the project folder: the folder that contains the files  .project  and  .cproject
    (Eclipse: right-click the project -> Properties -> Resource -> Location).
 2. Find the workspace folder (the parent of the project folders, the one that contains
    .metadata). Needed to resolve ${workspace_loc:/Project/...} paths.
    If you do not give it, the PARENT of the project folder is used.
 3. See which build configurations exist:
        python eclipse_project_scan.py --project "C:\ws\MyEcu" --list-configs
 4. Run it for the configuration you build (Debug / Release / ...):
        python eclipse_project_scan.py --project "C:\ws\MyEcu" --workspace "C:\ws" ^
               --config Debug --out eclipse_input

 Useful options
   --var NAME=VALUE    define a variable that the project uses, e.g. --var TRESOS_DIR=C:\tresos
                       (repeatable). Unresolved variables are listed in report.txt.
   --exclude TEXT      drop .c files whose path contains TEXT (repeatable, e.g. --exclude plugins)
   --base-dir DIR      folder used for RELATIVE include paths (default: <project>\<config>,
                       which is the build folder of a managed build)

--------------------------------------------------------------------------------
WHAT IT READS
--------------------------------------------------------------------------------
 .cproject   build configurations; for the chosen one:
               - options of type includePath / definedSymbols (Include paths, Symbols)
               - <entry kind="includePath"|"macro"> language-settings entries
               - <pathentry kind="inc"|"mac"|"src"> (old-style, non-managed projects)
               - <sourceEntries>: source folders and their "excluding" lists
 .project    linkedResources (linked folders/files, e.g. the tresos generated code)

--------------------------------------------------------------------------------
VARIABLES RESOLVED
--------------------------------------------------------------------------------
 ${ProjName}  ${ConfigName}  ${workspace_loc}  ${workspace_loc:/Proj/path}
 ${project_loc}  ${project_loc:/path}  ${env_var:NAME}  ${NAME} from --var or environment

--------------------------------------------------------------------------------
LIMITS (read these)
--------------------------------------------------------------------------------
 - Lists what COULD be compiled, not what was compiled (conditionally excluded files,
   files excluded in the make file, etc. are not known).
 - If tresos / the make files build the code and Eclipse is only used as an editor, the
   Eclipse settings may be incomplete or out of date.
 - Per-folder or per-file overrides of include paths/macros are merged into one list.
 - Linked folders are always included completely (their exclusions are not evaluated).
 - Tested only on a project I built by hand in the CDT format, not on a real Eclipse 3.7
   project. If a list is empty, send me the first ~100 lines of your .cproject.
"""
import argparse
import fnmatch
import os
import re
import sys
import xml.etree.ElementTree as ET

RE_VAR = re.compile(r"\$\{([^${}:]+)(?::([^${}]*))?\}")


def norm(p):
    return os.path.normpath(p).replace("\\", "/")


class Resolver(object):
    def __init__(self, project_dir, workspace, config, extra):
        self.project_dir = project_dir
        self.workspace = workspace
        self.config = config
        self.extra = extra
        self.unresolved = set()

    def one(self, name, arg):
        n = name.lower()
        proj = os.path.basename(self.project_dir.rstrip("/\\"))
        if n == "projname":
            return proj
        if n == "configname":
            return self.config
        if n == "workspace_loc":
            if not arg:
                return self.workspace
            return os.path.join(self.workspace, arg.lstrip("/\\"))
        if n == "project_loc":
            if not arg:
                return self.project_dir
            a = arg.lstrip("/\\")
            # ${project_loc:/Proj/x} -> workspace/Proj/x ; ${project_loc:x} -> project/x
            return os.path.join(self.workspace, a) if arg.startswith(("/", "\\")) \
                else os.path.join(self.project_dir, a)
        if n == "env_var" and arg:
            return os.environ.get(arg)
        if name in self.extra:
            return self.extra[name]
        if name.upper() in self.extra:
            return self.extra[name.upper()]
        if name in os.environ:
            return os.environ[name]
        return None

    def resolve(self, text):
        for _ in range(8):                      # nested variables
            changed = [False]

            def sub(m):
                val = self.one(m.group(1), m.group(2))
                if val is None:
                    self.unresolved.add(m.group(0))
                    return m.group(0)
                changed[0] = True
                return val
            new = RE_VAR.sub(sub, text)
            text = new
            if not changed[0]:
                break
        return text


def clean(v):
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1]
    return v.strip()


def local(tag):
    return tag.rsplit("}", 1)[-1]


def config_elements(root):
    """Return {name: cdtBuildSystem <configuration> element}."""
    res = {}
    for el in root.iter():
        if local(el.tag) == "configuration" and el.get("name") and \
                (el.get("parent") is not None or el.get("artifactName") is not None
                 or el.get("buildProperties") is not None):
            res[el.get("name")] = el
    return res


def options_of(cfg):
    """Yield (kind, value) from managed-build options and language-settings entries."""
    inc, mac = [], []
    for el in cfg.iter():
        t = local(el.tag)
        if t == "option":
            vt = (el.get("valueType") or "").lower()
            ident = ((el.get("id") or "") + " " + (el.get("superClass") or "")).lower()
            vals = [v.get("value") for v in el if local(v.tag) == "listOptionValue"
                    and v.get("value")]
            if vt == "includepath" or "include.paths" in ident:
                inc.extend(vals)
            elif vt == "definedsymbols" or "def.symbols" in ident or "preprocessor.def" in ident:
                mac.extend(vals)
    return inc, mac


def lang_entries(root, config):
    """<entry kind="includePath" name=".."/> and <entry kind="macro" name=".." value=".."/>"""
    inc, mac = [], []
    for el in root.iter():
        if local(el.tag) == "entry":
            k = el.get("kind")
            if k == "includePath" and el.get("name"):
                inc.append(el.get("name"))
            elif k == "macro" and el.get("name"):
                v = el.get("value")
                mac.append(el.get("name") + ("=" + v if v else ""))
    return inc, mac


def pathentries(root):
    inc, mac, src = [], [], []
    for el in root.iter():
        if local(el.tag) == "pathentry":
            k = el.get("kind")
            if k == "inc" and el.get("path"):
                inc.append(el.get("path"))
            elif k == "mac" and el.get("name"):
                v = el.get("value")
                mac.append(el.get("name") + ("=" + v if v else ""))
            elif k == "src":
                src.append((el.get("path") or "", el.get("excluding") or ""))
    return inc, mac, src


def source_entries(cfg):
    out = []
    for el in cfg.iter():
        if local(el.tag) == "entry" and el.get("kind") == "sourcePath":
            out.append((el.get("name") or "", el.get("excluding") or ""))
    return out


def is_excluded(rel, patterns):
    rel = rel.replace("\\", "/")
    for p in patterns:
        p = p.strip().replace("\\", "/")
        if not p:
            continue
        q = p.rstrip("/")
        if rel == q or rel.startswith(q + "/"):
            return True
        if any(ch in p for ch in "*?[") and (fnmatch.fnmatch(rel, q) or
                                              fnmatch.fnmatch(os.path.basename(rel), q)):
            return True
    return False


def walk_c(folder, excluding, found, skip_dirs=(".git", ".svn", ".settings", ".metadata")):
    patterns = [x for x in excluding.split("|") if x] if excluding else []
    for root, dirs, names in os.walk(folder):
        rel_root = os.path.relpath(root, folder).replace("\\", "/")
        dirs[:] = [d for d in dirs if d not in skip_dirs and not is_excluded(
            (d if rel_root == "." else rel_root + "/" + d), patterns)]
        for n in names:
            if n.lower().endswith(".c"):
                rel = n if rel_root == "." else rel_root + "/" + n
                if not is_excluded(rel, patterns):
                    found.append(norm(os.path.join(root, n)))


def linked_resources(project_dir, workspace):
    """Return [(type, location)]  type 1 = file, 2 = folder."""
    path = os.path.join(project_dir, ".project")
    res = []
    if not os.path.isfile(path):
        return res
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        return res
    for link in root.iter():
        if local(link.tag) != "link":
            continue
        typ, loc, uri = None, None, None
        for ch in link:
            t = local(ch.tag)
            if t == "type":
                typ = (ch.text or "").strip()
            elif t == "location":
                loc = (ch.text or "").strip()
            elif t == "locationURI":
                uri = (ch.text or "").strip()
        target = loc or uri
        if not target:
            continue
        if target.lower().startswith("file:"):
            target = re.sub(r"^file:/{1,3}", "" if re.match(r"^file:/{1,3}[A-Za-z]:", target)
                            else "/", target)
        m = re.match(r"^PARENT-(\d+)-PROJECT_LOC/?(.*)$", target)
        if m:
            base = project_dir
            for _ in range(int(m.group(1))):
                base = os.path.dirname(base.rstrip("/\\"))
            target = os.path.join(base, m.group(2))
        elif target.startswith("PROJECT_LOC"):
            target = os.path.join(project_dir, target[len("PROJECT_LOC"):].lstrip("/\\"))
        elif target.startswith("WORKSPACE_LOC"):
            target = os.path.join(workspace, target[len("WORKSPACE_LOC"):].lstrip("/\\"))
        res.append((typ, target))
    return res


def uniq(items):
    seen, out = set(), []
    for i in items:
        k = os.path.normcase(i)
        if k not in seen:
            seen.add(k)
            out.append(i)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", required=True,
                    help="project folder (contains .project and .cproject)")
    ap.add_argument("--workspace", help="workspace folder (default: parent of the project)")
    ap.add_argument("--config", help="build configuration name, e.g. Debug")
    ap.add_argument("--list-configs", action="store_true")
    ap.add_argument("--out", default="eclipse_input")
    ap.add_argument("--var", action="append", default=[], help="NAME=VALUE (repeatable)")
    ap.add_argument("--exclude", action="append", default=[])
    ap.add_argument("--base-dir", help="base for relative include paths")
    a = ap.parse_args(fix_args(sys.argv[1:], ap))

    project = os.path.abspath(a.project)
    cpath = os.path.join(project, ".cproject")
    if not os.path.isfile(cpath):
        sys.exit("ERROR: %s not found. --project must be the folder that contains .cproject"
                 % cpath)
    workspace = os.path.abspath(a.workspace) if a.workspace else os.path.dirname(project)
    try:
        root = ET.parse(cpath).getroot()
    except ET.ParseError as e:
        sys.exit("ERROR: cannot parse .cproject: %s" % e)

    cfgs = config_elements(root)
    if a.list_configs or not cfgs:
        print("Configurations in %s:" % cpath)
        for n in cfgs:
            print("  " + n)
        if not cfgs:
            print("  (none found - old-style project? trying pathentry settings)")
        if a.list_configs:
            return 0
    if a.config:
        if a.config not in cfgs:
            sys.exit("ERROR: configuration '%s' not found. Available: %s"
                     % (a.config, ", ".join(cfgs) or "-"))
        cname = a.config
    else:
        cname = next(iter(cfgs), "Debug")
        print("No --config given: using '%s' (available: %s)" % (cname, ", ".join(cfgs)))
    cfg = cfgs.get(cname)

    extra = {}
    for v in a.var:
        if "=" in v:
            k, val = v.split("=", 1)
            extra[k] = val
    rs = Resolver(project, workspace, cname, extra)

    inc_raw, mac_raw, src_entries = [], [], []
    if cfg is not None:
        i, m = options_of(cfg)
        inc_raw += i
        mac_raw += m
        src_entries += source_entries(cfg)
    i, m = lang_entries(root, cname)
    inc_raw += i
    mac_raw += m
    pi, pm, ps = pathentries(root)
    inc_raw += pi
    mac_raw += pm
    if not src_entries:
        src_entries = ps

    # ---- include paths
    build_dir = a.base_dir or os.path.join(project, cname)
    if not os.path.isdir(build_dir):
        build_dir = project
    inc = []
    for raw in inc_raw:
        p = rs.resolve(clean(raw))
        if not p:
            continue
        if not (os.path.isabs(p) or re.match(r"^[A-Za-z]:", p) or p.startswith("${")):
            p = os.path.join(build_dir, p)
        inc.append(norm(p) if not p.startswith("${") else p)
    inc = uniq(inc)

    # ---- macros
    macros = uniq([rs.resolve(clean(m)) for m in mac_raw if clean(m)])

    # ---- C files
    cfiles = []
    if not src_entries:
        walk_c(project, "", cfiles)
    for name, excl in src_entries:
        folder = os.path.join(project, name) if name else project
        if os.path.isdir(folder):
            walk_c(folder, excl, cfiles)
    linked = linked_resources(project, workspace)
    n_linked = 0
    for typ, target in linked:
        target = rs.resolve(target)
        if os.path.isdir(target):
            before = len(cfiles)
            walk_c(target, "", cfiles)
            n_linked += len(cfiles) - before
        elif target.lower().endswith(".c") and os.path.isfile(target):
            cfiles.append(norm(target))
            n_linked += 1
    cfiles = uniq(cfiles)
    dropped = [c for c in cfiles if any(e.lower() in c.lower() for e in a.exclude)]
    cfiles = [c for c in cfiles if c not in dropped]

    os.makedirs(a.out, exist_ok=True)

    def wl(name, items):
        with open(os.path.join(a.out, name), "w") as fh:
            for i in items:
                fh.write(i + "\n")

    wl("c_files.txt", sorted(cfiles, key=os.path.normcase))
    wl("macros.txt", macros)
    wl("include_paths.txt", inc)
    missing_inc = [i for i in inc if not i.startswith("${") and not os.path.isdir(i)]
    rep = [
        "project            : %s" % project,
        "workspace          : %s%s" % (workspace, "" if a.workspace else "  (assumed, give --workspace)"),
        "configuration      : %s   (available: %s)" % (cname, ", ".join(cfgs) or "-"),
        "source entries     : %s" % (", ".join((n or ".") + (" (excl: " + e + ")" if e else "")
                                              for n, e in src_entries) or "none -> whole project"),
        "C files            : %d  (%d from linked resources, %d dropped by --exclude)"
        % (len(cfiles), n_linked, len(dropped)),
        "macros             : %d" % len(macros),
        "include paths      : %d  (%d not found on disk)" % (len(inc), len(missing_inc)),
        "",
        "-- unresolved variables (give them with --var NAME=VALUE) --",
    ] + sorted(rs.unresolved) + ["", "-- include paths not found on disk --"] + missing_inc
    wl("report.txt", rep)
    print("\n".join(rep[:7]))
    if rs.unresolved:
        print("WARNING: unresolved variables: %s" % ", ".join(sorted(rs.unresolved)))
    print("Written to %s" % os.path.abspath(a.out))
    return 0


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
