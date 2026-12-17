#!/bin/bash
# Post-reboot verification for bCM AES67 tuning
echo "== uptime"; uptime
echo "== wireless (expect no wlan0/hci0)"; ip -br link | grep -E 'wlan|eth'; ls /sys/class/bluetooth 2>/dev/null || echo "no bluetooth"
echo "== services"; for s in aes67-phc-sync aes67-daemon aes67-dac-bridge bluetooth wpa_supplicant; do printf '%-18s %s\n' $s "$(systemctl is-active $s)"; done
echo "== order (phc-sync before daemon)"; systemctl show -p ActiveEnterTimestamp aes67-phc-sync aes67-daemon
echo "== module"; sha256sum /lib/modules/$(uname -r)/extra/MergingRavennaALSA.ko | cut -c1-16
for p in ptp_hw_ts ptp_hw_ts_used ptp_sw_ts_used ptp_hw_ts_rejected audio_cpu_affinity; do printf '%-20s %s\n' $p "$(cat /sys/module/MergingRavennaALSA/parameters/$p 2>/dev/null)"; done
echo "== PTP"; curl -s localhost:8080/api/ptp/status; echo
echo "== RT prios"; for c in ksoftirqd/3 irq/16-DMA; do p=$(pgrep -x "$c"); echo "$c: $(chrt -p $p | tr '\n' ' ')"; done
ps -eo pid,cls,rtprio,psr,comm | grep -E 'eth1|alsaloop'
echo "== cmdline"; grep -o 'isolcpus=[^ ]*\|irqaffinity=[^ ]*' /proc/cmdline
echo "== eth1 coalesce"; ethtool -c eth1 | grep -E '^rx-usecs:'
echo "== phc2sys"; journalctl -u aes67-phc-sync -b --no-pager | tail -2
