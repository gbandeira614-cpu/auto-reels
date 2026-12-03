# Auto-Reels Pipeline - Multi-stage Dockerfile for ARM64 (Oracle Cloud)
# Build: docker build --platform linux/arm64 -t auto-reels .
# Run: docker run --rm -it -v /mnt/videos:/mnt/videos auto-reels

# ============================================================
# STAGE 1: Base System Dependencies
# ============================================================
FROM ubuntu:22.04 AS base

# Prevent interactive prompts
ENV DEBIAN_FRONTEND=noninteractive
ENV TZ=America/Sao_Paulo

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    # Core utilities
    ca-certificates \
    curl \
    wget \
    gnupg \
    lsb-release \
    software-properties-common \
    # Build tools
    build-essential \
    cmake \
    pkg-config \
    # FFmpeg with ARM optimizations
    ffmpeg \
    # Python
    python3.11 \
    python3.11-venv \
    python3.11-dev \
    # MediaPipe/OpenCV deps
    libglib2.0-0 \
    libsm6 \
    libxext6 \
    libxrender-dev \
    libgl1-mesa-glx \
    # Audio
    libsndfile1 \
    # Cleanup
    && rm -rf /var/lib/apt/lists/*

# Set Python 3.11 as default
RUN update-alternatives --install /usr/bin/python3 python3 /usr/bin/python3.11 1 \
    && update-alternatives --install /usr/bin/python python /usr/bin/python3.11 1

# ============================================================
# STAGE 2: Python Dependencies (Build Wheels)
# ============================================================
FROM base AS python-deps

# Install pip and build tools
RUN python3 -m ensurepip --upgrade \
    && pip install --no-cache-dir --upgrade pip setuptools wheel

# Create virtual environment
RUN python3 -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Copy requirements first for caching
COPY requirements.txt /tmp/requirements.txt

# Install Python dependencies with ARM optimizations
RUN pip install --no-cache-dir -r /tmp/requirements.txt \
    # Install faster-whisper with CT2 optimizations
    && pip install --no-cache-dir --no-binary=ctranslate2 ctranslate2==4.3.0 \
    # Install MoviePy with FFmpeg support
    && pip install --no-cache-dir "moviepy[optional]>=1.0.3"

# ============================================================
# STAGE 3: Whisper Models Download
# ============================================================
FROM python-deps AS models

# Download faster-whisper models (cached in image)
# Using CT2 quantized models for ARM CPU
ENV WHISPER_CACHE_DIR=/opt/whisper_models

RUN mkdir -p $WHISPER_CACHE_DIR && \
    python3 -c "
from faster_whisper import WhisperModel
# Download and convert to CT2 int8 for ARM
model = WhisperModel('large-v3', device='cpu', compute_type='int8', download_root='$WHISPER_CACHE_DIR')
print('Model large-v3 downloaded and converted')
"

# ============================================================
# STAGE 4: Runtime Image (Minimal)
# ============================================================
FROM ubuntu:22.04 AS runtime

ENV DEBIAN_FRONTEND=noninteractive
ENV TZ=America/Sao_Paulo
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

# Install only runtime dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    ffmpeg \
    python3.11 \
    libglib2.0-0 \
    libsm6 \
    libxext6 \
    libxrender-dev \
    libgl1-mesa-glx \
    libsndfile1 \
    rclone \
    && rm -rf /var/lib/apt/lists/*

# Copy virtual environment from build stage
COPY --from=python-deps /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Copy whisper models
COPY --from=models /opt/whisper_models /opt/whisper_models
ENV WHISPER_CACHE_DIR=/opt/whisper_models

# Create app user (non-root)
RUN groupadd -r appuser && useradd -r -g appuser -m -d /home/appuser appuser

# Create work directories
RUN mkdir -p /mnt/videos/auto-reels/{work,output,cache,backup} \
    && chown -R appuser:appuser /mnt/videos/auto-reels

# Set working directory
WORKDIR /app

# Copy application code
COPY --chown=appuser:appuser src/ ./src/
COPY --chown=appuser:appuser templates/ ./templates/
COPY --chown=appuser:appuser config.yaml ./config.yaml
COPY --chown=appuser:appuser scripts/ ./scripts/

# Switch to app user
USER appuser

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD python3 -c "import src; print('OK')" || exit 1

# Default command
ENTRYPOINT ["python3", "-m", "src.pipeline"]
CMD ["--help"]