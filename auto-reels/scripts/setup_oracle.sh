#!/bin/bash
# ============================================================
# Auto-Reels Oracle Cloud Free Tier Setup Script
# Run this on a fresh Ubuntu 22.04 VM in Oracle Cloud
# ============================================================

set -euo pipefail

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

log_info() { echo -e "${BLUE}[INFO]${NC} $*"; }
log_success() { echo -e "${GREEN}[SUCCESS]${NC} $*"; }
log_warn() { echo -e "${YELLOW}[WARN]${NC} $*"; }
log_error() { echo -e "${RED}[ERROR]${NC} $*"; }

# ============================================================
# Configuration
# ============================================================
ORACLE_REGION="${ORACLE_REGION:-sa-saopaulo-1}"
VM_SHAPE="VM.Standard.A1.Flex"
VM_OCPU=4
VM_MEMORY=24
BLOCK_VOLUME_SIZE=200  # GB
COMPARTMENT_ID=""  # Will be auto-detected

# ============================================================
# Pre-flight checks
# ============================================================
check_requirements() {
    log_info "Checking requirements..."

    # Check if running as root
    if [[ $EUID -eq 0 ]]; then
        log_error "Don't run as root! Run as ubuntu user."
        exit 1
    fi

    # Check Ubuntu version
    if ! grep -q "22.04" /etc/os-release; then
        log_warn "This script is tested on Ubuntu 22.04. Current: $(lsb_release -d)"
    fi

    # Check OCI CLI
    if ! command -v oci &> /dev/null; then
        log_info "Installing OCI CLI..."
        bash -c "$(curl -L https://raw.githubusercontent.com/oracle/oci-cli/master/scripts/install/install.sh)" -- --accept-all-defaults
        echo 'export PATH=$HOME/bin:$PATH' >> ~/.bashrc
        source ~/.bashrc
    fi

    # Check if OCI config exists
    if [[ ! -f ~/.oci/config ]]; then
        log_error "OCI config not found! Run 'oci setup config' first."
        exit 1
    fi

    log_success "Requirements check passed"
}

# ============================================================
# Create VM Instance
# ============================================================
create_vm() {
    log_info "Creating VM instance..."

    # Get compartment ID
    COMPARTMENT_ID=$(oci iam compartment list --all --query "data[?name=='$(oci iam compartment get --compartment-id $(oci iam availability-domain list --query 'data[0].compartment-id' --raw-output) --raw-output).name'] | [0].id" --raw-output 2>/dev/null || echo "")

    if [[ -z "$COMPARTMENT_ID" ]]; then
        COMPARTMENT_ID=$(oci iam compartment list --all --query "data[0].id" --raw-output)
    fi

    log_info "Using compartment: $COMPARTMENT_ID"

    # Get availability domain
    AD=$(oci iam availability-domain list --compartment-id "$COMPARTMENT_ID" --query 'data[0].name' --raw-output)
    log_info "Using availability domain: $AD"

    # Get Ubuntu 22.04 image
    IMAGE_ID=$(oci compute image list \
        --compartment-id "$COMPARTMENT_ID" \
        --operating-system "Canonical Ubuntu" \
        --operating-system-version "22.04" \
        --shape "$VM_SHAPE" \
        --query 'data[0].id' --raw-output)

    log_info "Using image: $IMAGE_ID"

    # Create cloud-init user data
    cat > /tmp/cloud-init.yaml << 'EOF'
#cloud-config
package_update: true
package_upgrade: true
packages:
  - docker.io
  - docker-compose
  - ffmpeg
  - python3.11
  - python3.11-venv
  - python3.11-dev
  - build-essential
  - cmake
  - pkg-config
  - libglib2.0-0
  - libsm6
  - libxext6
  - libxrender-dev
  - libgl1-mesa-glx
  - libsndfile1
  - rclone
  - git
  - curl
  - wget
  - htop
  - nvtop
  - jq

runcmd:
  - systemctl enable docker
  - systemctl start docker
  - usermod -aG docker ubuntu
  - mkdir -p /mnt/videos/auto-reels/{work,output,cache,backup}
  - chown -R ubuntu:ubuntu /mnt/videos

write_files:
  - path: /etc/systemd/system/auto-reels.service
    content: |
      [Unit]
      Description=Auto-Reels Pipeline
      After=docker.service
      Requires=docker.service

      [Service]
      Type=simple
      User=ubuntu
      WorkingDirectory=/home/ubuntu/auto-reels
      ExecStart=/home/ubuntu/auto-reels/start.sh
      Restart=always
      RestartSec=10
      Environment=PYTHONUNBUFFERED=1

      [Install]
      WantedBy=multi-user.target
EOF

    # Create instance
    INSTANCE_ID=$(oci compute instance launch \
        --availability-domain "$AD" \
        --compartment-id "$COMPARTMENT_ID" \
        --shape "$VM_SHAPE" \
        --shape-config '{"ocpus":'$VM_OCPU',"memoryInGBs":'$VM_MEMORY'}' \
        --image-id "$IMAGE_ID" \
        --subnet-id "$(oci network subnet list --compartment-id "$COMPARTMENT_ID" --query 'data[0].id' --raw-output)" \
        --display-name "auto-reels-worker" \
        --user-data-file /tmp/cloud-init.yaml \
        --wait-for-state RUNNING \
        --query 'data.id' --raw-output)

    log_success "VM created: $INSTANCE_ID"

    # Get public IP
    PUBLIC_IP=$(oci compute instance list-vnics --instance-id "$INSTANCE_ID" --query 'data[0]."public-ip"' --raw-output)
    log_info "Public IP: $PUBLIC_IP"

    # Save instance info
    cat > ~/auto-reels-instance.json << EOF
{
    "instance_id": "$INSTANCE_ID",
    "public_ip": "$PUBLIC_IP",
    "region": "$ORACLE_REGION",
    "shape": "$VM_SHAPE",
    "ocpu": $VM_OCPU,
    "memory_gb": $VM_MEMORY
}
EOF

    echo "$PUBLIC_IP" > ~/auto-reels-ip.txt
}

