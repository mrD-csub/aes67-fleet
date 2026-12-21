#!/bin/bash
# provision.sh - stand up (or check) an AES67 fleet receiver node, Node D layout.
#
#   sudo ./provision.sh --name "Node G"            # apply
#   ./provision.sh --name "Node D" --dry-run       # report drift only, changes nothing (no root needed)
#
# Options:
#   --name NAME        aes67-daemon node_id / custom_node_id (required when applying)
#   --map LIST         sink channel map, comma list (default from template: 2,3,4,5,0,1,6,7 = plays VAD ch3/4)
#   --delay N          sink delay in samples (default 48)
#   --hostname H       also set the hostname
#   --keep-wifi        do not add disable-wifi / disable-bt
#   --no-apt-proxy     do not point apt at F's cache (http://10.1.10.106:3142)
#   --force-config     rewrite /etc/daemon.conf and /etc/status.json even if present
#   --dry-run          report what would change
#
# Target: Raspberry Pi OS (trixie, arm64) on a CM4 with an Intel i210 as eth1 and an Adafruit PCM5122 on I2S.
# Idempotent: re-running only changes what differs. Never reboots; prints whether a reboot is needed.
set -uo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/.." && pwd)
NAME=""; MAP=""; DELAY=48; HOSTN=""; KEEP_WIFI=0; APT_PROXY=1; FORCE_CFG=0; DRY=0
APT_PROXY_URL="http://10.1.10.106:3142"
DRV_VER=2.4.p4
while [ $# -gt 0 ]; do
  case "$1" in
    --name) NAME=$2; shift;; --map) MAP=$2; shift;; --delay) DELAY=$2; shift;;
    --hostname) HOSTN=$2; shift;; --keep-wifi) KEEP_WIFI=1;; --no-apt-proxy) APT_PROXY=0;;
    --force-config) FORCE_CFG=1;; --dry-run) DRY=1;;
    -h|--help) sed -n '2,20p' "$0"; exit 0;;
    *) echo "unknown option $1"; exit 2;;
  esac; shift
done
if [ $DRY = 0 ]; then
  [ "$(id -u)" = 0 ] || { echo "run with sudo (or use --dry-run)"; exit 1; }
  [ -n "$NAME" ] || { echo "--name is required"; exit 2; }
fi

CHANGES=0; REBOOT=0; FAIL=0
say()  { printf '%s\n' "$*"; }
ok()   { printf '  ok      %s\n' "$*"; }
chg()  { printf '  %s  %s\n' "$([ $DRY = 1 ] && echo 'WOULD ' || echo 'CHANGED')" "$*"; CHANGES=$((CHANGES+1)); }
bad()  { printf '  FAIL    %s\n' "$*"; FAIL=$((FAIL+1)); }
run()  { [ $DRY = 1 ] || "$@"; }

# install_file SRC DEST MODE [OWNER]: copy if content/mode differs
install_file() {
  local src=$1 dst=$2 mode=$3 own=${4:-root:root}
  if [ -f "$dst" ] && cmp -s "$src" "$dst" && [ "$(stat -c %a "$dst")" = "$mode" ]; then ok "$dst"; return 1; fi
  chg "$dst$([ -f "$dst" ] && echo ' (differs)' || echo ' (new)')"
  if [ $DRY = 0 ]; then
    mkdir -p "$(dirname "$dst")"
    [ -f "$dst" ] && cp -a "$dst" "$dst.pre-provision" 2>/dev/null
    install -m "$mode" -o "${own%%:*}" -g "${own##*:}" "$src" "$dst"
  fi
  return 0
}

say "== preflight ($(hostname), $(uname -r))"
grep -q "Compute Module 4" /proc/device-tree/model 2>/dev/null && ok "CM4" || bad "not a CM4: $(tr -d '\0' </proc/device-tree/model)"
DRV=$(basename "$(readlink /sys/class/net/eth1/device/driver 2>/dev/null)" 2>/dev/null)
[ "$DRV" = igb ] && ok "eth1 is igb (i210)" || bad "eth1 driver is '${DRV:-missing}', expected igb (i210 on M.2/PCIe)"
OSCODE=$(. /etc/os-release; echo "${VERSION_CODENAME:-}")   # subshell: os-release defines NAME, which would clobber --name
[ "$OSCODE" = trixie ] && ok "OS trixie" || bad "OS ${OSCODE:-?}, template built on trixie"
[ $FAIL = 0 ] || { [ $DRY = 1 ] || { say "preflight failed"; exit 1; }; }

