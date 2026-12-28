FROM python:3.12-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates \
      curl \
      fonts-dejavu-core \
      jq \
      libjpeg62-turbo \
      libfreetype6 \
      zlib1g \
    && rm -rf /var/lib/apt/lists/*

# Install official cloudflared binary matching container architecture (arm64 on Pi CM5, amd64 on x86)
RUN ARCH="$(dpkg --print-architecture)" \
    && curl -fsSL "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-${ARCH}" \
         -o /usr/local/bin/cloudflared \
    && chmod +x /usr/local/bin/cloudflared

# Install Python runtime dependencies (Studio + ShelfKit-Server + esptool)
RUN pip install --no-cache-dir \
      "pyserial>=3.5" \
      "pillow>=10" \
      "paho-mqtt>=2.1" \
      "esptool>=4.7"

WORKDIR /app
COPY app/ /app/
COPY run.sh /run.sh
RUN chmod +x /run.sh

CMD ["/run.sh"]