# ============================================================
# Attach Block Volume
# ============================================================
attach_block_volume() {
    log_info "Creating and attaching block volume..."

    # Create volume
    VOLUME_ID=$(oci bv volume create \
        --availability-domain "$AD" \
        --compartment-id "$COMPARTMENT_ID" \
        --size-in-gbs "$BLOCK_VOLUME_SIZE" \
        --display-name "auto-reels-storage" \
        --wait-for-state AVAILABLE \
        --query 'data.id' --raw-output)

    log_info "Volume created: $VOLUME_ID"

    # Attach to instance
    oci compute volume-attachment attach \
        --instance-id "$INSTANCE_ID" \
        --volume-id "$VOLUME_ID" \
        --type iscsi \
        --wait-for-state ATTACHED

    log_success "Block volume attached"

    # Save volume info
    cat > ~/auto-reels-volume.json << EOF
{
    "volume_id": "$VOLUME_ID",
    "size_gb": $BLOCK_VOLUME_SIZE
}
EOF
}

# ============================================================
# Configure Block Volume on VM
# ============================================================
configure_block_volume() {
    log_info "Configuring block volume on VM..."

    # This runs ON the VM via SSH
    ssh -o StrictHostKeyChecking=no ubuntu@"$PUBLIC_IP" << 'REMOTE_EOF'
set -euo pipefail

# Find the block device
DEVICE=$(lsblk -o NAME,SIZE,TYPE,MOUNTPOINT | grep -E "200G.*disk" | awk '{print "/dev/"$1}')
if [[ -z "$DEVICE" ]]; then
    # Try iSCSI
    DEVICE=$(lsblk -o NAME,SIZE,TYPE | grep disk | tail -1 | awk '{print "/dev/"$1}')
fi

echo "Using device: $DEVICE"

# Format if needed
if ! blkid "$DEVICE"; then
    sudo mkfs.ext4 "$DEVICE"
fi

# Mount
sudo mkdir -p /mnt/videos
sudo mount "$DEVICE" /mnt/videos

# Add to fstab for persistence
echo "$DEVICE /mnt/videos ext4 defaults,nofail 0 2" | sudo tee -a /etc/fstab

# Create directories
sudo mkdir -p /mnt/videos/auto-reels/{work,output,cache,backup}
sudo chown -R ubuntu:ubuntu /mnt/videos

echo "Block volume configured"
REMOTE_EOF

    log_success "Block volume configured on VM"
}

# ============================================================
# Deploy Application
# ============================================================
deploy_app() {
    log_info "Deploying application to VM..."

    # Copy project files
    rsync -avz --exclude='.git' --exclude='__pycache__' --exclude='*.pyc' \
        --exclude='data' --exclude='*.log' \
        ./ ubuntu@"$PUBLIC_IP":~/auto-reels/

    # Create start script
    ssh ubuntu@"$PUBLIC_IP" << 'REMOTE_EOF'
cat > ~/auto-reels/start.sh << 'SCRIPT_EOF'
#!/bin/bash
cd /home/ubuntu/auto-reels

# Load environment
export PYTHONUNBUFFERED=1
export TZ=America/Sao_Paulo

# Run pipeline worker
docker-compose up -d --build auto-reels

# Keep running
tail -f /dev/null
SCRIPT_EOF

chmod +x ~/auto-reels/start.sh

# Build and start
cd ~/auto-reels
docker-compose build --pull
docker-compose up -d auto-reels

echo "Application deployed"
REMOTE_EOF

    log_success "Application deployed"
}

