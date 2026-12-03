#!/bin/bash
# ============================================================
# Mount Storage Script for Auto-Reels
# Configures block volume and rclone remotes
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

# ============================================================
# Mount Oracle Block Volume
# ============================================================
mount_block_volume() {
    log_info "Mounting Oracle Block Volume..."

    # Find block device (usually /dev/sdb or /dev/nvme1n1)
    DEVICE=""
    for dev in /dev/sd[b-z] /dev/nvme[1-9]n1; do
        if [[ -b "$dev" ]]; then
            # Check if it's ~200GB and unmounted
            SIZE=$(lsblk -b -n -o SIZE "$dev" 2>/dev/null | head -1)
            if [[ -n "$SIZE" ]] && [[ $SIZE -gt 190000000000 ]] && [[ $SIZE -lt 210000000000 ]]; then
                MOUNT=$(lsblk -n -o MOUNTPOINT "$dev" 2>/dev/null | head -1)
                if [[ -z "$MOUNT" ]]; then
                    DEVICE="$dev"
                    break
                fi
            fi
        fi
    done

    if [[ -z "$DEVICE" ]]; then
        log_error "Could not find 200GB block device"
        log_info "Available devices:"
        lsblk -o NAME,SIZE,TYPE,MOUNTPOINT
        return 1
    fi

    log_info "Found device: $DEVICE"

    # Format if needed
    if ! blkid "$DEVICE" >/dev/null 2>&1; then
        log_info "Formatting $DEVICE as ext4..."
        sudo mkfs.ext4 "$DEVICE"
    fi

    # Create mount point
    sudo mkdir -p /mnt/videos

    # Mount
    if ! mountpoint -q /mnt/videos; then
        log_info "Mounting $DEVICE to /mnt/videos..."
        sudo mount "$DEVICE" /mnt/videos
    fi

    # Add to fstab
    UUID=$(blkid -s UUID -o value "$DEVICE")
    if ! grep -q "$UUID" /etc/fstab; then
        log_info "Adding to /etc/fstab..."
        echo "UUID=$UUID /mnt/videos ext4 defaults,nofail 0 2" | sudo tee -a /etc/fstab
    fi

    # Create directories
    sudo mkdir -p /mnt/videos/auto-reels/{work,output,cache,backup}
    sudo chown -R $USER:$USER /mnt/videos

    log_success "Block volume mounted at /mnt/videos"
    df -h /mnt/videos
}

# ============================================================
# Configure rclone for Google Drive
# ============================================================
configure_gdrive() {
    log_info "Configuring rclone for Google Drive..."

    if rclone listremotes | grep -q "^gdrive:"; then
        log_warn "Remote 'gdrive' already configured"
        read -p "Reconfigure? (y/N) " -n 1 -r
        echo
        if [[ ! $REPLY =~ ^[Yy]$ ]]; then
            return 0
        fi
    fi

    log_info "Starting rclone config wizard..."
    log_info "Follow the prompts:"
    echo "  1. n) New remote"
    echo "  2. name> gdrive"
    echo "  3. Type: drive (Google Drive)"
    echo "  4. client_id> (press Enter for default)"
    echo "  5. client_secret> (press Enter)"
    echo "  6. scope> 1 (Full access)"
    echo "  7. root_folder_id> (press Enter)"
    echo "  8. service_account_file> (press Enter)"
    echo "  9. Edit advanced config? n"
    echo "  10. Remote config> y (Use auto config)"
    echo "  11. Follow browser auth"
    echo "  12. q) Quit"
    echo ""

    rclone config

    # Test
    if rclone lsd gdrive: >/dev/null 2>&1; then
        log_success "Google Drive configured successfully"
        rclone lsd gdrive:
    else
        log_error "Failed to configure Google Drive"
        return 1
    fi
}

# ============================================================
# Configure rclone for Oracle Object Storage (optional)
# ============================================================
configure_oracle_os() {
    log_info "Configuring rclone for Oracle Object Storage..."

    if rclone listremotes | grep -q "^oracle:"; then
        log_warn "Remote 'oracle' already configured"
        return 0
    fi

    # This requires Oracle credentials - typically done via OCI CLI config
    cat << 'EOF'

    To configure Oracle Object Storage:

    1. Get your OCI credentials:
       - Tenancy OCID
       - User OCID
       - Region (e.g., sa-saopaulo-1)
       - Private key file (PEM format)
       - Key fingerprint

    2. Run: rclone config
       n) New remote
       name> oracle
       Type: oracleobjectstorage
       compartment> <your-compartment-ocid>
       user> <your-user-ocid>
       fingerprint> <key-fingerprint>
       private_key_file> <path-to-pem-file>
       region> sa-saopaulo-1
       tenancy> <your-tenancy-ocid>
       auth_type> API_KEY

    3. Test: rclone lsd oracle:

EOF
}

# ============================================================
# Verify Setup
# ============================================================
verify_setup() {
    log_info "Verifying storage setup..."

    echo ""
    echo "=== Block Volume ==="
    df -h /mnt/videos 2>/dev/null || echo "Not mounted"

    echo ""
    echo "=== Directories ==="
    ls -la /mnt/videos/auto-reels/ 2>/dev/null || echo "Not created"

    echo ""
    echo "=== rclone Remotes ==="
    rclone listremotes

    echo ""
    echo "=== Google Drive Test ==="
    if rclone listremotes | grep -q "gdrive:"; then
        rclone lsd gdrive: 2>/dev/null | head -5 || echo "Not accessible"
    else
        echo "Not configured"
    fi

    echo ""
    echo "=== Oracle OS Test ==="
    if rclone listremotes | grep -q "oracle:"; then
        rclone lsd oracle: 2>/dev/null | head -5 || echo "Not accessible"
    else
        echo "Not configured"
    fi
}

# ============================================================
# Main
# ============================================================
main() {
    case "${1:-all}" in
        block)
            mount_block_volume
            ;;
        gdrive)
            configure_gdrive
            ;;
        oracle)
            configure_oracle_os
            ;;
        verify)
            verify_setup
            ;;
        all)
            mount_block_volume
            configure_gdrive
            configure_oracle_os
            verify_setup
            ;;
        *)
            echo "Usage: $0 {block|gdrive|oracle|verify|all}"
            exit 1
            ;;
    esac
}

main "$@"