#!/usr/bin/env python3
"""fleetmon - AES67 fleet monitor running on F.

Polls each node every INTERVAL s over SSH (key restricted to ~/fleetmon-probe.sh on the node),
stores samples in SQLite, and logs alerts (journal priority warning + alerts table).

  fleetmon.py run        # collector loop (systemd user unit)
  fleetmon.py status     # latest sample per node + alerts of the last 24 h
  fleetmon.py alerts [h] # alerts of the last h hours (default 24)
"""
import json, os, re, sqlite3, subprocess, sys, threading, time

HOME = os.path.expanduser("~")
CONF = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nodes.json")
DB = os.path.join(HOME, "fleetmon-data", "fleetmon.db")
KEY = os.path.join(HOME, ".ssh", "fleetmon_ed25519")
INTERVAL = 10

# alert thresholds
JITTER_WARN = 50          # us, driver tick jitter
PHC_RMS_WARN = 1000       # ns, PHC servo rms (ptp4l vs GM, or phc2sys vs CLOCK_REALTIME)
REJ_RATE_WARN = 50        # hw timestamps rejected per second
LOCAL_PTP_RMS_WARN = 1000 # ns, F's own ptp4l rms
# Unlucky boot: on some boots the kernel tick lands just before the RAVENNA TIC timer and the
# driver jitter stays at ~10-20 us until the next reboot (healthy boots: 3-6 us). Judged once per
# boot, from the median of the first BOOT_JIT_N samples after BOOT_GRACE. History 12-16..12-18:
# healthy boots' first-window medians <= 5 us; the two unlucky boots 9 and 18 us.
BOOT_JIT_N = 60           # samples (10 min at INTERVAL 10)
BOOT_JIT_WARN = 7         # us, median
JITTER_GARBAGE = 1000000  # us; the driver occasionally reports absurd values, ignore them
BRIDGE_STALL_S = 150      # s, bridge active but no stats line this long (it logs one every 60 s)
BRIDGE_STARTFAIL_WARN = 10  # "start:" failures in the last 60 s (it retries once a second)
# For this long after a node boots (by the node's own uptime), only down/up/reboot/power alerts fire:
# PTP lock, phc2sys step, bridge start and the hw timestamp rejections are all expected to settle.
# A problem still present after the window alerts on the next sample.
BOOT_GRACE = 300          # s
NO_GM = "00-00-00-00-00-00-00-00"

SCHEMA = """
create table if not exists samples(
  ts real, node text, ok int, ptp_status text, gmid text, jitter int,
  hw int, sw int, rej int, boot_id text, uptime real,
  phc_rms int, phc_max int, lat real, xruns int, bridge_active text,
  load1 real, temp real, throttled text);
create index if not exists samples_node_ts on samples(node, ts);
create table if not exists alerts(ts real, node text, kind text, msg text);
create index if not exists alerts_ts on alerts(ts);
"""

def db():
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    c = sqlite3.connect(DB, timeout=30)
    c.executescript(SCHEMA)
    return c

def log(msg, warn=False):
    # systemd maps "<4>" prefix to priority warning
    print(("<4>" if warn else "<6>") + msg, flush=True)

def probe(host):
    cmd = ["ssh", "-i", KEY, "-o", "BatchMode=yes", "-o", "ConnectTimeout=4",
           "-o", "ControlMaster=auto", "-o", f"ControlPath={HOME}/.ssh/fm-%r@%h",
           "-o", "ControlPersist=120", "-o", "ServerAliveInterval=10", f"tonic@{host}", "probe"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or "ssh failed").strip().splitlines()[-1][:200])
    kv = {}
    for line in r.stdout.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            kv[k] = v
    return kv

def num(rx, s, cast=float):
    m = re.search(rx, s or "")
    return cast(m.group(1)) if m else None

