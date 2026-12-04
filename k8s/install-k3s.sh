#!/usr/bin/env bash
# Installe SSH et K3s sur le serveur Ubuntu (ici une machine WSL2).
#   sudo bash k8s/install-k3s.sh
set -euo pipefail

if [[ "$(id -u)" -ne 0 ]]; then
    echo "À lancer avec sudo." >&2
    exit 1
fi

TARGET_USER="${SUDO_USER:?Lancer le script avec sudo depuis un compte utilisateur}"
TARGET_HOME="$(getent passwd "$TARGET_USER" | cut -d: -f6)"

echo "== Paquets =="
apt-get update -qq
apt-get install -y -qq curl openssh-server
systemctl enable --now ssh

echo "== K3s =="
# Traefik n'est pas utilisé (services exposés en NodePort) : mémoire économisée.
curl -sfL https://get.k3s.io | INSTALL_K3S_CHANNEL=stable sh -s - --disable traefik

echo "== Attente du nœud =="
timeout 180 bash -c 'until k3s kubectl get nodes 2>/dev/null | grep -q " Ready"; do sleep 3; done'

# Copie de la configuration pour l'utilisateur, sans écraser un ~/.kube/config existant.
install -d -m 700 -o "$TARGET_USER" -g "$TARGET_USER" "$TARGET_HOME/.kube"
install -m 600 -o "$TARGET_USER" -g "$TARGET_USER" /etc/rancher/k3s/k3s.yaml "$TARGET_HOME/.kube/k3s.yaml"

k3s kubectl get nodes -o wide
echo "Installation terminée. Configuration kubectl : $TARGET_HOME/.kube/k3s.yaml"
