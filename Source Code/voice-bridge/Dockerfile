FROM node:22-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    git \
    python3 \
    make \
    g++ \
    ca-certificates \
  && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install exactly what package-lock.json pins (Baileys, baileys-caller commit, VAD libraries), so every build
# - local x64 or the ARM64 server - runs the same versions. The postinstall step patches baileys-caller.
COPY package.json package-lock.json ./
COPY scripts ./scripts
RUN npm ci --omit=dev --no-audit --no-fund

# Voice activity detection: Silero VAD model + audio pipeline (see README.md).
COPY models ./models
COPY audio ./audio
COPY server.mjs ./

RUN mkdir -p /app/sessions

EXPOSE 3006
CMD ["node", "server.mjs"]