def parse(kv):
    s = {}
    try:
        p = json.loads(kv.get("ptp") or "{}")
    except ValueError:
        p = {}
    s["ptp_status"] = p.get("status")
    s["gmid"] = p.get("gmid")
    s["jitter"] = p.get("jitter")
    for k, col in (("ptp_hw_ts_used", "hw"), ("ptp_sw_ts_used", "sw"), ("ptp_hw_ts_rejected", "rej")):
        s[col] = int(kv[k]) if kv.get(k, "").isdigit() else None
    s["boot_id"] = kv.get("boot_id")
    s["uptime"] = float(kv["uptime"]) if kv.get("uptime") else None
    s["phc_rms"] = num(r"rms\s+(\d+)", kv.get("phc"), int)
    s["phc_max"] = num(r"max\s+(\d+)", kv.get("phc"), int)
    s["lat"] = num(r"lat avg ([\d.]+)", kv.get("bridge"))
    s["xruns"] = num(r"xruns (\d+)", kv.get("bridge"), int)
    s["bridge_active"] = kv.get("bridge_active")
    # Bridge stall: seconds since the unit became active, and since its last stats line.
    # A stats line older than the activation belongs to the previous run: treat it as none,
    # and blank lat/xruns so status doesn't show the old run's numbers as current.
    t_node = num(r"^([\d.]+)", kv.get("time"))
    t_stats = num(r"^([\d.]+)", kv.get("bridge_stats_ts"))
    t_act = num(r"^(\d+)", kv.get("bridge_active_ts"))
    s["bridge_up"] = t_node - t_act if None not in (t_node, t_act) else None
    if t_stats is not None and t_act is not None and t_stats < t_act:
        t_stats = None
    s["bridge_stats_age"] = t_node - t_stats if None not in (t_node, t_stats) else None
    s["bridge_startfail"] = int(kv["bridge_startfail"]) if kv.get("bridge_startfail", "").isdigit() else None
    if s["bridge_up"] is not None and s["bridge_stats_age"] is None and kv.get("bridge_active_ts"):
        s["lat"] = s["xruns"] = None
    s["load1"] = num(r"^([\d.]+)", kv.get("load"))
    s["temp"] = float(kv["temp"]) / 10 if kv.get("temp", "").isdigit() else None
    s["throttled"] = kv.get("throttled")
    return s

