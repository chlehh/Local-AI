# Guide d'Utilisation du Cluster de Virtualisation Proxmox VE (R&T Colmar)

**Catégorie :** Fiches Techniques & TP R&T  
**Référence :** Infrastructure : Cluster Proxmox VE Département R&T | Accès : https://proxmox.rt.iutcolmar.uha.fr:8006

---

## 1. Organisation des ressources étudiants sur le cluster Proxmox

Afin de permettre à chaque étudiant de déployer des architectures multi-machines (routeurs virtuels, pare-feux, contrôleurs de domaine Windows Server, serveurs Linux) sans surcharger la mémoire vive de son poste local, le département R&T met à disposition un cluster Proxmox VE hébergé dans la salle serveurs du Bâtiment F.

L'authentification sur l'interface web (port TCP 8006) s'effectue avec le royaume LDAP/UHA ou les identifiants dédiés communiqués par l'enseignant responsable du module.

- Chaque étudiant dispose d'un Pool de ressources nominatif (ex. `pool-etu-nom`) limitant le nombre de vCPU, la RAM allouée et l'espace disque sur le stockage partagé Ceph/NFS.
- Respectez strictement la plage d'identifiants VMID attribuée à votre groupe de TP (ex. VMID 2100 à 2199 pour le groupe TP1) afin d'éviter tout conflit.
- Utilisez impérativement les modèles (Templates) cloud-init ou clonages liés (Linked Clones) mis à disposition dans le stockage ISO/Templates plutôt que de réinstaller intégralement chaque OS.

## 2. Gestion des réseaux virtuels isolés (Linux Bridges et VLAN Tagging)

Les nœuds Proxmox disposent d'un pont réseau pédagogique (`vmbr1` ou `vmbr_tp`) compatible VLAN aware. Pour interconnecter vos machines virtuelles en réseau privé sans perturber le réseau de l'IUT :

- Attribuez à toutes les VM d'un même sous-réseau privé le même numéro de tag VLAN (ex. votre numéro de poste + 1000) dans les paramètres de la carte réseau virtuelle (modèle VirtIO recommandé).
- Ne raccordez jamais directement une VM sans pare-feu ni serveur DHCP actif sur le pont d'administration principal (`vmbr0`).
- Pensez à éteindre vos VM (« Shutdown » propre) à la fin de chaque séance de TP.
