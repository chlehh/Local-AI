#!/usr/bin/env bash
# Installe Docker Engine + plugin Compose sur Debian 13 (méthode officielle : dépôt APT Docker).
# À lancer en root :  su -  puis  bash scripts/install_docker.sh
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Ce script doit être lancé en root (su -)." >&2
  exit 1
fi

# L'Ollama installé directement sur la VM occupe le port 11434 : on le désactive,
# c'est désormais le conteneur qui fournit le service.
if systemctl is-enabled ollama >/dev/null 2>&1 || systemctl is-active ollama >/dev/null 2>&1; then
  echo ">> Arrêt du service Ollama natif (remplacé par le conteneur)"
  systemctl disable --now ollama || true
fi

echo ">> Dépendances"
apt-get update
apt-get install -y ca-certificates curl git openssl

echo ">> Dépôt APT Docker"
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc

# shellcheck disable=SC1091
tee /etc/apt/sources.list.d/docker.sources >/dev/null <<EOF
Types: deb
URIs: https://download.docker.com/linux/debian
Suites: $(. /etc/os-release && echo "$VERSION_CODENAME")
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF

echo ">> Installation de Docker"
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
systemctl enable --now docker

# Donne l'accès à Docker à l'utilisateur normal passé en argument (ex. : bash install_docker.sh etudiant)
if [ "${1:-}" != "" ]; then
  usermod -aG docker "$1"
  echo ">> $1 ajouté au groupe docker (se déconnecter/reconnecter pour l'appliquer)"
fi

docker --version
docker compose version
docker run --rm hello-world
echo ">> Docker est prêt."
