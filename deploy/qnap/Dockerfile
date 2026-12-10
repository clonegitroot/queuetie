FROM python:3.12-slim-bookworm AS renderer
RUN apt-get update && apt-get install -y --no-install-recommends curl xz-utils ca-certificates \
    && curl --fail --location --retry 3 https://download.blender.org/release/Blender5.2/blender-5.2.3-linux-x64.tar.xz -o /tmp/blender.tar.xz \
    && echo '78486c018b4443efe5e75ab54c290ed8c15abafd249b862c2c9ce2530a918eec  /tmp/blender.tar.xz' | sha256sum -c - \
    && mkdir /opt/blender && tar -xJf /tmp/blender.tar.xz --strip-components=1 -C /opt/blender

FROM python:3.12-slim-bookworm AS runtime
RUN apt-get update && apt-get install -y --no-install-recommends caddy ca-certificates openssl \
    libgl1 libx11-6 libxi6 libxrender1 libxfixes3 libxkbcommon0 libsm6 libgomp1 libwayland-client0 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=renderer /opt/blender /opt/blender

FROM runtime
WORKDIR /app
COPY queuetie.py queue_state.py queue_storage.py lan.py updates.py studio_update.py thumbnails.py asset_paths.py verified_assets.py dashboard.html /app/
COPY LICENSE /app/LICENSE
COPY addon/__init__.py addon/blender_manifest.toml /app/addon/
COPY render_modules/ /app/render_modules/
COPY deploy/qnap/Caddyfile deploy/qnap/studio.py /opt/studio/
ENV QUEUETIE_DATA=/queue QUEUETIE_OUTPUT_ROOT=/queue/outputs QUEUETIE_STUDIO_PROJECT_OUTPUTS=1 QUEUETIE_STUDIO_SECURE_TEAMS=1 PYTHONUNBUFFERED=1
VOLUME ["/queue", "/trust"]
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=30s --timeout=5s --start-period=45s CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8765/health', timeout=3).close()"]
ENTRYPOINT ["python", "/opt/studio/studio.py"]
