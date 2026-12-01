FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends libgtk-3-0 libnss3 libasound2 libgbm1 libdrm2 libxshmfence1 libxss1 libxtst6 libatk-bridge2.0-0 libgl1-mesa-dri fonts-liberation fonts-wqy-microhei openbox x11vnc novnc websockify xvfb x11-utils x11-apps xdotool python3 ca-certificates procps && rm -rf /var/lib/apt/lists/*
ARG VIEWER_UID=501
RUN useradd -m -u "$VIEWER_UID" -s /bin/sh viewer
ENV DISPLAY=:44 LIBGL_ALWAYS_SOFTWARE=1 HOME=/home/viewer
USER viewer