say "== apt"
if [ $APT_PROXY = 1 ]; then
  T=$(mktemp); printf 'Acquire::http::Proxy "%s";\nAcquire::https::Proxy "DIRECT";\n' "$APT_PROXY_URL" > $T  # https cannot be cached; send it direct
  install_file $T /etc/apt/apt.conf.d/01fleet-proxy 644; rm -f $T
fi
PKGS="linuxptp ethtool dkms build-essential libasound2-dev linux-image-rpi-v8-rt linux-headers-rpi-v8-rt
      avahi-daemon libavahi-client3 libboost-log1.83.0 libboost-program-options1.83.0 libboost-thread1.83.0
      libboost-filesystem1.83.0 libfaac0t64 libasound2t64 libcap2 chrony curl python3 alsa-utils"
MISSING=$(for p in $PKGS; do dpkg-query -W -f='${Status}' $p 2>/dev/null | grep -q "ok installed" || echo $p; done | tr '\n' ' ')
if [ -n "$MISSING" ]; then
  chg "install: $MISSING"
  if [ $DRY = 0 ]; then
    apt-get update -q >/dev/null && DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends $MISSING >/tmp/provision-apt.log 2>&1 \
      || { bad "apt install failed, see /tmp/provision-apt.log"; tail -5 /tmp/provision-apt.log; exit 1; }
    case "$MISSING" in *linux-image*) REBOOT=1;; esac
  fi
else ok "packages present"; fi
HOLD="pipewire pipewire-bin pipewire-alsa pipewire-audio pipewire-pulse pipewire-libcamera libpipewire-0.3-0t64 libpipewire-0.3-common libpipewire-0.3-modules libspa-0.2-modules libspa-0.2-bluetooth libspa-0.2-libcamera"
HELD=" $(apt-mark showhold | tr '\n' ' ') "
TOHOLD=$(for p in $HOLD; do dpkg-query -W -f='${Status}' $p 2>/dev/null | grep -q "ok installed" && [[ "$HELD" != *" $p "* ]] && echo $p; done | tr '\n' ' ')
[ -n "$TOHOLD" ] && { chg "apt-mark hold $TOHOLD"; run apt-mark hold $TOHOLD >/dev/null; } || ok "pipewire holds"

say "== boot config"
CFG=/boot/firmware/config.txt
BLOCK=$(mktemp)
{ echo "# BEGIN aes67-fleet (managed by provision.sh)"
  echo "[all]"
  echo "kernel=kernel8_rt.img"
  echo "dtparam=i2c_vc=on"
  echo "dtoverlay=i2c-rtc,pcf85063a,i2c_csi_dsi"
  echo "dtoverlay=hifiberry-dac"
  [ $KEEP_WIFI = 1 ] || { echo "dtoverlay=disable-wifi"; echo "dtoverlay=disable-bt"; }
  echo "# END aes67-fleet"; } > $BLOCK
NEWCFG=$(mktemp)
# drop any previous managed block, then drop loose copies of the managed lines, then append the block
sed '/^# BEGIN aes67-fleet/,/^# END aes67-fleet/d' $CFG \
  | grep -vxE 'kernel=kernel8_rt\.img|dtparam=i2c_vc=on|dtoverlay=i2c-rtc,pcf85063a,i2c_csi_dsi|dtoverlay=hifiberry-dac|dtoverlay=disable-wifi|dtoverlay=disable-bt' > $NEWCFG
cat $BLOCK >> $NEWCFG
# ok if every managed line is already present (hand-configured nodes don't churn); else rewrite with the block
NEED=$(grep -vE '^(#|\[)' $BLOCK)
CFG_MISSING=$(for l in $NEED; do grep -qx "$l" $CFG || echo "$l"; done | tr '\n' ' ')
if [ -z "$CFG_MISSING" ]; then
  ok "$CFG"
else
  chg "$CFG: add $CFG_MISSING"
  [ $DRY = 0 ] && { cp -a $CFG $CFG.pre-provision; cat $NEWCFG > $CFG; REBOOT=1; }
fi
rm -f $BLOCK $NEWCFG
CMD=/boot/firmware/cmdline.txt; C0=$(cat $CMD)
C1=$(echo "$C0" | sed -E 's/ ?video=[^ ]*//g; s/ ?isolcpus=[^ ]*//g; s/ ?irqaffinity=[^ ]*//g'); C1="$C1 isolcpus=domain,managed_irq,1-3"
if [ "$(echo $C0 | tr ' ' '\n' | sort)" = "$(echo $C1 | tr ' ' '\n' | sort)" ]; then ok "$CMD"
else chg "$CMD -> isolcpus=domain,managed_irq,1-3, no video="; [ $DRY = 0 ] && { cp -a $CMD $CMD.pre-provision; echo "$C1" > $CMD; REBOOT=1; }; fi

