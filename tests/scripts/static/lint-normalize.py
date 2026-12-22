#!/usr/bin/env python3
"""Normalise ruff / mypy / eslint output into the bandit-shaped JSON summarize.py already renders.
Usage: lint-normalize.py <ruff|mypy|eslint> <input> <output.json>
Severity: every lint ERROR is HIGH (lint is pass/fail: any finding fails the script at the default threshold), warnings are LOW."""
import json, re, sys

def row(rule, name, sev, path, line, text, more=""):
    return {"test_id": rule, "test_name": name, "issue_severity": sev, "filename": path, "line_number": line, "issue_text": text, "more_info": more}

def ruff(raw):
    out = []
    for d in json.loads(raw):
        fix = " (autofix available)" if d.get("fix") else ""
        out.append(row(d["code"], "", "HIGH", d["filename"].replace("/src/", "api/", 1), d["location"]["row"], d["message"] + fix, d.get("url") or ""))
    return out

def mypy(raw):
    out = []
    for ln in raw.splitlines():
        ln = ln.strip()
        if not ln.startswith("{"): continue
        d = json.loads(ln)
        if d.get("severity") == "note": continue
        out.append(row(f"mypy:{d.get('code') or 'error'}", "", "HIGH", "api/" + d["file"], d["line"], d["message"]))
    return out

def eslint(raw):
    out = []
    for f in json.loads(raw):
        path = re.sub(r"^/tmp/w/", "web/", f["filePath"])
        for m in f.get("messages", []):
            out.append(row(m.get("ruleId") or "parse-error", "", "HIGH" if m.get("severity") == 2 else "LOW", path, m.get("line", 0), m["message"]))
    return out

if __name__ == "__main__":
    tool, src, dst = sys.argv[1:4]
    raw = open(src).read()
    json.dump({"results": {"ruff": ruff, "mypy": mypy, "eslint": eslint}[tool](raw)}, open(dst, "w"))
