# AES67 fleet node bundle

This is the install bundle that brought Node C (c-cm4aes67) to the same setup as Node D and bCM on 2026-12-16. It's the first draft of the fleet provisioning script.

## What's in it

| Path | What |
|---|---|
| `install.sh` | Run as root from this directory. It backs up the node to `/root/pre-fleet-<date>`, then installs everything below and enables the services. |
| `mod/MergingRavennaALSA.ko.xz` | The patched RAVENNA driver (srcversion `37AB8E731DC8FF3C9B250FE`), built for kernel `6.18.60+rpt-rpi-v8-rt`. Only use it on that kernel. |
| `bin/aes67-bridge` | The custom fixed-latency bridge (source: `~/aes67-bridge`). |
| `bin/aes67-bridge-guard.py`, `bin/aes67-sink-guard.py` | Guards, as on Node D. |
| `bin/aes67-sink-sync` | Sink follower, with the 2026-12-16 fix: `last_seen` is an age, so it picks `min`, not `max`. |
| `sbin/aes67-stack-reload` | Clean reload of the driver, daemon and bridge after a sink re-apply. |
| `sbin/hwstamp_ctl`, `sbin/phc2sys` | linuxptp 4.2 binaries, for nodes without internet. |
| `units/` | systemd units. The bridge runs with `-D 72`, CPU1, FIFO 70. `cpu3.conf` puts the daemon and both pollers on CPU3. |
| `sink.json` | Node D's sink body: Mac VAD, delay 48, map `[2,3,0,1,4,5,6,7]` (stream ch 3/4). Apply it after reboot with `curl -X PUT -H 'Content-Type: application/json' --data @sink.json http://<node>:8080/api/sink/0`. |
| `tools/` | Measurement and fix scripts from 2026-12-16: mute counter, RTP lateness against PTP (`rtpptp.py`, `lattail.py`), the Node D fixes, and `snaplat.py` (end-to-end latency from a two-channel recording of finger snaps: reference vs node output). |

## What `install.sh` also changes
- Sets `/etc/daemon.conf` to a 32-frame TIC and the node's current eth1 IP.
- Adds `hifiberry-dac`, `disable-wifi` and `disable-bt` to `/boot/firmware/config.txt`. Check the node is wired-only first.
- Removes the old alsaloop override and disables the daily-restart timer.

## Not handled yet (to do for a real provisioning script)
- **Per-board identity:** hostname, `smsc95xx.macaddr`, SSH keys, machine-id.
- **Channel map per node:** `sink.json` is Node D's, playing ch 3/4. bCM plays ch 1/2.
- **Base image:** the RT kernel, isolcpus, the aes67-daemon install and its user. The bundle assumes these are already there.
- **Kernel:** bCM runs 6.18.65 with DKMS. This bundle's driver is built for 6.18.60.
- **sudo policy:** steps that need sudo currently need the user's password typed on each node.
