# Building and releasing Unsplit

The [verification workflow](../.github/workflows/check.yml) builds the native Windows installer. A main-branch build is a time-limited qualification candidate. Only a published [GitHub pre-release](https://github.com/Syraxius/unsplit/releases) is a download for users.

## Rebuild the native installer

Start in a clean checkout of the source commit on Linux x86-64 with Docker, KVM and an unprivileged account. Use a fresh output directory. The [builder](../ci/Dockerfile) pins the base image and Debian snapshot. APT verifies the archive signatures and package hashes. Snapshot expiry checks are disabled for historical indices. The build verifies Debian GRUB source checksums and the unmodified modules, applies the display patch and checks all four output hashes. No developer machine profiles or signing keys are required.

Install the Lean 4.16.0 Linux archive as shown in the workflow and point `LEAN_DIR` at its unpacked directory. Use the following Bash commands.

~~~sh
docker build -t unsplit-ci - < ci/Dockerfile
mkdir -m700 dist
opts=(--rm --cap-drop ALL --user "$(id -u):$(id -g)" -v "$PWD:/src:ro" -v "$PWD/dist:/work")
docker run "${opts[@]}" --network none --device=/dev/kvm --group-add "$(stat -c %g /dev/kvm)" \
  -v "$LEAN_DIR:/lean:ro" unsplit-ci bash ci/build.sh
docker run "${opts[@]}" unsplit-ci python3 -IB ci/bundle.py /work/candidate /work/assets /work/inputs /work/cache
(cd dist/assets && sha256sum --strict -c SHA256SUMS)
~~~

The build runs source tests, Lean models, simulated failures and KVM fault cases. The archive test checks the ZIP inventory, runs tests from extracted sources and reproduces the ZIP with the same toolchain. PE and MSI builds can differ between runs. Never substitute a rebuild for tested bytes.

The bundler resolves the copied Debian tools, libraries, codecs, kernel, modules and font inputs. It validates the inventory against the upstream SPDX 2.3 schema. It includes the unsigned kernel sources as well as the signed package recipe and checks the source files against snapshot hashes. Extract the Debian tar into an empty directory and use `dpkg-source -x` on a selected .dsc. The modified GRUB source consists of the matching Debian files plus [display.patch](../diagnostic/grub11/display.patch), [settle.h](../diagnostic/grub11/settle.h) and the [build steps](../installer/iso/build-display.sh). Review the notices and source inventory whenever the payload changes.

The hosted Windows job exercises cancellation, clean installation, upgrade from an inert predecessor fixture, registry and shortcut metadata, UI startup, intact and missing-file repair and both removal routes. It does not change real boot settings.

## Disposable boot rehearsal

Use a verified Debian 13.8.0 amd64 netinst ISO, the downloaded qualification installer and an empty scratch directory with at least 100 GiB free. The harness checks the pinned ISO, runs the vendor installer and tests both a stopped installation disk and an extracted ext4 partition through the embedded converter. It rechecks both input hashes and exercises the embedded menu under KVM. Only the KVM device is passed through. Never invoke guest scripts on the host.

~~~sh
mkdir -m700 dist/scratch
docker run --rm --network none --cap-drop ALL --user "$(id -u):$(id -g)" \
  --device=/dev/kvm --group-add "$(stat -c %g /dev/kvm)" \
  -v "$PWD:/src:ro" -v "$ISO:/debian.iso:ro" -v "$PWD/dist/scratch:/work" \
  unsplit-ci python3 -B ci/rehearse.py /src/dist/test/Unsplit-Setup.exe /debian.iso /work \
  --shim /shim/usr/lib/shim/shimx64.efi.signed
~~~

The optional shim argument exercises signed and rejected boot paths with temporary OVMF variables. It leaves physical firmware untouched.

## Before publication

1. Check that `release.VERSION`, the citation, changelog and [release notes](ALPHA.md) agree. Review `git ls-files` against the explicit release inventory, scan for secrets, and inspect all screenshots. Keep private paired installers, test fixtures and signing material out of Git.
2. Push reviewed source to main. Review the Linux, PowerShell, Windows and provenance jobs. Only successful main pushes in the upstream repository can attest a candidate. GitHub provenance and Windows Authenticode are separate.
3. Use the [qualification kit](../qualification/RELEASE.md). The maintainer must review both reports and the underlying evidence. The hardware report covers a Windows upgrade, a new ISO installation and preservation of the existing signed Mint path. The disposable lab covers migration, fault handling and repeated boots. Any failed, missing or skipped check blocks release. Repeating the build restarts qualification.
4. From the owner account dispatch [Publish reviewed pre-release](../.github/workflows/release.yml) on that exact main commit with the successful run ID and two issue comment IDs. The workflow checks identity, names, digests, author, evidence and attestations. It refuses existing releases or tags and compares downloads from the draft and published pre-release with the original files. Do not publish test artifacts, earlier planning builds or any package made with `--migration-kit`.
5. Verify the links and checksums in a clean download. If a regression is discovered, withdraw the pre-release, leave the tag and evidence intact, notify affected users through a reviewed advisory, and prepare a new version. Never replace published bytes under the same version.

## Optional Mint live boot

The older desktop lab exercises a verified Mint ISO copied to disposable NTFS under OVMF. See [lab instructions](../installer/README.md). A successful live boot cannot qualify native installation.

## Research qualification

See the [roadmap](../ROADMAP.md) and [hardware evidence](COMPATIBILITY.md). Research fixtures and earlier machine-specific tests are separate from the public installer.
