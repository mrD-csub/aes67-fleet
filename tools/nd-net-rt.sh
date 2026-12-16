#!/bin/bash
# Node D: give eth1 RX the same treatment bCM has (runtime only, gone at reboot).
#   nd-net-rt.sh        apply: eth1 IRQ threads FIFO 85, igb rx-usecs 0, EEE off
#   nd-net-rt.sh undo   back to FIFO 50, rx-usecs 3
set -e
pids=$(ps -eo pid=,comm= | awk '$2~/^irq\/[0-9]+-eth1/{print $1}')
if [ "$1" = undo ]; then
  for p in $pids; do sudo chrt -fp 50 $p; done
  sudo /sbin/ethtool -C eth1 rx-usecs 3
  echo "undone"; exit 0
fi
c() { journalctl -u aes67-sink-guard --since "$1" --until "$2" --no-pager | grep -c "+all_muted"; }
echo "mute flags, last 30 min before change: $(c -30min now)"
for p in $pids; do sudo chrt -fp 85 $p; done
sudo /sbin/ethtool -C eth1 rx-usecs 0
sudo /sbin/ethtool --set-eee eth1 eee off 2>/dev/null || true
ps -o comm=,cls=,rtprio= -p $(echo $pids | tr ' ' ,)
/sbin/ethtool -c eth1 | grep '^rx-usecs:'
date > /tmp/nd-net-rt.applied
echo "applied $(date +%T); counting mute flags for 10 min..."
for m in $(seq 10); do sleep 60; echo "$(date +%T)  mute flags since change: $(c "$(cat /tmp/nd-net-rt.applied)" now)"; done
