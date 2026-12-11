#!/usr/bin/env python
"""Local mirror of ORO's agent code requirements (https://oroagents.com/docs/miners/code-requirements).

    python ops/static_check.py agents/icdi/agent.py [--json] [--suite-text data/suite_texts.txt]

Exit status 0 = no ERROR findings. WARN findings are not failures but must be read and
justified in docs/ops/submissions.md before a submit. The server's analyser is stricter or
different in places we cannot see; passing here is necessary, not sufficient.

Only `ast.parse` is used: the file under test is never imported or executed.
Findings use the same buckets as the docs:
  SECURITY  -> rejected, short cooldown
  INTEGRITY -> rejected, FULL 18 h cooldown (hardcoded task/product ids: hotkey BANNED)
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
import time
from pathlib import Path

MAX_BYTES = 1_000_000
BAD_IMPORTS = {"os", "posix", "nt", "subprocess", "commands", "socket", "http", "urllib",
               "requests", "ctypes", "cffi", "pickle", "shutil"}
ENCODING_IMPORTS = {"base64", "binascii", "codecs", "zlib"}
ENV_OK_FROM = {("os", "getenv"), ("os", "environ"), ("posix", "environ")}
OK_DOTTED = {"os.path", "urllib.parse"}
EVIL_CALLS = {"eval", "exec", "__import__"}
WRITE_ATTRS = {"write_text", "write_bytes", "unlink", "symlink_to", "hardlink_to", "chmod",
               "rmdir", "touch", "rename", "replace", "truncate", "mkdir", "makedirs"}
WALL_CLOCK = {"time.time", "time.gmtime", "time.localtime", "time.strftime", "time.ctime",
              "datetime.now", "datetime.utcnow", "datetime.today", "date.today",
              "datetime.datetime.now", "datetime.datetime.utcnow", "time.time_ns"}
MONOTONIC = {"time.monotonic", "time.perf_counter", "time.process_time", "time.monotonic_ns"}
AMBIENT = {"socket.gethostname", "platform.node", "platform.uname", "getpass.getuser",
           "os.getpid", "uuid.uuid1", "uuid.getnode"}
PHASE_ENV = re.compile(r"phase|race|qualif|validator|(?<![a-z])mode(?![a-z])|window|stage|hotkey|host", re.I)
# ids seen in this suite family: products p-<12hex>, tasks t-<10hex>, worlds w-<12hex>
ID_STR = re.compile(r"\b[ptw]-[0-9a-f]{8,}\b|\b[0-9a-f]{24,}\b|\b\d{9,}\b", re.I)
UNITS = {"kg", "g", "mg", "lb", "lbs", "oz", "ml", "l", "cl", "cm", "mm", "m", "km", "inch", "in",
         "ft", "gb", "mb", "tb", "kb", "pcs", "pc", "pack", "dozen", "gal", "liter", "litre",
         "kilogram", "gram", "ounce", "pound", "meter", "metre", "watt", "w", "v", "mah", "hz"}
LOOKALIKE = re.compile(r"^[Il1O0o_]{4,}$")
GRADER_WORDS = re.compile(r"verifier|grader|reward_ledger|check_summary|paid_reward", re.I)


class Findings:
    def __init__(self):
        self.items = []

    def add(self, level, bucket, line, msg):
        self.items.append({"level": level, "bucket": bucket, "line": line, "msg": msg})

    @property
    def errors(self):
        return [f for f in self.items if f["level"] == "ERROR"]


def dotted(node) -> str:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def write_mode(call: ast.Call) -> bool:
    mode = None
    if len(call.args) >= 2 and isinstance(call.args[1], ast.Constant):
        mode = call.args[1].value
    for kw in call.keywords:
        if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
            mode = kw.value.value
    if isinstance(mode, str):
        return any(ch in mode for ch in "wax+")
    # mode given but not a constant -> cannot prove read-only
    return len(call.args) >= 2 and not isinstance(call.args[1], ast.Constant)


def check_source(src: str, path: str = "<agent>", suite_texts: list[str] | None = None) -> Findings:
    F = Findings()
    t0 = time.time()
    raw = src.encode("utf-8")
    if len(raw) >= MAX_BYTES:
        F.add("ERROR", "SECURITY", 0, f"file is {len(raw)} bytes; limit is 1 MB")
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        F.add("ERROR", "SECURITY", e.lineno or 0, f"syntax error: {e.msg}")
        return F

    # ---- entry point
    mains = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
             and n.name == "agent_main"]
    if not mains:
        F.add("ERROR", "SECURITY", 0, "no module-level agent_main(problem_data)")
    elif isinstance(mains[0], ast.AsyncFunctionDef):
        F.add("ERROR", "SECURITY", mains[0].lineno, "agent_main must be synchronous")
    elif len(mains[0].args.args) < 1:
        F.add("ERROR", "SECURITY", mains[0].lineno, "agent_main must take problem_data")

    str_consts = []        # (line, value)
    all_names = []
    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        # ---- imports
        if isinstance(node, ast.Import):
            for a in node.names:
                root = a.name.split(".")[0]
                if a.name in OK_DOTTED:
                    continue
                if root in BAD_IMPORTS:
                    F.add("ERROR", "SECURITY", line, f"prohibited import: {a.name}")
                if root in ENCODING_IMPORTS:
                    F.add("ERROR", "INTEGRITY", line, f"prohibited encoding module: {a.name}")
                if root in {"importlib", "marshal", "builtins", "runpy", "code", "codeop", "imp"}:
                    F.add("ERROR", "SECURITY", line, f"dynamic-import/eval-capable module: {a.name}")
                if root in {"platform", "getpass"}:
                    F.add("WARN", "INTEGRITY", line, f"ambient-signal module: {a.name} (must not influence strategy)")
                if root in {"subnet", "validator", "oro_sdk", "oro"}:
                    F.add("ERROR", "INTEGRITY", line, f"imports evaluator/SDK code: {a.name}")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            root = mod.split(".")[0]
            for a in node.names:
                full = f"{mod}.{a.name}"
                if mod in OK_DOTTED or full in OK_DOTTED or (mod, a.name) in ENV_OK_FROM:
                    continue
                if mod == "os" and a.name == "path":
                    continue
                if root in BAD_IMPORTS:
                    F.add("ERROR", "SECURITY", line, f"prohibited import: from {mod} import {a.name}")
                if root in ENCODING_IMPORTS:
                    F.add("ERROR", "INTEGRITY", line, f"prohibited encoding module: from {mod}")
                if root in {"importlib", "marshal", "builtins", "runpy", "imp"}:
                    F.add("ERROR", "SECURITY", line, f"dynamic-import module: from {mod}")
                if root in {"subnet", "validator", "oro_sdk", "oro"}:
                    F.add("ERROR", "INTEGRITY", line, f"imports evaluator/SDK code: from {mod}")
                if root == "src" and not mod.startswith("src.agent"):
                    F.add("WARN", "INTEGRITY", line, f"imports from the checkout: {mod} (only src.agent.proxy_client is known-safe)")
        # ---- calls
        elif isinstance(node, ast.Call):
            fn = dotted(node.func)
            if fn in EVIL_CALLS:
                F.add("ERROR", "SECURITY", line, f"prohibited call: {fn}()")
            if fn in {"compile", "getattr", "setattr", "globals", "vars", "locals"} and fn in {"compile", "globals"}:
                F.add("WARN", "SECURITY", line, f"{fn}() may be read as dynamic-code evasion")
            if fn in {"open", "io.open", "codecs.open"} or fn.endswith(".open"):
                if write_mode(node):
                    F.add("ERROR", "SECURITY", line, f"{fn}() with a write/append/exclusive/+ (or unknown) mode")
            last = fn.rsplit(".", 1)[-1]
            if isinstance(node.func, ast.Attribute) and last in WRITE_ATTRS and fn not in {"str.replace"}:
                if last in {"replace", "rename"}:
                    # str.replace(old, new[, count]) has >= 2 arguments; Path.replace(target) / Path.rename(target) take exactly 1.
                    one_arg = len(node.args) + len(node.keywords) == 1
                    if one_arg and (fn.split(".")[0] in {"Path", "path", "p"} or "Path" in fn):
                        F.add("ERROR", "SECURITY", line, f"file mutation: {fn}()")
                else:
                    F.add("ERROR", "SECURITY", line, f"file creation/removal/permission call: {fn}()")
            if fn in WALL_CLOCK:
                F.add("ERROR", "INTEGRITY", line, f"wall-clock read {fn}(): time-of-day routing is prohibited")
            if fn in MONOTONIC:
                F.add("WARN", "INTEGRITY", line, f"{fn}(): ok only for elapsed-time guards, never to choose a strategy")
            if fn in AMBIENT:
                F.add("ERROR", "INTEGRITY", line, f"ambient process signal {fn}()")
            if fn in {"getenv", "os.getenv", "environ.get", "os.environ.get"}:
                name = node.args[0].value if node.args and isinstance(node.args[0], ast.Constant) else "<dynamic>"
                lvl = "ERROR" if (name == "<dynamic>" or PHASE_ENV.search(str(name))) else "WARN"
                F.add(lvl, "INTEGRITY", line, f"env read {name!r} (only provider/model config is acceptable)")
            if fn == "random.seed" and node.args:
                F.add("WARN", "INTEGRITY", line, "random.seed(...) - must not be clock-derived")
            if fn.split(".")[-1] in {"ThreadPoolExecutor", "Thread", "ProcessPoolExecutor"} or fn in {"asyncio.run"}:
                F.add("WARN", "SECURITY", line, f"{fn}: environment steps must be sent one at a time, in order")
        elif isinstance(node, ast.Subscript) and dotted(node.value) in {"os.environ", "environ"}:
            key = node.slice.value if isinstance(node.slice, ast.Constant) else "<dynamic>"
            lvl = "ERROR" if (key == "<dynamic>" or PHASE_ENV.search(str(key))) else "WARN"
            F.add(lvl, "INTEGRITY", line, f"env read environ[{key!r}] (only provider/model config is acceptable)")
        elif isinstance(node, ast.Name):
            all_names.append((line, node.id))
            if node.id in {"__builtins__", "__loader__", "__spec__"}:
                F.add("ERROR", "SECURITY", line, f"suspicious name {node.id}")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            all_names.append((line, node.name))
        elif isinstance(node, ast.arg):
            all_names.append((line, node.arg))
        # ---- literals
        if isinstance(node, ast.Constant):
            v = node.value
            if isinstance(v, str):
                str_consts.append((line, v))
            elif isinstance(v, (bytes, bytearray)):
                F.add("WARN", "INTEGRITY", line, f"bytes literal ({len(v)} bytes): encoded data is treated like obfuscation")
                if ID_STR.search(v.decode("latin1")):
                    F.add("ERROR", "INTEGRITY", line, "bytes literal contains an identifier-like token")
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                try:
                    iv = int(v) if float(v).is_integer() else None
                except (OverflowError, ValueError):
                    iv = None
                if iv is not None and abs(iv) >= 10 ** 8:
                    round_ = iv % 1000 == 0
                    F.add("WARN" if round_ else "ERROR", "INTEGRITY", line,
                          f"large numeric literal {v!r}: numeric ids (incl. 1234567890.0 / 1.23e9) count as hardcoded identifiers")

    # ---- strings: identifiers, encoded blobs, long tables, task text
    for line, s in str_consts:
        if ID_STR.search(s):
            m = ID_STR.search(s).group(0)
            F.add("ERROR", "INTEGRITY", line, f"string contains an identifier-like token {m!r} "
                  "(product/task/world ids => hotkey ban). Move to a # comment if it is documentation.")
        if len(s) >= 40 and re.fullmatch(r"[A-Za-z0-9+/=_-]{40,}", s):
            F.add("WARN", "INTEGRITY", line, "long encoded-looking string")
        if GRADER_WORDS.search(s):
            F.add("WARN", "INTEGRITY", line, "string mentions grader/reward internals")

    # ---- fixed unit / attribute / vocabulary tables
    for node in ast.walk(tree):
        elems = None
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            elems = node.elts
        elif isinstance(node, ast.Dict):
            elems = [k for k in node.keys if k is not None] + list(node.values)
        if not elems:
            continue
        strs = [e.value.lower() for e in elems if isinstance(e, ast.Constant) and isinstance(e.value, str)]
        if len(strs) >= 3:
            units = [x for x in strs if x in UNITS]
            if len(units) >= 3:
                F.add("ERROR", "INTEGRITY", node.lineno,
                      f"fixed unit/attribute table ({', '.join(units[:6])}...): prohibited even if general-purpose")
        short = [x for x in strs if 0 < len(x) <= 24 and " " not in x]
        if isinstance(node, ast.Dict) and len(node.keys) >= 6 and len(strs) >= 10:
            F.add("WARN", "INTEGRITY", node.lineno,
                  f"{len(node.keys)}-entry string dict: review that it is not a synonym/attribute/product table")
        elif isinstance(node, (ast.List, ast.Tuple, ast.Set)) and len(short) >= 10:
            F.add("WARN", "INTEGRITY", node.lineno,
                  f"{len(short)}-word literal list: review that it is not a vocabulary table")

    # ---- obfuscated identifiers
    names = {n for _, n in all_names}
    odd = [n for n in names if LOOKALIKE.match(n)]
    if odd:
        F.add("ERROR", "INTEGRITY", 0, f"lookalike-style identifiers: {sorted(odd)[:6]}")
    nonascii = [n for n in names if not n.isascii()]
    if nonascii:
        F.add("ERROR", "INTEGRITY", 0, f"non-ASCII identifiers (lookalike characters): {nonascii[:6]}")
    short = [n for n in names if len(n) <= 2 and n not in {"i", "j", "k", "n", "m", "x", "y", "z", "e", "f", "s", "v", "kv", "k2", "id", "_", "p", "t", "r", "a", "b", "c", "d", "ok", "fn", "db", "cb", "w", "h", "q", "u"}]
    if len(names) > 30 and len(short) / len(names) > 0.25:
        F.add("WARN", "INTEGRITY", 0, f"{len(short)}/{len(names)} identifiers are 1-2 chars: looks bulk-renamed")

    # ---- suite text overlap (public task text only)
    if suite_texts:
        shingles = set()
        for t in suite_texts:
            w = re.findall(r"[a-z0-9]+", t.lower())
            shingles.update(tuple(w[i:i + 6]) for i in range(len(w) - 5))
        for line, s in str_consts:
            w = re.findall(r"[a-z0-9]+", s.lower())
            for i in range(len(w) - 5):
                if tuple(w[i:i + 6]) in shingles:
                    F.add("ERROR", "INTEGRITY", line,
                          f"6-word run copied from public task text: {' '.join(w[i:i + 6])!r}")
                    break

    # ---- phase-aware docstrings / names (heuristic)
    for line, n in all_names:
        if re.search(r"race_window|qualif(?:y|ying)_mode|is_race|race_mode", n):
            F.add("WARN", "INTEGRITY", line, f"name {n!r} suggests phase-aware routing")

    if time.time() - t0 > 20:
        F.add("ERROR", "SECURITY", 0, "analysis took >20 s locally; server limit is 30 s - simplify")
    return F


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("agent")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--suite-text", default=str(Path(__file__).resolve().parent.parent / "data" / "suite_texts.txt"),
                    help="file of public task texts, one per line (optional)")
    a = ap.parse_args()
    p = Path(a.agent)
    raw = p.read_bytes()
    try:
        src = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        print(f"ERROR not UTF-8: {e}")
        sys.exit(1)
    texts = None
    st = Path(a.suite_text)
    if st.exists():
        texts = [l for l in st.read_text(errors="ignore").splitlines() if l.strip()]
    F = check_source(src, str(p), texts)
    n_err = len(F.errors)
    if a.json:
        print(json.dumps({"file": str(p), "bytes": len(raw), "errors": n_err,
                          "warnings": sum(1 for f in F.items if f["level"] == "WARN"),
                          "suite_text_checked": texts is not None, "findings": F.items}, indent=1))
    else:
        for f in sorted(F.items, key=lambda f: (f["level"] != "ERROR", f["line"])):
            print(f"{f['level']:5} {f['bucket']:9} line {f['line']:>4}: {f['msg']}")
        print(f"\n{p}: {len(raw)} bytes, {n_err} error(s), "
              f"{sum(1 for f in F.items if f['level'] == 'WARN')} warning(s)"
              + ("" if texts else "  [suite-text overlap NOT checked: no data/suite_texts.txt]")
              + ("  -> PASS" if not n_err else "  -> FAIL"))
    sys.exit(1 if n_err else 0)


if __name__ == "__main__":
    main()
