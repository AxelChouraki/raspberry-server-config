# raspberry-server-config

Configuration Ansible de mon serveur domestique (Raspberry Pi 5, SSD NVMe 1 To) et documentation associée.

**Politique** : rien n'est exposé sur Internet. Tous les services passent par [Tailscale](docs/ansible.md#tailscale). Un seul serveur, qui se surveille lui-même, un seul pare-feu, et des services Docker qu'on active ou désactive.

## Ce que fait ce dépôt

Un seul point d'entrée, `site.yml`, applique ces rôles au serveur :

| Rôle | Ce qu'il fait |
|------|---------------|
| `common` | Paquets de base, mises à jour de sécurité automatiques |
| `ssh` | Clés SSH autorisées, durcissement de sshd (clés uniquement, algorithmes modernes) |
| `firewall` | Pare-feu nftables : tout fermé sauf Tailscale et le SSH depuis le LAN, conteneurs Docker inclus |
| `tailscale` | Installe Tailscale et publie les services sur le réseau Tailscale (`tailscale serve`) |
| `docker` | Docker et Compose, ports publiés sur `127.0.0.1` par défaut |
| `monitoring` | Service Docker : Prometheus, Alertmanager (Discord), node_exporter, Grafana, test des services, témoin externe |
| `minecraft` | Service Docker : serveur Minecraft |
| `nextcloud` | Service Docker : Nextcloud AIO, données plafonnées à 80 Go |
| `backup` | Copie chaque nuit la sauvegarde de Nextcloud vers Google Drive |

Les services se choisissent dans `group_vars/all/main.yml` :

```yaml
services_enabled:
  - monitoring
  - minecraft
  - nextcloud
```

## Accès aux services

Depuis un appareil connecté à Tailscale (réseau `mudpuppy-bicolor.ts.net`) :

| Service | Adresse |
|---------|---------|
| Nextcloud | https://rpi2.mudpuppy-bicolor.ts.net |
| Administration Nextcloud AIO | https://rpi2.mudpuppy-bicolor.ts.net:8443 |
| Grafana | https://rpi2.mudpuppy-bicolor.ts.net:3000 |
| Minecraft | `rpi2.mudpuppy-bicolor.ts.net:25565` |
| SSH | `ssh sramy@rpi2` (via Tailscale) ou `ssh sramy@192.168.1.3` (depuis le LAN) |

Prometheus et Alertmanager ne sont pas publiés : voir [docs/ansible.md](docs/ansible.md#monitoring) pour y accéder par tunnel SSH.

## Démarrage rapide

Depuis WSL (voir [docs/ansible.md](docs/ansible.md) pour l'installation, le premier déploiement et les étapes manuelles) :

```bash
ansible-galaxy collection install -r requirements.yml
cp secrets.example.yml group_vars/all/secrets.yml   # puis renseigner les valeurs
ansible-playbook site.yml
```

## Organisation

```
site.yml                 point d'entrée : les rôles, dans l'ordre
inventory/hosts.yml      le serveur
group_vars/all/          variables (main.yml, secrets.yml ignoré par git)
roles/<rôle>/            tasks, templates, handlers, defaults (variables documentées)
docs/                    documentation
```

## Documentation

- [docs/architecture-actuelle.md](docs/architecture-actuelle.md) : **l'architecture en place** (un serveur, tout via Tailscale) et pourquoi
- [docs/ansible.md](docs/ansible.md) : utiliser le dépôt, services, pare-feu, Tailscale, sauvegarde, étapes manuelles
- [docs/stockage-cloud.md](docs/stockage-cloud.md) : pourquoi Nextcloud AIO, et les options de sauvegarde hors site
- [docs/materiel.md](docs/materiel.md) : matériel et plan d'adressage
- [docs/installation-manuelle.md](docs/installation-manuelle.md) : préparer une Raspberry Pi, démarrer sur NVMe
- [docs/architecture-ancienne.md](docs/architecture-ancienne.md) : l'ancienne architecture, deux Raspberry Pi qui se surveillaient (archive)
- [docs/architecture-exposee.md](docs/architecture-exposee.md) : l'architecture possible si des services étaient exposés (OPNsense, DMZ, VLAN), étudiée puis écartée
- [docs/archive/](docs/archive/) : notes d'origine, conservées telles quelles
