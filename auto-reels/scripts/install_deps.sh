#!/bin/bash
# ============================================================
# Install System Dependencies for Auto-Reels
# Run on Ubuntu 22.04 (local or VM)
# ============================================================

set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

log_info() { echo -e "${BLUE}[INFO]${NC} $*"; }
log_success() { echo -e "${GREEN}[SUCCESS]${NC} $*"; }
log_warn() { echo -e "${YELLOW}[WARN]${NC} $*"; }
log_error() { echo -e "${RED}[ERROR]${NC} $*"; }

# Check Ubuntu version
if ! grep -q "22.04" /etc/os-release; then
    log_warn "This script is designed for Ubuntu 22.04"
fi

# Update package list
log_info "Updating package list..."
sudo apt-get update

# Install system packages
log_info "Installing system packages..."
sudo apt-get install -y \
    # Core
    curl wget git unzip jq \
    # Build tools
    build-essential cmake pkg-config \
    # FFmpeg with codecs
    ffmpeg \
    # Python
    python3.11 python3.11-venv python3.11-dev \
    # MediaPipe/OpenCV deps
    libglib2.0-0 libsm6 libxext6 libxrender-dev libgl1-mesa-glx \
    # Audio
    libsndfile1 \
    # Docker
    docker.io docker-compose \
    # Monitoring
    htop nvtop \
    # rclone
    rclone

# Add user to docker group
log_info "Adding user to docker group..."
sudo usermod -aG docker $USER

# Install yt-dlp
log_info "Installing yt-dlp..."
sudo curl -L https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp -o /usr/local/bin/yt-dlp
sudo chmod +x /usr/local/bin/yt-dlp

# Install Python packages globally (optional, for non-Docker usage)
log_info "Installing Python packages..."
python3.11 -m pip install --upgrade pip setuptools wheel
python3.11 -m pip install \
    yt-dlp \
    scenedetect[opencv] \
    faster-whisper \
    moviepy \
    opencv-python-headless \
    mediapipe \
    numpy pillow \
    pydantic pydantic-settings python-dotenv \
    aiosqlite sqlalchemy \
    rich click tqdm \
    imagehash librosa pydub \
    pytest pytest-asyncio

# Create directories
log_info "Creating directories..."
mkdir -p ~/auto-reels/{work,output,cache,backup}
mkdir -p ~/auto-reels/data/{work,output,cache,backup}

log_success "Dependencies installed!"
log_warn "You need to log out and back in for docker group changes to take effect."
log_info "Then run: docker-compose up --build"