class Node:
    def __init__(self, name, host):
        self.name, self.host = name, host
        self.prev = None
        self.down_since = None
        self.boot_jit_id, self.boot_jit = None, []

    def check(self, s, now, alert):
        self._alert = alert
        p = self.prev
        settling = s["uptime"] is not None and s["uptime"] < BOOT_GRACE
        if p and p["boot_id"] and s["boot_id"] != p["boot_id"]:
            alert(self.name, "reboot", f"node rebooted (was up {p['uptime'] or 0:.0f} s, now up {s['uptime'] or 0:.0f} s)")
        if s["throttled"] not in (None, "", "0x0"):
            alert(self.name, "power", f"throttled={s['throttled']}")
        if settling:
            self.settling = True
            return
        if getattr(self, "settling", False):
            self.settling = False
            log(f"{self.name} settled after boot: ptp {s['ptp_status']}, jitter {s['jitter']}, "
                f"phc rms {s['phc_rms']}, bridge {s['bridge_active']} lat {s['lat']} xruns {s['xruns']}")
        if s["ptp_status"] != "locked":
            alert(self.name, "ptp", f"PTP status {s['ptp_status']}")
        if s["bridge_active"] != "active":
            alert(self.name, "bridge", f"bridge {s['bridge_active']}")
        elif s["bridge_up"] is not None and s["bridge_up"] > BRIDGE_STALL_S:
            age = s["bridge_stats_age"]
            if age is None or age > BRIDGE_STALL_S:
                since = f"for {age:.0f} s" if age is not None else f"since it started {s['bridge_up']:.0f} s ago"
                alert(self.name, "stall", f"bridge active but no stats {since} "
                                          f"({s['bridge_startfail']} start failures in the last 60 s)")
        if s["bridge_startfail"] is not None and s["bridge_startfail"] >= BRIDGE_STARTFAIL_WARN:
            alert(self.name, "startfail", f"bridge failing to start: {s['bridge_startfail']} start failures in the last 60 s")
        self.check_boot_jitter(s)
        if s["jitter"] is not None and JITTER_WARN < s["jitter"] < JITTER_GARBAGE:
            alert(self.name, "jitter", f"tick jitter {s['jitter']} us")
        if s["phc_rms"] is not None and s["phc_rms"] > PHC_RMS_WARN:
            alert(self.name, "phc", f"PHC servo rms {s['phc_rms']} ns (max {s['phc_max']})")
        if p:
            if p["boot_id"] == s["boot_id"] and p["gmid"] and s["gmid"] and s["gmid"] != p["gmid"] \
                    and NO_GM not in (p["gmid"], s["gmid"]):
                alert(self.name, "gm", f"grandmaster changed {p['gmid']} -> {s['gmid']}")
            if p["boot_id"] == s["boot_id"]:
                if None not in (p["rej"], s["rej"]) and s["rej"] >= p["rej"]:
                    rate = (s["rej"] - p["rej"]) / max(now - p["ts"], 1)
                    if rate > REJ_RATE_WARN:
                        alert(self.name, "hwts", f"{rate:.0f} hw timestamps rejected/s")
                if None not in (p["xruns"], s["xruns"]) and s["xruns"] > p["xruns"]:
                    alert(self.name, "xrun", f"bridge xruns {p['xruns']} -> {s['xruns']}")
                if None not in (p["uptime"], s["uptime"]) and s["uptime"] < p["uptime"]:
                    alert(self.name, "reboot", "uptime went backwards")

    def check_boot_jitter(self, s):
        """Once per boot: median jitter of the first BOOT_JIT_N settled samples."""
        if s["boot_id"] != self.boot_jit_id:
            # Only judge a boot whose opening window we see (not one fleetmon joined late).
            fresh = s["uptime"] is not None and s["uptime"] < BOOT_GRACE + 120
            self.boot_jit_id, self.boot_jit = s["boot_id"], ([] if fresh else None)
        if self.boot_jit is None or s["jitter"] is None or s["jitter"] >= JITTER_GARBAGE:
            return None
        self.boot_jit.append(s["jitter"])
        if len(self.boot_jit) < BOOT_JIT_N:
            return None
        js, self.boot_jit = sorted(self.boot_jit), None   # done for this boot
        med = js[len(js) // 2]
        if med >= BOOT_JIT_WARN:
            self._alert(self.name, "bootjit", f"unlucky boot: driver jitter median {med} us over the first "
                        f"{BOOT_JIT_N * INTERVAL // 60} min after settling (healthy 3-6 us); a reboot re-rolls it")
        else:
            log(f"{self.name} boot jitter ok: median {med} us over the first {BOOT_JIT_N * INTERVAL // 60} min")
        return med

def local_ptp():
    """F's own PTP client (independent view of the grandmaster)."""
    r = subprocess.run(["journalctl", "-u", "aes67-meas-ptp4l", "-n", "1", "--no-pager", "-o", "cat"],
                       capture_output=True, text=True)
    line = r.stdout.strip()
    return num(r"rms\s+(\d+)", line, int), num(r"max\s+(\d+)", line, int)

def run():
    nodes = [Node(n["name"], n["host"]) for n in json.load(open(CONF))]
    con = db()
    lock = threading.RLock()  # alert() is called while the main loop already holds it
    last_alert = {}

    def alert(node, kind, msg):
        # rate-limit identical kinds per node to once per 10 min
        k = (node, kind)
        now = time.time()
        if now - last_alert.get(k, 0) < 600 and kind not in ("reboot", "gm"):
            return
        last_alert[k] = now
        log(f"ALERT {node} {kind}: {msg}", warn=True)
        with lock:
            con.execute("insert into alerts values(?,?,?,?)", (now, node, kind, msg))

    log(f"fleetmon started: {', '.join(n.name for n in nodes)} every {INTERVAL} s, db {DB}")
    while True:
        t0 = time.time()
        results = {}

        def work(n):
            try:
                results[n.name] = parse(probe(n.host))
            except Exception as e:
                results[n.name] = e

        th = [threading.Thread(target=work, args=(n,)) for n in nodes]
        [t.start() for t in th]
        [t.join(20) for t in th]
        now = time.time()
        with lock:
            for n in nodes:
                s = results.get(n.name)
                if isinstance(s, dict):
                    if n.down_since:
                        alert(n.name, "up", f"reachable again after {now - n.down_since:.0f} s")
                        n.down_since = None
                    s["ts"] = now
                    n.check(s, now, alert)
                    con.execute("insert into samples values(?,?,1,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                (now, n.name, s["ptp_status"], s["gmid"], s["jitter"], s["hw"], s["sw"], s["rej"],
                                 s["boot_id"], s["uptime"], s["phc_rms"], s["phc_max"], s["lat"], s["xruns"],
                                 s["bridge_active"], s["load1"], s["temp"], s["throttled"]))
                    n.prev = s
                else:
                    if not n.down_since:
                        n.down_since = now
                        alert(n.name, "down", f"unreachable: {s}")
                    con.execute("insert into samples(ts,node,ok) values(?,?,0)", (now, n.name))
            rms, mx = local_ptp()
            con.execute("insert into samples(ts,node,ok,phc_rms,phc_max) values(?,?,1,?,?)", (now, "F-ptp4l", rms, mx))
            if rms is not None and rms > LOCAL_PTP_RMS_WARN:
                alert("F-ptp4l", "ptp", f"F's own PTP client rms {rms} ns (max {mx})")
            con.commit()
        time.sleep(max(1, INTERVAL - (time.time() - t0)))

