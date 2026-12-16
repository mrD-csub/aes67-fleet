#!/bin/bash
# Node D: aes67-sink-sync picked the STALEST duplicate source (daemon's last_seen is an age
# in seconds, not a timestamp). Fix max -> min, restart it, let it re-apply the current SDP.
# Rollback: sudo cp /usr/local/bin/aes67-sink-sync.pre-lastseen /usr/local/bin/aes67-sink-sync && sudo systemctl restart aes67-sink-sync
set -e
F=/usr/local/bin/aes67-sink-sync
sudo cp -n $F $F.pre-lastseen
sudo sed -i 's|# Most recently seen announcement wins (stale entries linger until timeout)|# Most recently seen announcement wins: last_seen is seconds SINCE last seen, so smallest|; s|src = max(matches, key=lambda s: s.get("last_seen", 0))|src = min(matches, key=lambda s: s.get("last_seen", 0))|' $F
grep -n 'src = min' $F
sudo systemctl restart aes67-sink-sync
echo "restarted $(date +%T); sink-sync should now switch sink 0 to framecount 32 and reload the stack"
sleep 45
journalctl -u aes67-sink-sync --since -1min --no-pager | tail -6
curl -s http://127.0.0.1:8080/api/sinks | grep -oE 'a=framecount:[0-9]+|a=ptime:[0-9.]+' | head -2
date > /tmp/nd-sinksync.fixed
echo "counting mute flags for 5 min..."
for m in 1 2 3 4 5; do sleep 60; echo "$(date +%T)  mute flags since fix: $(journalctl -u aes67-sink-guard --since "$(cat /tmp/nd-sinksync.fixed)" --no-pager | grep -c '+all_muted')"; done
