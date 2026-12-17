#!/usr/bin/env python3
import re, time, subprocess, threading, collections, syslog, os, sys, json, urllib.request, glob
syslog.openlog("aes67-bridge-guard")
log = lambda m: syslog.syslog(m)
lock = threading.Lock()
state = {"ptp": None, "changed_at": 0.0, "last_restart": 0.0}
under = collections.deque()
PTP_RE = re.compile(r"PTP lock \[\d+\] status changed from (\d+) to (\d+)")
GM_RE = re.compile(r"Updating PTP Master GMID")
SKIP_FLAG = "/run/aes67-skip-ptp-wait"      # read by aes67-wait-ptp.py: PTP was already stable, don't wait again
STORM_DIR = "/var/log/aes67-storm"
CG = "/sys/fs/cgroup/system.slice/aes67-bridge.service/cgroup.procs"
TICK = 0.5
ring = collections.deque(maxlen=120)         # last 60 s of stall evidence, filled by file reads only (no process launches)

def read_cpu():
    cpus = {}; running = 0; ctxt = 0
    with open("/proc/stat") as f:
        for l in f:
            if l.startswith("cpu") and l[3].isdigit():
                p = l.split(); v = [int(x) for x in p[1:9]]
                cpus[p[0]] = (sum(v), v[3] + v[4])
            elif l.startswith("procs_running"):
                running = int(l.split()[1])
            elif l.startswith("ctxt"):
                ctxt = int(l.split()[1])
    return cpus, running, ctxt

def bridge_ticks():
    tot = 0
    try:
        for pid in open(CG).read().split():
            try:
                f = open("/proc/%s/stat" % pid).read().rsplit(")", 1)[1].split()
                tot += int(f[11]) + int(f[12])
            except Exception:
                pass
    except Exception:
        return None
    return tot

PB = "/proc/asound/sndrpihifiberry/pcm0p/sub0/status"

def read_pb():
    """HDMI playback queue: (delay = frames queued between appl and hw pointer, avail, avail_max since the previous read) or None."""
    try:
        v = {}
        for l in open(PB):
            k, _, x = l.partition(":")
            if k.strip() in ("delay", "avail", "avail_max"):
                v[k.strip()] = int(x)
        return (v["delay"], v["avail"], v["avail_max"]) if len(v) == 3 else None
    except Exception:
        return None

def loop_pid():
    try:
        for pid in open(CG).read().split():
            try:
                if open("/proc/%s/comm" % pid).read().strip() in ("alsaloop", "aes67-bridge"):
                    return pid
            except Exception:
                pass
    except Exception:
        pass
    return None

