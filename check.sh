#!/usr/bin/env bash
# Fast source checks only. No image creation or virtualization.
set -euo pipefail
cd "$(dirname "$0")"
sh -n installer/iso/switch-proof
[[ $# == 0 || ( $# == 1 && $1 == --lean ) ]] || { echo "Usage: ./check.sh [--lean]" >&2; exit 2; }
work=$(mktemp -d)
trap 'rm -r -- "$work"' EXIT
for suite in windows research/bitlocker tests; do
    python3 -B -m unittest discover -s "$suite" -p 'test_*.py' -v
done
for file in installer/iso/{deploy-init,import-root,prepare-lab,discover-lab,probe,discover-root,prepare-native,native-init,measured-init} diagnostic/{migrate-init,reclaimed-init,internal-init,internal-shutdown,capacity-init}; do sh -n "$file"; done
sh -n installer/iso/protected-host
for file in diagnostic/{mint-start,mint-transfer,mint-secure,mint-preview,mint-preview-nvidia,mint-session-nvidia} tests/{mint-fixture,mint-guest}; do sh -n "$file"; done
sh -n installer/iso/protected-tpm
sh -n installer/iso/pcr-phase
if command -v mcs >/dev/null; then
    mcs -sdk:4.7.2 -warnaserror -optimize+ -platform:x64 -r:System.Management -r:System.Net.Http \
        -out:"$work/Trial.exe" installer/{iso/Trial,Firmware,Storage,MintMedia}.cs
    mcs -sdk:4.7.2 -warnaserror -r:System.Net.Http -r:System.Management -r:System.Windows.Forms \
        -main:NativeTests -out:"$work/NativeTests.exe" tests/{NativeTests,ProtectedTrial}.cs installer/{Storage,MintMedia,Firmware,Migration,Management,Capacity,Native,Brand,RestartRequest,ProtectedSetup}.cs -r:System.Drawing
    mcs -sdk:4.7.2 -warnaserror -define:OWNER_KEY -r:System.Net.Http -r:System.Management -r:System.Windows.Forms \
        -main:OwnerTests -out:"$work/OwnerTests.exe" tests/{OwnerTests,OwnerTrial,ProtectedTrial}.cs installer/{Storage,MintMedia,Firmware,Migration,Management,Capacity,Native,Brand,RestartRequest,ProtectedSetup,OwnerRequest}.cs -r:System.Drawing
    mcs -sdk:4.7.2 -warnaserror -r:System.Net.Http -r:System.Management -r:System.Windows.Forms -r:System.Drawing \
        -out:"$work/MigrationTests.exe" tests/MigrationTests.cs installer/{Storage,MintMedia,Firmware,Migration,Management,Capacity}.cs
    if command -v mono >/dev/null; then
        mcs -sdk:4.7.2 -warnaserror -define:OWNER_KEY -r:System.Net.Http -r:System.Management -r:System.Windows.Forms -r:System.Drawing \
            -main:MintSlotTests -out:"$work/MintSlotTests.exe" tests/{MintTrial,MintPreview,MintSlotTests,OwnerTrial,ProtectedTrial}.cs \
            installer/{Storage,MintMedia,Firmware,Migration,Management,Capacity,Native,Brand,RestartRequest,ProtectedSetup,OwnerRequest,MintSlots,MintImageAccess,MintSession}.cs
        mono "$work/MintSlotTests.exe"
        if command -v xvfb-run >/dev/null && command -v xauth >/dev/null; then
            xvfb-run -a mono "$work/MintSlotTests.exe" consent
        fi
        mono "$work/NativeTests.exe"
        mcs -sdk:4.7.2 -warnaserror -r:System.Net.Http -r:System.Management -r:System.Windows.Forms -r:System.Drawing \
            -define:NATIVE_ISO,POWER_AWARE,OWNER_KEY,SIGNED_PROFILES -main:ProfileTests -out:"$work/ProfileTests.exe" \
            tests/ProfileTests.cs installer/{Brand,IsoPage,Storage,Firmware,Migration,NativeApp,IsoShell,Readiness,Native,RestartRequest,ProtectedSetup,OwnerRequest,MintSlots,MintSession,MintImageAccess,MintMenu,BootProfile,NativeProfile,SecurePage}.cs
        mono "$work/ProfileTests.exe"
        if command -v openssl >/dev/null; then
            openssl req -x509 -nodes -newkey rsa:3072 -sha256 -days 1 -subj '/CN=Unsplit owner test/' \
                -keyout /dev/null -outform DER -out "$work/owner.der" 2>/dev/null
            mono "$work/OwnerTests.exe" "$work/owner.der"
        fi
        mono "$work/MigrationTests.exe"
    fi
fi
if [[ $(uname -s) == Linux ]] && command -v pwsh >/dev/null; then
    pwsh -NoProfile -File tests/reclaim.ps1
    pwsh -NoProfile -File tests/protected-readiness.ps1
fi
for file in research/bitlocker/{init,finish,session,tpm-boot,capacity}; do sh -n "$file"; done
sh -n research/bitlocker/mint-roundtrip-init
for file in research/bitlocker/home-{init,observe,shutdown}; do sh -n "$file"; done
bash -n research/bitlocker/make-fixture.sh
if [[ $(uname -s) == Linux ]]; then
    "${CC:-cc}" -std=c11 -Wall -Wextra -Werror -O2 -fsyntax-only research/bitlocker/fixture-prompt.c
    "${CC:-cc}" -std=c11 -Wall -Wextra -Werror -Os -fsyntax-only installer/iso/recovery-prompt.c
fi
bash -n research/bitlocker/uki.sh
bash -n research/desktop/build.sh
bash -n run.sh
bash -n diagnostic/ram-check
for file in diagnostic/{alpine-session,desktop-init,desktop-session}; do sh -n "$file"; done
sh -n pressure.init
sh -n fragment.init
for file in research/bridge/{desktop,seed,shutdown,observe,guard}; do sh -n "$file"; done
python3 -IB -c 'import ast,pathlib; [ast.parse(p.read_text()) for p in [pathlib.Path("unsplit"),*pathlib.Path("research/bridge").glob("*.py")]]'
for file in research/desktop/{init,observe,shutdown}; do sh -n "$file"; done
"${CC:-cc}" -std=c11 -Wall -Wextra -Werror -O2 windows/test_window.c -o "$work/test-window"
"$work/test-window"
if printf '#include <hivex.h>\n' | "${CC:-cc}" -x c -E - >/dev/null 2>&1; then
    "${CC:-cc}" -std=c11 -Wall -Wextra -Werror -fsyntax-only installer/iso/restart-check.c
fi
"${CC:-cc}" -std=c11 -Wall -Wextra -Werror -DTARGET_RELEASE='"check"' -fsyntax-only diagnostic/init.c
"${CC:-cc}" -std=c11 -Wall -Wextra -Werror -DTARGET_RELEASE='"check"' -DSTORAGE_CHECK -fsyntax-only diagnostic/init.c
for mode in CYCLE_LAB PERSIST_CHECK; do
    "${CC:-cc}" -std=c11 -Wall -Wextra -Werror -DTARGET_RELEASE='"check"' -DSTORAGE_CHECK "-D$mode" -fsyntax-only diagnostic/init.c
done
"${CC:-cc}" -std=c11 -Wall -Wextra -Werror -DTARGET_RELEASE='"check"' -DSTORAGE_CHECK \
    -DPERSIST_CHECK -DSYSTEM_CHECK -fsyntax-only diagnostic/init.c
"${CC:-cc}" -std=c11 -Wall -Wextra -Werror -DTARGET_RELEASE='"check"' -DSTORAGE_CHECK \
    -DCYCLE_LAB -DDESKTOP_CHECK -fsyntax-only diagnostic/init.c
"${CC:-cc}" -std=c11 -Wall -Wextra -Werror -DTARGET_RELEASE='"check"' -DSTORAGE_CHECK \
    -DPERSIST_CHECK -DSYSTEM_CHECK -DDESKTOP_CHECK -fsyntax-only diagnostic/init.c
"${CC:-cc}" -std=c11 -Wall -Wextra -Werror -DTARGET_RELEASE='"check"' -DSTORAGE_CHECK \
    -DPERSIST_CHECK -DSYSTEM_CHECK -DDESKTOP_CHECK -DSHARE_CHECK -fsyntax-only diagnostic/init.c
if command -v pkg-config >/dev/null && pkg-config --exists cairo x11; then
    read -r -a flags <<<"$(pkg-config --cflags cairo x11)"
    "${CC:-cc}" -std=c11 -Wall -Wextra -Werror "${flags[@]}" -fsyntax-only diagnostic/studio.c
fi
if [[ $# == 1 ]]; then
    for model in windows/Window.lean windows/native/{Budget,Checkpoint}.lean research/bitlocker/Handoff.lean; do
        lean "$model"
        echo "PASS $model"
    done
    lean --run manager/Migration.lean | python3 -B -m manager.compare
    lean --run manager/Equivalence.lean | python3 -B -m manager.compare_equivalence
fi
