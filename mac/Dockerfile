# What qoo-mac needs on top of qoo's own image: FFmpeg, for the pictures.
FROM qoo-dev
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      libavcodec-dev libavutil-dev libswscale-dev \
    && rm -rf /var/lib/apt/lists/*