# ============================================================
# Configure rclone for Google Drive
# ============================================================
configure_rclone() {
    log_info "Configuring rclone for Google Drive..."

    cat << 'EOF'

    ============================================================
    MANUAL STEP REQUIRED: Configure rclone for Google Drive
    ============================================================

    On the VM, run:

    ssh ubuntu@<PUBLIC_IP>
    rclone config

    Steps:
    1. n) New remote
    2. name> gdrive
    3. Type: drive (Google Drive)
    4. client_id> (leave blank for built-in)
    5. client_secret> (leave blank)
    6. scope> 1 (Full access)
    7. root_folder_id> (leave blank)
    8. service_account_file> (leave blank)
    9. Edit advanced config? n
    10. Remote config> y (Use auto config)
    11. Follow browser authentication
    12. q) Quit

    Then test: rclone lsd gdrive:

    ============================================================

EOF

    # Also create a helper script on VM
    ssh ubuntu@"$PUBLIC_IP" << 'REMOTE_EOF'
cat > ~/configure-gdrive.sh << 'SCRIPT_EOF'
#!/bin/bash
echo "Run 'rclone config' and follow the steps above"
echo "Then test with: rclone lsd gdrive:"
rclone config
SCRIPT_EOF
chmod +x ~/configure-gdrive.sh
REMOTE_EOF
}

# ============================================================
# Setup Monitoring
# ============================================================
setup_monitoring() {
    log_info "Setting up basic monitoring..."

    ssh ubuntu@"$PUBLIC_IP" << 'REMOTE_EOF'
# Install monitoring tools
sudo apt-get update && sudo apt-get install -y prometheus-node-exporter

# Create health check script
cat > ~/health-check.sh << 'SCRIPT_EOF'
#!/bin/bash
echo "=== Auto-Reels Health Check ==="
echo "Date: $(date)"
echo ""
echo "--- Disk Usage ---"
df -h /mnt/videos
echo ""
echo "--- Docker Containers ---"
docker ps --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"
echo ""
echo "--- Auto-Reels Logs (last 50 lines) ---"
docker logs auto-reels --tail 50 2>/dev/null || echo "Container not running"
echo ""
echo "--- System Resources ---"
free -h
echo ""
nproc
echo "CPU cores: $(nproc)"
SCRIPT_EOF
chmod +x ~/health-check.sh

# Add cron for daily stats
(crontab -l 2>/dev/null; echo "0 2 * * * /home/ubuntu/health-check.sh >> /home/ubuntu/health.log 2>&1") | crontab -
REMOTE_EOF

    log_success "Monitoring configured"
}

# ============================================================
# Main
# ============================================================
main() {
    echo "============================================================"
    echo "  Auto-Reels Oracle Cloud Free Tier Setup"
    echo "============================================================"
    echo ""

    check_requirements

    echo ""
    log_info "This will create:"
    echo "  - VM: $VM_SHAPE ($VM_OCPU OCPU, ${VM_MEMORY}GB RAM)"
    echo "  - Block Volume: ${BLOCK_VOLUME_SIZE}GB"
    echo "  - Region: $ORACLE_REGION"
    echo ""
    read -p "Continue? (y/N) " -n 1 -r
    echo
    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        exit 0
    fi

    create_vm
    attach_block_volume
    configure_block_volume
    deploy_app
    configure_rclone
    setup_monitoring

    echo ""
    echo "============================================================"
    log_success "Setup complete!"
    echo "============================================================"
    echo ""
    echo "VM Public IP: $PUBLIC_IP"
    echo ""
    echo "Next steps:"
    echo "1. SSH to VM: ssh ubuntu@$PUBLIC_IP"
    echo "2. Configure Google Drive: ~/configure-gdrive.sh"
    echo "3. Test pipeline: docker exec auto-reels python -m src.pipeline process --help"
    echo "4. Check logs: docker logs -f auto-reels"
    echo "5. Health check: ~/health-check.sh"
    echo ""
    echo "Instance info saved to ~/auto-reels-instance.json"
    echo "Volume info saved to ~/auto-reels-volume.json"
}

# Run main if not sourced
if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
    main "$@"
fi