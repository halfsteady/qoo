# Build, test and demo environment for qoo. The host needs only Docker.

# What wayvnc draws on, newer than Ubuntu has it. 0.9.1 reads past the end of a picture
# that got smaller while a viewer was still waiting for the one before, and wayvnc ends
# by that: a phone that is turned. (Fixed in 0.9.2; Ubuntu's own can come back once it
# is that.)
FROM ubuntu:26.04 AS neatvnc
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      build-essential meson ninja-build pkg-config ca-certificates git \
      libaml-dev libpixman-1-dev libturbojpeg0-dev zlib1g-dev libgnutls28-dev \
      nettle-dev libgmp-dev libgbm-dev libdrm-dev \
      libavcodec-dev libavfilter-dev libavutil-dev \
    && rm -rf /var/lib/apt/lists/*
# (How much is sent before a viewer has answered: see in there.)
COPY neatvnc-flow.patch neatvnc-tiles.patch test-tight.c /
RUN git init -q /neatvnc && cd /neatvnc \
    && git fetch -q --depth 1 https://github.com/any1/neatvnc \
         3295c11b934a83dbcb44beabf3f21a8b885a2d11 \
    && git checkout -q FETCH_HEAD \
    && git apply /neatvnc-flow.patch \
    && git apply /neatvnc-tiles.patch \
    && cp /test-tight.c . \
    && echo "executable('test-tight', 'test-tight.c', objects: neatvnc.extract_all_objects(recursive: true), dependencies: dependencies, include_directories: inc)" >> meson.build \
    # (Else it is called after the commit as well, which is longer than wayvnc expects.)
    && rm -rf .git \
    && meson setup build --prefix /usr/local --libdir lib --buildtype release \
         -Djpeg=enabled -Dtls=enabled -Dnettle=enabled -Dgbm=enabled -Dh264=enabled \
    && ninja -C build test-tight && ./build/test-tight \
    && ninja -C build install && strip /usr/local/lib/libneatvnc.so.0.0.0

FROM ubuntu:26.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      build-essential meson ninja-build pkg-config ca-certificates git gdb \
      libwlroots-0.19-dev libwayland-dev wayland-protocols libxkbcommon-dev \
      libpixman-1-dev libinput-dev libdrm-dev libcairo2-dev libpango1.0-dev \
      libsystemd-dev libpam0g-dev \
      foot foot-terminfo grim wayvnc wtype wl-clipboard wayland-utils \
      novnc websockify dbus \
      mousepad thunar ristretto galculator \
      libnotify-bin wlr-randr wdisplays waybar swaybg fuzzel \
      adwaita-icon-theme dmz-cursor-theme tzdata \
      fonts-dejavu-core fonts-noto-core xkb-data python3 python3-pil \
      patchelf file less nano procps \
    && rm -rf /var/lib/apt/lists/* \
    # Launcher entries that are helpers rather than apps.
    && cd /usr/share/applications \
    && rm -f foot-server.desktop footclient.desktop thunar-bulk-rename.desktop \
         thunar-settings.desktop org.xfce.mousepad-settings.desktop python3*.desktop
# (curl: Settings asks a Controlplaine install who it is with it.)
RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*
# (rsvg-convert: the icons of apps that have them as drawings only.)
RUN apt-get update && apt-get install -y --no-install-recommends librsvg2-bin \
    && rm -rf /var/lib/apt/lists/*
# (libjpeg: a photograph as the desktop background.)
RUN apt-get update && apt-get install -y --no-install-recommends libjpeg-dev \
    && rm -rf /var/lib/apt/lists/*
COPY --from=neatvnc /usr/local/lib/libneatvnc.so.0.0.0 /usr/local/lib/
RUN ldconfig && ldd /usr/bin/wayvnc | grep -q /usr/local/lib/libneatvnc.so.0
# (qoo-share asks for this: one more when it needs something that was not there.)
LABEL qoo.viewer=2
WORKDIR /src