def sampler():
    prev_t = time.monotonic(); prev_cpu, _, prev_ctx = read_cpu(); prev_bt = bridge_ticks()
    hl = {"pid": None, "start": 0.0, "seen": False, "win": [], "cpu": [], "avm": 0, "done": set()}
    while True:
        time.sleep(TICK)
        t = time.monotonic(); dt = t - prev_t
        try:
            cpu, running, ctx = read_cpu(); bt = bridge_ticks()
            busy = []
            for k in sorted(cpu):
                dtot = cpu[k][0] - prev_cpu.get(k, cpu[k])[0]; didle = cpu[k][1] - prev_cpu.get(k, cpu[k])[1]
                busy.append(int(round(100.0 * (dtot - didle) / dtot)) if dtot > 0 else 0)
            loop = int(round(100.0 * (bt - prev_bt) / 100.0 / dt)) if bt is not None and prev_bt is not None else -1
            pid = loop_pid()
            if pid != hl["pid"]:       # alsaloop (re)started: begin a fresh health window
                hl.update(pid=pid, start=t, win=[], cpu=[], avm=0, done=set())
                if pid:
                    log("alsaloop pid %s %s" % (pid, "seen" if not hl["seen"] else "(re)started"))
                    hl["seen"] = True
            pb = read_pb() if pid else None
            if pb:
                hl["win"].append(pb[0]); hl["avm"] = max(hl["avm"], pb[2])
            if pid and loop >= 0:
                hl["cpu"].append(loop)
            for mark in (30, 60):
                if pid and t - hl["start"] >= mark and mark not in hl["done"]:
                    hl["done"].add(mark); w = hl["win"]; c = hl["cpu"]
                    if w:
                        log("bridge health +%ds (pid %s): HDMI queued frames min/mean/max %d/%d/%d over %d samples, device avail_max %d, alsaloop cpu avg %d%%" % (
                            mark, pid, min(w), sum(w) // len(w), max(w), len(w), hl["avm"], sum(c) // max(len(c), 1)))
                    else:
                        log("bridge health +%ds (pid %s): HDMI playback status unreadable" % (mark, pid))
                    hl["win"] = []; hl["cpu"] = []; hl["avm"] = 0
            ring.append((time.time(), (dt - TICK) * 1000.0, busy, running, int((ctx - prev_ctx) / dt), loop, pb))
            prev_cpu, prev_ctx, prev_bt = cpu, ctx, bt
        except Exception:
            pass
        prev_t = t

def api(path):
    try:
        return json.load(urllib.request.urlopen("http://127.0.0.1:8080" + path, timeout=1))
    except Exception as e:
        return "unavailable: %s" % e

def run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=5).stdout
    except Exception as e:
        return "failed: %s\n" % e

def snapshot(reason, outdir=STORM_DIR):
    """Written before the restart: sampler ring + daemon state. Extras (journal, ps) are appended after it."""
    try:
        os.makedirs(outdir, exist_ok=True)
        path = os.path.join(outdir, time.strftime("storm-%Y%m%d-%H%M%S.txt"))
        with open(path, "w") as f:
            f.write("reason: %s\nat: %s\n\n" % (reason, time.strftime("%F %T")))
            f.write("== last %d s, 0.5 s samples: over = guard wake-up lateness (system-wide stall indicator), cpu = busy%% per core, run = runnable tasks, loop = alsaloop cpu%%, hdmi = frames queued in the HDMI playback buffer / avail_max ==\n" % (len(ring) * TICK))
            for ts, over, busy, running, ctx, loop, pb in list(ring):
                mark = "  <<" if over > 20 or max(busy or [0]) >= 95 or (pb and pb[0] < 100) else ""
                f.write("%s.%03d over=%+6.1fms cpu=%-16s run=%d ctx/s=%-6d loop=%d%% hdmi=%s%s\n" % (
                    time.strftime("%H:%M:%S", time.localtime(ts)), int(ts * 1000) % 1000, over,
                    ",".join(str(b) for b in busy), running, ctx, loop, "%d/%d" % (pb[0], pb[2]) if pb else "-", mark))
            f.write("\n== ptp ==\n%s\n== sink 0 ==\n%s\n== sink 1 ==\n%s\n" % (
                api("/api/ptp/status"), api("/api/sink/status/0"), api("/api/sink/status/1")))
        old = sorted(glob.glob(os.path.join(outdir, "storm-*.txt")))[:-30]
        for o in old:
            os.remove(o)
        return path
    except Exception as e:
        log("snapshot failed: %s" % e)
        return None

def snapshot_extras(path):
    if not path:
        return
    try:
        with open(path, "a") as f:
            f.write("\n== throttled ==\n" + run(["vcgencmd", "get_throttled"]) + run(["vcgencmd", "measure_temp"]))
            f.write("\n== chronyc tracking ==\n" + run(["chronyc", "tracking"]))
            f.write("\n== top threads by cpu ==\n" + run(["bash", "-c", "ps -eLo pid,tid,cls,rtprio,psr,pcpu,comm --sort=-pcpu | head -15"]))
            f.write("\n== kernel, last 60 s (alsa chatter dropped) ==\n" + run(["bash", "-c", "journalctl -k --since -60s --no-pager | grep -v mr_alsa | tail -40"]))
            f.write("\n== daemon + guards, last 60 s (http polls dropped) ==\n" + run(["bash", "-c",
                "journalctl -u aes67-daemon -u aes67-sink-guard -u aes67-bridge-guard --since -60s --no-pager | grep -v 'http_server:: GET' | tail -40"]))
            f.write("\n== bridge, last 60 s (underrun lines counted) ==\n" + run(["bash", "-c",
                "journalctl -u aes67-bridge --since -60s --no-pager -o short-precise > /tmp/.bridge60; "
                "echo underruns: $(grep -c 'underrun' /tmp/.bridge60); grep -m1 underrun /tmp/.bridge60; grep -v underrun /tmp/.bridge60 | tail -15; rm -f /tmp/.bridge60"]))
    except Exception as e:
        log("snapshot extras failed: %s" % e)

def restart(reason, skip_wait):
    with lock:
        if time.time() - state["last_restart"] < 60:
            return
        state["last_restart"] = time.time()
    path = snapshot(reason)
    log("%s: restarting aes67-bridge%s%s" % (reason, " (PTP already stable, skipping the wait)" if skip_wait else "",
                                             "; evidence in %s" % path if path else ""))
    if skip_wait:
        try:
            open(SKIP_FLAG, "w").close()
        except Exception as e:
            log("could not write skip flag: %s" % e)
    subprocess.run(["systemctl", "restart", "aes67-bridge.service"])
    snapshot_extras(path)

def follow(args, handler):
    while True:   # one long-lived journalctl per source; relaunched only if it ever exits
        p = subprocess.Popen(["journalctl"] + args + ["-f", "-n", "0", "-o", "cat", "--no-pager"],
                             stdout=subprocess.PIPE, text=True)
        for line in p.stdout:
            handler(line)
        time.sleep(5)
def on_kernel(line):
    m = PTP_RE.search(line)
    if m:
        with lock:
            state["ptp"] = int(m.group(2)); state["changed_at"] = time.time()
        log("PTP lock status %s -> %s" % (m.group(1), m.group(2)))
    elif GM_RE.search(line):
        with lock:
            state["changed_at"] = time.time()
        log("PTP master updated")
def on_bridge(line):
    if "underrun" in line:
        with lock:
            under.append(time.time())

threading.Thread(target=sampler, daemon=True).start()
if len(sys.argv) > 2 and sys.argv[1] == "--selftest":     # write a snapshot to DIR and exit; touches nothing else
    time.sleep(4)
    p = snapshot("selftest", sys.argv[2]); snapshot_extras(p); print(p); sys.exit(0)
threading.Thread(target=follow, args=(["-k"], on_kernel), daemon=True).start()
threading.Thread(target=follow, args=(["-u", "aes67-bridge"], on_bridge), daemon=True).start()
log("guard v4 started (event-driven; keeps a 60 s stall-evidence ring from /proc reads, dumps it to %s on a storm)" % STORM_DIR)
while True:
    time.sleep(2)
    now = time.time()
    with lock:
        ch = state["changed_at"]; ptp = state["ptp"]
        while under and now - under[0] > 10:
            under.popleft()
        n = len(under)
    if ch and ptp == 2 and now - ch >= 60:
        with lock:
            state["changed_at"] = 0.0
        restart("PTP locked and stable for 60 s after a change", True)
    if n >= 15:
        with lock:
            under.clear()
        restart("underrun storm (%d lines in 10 s)" % n, True)