def fmt_ts(t):
    return time.strftime("%m-%d %H:%M:%S", time.localtime(t))

def status():
    con = db()
    print(f"{'node':8} {'seen':15} {'ptp':7} {'jit':>4} {'phc rms':>8} {'lat':>6} {'xrun':>5} {'rej/s':>6} {'up':>8} {'temp':>5}")
    for (node,) in con.execute("select distinct node from samples order by node"):
        rows = con.execute("select * from samples where node=? and ok=1 order by ts desc limit 2", (node,)).fetchall()
        if not rows:
            print(f"{node:8} never reached"); continue
        r = dict(zip([d[0] for d in con.execute("select * from samples limit 0").description], rows[0]))
        rate = ""
        if len(rows) == 2:
            q = dict(zip(r.keys(), rows[1]))
            if None not in (r["rej"], q["rej"]) and r["boot_id"] == q["boot_id"]:
                rate = f"{(r['rej'] - q['rej']) / max(r['ts'] - q['ts'], 1):.0f}"
        up = f"{r['uptime'] / 3600:.1f}h" if r["uptime"] else ""
        f = lambda v: "" if v is None else str(v)
        print(f"{node:8} {fmt_ts(r['ts']):15} {f(r['ptp_status']):7} {f(r['jitter']):>4} {f(r['phc_rms']):>8} "
              f"{f(r['lat']):>6} {f(r['xruns']):>5} {rate:>6} {up:>8} {f(r['temp']):>5}")
    alerts(24, con)

def alerts(hours=24, con=None):
    con = con or db()
    rows = con.execute("select ts,node,kind,msg from alerts where ts>? order by ts", (time.time() - hours * 3600,)).fetchall()
    print(f"\nalerts, last {hours:g} h: {len(rows)}")
    for ts, node, kind, msg in rows[-40:]:
        print(f"  {fmt_ts(ts)} {node:8} {kind:7} {msg}")

if __name__ == "__main__":
    a = sys.argv[1:] or ["status"]
    if a[0] == "run":
        run()
    elif a[0] == "alerts":
        alerts(float(a[1]) if len(a) > 1 else 24)
    else:
        status()
