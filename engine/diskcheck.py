#!/usr/bin/env python3
"""Monthly disk check (hype-diskcheck.timer, 1st of the month 03:20) – the server has two old 6 TB hard disks in RAID 1.
Reads the disks' own health report (SMART) and the RAID state, compares with last month, starts a short self-test (its
result is read next month) and writes /var/lib/hype/diskcheck.json. The guard puts ONE warning in Hype Live when something
is wrong (a measurement, not an outage). Only reads: nothing on air changes."""
import json, os, re, subprocess, time
OUT = "/var/lib/hype/diskcheck.json"; DISKS = ["/dev/sda", "/dev/sdb"]
WATCH = {"5": "reallocated sectors", "197": "pending sectors", "198": "unreadable sectors", "199": "cable errors"}
def run(*a): return subprocess.run(list(a), capture_output=True, text=True, timeout=120).stdout
try: prev = json.load(open(OUT))
except Exception: prev = {}
res = {"t": time.time(), "disks": {}, "problems": []}
for d in DISKS:
    out = run("smartctl", "-H", "-A", "-l", "selftest", d)
    health = "PASSED" if "PASSED" in out else ("FAILED" if "FAILED" in out else "unknown")
    attrs = {}
    for line in out.splitlines():
        m = re.match(r"\s*(\d+)\s+\S+\s+0x\w+\s+\d+\s+\d+\s+\d+\s+\S+\s+\S+\s+\S+\s+(\d+)", line)
        if m and m.group(1) in WATCH | {"9": "", "194": ""}: attrs[m.group(1)] = int(m.group(2))
    st = re.search(r"#\s*1\s+(.+?)\s{2,}(.+?)\s{2,}", out)
    last_test = (st.group(1) + ": " + st.group(2)) if st else "none"
    res["disks"][d] = {"health": health, "attrs": attrs, "hours": attrs.get("9"), "temp_c": attrs.get("194"), "last_selftest": last_test}
    if health != "PASSED": res["problems"].append("%s: health %s" % (d, health))
    if "failure" in last_test.lower(): res["problems"].append("%s: self-test %s" % (d, last_test))
    old = ((prev.get("disks") or {}).get(d) or {}).get("attrs") or {}
    for k, name in WATCH.items():
        v = attrs.get(k)
        if v is None: continue
        if k in ("197", "198") and v > 0: res["problems"].append("%s: %d %s" % (d, v, name))
        elif k in old and v > old[k]: res["problems"].append("%s: %s went up %d -> %d" % (d, name, old[k], v))
    run("smartctl", "-t", "short", d)          # a 2-minute self-test in the background; its result is read next month
md = open("/proc/mdstat").read()
res["raid"] = re.findall(r"^(md\d+) : .*?\n.*?\[([U_]+)\]", md, re.M)
for name, state in res["raid"]:
    if "_" in state: res["problems"].append("RAID %s is missing a disk [%s]" % (name, state))
res["ok"] = not res["problems"]
tmp = OUT + ".tmp"; json.dump(res, open(tmp, "w"), indent=1); os.replace(tmp, OUT)
print("disk check:", "OK" if res["ok"] else "; ".join(res["problems"]))
