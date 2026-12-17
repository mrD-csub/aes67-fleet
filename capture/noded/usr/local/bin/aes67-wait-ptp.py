#!/usr/bin/env python3
"""Block until the aes67 daemon reports PTP locked with jitter <= MAXJ for NEED consecutive seconds (or TIMEOUT s, then give up and let the caller start anyway).
Used as ExecStartPre of aes67-bridge: starting alsaloop while the PTP clock is still converging (jitter 200-500) makes it storm.
Fast path: the bridge guard drops /run/aes67-skip-ptp-wait (<60 s old) when it restarts the bridge for a reason where PTP was already stable
(an underrun storm, or 60 s after a PTP change). The flag is consumed here, and honoured only if PTP is locked with jitter <= MAXJ right now.
One long-lived process, no spawns.   usage: aes67-wait-ptp.py [NEED=20] [MAXJ=100] [TIMEOUT=180]"""
import json, os, sys, time, urllib.request
need = int(sys.argv[1]) if len(sys.argv) > 1 else 20
maxj = int(sys.argv[2]) if len(sys.argv) > 2 else 100
timeout = int(sys.argv[3]) if len(sys.argv) > 3 else 180
FLAG = "/run/aes67-skip-ptp-wait"

def poll():
    try:
        s = json.load(urllib.request.urlopen("http://127.0.0.1:8080/api/ptp/status", timeout=2))
        j = int(s.get("jitter", 99999)); return s.get("status") == "locked" and j <= maxj, "%s jitter %d" % (s.get("status"), j)
    except Exception:
        return False, "daemon not reachable"

try:
    fresh = time.time() - os.stat(FLAG).st_mtime < 60
except OSError:
    fresh = False
try:
    os.remove(FLAG)
except OSError:
    pass
if fresh:
    ok, last = poll()
    if ok:
        print("PTP already stable (%s), guard-requested restart: not waiting" % last, flush=True); sys.exit(0)
    print("skip flag present but PTP not good now (%s): waiting normally" % last, flush=True)

t0 = time.time(); good = 0; last = "daemon not reachable"
while time.time() - t0 < timeout:
    ok, last = poll()
    good = good + 1 if ok else 0
    if good >= need:
        print("PTP stable for %d s (jitter <= %d) after %.0f s" % (need, maxj, time.time() - t0), flush=True); sys.exit(0)
    time.sleep(1)
print("PTP not stable after %d s (last: %s), starting the bridge anyway" % (timeout, last), flush=True)
