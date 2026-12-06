# Render service: Node 22 + HyperFrames 0.8.152 + chrome-headless-shell + ffmpeg + fonts, and Python for the storyboard videos.
# Follows HyperFrames 0.8.152's own Dockerfile.render (what `hyperframes render --docker` builds;
# there is no published image), with the browser pinned to the version 0.8.152 manages.
FROM node:22.23.3-bookworm-slim

ARG CHROME_HEADLESS_SHELL=152.0.7977.30

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates tini ffmpeg \
      libgbm1 libnss3 libatk-bridge2.0-0 libdrm2 libxcomposite1 \
      libxdamage1 libxrandr2 libcups2 libasound2 libpangocairo-1.0-0 \
      libxshmfence1 libgtk-3-0 \
      fonts-liberation fonts-noto-core fonts-noto-color-emoji fonts-dejavu-core fontconfig \
    && rm -rf /var/lib/apt/lists/* && fc-cache -f

WORKDIR /app
COPY package.json package-lock.json ./
# onnxruntime-node (background removal, CPU): skip its CUDA download, keep only the linux-x64 binaries
ENV ONNXRUNTIME_NODE_INSTALL=skip
RUN npm ci --omit=dev && npm cache clean --force \
    && rm -rf node_modules/onnxruntime-node/bin/napi-v6/darwin node_modules/onnxruntime-node/bin/napi-v6/win32 \
              node_modules/onnxruntime-node/bin/napi-v6/linux/arm64 \
    && test -f node_modules/onnxruntime-node/bin/napi-v6/linux/x64/onnxruntime_binding.node

# The cut-out model: ISNet "general use" (DIS, Apache-2.0), as rembg publishes it, checked by sha256.
COPY bin/fetch-model.mjs ./bin/fetch-model.mjs
RUN node bin/fetch-model.mjs https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx \
      60920e99c45464f2ba57bee2ad08c919a52bbf852739e96947fbb4358c0d964a /opt/models/isnet-general-use.onnx

# Pinned chrome-headless-shell (BeginFrame capture), installed with HyperFrames' own @puppeteer/browsers.
RUN node_modules/.bin/browsers install chrome-headless-shell@${CHROME_HEADLESS_SHELL} --path /opt/chrome \
    && test -x /opt/chrome/chrome-headless-shell/linux-${CHROME_HEADLESS_SHELL}/chrome-headless-shell-linux64/chrome-headless-shell

# Storyboard videos (python/): Debian's Python 3.11 with skia-python, numpy and Pillow from pinned, hash-checked wheels.
# libfribidi0: Pillow's raqm loads it for the Arabic shaping (checked below); libgl1/libegl1: skia-python links them
# (it draws on the CPU, no GPU).
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv libfribidi0 libgl1 libegl1 \
    && rm -rf /var/lib/apt/lists/*
COPY python/requirements.txt ./python/requirements.txt
RUN python3 -m venv /opt/storyboard \
    && /opt/storyboard/bin/pip install --no-cache-dir --only-binary=:all: --require-hashes -r python/requirements.txt \
    && /opt/storyboard/bin/python -c "import skia, numpy; from PIL import features; assert features.check('raqm'), 'no raqm'"

COPY src ./src
COPY bin ./bin
COPY python ./python
COPY templates ./templates
COPY director ./director
COPY agent-skills ./agent-skills

ENV NODE_ENV=production \
    CONTAINER=true \
    PRODUCER_HEADLESS_SHELL_PATH=/opt/chrome/chrome-headless-shell/linux-${CHROME_HEADLESS_SHELL}/chrome-headless-shell-linux64/chrome-headless-shell \
    DATA_DIR=/data \
    CUTOUT_MODEL=/opt/models/isnet-general-use.onnx \
    STORYBOARD_PYTHON=/opt/storyboard/bin/python \
    PORT=8080 \
    DO_NOT_TRACK=1 \
    CI=1

RUN mkdir -p /data && chown node:node /data
USER node
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD node -e "fetch('http://127.0.0.1:8080/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["node", "src/server.js"]
