# AES67 fleet repo (lives on F, f-cm4aes67, ~/fleet)

Source of truth for standing up and maintaining fleet receiver nodes.

| Path | What |
|---|---|
| `driver/` | Merging RAVENNA ALSA driver: DKMS package `merging-ravenna-alsa-2.4.p3` (bondagit-2.4 + patches 0001-0003, already applied in the tarball) and the patches themselves |
| `bridge/` | `aes67-bridge` source: fixed-latency RAVENNA -> I2S bridge. Fleet rule: same `-D` on every node (currently `-D 72 -s 60`) |
| `tools/` | One-off fix scripts used on the fleet (DKMS registration, phc2sys step option, RTC set, post-boot check) |
| `capture/bcm/`, `capture/noded/` | Snapshot of the live config on bCM and Node D, 2026-12-16. C and E run the Node D layout. Per-node fields in `etc/daemon.conf`: `node_id`, `custom_node_id`, `mac_addr`, `ip_addr` |
| `fleetmon/` | Fleet monitor that runs on F (see below) |

## Fleet monitor
`~/fleet/fleetmon/fleetmon.py` runs as a systemd *user* unit on F (`systemctl --user status fleetmon`).
It polls every node every 10 s over SSH with a key that is restricted on the nodes to `~/fleetmon-probe.sh`
(read-only), keeps history in `~/fleetmon-data/fleetmon.db` (SQLite) and logs alerts to the journal.

    ~/fleetmon            # latest per node + alerts, last 24 h
    ~/fleetmon alerts 72  # alerts, last 72 h

## Still to do
- Provisioning script: build from `capture/` into one idempotent script (decide bCM vs Node D layout as the fleet standard).
- apt cache: `apt-cacher-ng` runs on F (port 3142); nodes not yet pointed at it.
- eMMC flashing: `rpiboot` installed on F; untested with a module on F's USB.
