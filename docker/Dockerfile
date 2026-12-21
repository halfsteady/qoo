# Build, test and demo environment for qoo. The host needs only Docker.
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
# (libjpeg: a photograph as the desktop background.)
RUN apt-get update && apt-get install -y --no-install-recommends libjpeg-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src
