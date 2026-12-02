#!/bin/bash
# First boot (root, once): Docker, Compose, Buildx. Log: /var/log/user-data.log
set -euxo pipefail
exec > >(tee -a /var/log/user-data.log) 2>&1

COMPOSE_VERSION=v5.5.0
BUILDX_VERSION=v0.37.2
# SHA-256 of these files from checksums.txt of the same release (github.com/docker/compose/releases,
# github.com/docker/buildx/releases). A new version needs a new sum, otherwise the install stops.
COMPOSE_SHA256=c57ab918abd5b05ca7e7d0f275875dd1330a695074f309dc9eab1b49efafcd4b
BUILDX_SHA256=982ca20490b45ed1ec8d99795974d3d874a358f75938c9c237305010e6b7e548
PLUGINS=/usr/local/lib/docker/cli-plugins

dnf update -y
dnf install -y docker
systemctl enable --now docker
# ec2-user runs docker without sudo (from the next SSH login)
usermod -aG docker ec2-user

# Compose and Buildx are docker plugins; Amazon Linux has no packages for them, they come from GitHub releases
mkdir -p $PLUGINS
curl -fsSL "https://github.com/docker/compose/releases/download/$COMPOSE_VERSION/docker-compose-linux-x86_64" \
  -o $PLUGINS/docker-compose
curl -fsSL "https://github.com/docker/buildx/releases/download/$BUILDX_VERSION/buildx-$BUILDX_VERSION.linux-amd64" \
  -o $PLUGINS/docker-buildx
# A replaced or cut file has another sum: sha256sum -c fails and set -e stops the script before the plugin
# becomes executable
echo "$COMPOSE_SHA256  $PLUGINS/docker-compose" | sha256sum -c -
echo "$BUILDX_SHA256  $PLUGINS/docker-buildx" | sha256sum -c -
chmod +x $PLUGINS/docker-compose $PLUGINS/docker-buildx
docker compose version
docker buildx version

mkdir -p /home/ec2-user/app
chown ec2-user:ec2-user /home/ec2-user/app
