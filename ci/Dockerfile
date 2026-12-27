# Debian 13 amd64. Keep the current package signatures and the original source indices.
FROM python:3.13-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f
ENV PATH=/usr/sbin:/usr/bin:/sbin:/bin PYTHONDONTWRITEBYTECODE=1
RUN set -eu; rm -f /etc/apt/sources.list.d/debian.sources; \
    for kind in deb deb-src; do \
        echo "$kind [check-valid-until=no] https://snapshot.debian.org/archive/debian/20261223T120000Z/ trixie main"; \
        echo "$kind [check-valid-until=no] https://snapshot.debian.org/archive/debian-security/20261223T120000Z/ trixie-security main"; \
    done > /etc/apt/sources.list; \
    echo 'Acquire::Retries "4";' > /etc/apt/apt.conf.d/80retries; \
    apt-get -o APT::Update::Error-Mode=any update; \
    DEBIAN_FRONTEND=noninteractive apt-get install --no-install-recommends -y \
      ca-certificates curl python3 python3-pil python-is-python3 qemu-system-x86 qemu-utils ovmf \
      gcc libc6-dev busybox-static cpio zstd xz-utils rsync grub-efi-amd64-bin=2.12-9+deb13u4 \
      grub-common=2.12-9+deb13u4 ntfs-3g fdisk e2fsprogs mtools dosfstools gpgv mono-devel \
      msitools wixl librsvg2-bin libarchive-tools xorriso squashfs-tools file bzip2 git \
      linux-image-6.12.122+deb13-amd64 kmod systemd-ukify systemd-boot-efi python3-pefile \
      debian-keyring libssl-dev qemu-system-gui xauth xvfb libgdiplus libhivex-dev libhivex-bin \
      build-essential dpkg-dev autoconf automake autopoint bison flex gawk gettext pkg-config \
      libfreetype6-dev libdevmapper-dev liblzma-dev gnu-efi help2man libtool patch \
      fonts-unifont unifont fonts-dejavu-core libefivar-dev openssl openssh-client \
      sbsigntool swtpm swtpm-tools tpm2-tools cryptsetup-bin jq zip unzip; \
    mkdir /grub-source; cd /grub-source; \
    apt-get source --download-only grub2=2.12-9+deb13u4; chmod a+r ./*
# GRUB generates ascii.h from the PCF file in this package.
RUN apt-get install -y --no-install-recommends xfonts-unifont
# Verify emitted SPDX documents against the upstream 2.3 schema.
RUN apt-get install -y --no-install-recommends python3-jsonschema python3-virt-firmware && \
    curl -fsSL --retry 3 https://raw.githubusercontent.com/spdx/spdx-spec/v2.3/schemas/spdx-schema.json -o /spdx-schema.json && \
    echo '239208b7ac287b3cf5d9a9af23f9d69863971102a5e1587a27a398b43490b89b  /spdx-schema.json' | sha256sum -c - && \
    mkdir /shim && cd /shim && apt-get download shim-signed && dpkg-deb -x ./*.deb .
WORKDIR /src
