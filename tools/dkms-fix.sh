#!/bin/bash
# Register the patched 2.4.p3 driver with DKMS for the running kernel (replaces the hand-copied file in 2.3's slot).
# No reload: the loaded module is built from the same source.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
K=$(uname -r); V=merging-ravenna-alsa; F=/lib/modules/$K/updates/dkms/MergingRavennaALSA.ko.xz
LOADED=$(cat /sys/module/MergingRavennaALSA/srcversion)
B=/root/mra-backup-$(date +%Y%m%d-%H%M)-pre-dkms; mkdir -p $B
cp -a $F $B/ ; echo "backup: $B (loaded srcversion $LOADED)"
if [ ! -d /usr/src/$V-2.4.p3 ]; then tar -C /usr/src -xzf /home/tonic/mra-2.4.p3.tgz; chown -R root:root /usr/src/$V-2.4.p3; fi
dkms status -m $V -v 2.4.p3 | grep -q . || dkms add $V/2.4.p3
dkms remove $V/2.3 -k $K
dkms build $V/2.4.p3 -k $K
# dkms leaves the hand-copied file (differs from 2.3 build) and refuses to overwrite it; it is backed up above
rm -f $F
dkms install $V/2.4.p3 -k $K || { echo "INSTALL FAILED - restoring backup"; cp -a $B/MergingRavennaALSA.ko.xz $F; depmod -a $K; exit 1; }
NEW=$(/usr/sbin/modinfo -F srcversion MergingRavennaALSA); P=$(/usr/sbin/modinfo -n MergingRavennaALSA)
echo "installed: $P srcversion $NEW"
if [ "$NEW" != "$LOADED" ]; then echo "MISMATCH vs loaded - restoring backup"; cp -a $B/MergingRavennaALSA.ko.xz $F; depmod -a $K; exit 1; fi
dkms status
echo "DONE: dkms-fix ok"
