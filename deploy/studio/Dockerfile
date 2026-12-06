FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libx11-6 libxi6 libxrender1 libxfixes3 libxkbcommon0 libsm6 libgomp1 libwayland-client0 && rm -rf /var/lib/apt/lists/*
# Supply an extracted, official Blender Linux distribution matching your workers.
COPY blender-linux/ /opt/blender/
WORKDIR /app
COPY queuetie.py queue_state.py queue_storage.py lan.py updates.py thumbnails.py asset_paths.py verified_assets.py dashboard.html /app/
COPY render_modules/ /app/render_modules/
ENV QUEUETIE_DATA=/queue
ENTRYPOINT ["python3", "-u", "/app/queuetie.py"]
CMD ["--blender", "/opt/blender/blender", "--worker-bind", "0.0.0.0", "--cycles-device", "CPU"]
