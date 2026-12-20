# AES67 fleet repo (lives on F, f-cm4aes67, ~/fleet)

Source of truth for standing up and maintaining fleet receiver nodes.

| Path | What |
|---|---|
| `driver/` | Merging RAVENNA ALSA driver: DKMS package `merging-ravenna-alsa-2.4.p3` (bondagit-2.4 + patches 0001-0003, already applied in the tarball) and the patches themselves |
| `bridge/` | `aes67-bridge` source: fixed-latency RAVENNA -> I2S bridge. Fleet rule: same `-D` on every node (currently `-D 62 -s 60`, since 2026-12-20; live nodes also carry it as a `aes67-bridge.service.d` drop-in) |
| `tools/` | One-off fix scripts used on the fleet (DKMS registration, phc2sys step option, RTC set, post-boot check) |
| `capture/bcm/`, `capture/noded/` | Snapshot of the live config on bCM and Node D, 2026-12-16. C and E run the Node D layout. Per-node fields in `etc/daemon.conf`: `node_id`, `custom_node_id`, `mac_addr`, `ip_addr` |
| `fleetmon/` | Fleet monitor that runs on F (see below) |
| `provision/` | **provision.sh**: stands up a receiver node in the Node D layout (fleet standard, chosen 2026-12-16). `files/` = system files, `artifacts/` = aes67-daemon 4.0.2 + webui, templates for daemon.conf / status.json |

## Fleet monitor
`~/fleet/fleetmon/fleetmon.py` runs as a systemd *user* unit on F (`systemctl --user status fleetmon`).
It polls every node every 10 s over SSH with a key that is restricted on the nodes to `~/fleetmon-probe.sh`
(read-only), keeps history in `~/fleetmon-data/fleetmon.db` (SQLite) and logs alerts to the journal.

    ~/fleetmon            # latest per node + alerts, last 24 h
    ~/fleetmon alerts 72  # alerts, last 72 h

## Still to do
- provision.sh: dry-run validated against C, D and E (2026-12-16); apply mode not yet run on a fresh node.
- apt cache: `apt-cacher-ng` runs on F (port 3142); all nodes use it (`/etc/apt/apt.conf.d/01fleet-proxy`, written by provision.sh).
  Index files under `/dists/` are NOT cached (`fhost/apt-cacher-ng/zz_fleet_nocache_index.conf` → `/etc/apt-cacher-ng/`, then restart acng):
  acng twice served spliced InRelease files that failed signature checks (12-18, 12-20). Only `.deb` packages are cached.
- Upgrading nodes: `tools/node-upgrade.sh` (copy to node; `sudo env APT_DIRECT=1 ~/node-upgrade.sh` skips the proxy). Backs up the kernel, upgrades, checks the RAVENNA DKMS build; never reboots.
- eMMC flashing: `rpiboot` installed on F; untested with a module on F's USB.

## Provisioning a node
Copy the repo to the node (or clone it from F over ssh), then:

    ./provision/provision.sh --name "Node G" --dry-run   # what would change (no root)
    sudo ./provision/provision.sh --name "Node G"        # apply; never reboots, says if a reboot is needed

Options: --map 2,3,4,5,0,1,6,7 (sink channel map), --delay 48, --hostname g-cm4aes67, --keep-wifi,
--no-apt-proxy, --force-config. Per-node daemon.conf/status.json are only created when missing.
