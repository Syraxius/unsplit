#!/bin/bash
# Run inside the pinned non-root build container, with a new writable /work.
set -euo pipefail
cd /src
test "$(id -u)" -ne 0
export HOME=/work/home TMPDIR=/work/tmp
mkdir -m700 "$HOME" "$TMPDIR"
export PATH=/lean/bin:$PATH
test -x /lean/bin/lean
kernel=/boot/vmlinuz-6.12.122+deb13-amd64
export UNSPLIT_GRUB_DISPLAY=/work/modules
bash installer/iso/build-display.sh /grub-source "$UNSPLIT_GRUB_DISPLAY" >/work/display.log 2>&1 ||
    { tail -30 /work/display.log; exit 1; }
sha256sum /work/modules/*.mod
./check.sh --lean
python3 -B verify_release.py
python3 -B -m manager.faults
python3 -B windows/fault_campaign.py
python3 -B installer/iso/power_lab.py
python3 -B tests/storage_faults.py "$kernel"
UNSPLIT_COMPONENT_RECORD=/work/inputs python3 -IB installer/build.py /work/candidate --native-iso-kernel "$kernel"
python3 -IB installer/verify.py /work/candidate --native-iso
python3 -IB ci/upgrade_fixture.py /work/fixture
