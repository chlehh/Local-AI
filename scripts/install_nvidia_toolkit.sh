#!/usr/bin/env bash
# OPTIONNEL : uniquement si la VM dispose d'un GPU NVIDIA (passthrough PCI) avec son pilote installé.
# Installe le NVIDIA Container Toolkit (méthode officielle NVIDIA) et le branche sur Docker.
# À lancer en root, après scripts/install_docker.sh.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Ce script doit être lancé en root (su -)." >&2
  exit 1
fi

if ! command -v nvidia-smi >/dev/null 2>&1 || ! nvidia-smi >/dev/null 2>&1; then
  echo "Aucun GPU NVIDIA utilisable (nvidia-smi absent ou en erreur)." >&2
  echo "Installer d'abord le pilote NVIDIA, ou rester en mode CPU." >&2
  exit 1
fi

apt-get update
apt-get install -y --no-install-recommends ca-certificates curl gnupg2

curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey \
  | gpg --dearmor --yes -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list \
  | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' \
  | tee /etc/apt/sources.list.d/nvidia-container-toolkit.list >/dev/null

apt-get update
apt-get install -y nvidia-container-toolkit

nvidia-ctk runtime configure --runtime=docker
systemctl restart docker

echo ">> Toolkit installé. Décommenter COMPOSE_FILE dans .env puis : docker compose up -d"