say "== system files (Node D layout)"
while IFS= read -r f; do
  rel=${f#$HERE/files/}
  case "$rel" in usr/local/*) m=755;; *) m=644;; esac
  install_file "$f" "/$rel" $m && case "$rel" in
    etc/sysctl.d/*) run sysctl -q -p "/$rel";;
    etc/udev/*) run udevadm control --reload;;
    etc/modprobe.d/*|etc/modules-load.d/*) REBOOT=1;;
  esac
done < <(find "$HERE/files" -type f | sort)

say "== users, logs, time"
getent passwd aes67-daemon >/dev/null && ok "user aes67-daemon" || { chg "create user aes67-daemon"; run useradd -r -g audio -d /home/aes67-daemon -s /usr/sbin/nologin aes67-daemon; }
for d in /var/log/aes67-heartbeat /var/log/aes67-storm; do [ -d $d ] && ok $d || { chg "mkdir $d"; run mkdir -p $d; }; done
TS=$(systemctl is-enabled systemd-timesyncd 2>/dev/null); [ "$TS" = masked ] || [ -z "$TS" ] || [ "$TS" = not-found ] && ok "timesyncd masked/absent" || { chg "mask timesyncd"; run systemctl mask --now systemd-timesyncd >/dev/null 2>&1; }
systemctl is-enabled chrony >/dev/null 2>&1 && ok "chrony enabled" || { chg "enable chrony"; run systemctl enable --now chrony >/dev/null 2>&1; }
if [ -n "$HOSTN" ] && [ "$(hostname)" != "$HOSTN" ]; then chg "hostname $HOSTN"; run hostnamectl set-hostname "$HOSTN"; fi

say "== aes67-daemon (bondagit 4.0.2 + webui)"
TMPD=$(mktemp -d); tar -C $TMPD -xzf "$HERE/artifacts/aes67-daemon-4.0.2-noded.tgz"
install_file $TMPD/usr/local/bin/aes67-daemon /usr/local/bin/aes67-daemon 755
if diff -rq $TMPD/usr/local/share/aes67-daemon /usr/local/share/aes67-daemon >/dev/null 2>&1; then ok "/usr/local/share/aes67-daemon"
else chg "/usr/local/share/aes67-daemon"; run mkdir -p /usr/local/share; run rm -rf /usr/local/share/aes67-daemon; run cp -a $TMPD/usr/local/share/aes67-daemon /usr/local/share/; fi
rm -rf $TMPD
# per-node config: only created when missing (or --force-config); existing nodes keep theirs
IP=$(ip -4 -o addr show eth1 2>/dev/null | awk '{print $4}' | cut -d/ -f1); MAC=$(cat /sys/class/net/eth1/address 2>/dev/null)
if [ ! -f /etc/daemon.conf ] || [ $FORCE_CFG = 1 ]; then
  [ -n "$IP" ] || { bad "eth1 has no IPv4 address; daemon.conf needs it"; }
  chg "/etc/daemon.conf (node_id=$NAME ip=$IP mac=$MAC)"
  if [ $DRY = 0 ]; then
    python3 - "$HERE/daemon.conf.template" "$NAME" "$IP" "$MAC" > /tmp/daemon.conf.new <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); d["node_id"] = d["custom_node_id"] = sys.argv[2]
d["ip_addr"], d["mac_addr"], d["interface_name"] = sys.argv[3], sys.argv[4], "eth1"
print(json.dumps(d, indent=2))
PY
    [ -f /etc/daemon.conf ] && cp -a /etc/daemon.conf /etc/daemon.conf.pre-provision
    install -m 755 -o aes67-daemon -g root /tmp/daemon.conf.new /etc/daemon.conf
  fi
else
  NID=$(python3 -c 'import json;d=json.load(open("/etc/daemon.conf"));print(d.get("node_id"),d.get("ip_addr"),d.get("interface_name"))' 2>/dev/null)
  ok "/etc/daemon.conf kept ($NID)"; [ -n "$NAME" ] && [[ "$NID" != "$NAME "* ]] && say "          note: node_id differs from --name; use --force-config to rewrite"
fi
if [ ! -f /etc/status.json ] || [ $FORCE_CFG = 1 ]; then
  chg "/etc/status.json (sink Mac VAD, delay $DELAY${MAP:+, map $MAP})"
  if [ $DRY = 0 ]; then
    python3 - "$HERE/status.json.template" "$DELAY" "$MAP" > /tmp/status.json.new <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
for s in d.get("sinks", []):
    s["delay"] = int(sys.argv[2])
    if sys.argv[3]: s["map"] = [int(x) for x in sys.argv[3].split(",")]
print(json.dumps(d, indent=2))
PY
    [ -f /etc/status.json ] && cp -a /etc/status.json /etc/status.json.pre-provision
    install -m 755 -o aes67-daemon -g root /tmp/status.json.new /etc/status.json
  fi
else ok "/etc/status.json kept"; fi
# TIC 16 (2026-12-20): the sink mutes a TIC block unless its LAST sample has arrived, so a 16-frame TIC gives late
# packets 16 frames (0.33 ms) more time than 32. With bridge -D 46 the speaker timing equals TIC 32 at -D 62
# (Node A trial: 1 mute/h vs 13-20). Existing nodes keep their daemon.conf, so set just this key; the bridge -D
# and the TIC must change together (restart aes67-daemon, then aes67-bridge).
TIC=$(python3 -c 'import json;print(json.load(open("/etc/daemon.conf")).get("tic_frame_size_at_1fs"))' 2>/dev/null)
if [ -f /etc/daemon.conf ] && [ "$TIC" != 16 ]; then
  chg "daemon.conf tic_frame_size_at_1fs $TIC -> 16 (restart aes67-daemon + aes67-bridge)"
  [ $DRY = 0 ] && { cp -a /etc/daemon.conf /etc/daemon.conf.bak-tic$TIC; sed -i -E 's/("tic_frame_size_at_1fs": )[0-9]+/\116/' /etc/daemon.conf; }
elif [ -f /etc/daemon.conf ]; then ok "daemon.conf TIC 16"; fi

say "== RAVENNA driver (DKMS merging-ravenna-alsa/$DRV_VER)"
DK=/usr/sbin/dkms
if [ ! -d /usr/src/merging-ravenna-alsa-$DRV_VER ]; then
  chg "unpack /usr/src/merging-ravenna-alsa-$DRV_VER"
  run tar -C /usr/src -xzf "$REPO/driver/merging-ravenna-alsa-$DRV_VER.tgz"; run chown -R root:root /usr/src/merging-ravenna-alsa-$DRV_VER
else ok "/usr/src/merging-ravenna-alsa-$DRV_VER"; fi
for K in $(ls /lib/modules | grep -- '-rt$'); do
  [ -d /lib/modules/$K/build ] || { say "          skip $K (no headers)"; continue; }
  if $DK status merging-ravenna-alsa/$DRV_VER -k $K 2>/dev/null | grep -q installed; then ok "dkms $DRV_VER for $K"; continue; fi
  chg "dkms build/install $DRV_VER for $K"
  if [ $DRY = 0 ]; then
    $DK status -m merging-ravenna-alsa -v $DRV_VER | grep -q . || $DK add merging-ravenna-alsa/$DRV_VER >/dev/null
    for old in $($DK status -m merging-ravenna-alsa -k $K | grep -v "/$DRV_VER," | sed -E 's|^merging-ravenna-alsa/([^,]+),.*|\1|'); do
      $DK remove merging-ravenna-alsa/$old -k $K >/dev/null 2>&1; done
    F=/lib/modules/$K/updates/dkms/MergingRavennaALSA.ko.xz; [ -f $F ] && mv $F /root/MergingRavennaALSA.ko.xz.$K.pre-provision
    $DK build merging-ravenna-alsa/$DRV_VER -k $K >/tmp/provision-dkms.log 2>&1 && $DK install merging-ravenna-alsa/$DRV_VER -k $K >>/tmp/provision-dkms.log 2>&1 \
      || { bad "dkms failed for $K, see /tmp/provision-dkms.log"; continue; }
    [ "$K" = "$(uname -r)" ] && REBOOT=1   # only the running kernel matters now
  fi
done

say "== aes67-bridge (built from repo source)"
BS=/usr/local/src/aes67-bridge
if [ -x /usr/local/bin/aes67-bridge ] && diff -q "$REPO/bridge/aes67-bridge.c" $BS/aes67-bridge.c >/dev/null 2>&1; then ok "aes67-bridge (source unchanged)"
else
  chg "build + install aes67-bridge"
  if [ $DRY = 0 ]; then
    mkdir -p $BS && cp -a "$REPO/bridge/." $BS/ && make -C $BS >/tmp/provision-bridge.log 2>&1 \
      && install -m 755 $BS/aes67-bridge /usr/local/bin/aes67-bridge || bad "bridge build failed, see /tmp/provision-bridge.log"
  fi
fi

# A drop-in ExecStart overrides the unit's -D; warn when it differs from the fleet value in the unit file.
WANT_D=$(grep -oE 'aes67-bridge -D [0-9]+' "$HERE/files/etc/systemd/system/aes67-bridge.service" | awk '{print $3}')
for f in /etc/systemd/system/aes67-bridge.service.d/*.conf; do
  [ -f "$f" ] || continue; D=$(grep -oE 'aes67-bridge -D [0-9]+' "$f" | awk '{print $3}')
  [ -n "$D" ] && [ "$D" != "$WANT_D" ] && say "          WARN: $f sets -D $D, fleet is -D $WANT_D"
done

say "== fleet monitor access (F, read-only probe)"
install_file "$REPO/fleetmon/fleetmon-probe.sh" /home/tonic/fleetmon-probe.sh 755 tonic:tonic
AK=/home/tonic/.ssh/authorized_keys
if grep -qF "fleetmon@f-cm4aes67" $AK 2>/dev/null; then ok "fleetmon key"
else chg "authorize fleetmon key (restricted to the probe, from F only)"
  if [ $DRY = 0 ]; then install -d -m 700 -o tonic -g tonic /home/tonic/.ssh
    echo "restrict,command=\"/bin/bash /home/tonic/fleetmon-probe.sh\",from=\"10.1.10.106\" $(cat $HERE/fleetmon.pub)" >> $AK; chown tonic:tonic $AK; chmod 600 $AK; fi; fi

say "== services"
run systemctl daemon-reload
ENABLE="aes67-daemon aes67-bridge aes67-bridge-guard aes67-sink-guard aes67-sink-sync aes67-heartbeat aes67-ksoftirqd-rt aes67-ptp4l aes67-stack-reload.path cpufreq-performance aes67-mute-log"
DISABLE="aes67-glitch-logger aes67-ptp-watchdog aes67-bridge-daily-restart.timer"
for u in $ENABLE; do systemctl is-enabled $u >/dev/null 2>&1 && ok "enabled $u" || { chg "enable $u"; run systemctl enable $u >/dev/null 2>&1; }; done
# aes67-phc-sync (PHC follows NTP) is replaced by aes67-ptp4l (PHC locked to the PTP GM, chrony follows it).
# Disable it WITHOUT stopping: stopping it on a running node would leave the PHC free-running until reboot.
# The switch happens at the next boot; for a live switch use tools/ptp4l-changeover.sh.
systemctl is-enabled aes67-phc-sync 2>/dev/null | grep -q '^enabled' && { chg "disable aes67-phc-sync (aes67-ptp4l takes over at next boot)"; run systemctl disable aes67-phc-sync >/dev/null 2>&1; } || ok "disabled aes67-phc-sync"
# The kernel default governor is ondemand; its per-CPU sampling work lands on the isolated audio cores
# and adds TIC jitter (Node A, 2026-12-20: 7 us vs 3-4). Apply now as well, not only at next boot.
for g in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do
  [ "$(cat $g)" = performance ] || { chg "cpu governor performance (was $(cat $g))"; run systemctl start cpufreq-performance; break; }
done
for u in $DISABLE; do systemctl is-enabled $u 2>/dev/null | grep -q '^enabled' && { chg "disable $u"; run systemctl disable --now $u >/dev/null 2>&1; } || ok "disabled $u"; done

say "== summary"
[ "$(uname -r | grep -c -- '-rt$')" = 1 ] || REBOOT=1
say "  $([ $DRY = 1 ] && echo "dry run: $CHANGES change(s) would be made" || echo "$CHANGES change(s) made"), $FAIL failure(s)"
[ $REBOOT = 1 ] && [ $DRY = 0 ] && say "  REBOOT REQUIRED to load the RT kernel / boot config / driver (not done automatically)"
[ $DRY = 0 ] && [ $REBOOT = 0 ] && [ $CHANGES -gt 0 ] && say "  no reboot needed; restart services if units changed: systemctl restart aes67-daemon aes67-bridge"
exit $([ $FAIL = 0 ] && echo 0 || echo 1)
