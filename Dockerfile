# Screentone image converter
#
# Build:
#   docker build -t screentone .
#
# CLI (mount a folder with your images):
#   docker run --rm -v "%cd%:/data" screentone input.png output.png --cell-size 8
#
# GUI on Linux/macOS (needs an X11 display):
#   xhost +local:docker
#   docker run --rm -e DISPLAY=$DISPLAY -v /tmp/.X11-unix:/tmp/.X11-unix -v "$PWD:/data" screentone
#
# On Windows, prefer the native .exe for the GUI; use this image for CLI batch conversion.

FROM debian:bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# System Python + Tk (required even for CLI; screentone imports tkinter at startup)
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 \
    python3-pip \
    python3-venv \
    python3-tk \
    libtk8.6 \
    libx11-6 \
    libxext6 \
    libxrender1 \
    libxft2 \
    libxss1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# venv with system-site-packages so apt's python3-tk is visible to the app
RUN python3 -m venv --system-site-packages /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY screentone.py .

# Default working dir for mounted image files
WORKDIR /data
VOLUME ["/data"]

ENTRYPOINT ["python", "/app/screentone.py"]
CMD []
