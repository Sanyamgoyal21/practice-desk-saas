#!/bin/bash
# EC2 user-data: install Docker, mount the data volume at /data, fetch the code. Contains no secrets.
set -euxo pipefail
dnf install -y docker git
systemctl enable --now docker
mkdir -p /usr/local/lib/docker/cli-plugins
curl -fsSL "https://github.com/docker/compose/releases/latest/download/docker-compose-linux-$(uname -m)" \
  -o /usr/local/lib/docker/cli-plugins/docker-compose
chmod +x /usr/local/lib/docker/cli-plugins/docker-compose
BX=$(curl -fsSL https://api.github.com/repos/docker/buildx/releases/latest | grep -m1 '"tag_name"' | cut -d'"' -f4)
curl -fsSL "https://github.com/docker/buildx/releases/download/${BX}/buildx-${BX}.linux-amd64" \
  -o /usr/local/lib/docker/cli-plugins/docker-buildx
chmod +x /usr/local/lib/docker/cli-plugins/docker-buildx
usermod -aG docker ec2-user

# Data volume (second EBS disk): format only if empty, mount by UUID, survive reboots.
DEV=""
for i in $(seq 1 60); do
  for d in /dev/nvme1n1 /dev/xvdf /dev/sdf; do [ -b "$d" ] && DEV=$d && break 2; done
  sleep 2
done
if [ -n "$DEV" ]; then
  blkid "$DEV" || mkfs.xfs "$DEV"
  mkdir -p /data
  UUID=$(blkid -s UUID -o value "$DEV")
  grep -q "$UUID" /etc/fstab || echo "UUID=$UUID /data xfs defaults,nofail 0 2" >> /etc/fstab
  mount -a
  chown 10001:10001 /data      # the app container runs as uid 10001
fi

# 2 GB swap as a safety margin during model loading
[ -f /swapfile ] || { dd if=/dev/zero of=/swapfile bs=1M count=2048; chmod 600 /swapfile; mkswap /swapfile; echo "/swapfile swap swap defaults 0 0" >> /etc/fstab; swapon -a; }

mkdir -p /opt/practice-desk
[ -d /opt/practice-desk/src ] || git clone https://github.com/Sanyamgoyal21/practice-desk-saas.git /opt/practice-desk/src
chown -R ec2-user:ec2-user /opt/practice-desk
touch /opt/practice-desk/bootstrap-done
