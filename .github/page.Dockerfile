# Use the same noVNC client as the gateway. Debian supplies Chromium without snap.
FROM qoo-dev AS gateway
FROM debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
      chromium nodejs python3 fonts-dejavu-core fonts-noto-color-emoji \
    && rm -rf /var/lib/apt/lists/*
ADD --checksum=sha256:278b23535e0c0047aba3e773dc6733320afcc029d045664ee56b6e0d272ec743 \
    https://registry.npmjs.org/playwright-core/-/playwright-core-1.66.1.tgz /tmp/playwright-core.tgz
RUN mkdir -p /opt/page/node_modules/playwright-core \
    && tar -xzf /tmp/playwright-core.tgz --strip-components=1 -C /opt/page/node_modules/playwright-core
COPY --from=gateway /usr/share/novnc/ /usr/share/novnc/
ENV NODE_PATH=/opt/page/node_modules CHROME=/usr/bin/chromium
