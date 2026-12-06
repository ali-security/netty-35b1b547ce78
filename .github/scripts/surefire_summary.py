#!/usr/bin/env python3
# Prints the surefire/failsafe totals of this build and every skipped test grouped by its reason,
# so the job log ends with the test count and the skip report. A skip raised by a bare JUnit/AssertJ
# assumption carries no message, so its reason is the assumption's own source line, found from the
# first project frame of the recorded stack trace.
import glob
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import OrderedDict

FRAME = re.compile(r"^\s*at ([\w.$]+)\.[\w$<>]+\(([\w$]+\.java):(\d+)\)")
FRAMEWORK = ("org.junit", "org.opentest4j", "org.assertj", "java.", "jdk.", "sun.", "org.apache.maven")
GENERIC = re.compile(r"^(Assumption failed: assumption is not (true|false)|Assumption failed:?|"
                     r"Expecting (value|actual).*|)$", re.S)
_sources = {}


def source_line(cls, filename, lineno):
    pkg_dir = cls.rsplit(".", 1)[0].replace(".", "/") if "." in cls else ""
    key = (pkg_dir, filename)
    if key not in _sources:
        hits = glob.glob("**/src/*/java/%s/%s" % (pkg_dir, filename), recursive=True)
        _sources[key] = open(hits[0], encoding="utf-8", errors="replace").read().splitlines() if hits else None
    lines = _sources[key]
    if not lines or lineno > len(lines):
        return None
    code = lines[lineno - 1].strip()
    i = lineno
    while not code.endswith((";", "{", ")")) and i < len(lines) and i < lineno + 3:
        code += " " + lines[i].strip()
        i += 1
    return code


def reason_of(skipped):
    message = (skipped.get("message") or "").strip()
    text = skipped.text or ""
    first = message.splitlines()[0] if message else ""
    if not first and text.strip():
        first = re.sub(r"^[\w.$]+(Exception|Error):\s*", "", text.strip().splitlines()[0]).strip()
    if first and not GENERIC.match(first):
        return first[:160]
    for line in text.splitlines():
        m = FRAME.match(line)
        if not m or m.group(1).startswith(FRAMEWORK):
            continue
        code = source_line(m.group(1), m.group(2), int(m.group(3)))
        if code:
            return "%s [%s:%s]" % (code[:130], m.group(2), m.group(3))
        return "assumption at %s:%s" % (m.group(2), m.group(3))
    return first or "no reason reported by the runner"


def h2spec_report(output="build.output"):
    if not os.path.exists(output) or not os.path.exists("testsuite-http2/pom.xml"):
        return
    log = open(output, encoding="utf-8", errors="replace").read().splitlines()
    summary = [l for l in log if re.match(r"^\d+ tests, \d+ passed, \d+ skipped, \d+ failed", l.strip())]
    if not summary:
        return
    excluded = [s.split(" - ", 1)[-1] for s in
                re.findall(r"<excludeSpec>(.*?)</excludeSpec>", open("testsuite-http2/pom.xml").read())]
    start = max((i for i, l in enumerate(log) if l.strip() == "Failures:"), default=None)
    failed = []
    if start is not None:
        for l in log[start:]:
            m = re.match(r"^\s*\S+\s+\d+: (.+)$", l)
            if m and not l.strip().startswith("->"):
                failed.append(m.group(1).strip())
            if l.startswith("Finished in"):
                break
    unexpected = [f for f in failed if not any(f.endswith(e) or e.endswith(f) for e in excluded)]
    print("H2SPEC (testsuite-http2): %s; %d failed spec(s), %d of them listed in testsuite-http2/pom.xml "
          "<excludeSpecs> (known deviations the plugin ignores)%s"
          % (summary[-1].strip(), len(failed), len(failed) - len(unexpected),
             "" if not unexpected else "; NOT excluded: " + "; ".join(unexpected)))


totals = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
skips = OrderedDict()
modules = set()
for path in sorted(glob.glob("**/target/*-reports/TEST-*.xml", recursive=True)):
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        continue
    modules.add(path.split("/target/")[0])
    for key in totals:
        totals[key] += int(float(root.get(key, "0") or 0))
    for case in root.iter("testcase"):
        skipped = case.find("skipped")
        if skipped is None:
            continue
        cls = case.get("classname", "").rsplit(".", 1)[-1]
        skips.setdefault(reason_of(skipped), []).append(cls)

passed = totals["tests"] - totals["failures"] - totals["errors"] - totals["skipped"]
print("=" * 72)
print("SKIPPED TESTS BY REASON (%d skipped, %d distinct reasons; count, reason [assumption site], test classes):"
      % (totals["skipped"], len(skips)))
for reason, classes in sorted(skips.items(), key=lambda kv: -len(kv[1])):
    uniq = list(OrderedDict.fromkeys(classes))
    listed = []
    for name in uniq:
        if sum(len(n) + 2 for n in listed) + len(name) > 110:
            break
        listed.append(name)
    shown = ", ".join(listed) + ("" if len(listed) == len(uniq) else " +%d more" % (len(uniq) - len(listed)))
    print("  [%d] %s -> %s" % (len(classes), reason, shown))
h2spec_report()
print("TEST SUMMARY (%d modules): tests run: %d, passed: %d, failures: %d, errors: %d, skipped: %d"
      % (len(modules), totals["tests"], passed, totals["failures"], totals["errors"], totals["skipped"]))
print("=" * 72)
sys.exit(0)
