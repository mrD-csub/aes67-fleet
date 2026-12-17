#!/bin/bash
# Read-only status probe for the fleet monitor on F. Run via a forced command in authorized_keys.
P=/sys/module/MergingRavennaALSA/parameters
echo "host=$(hostname)"
echo "boot_id=$(cat /proc/sys/kernel/random/boot_id)"
echo "uptime=$(cut -d' ' -f1 /proc/uptime)"
echo "ptp=$(curl -s -m 2 localhost:8080/api/ptp/status | tr -d '\n')"
for f in ptp_hw_ts_used ptp_sw_ts_used ptp_hw_ts_rejected; do echo "$f=$(cat $P/$f 2>/dev/null)"; done
echo "phc=$(journalctl -u aes67-phc-sync -n 1 --no-pager -o cat 2>/dev/null)"
B=aes67-bridge; systemctl cat aes67-dac-bridge >/dev/null 2>&1 && B=aes67-dac-bridge
echo "bridge_active=$(systemctl is-active $B)"
echo "bridge=$(journalctl -u $B -n 1 --no-pager -o cat --grep 'lat avg' 2>/dev/null)"
echo "load=$(cut -d' ' -f1-3 /proc/loadavg)"
echo "temp=$(( $(cat /sys/class/thermal/thermal_zone0/temp) / 100 ))"
echo "throttled=$(vcgencmd get_throttled 2>/dev/null | cut -d= -f2)"
echo "time=$(date +%s.%N)"
