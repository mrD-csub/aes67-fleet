#!/bin/bash
# Read-only status probe for the fleet monitor on F. Run via a forced command in authorized_keys.
P=/sys/module/MergingRavennaALSA/parameters
echo "host=$(hostname)"
echo "boot_id=$(cat /proc/sys/kernel/random/boot_id)"
echo "uptime=$(cut -d' ' -f1 /proc/uptime)"
echo "ptp=$(curl -s -m 2 localhost:8080/api/ptp/status | tr -d '\n')"
for f in ptp_hw_ts_used ptp_sw_ts_used ptp_hw_ts_rejected; do echo "$f=$(cat $P/$f 2>/dev/null)"; done
# PHC servo: ptp4l (PHC vs PTP grandmaster) where aes67-ptp4l runs, else phc2sys (PHC vs CLOCK_REALTIME)
if systemctl is-active -q aes67-ptp4l; then echo "phc=$(journalctl -u aes67-ptp4l -n 1 --grep ' rms ' --no-pager -o cat 2>/dev/null)"
else echo "phc=$(journalctl -u aes67-phc-sync -n 1 --no-pager -o cat 2>/dev/null)"; fi
B=aes67-bridge; systemctl cat aes67-dac-bridge >/dev/null 2>&1 && B=aes67-dac-bridge
echo "bridge_active=$(systemctl is-active $B)"
BL=$(journalctl -u $B -n 1 --no-pager -o short-unix --grep 'lat avg' 2>/dev/null)
echo "bridge=${BL#*]: }"
# Stall detection: when the last stats line was logged, when the unit last became active
# (a stats line older than that belongs to the previous run), and recent start-up failures.
echo "bridge_stats_ts=${BL%% *}"
echo "bridge_active_ts=$(systemctl show $B -p ActiveEnterTimestamp --value --timestamp=unix 2>/dev/null | tr -d @)"
echo "bridge_startfail=$(journalctl -u $B --since -60s --no-pager -o cat --grep '^start:' 2>/dev/null | wc -l)"
echo "load=$(cut -d' ' -f1-3 /proc/loadavg)"
echo "temp=$(( $(cat /sys/class/thermal/thermal_zone0/temp) / 100 ))"
echo "throttled=$(vcgencmd get_throttled 2>/dev/null | cut -d= -f2)"
echo "time=$(date +%s.%N)"
