#!/bin/bash
echo "=== Full lspci for NVIDIA ==="
lspci -v 2>/dev/null | grep -A 20 -i "nvidia" | head -60

echo ""
echo "=== Dmesg NVIDIA ==="
sudo dmesg 2>/dev/null | grep -i nvidia | tail -20

echo ""
echo "=== IOMMU Check ==="
dmesg 2>/dev/null | grep -i iommu | head -10
cat /proc/cmdline | tr ' ' '\n' | grep -E "iommu|vfio"

echo ""
echo "=== Checking if this is a VM ==="
sudo dmidecode -t system 2>/dev/null | grep -E "Product Name|Manufacturer" | head -5
systemd-detect-virt 2>/dev/null || echo "systemd-detect-virt not available"

echo ""
echo "=== PCI device file access ==="
ls -la /dev/nvidia* 2>/dev/null || echo "No /dev/nvidia* devices"

echo ""
echo "=== NVIDIA driver install check ==="
dpkg -l | grep nvidia | head -10
ls /lib/modules/$(uname -r)/updates/dkms/nvidia* 2>/dev/null | head -5 || echo "no DKMS nvidia module"
ls /lib/modules/$(uname -r)/kernel/drivers/video/fbdev/nvidia/ 2>/dev/null

echo ""
echo "=== Other driver possibility ==="
# Check if nouveau is blocking
lsmod | grep nouveau
# Check if there's a blacklist
cat /etc/modprobe.d/blacklist-nvidia.conf 2>/dev/null | head -5
cat /etc/modprobe.d/*.conf 2>/dev/null | grep -i "nvidia\|nouveau" | head -10
