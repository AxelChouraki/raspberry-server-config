# Architecture ancienne (jusqu'en novembre 2026)

> **Archive : ce n'est plus ce qui tourne.** L'architecture en place est décrite dans [architecture-actuelle.md](architecture-actuelle.md). Ce document garde la trace de l'ancienne, pour comprendre d'où viennent certains choix. Le code correspondant est dans l'historique git, jusqu'au commit `d1febf4`.

## Le principe

- **Deux serveurs** sur le LAN de la Freebox, sans segmentation : rpi1 (Raspberry Pi 5, carte SD 256 Go) et rpi2 (Raspberry Pi 5, SSD NVMe 1 To).
- **Les services tournaient directement sur le système** (binaires et paquets installés par Ansible, pas de Docker).
- **Chaque serveur surveillait l'autre** : pas de machine dédiée au monitoring.
- Certains services étaient **ouverts sur le réseau** : Minecraft à tous, un site web à Cloudflare.

## Le schéma

```
Internet ── Freebox (192.168.1.254) ── LAN 192.168.1.0/24, à plat
                                          │
                     ┌────────────────────┼─────────────────────┐
                     │                    │                     │
                PC (.42)           rpi1 (.44, SD)        rpi2 (.46, NVMe)
                                   ├ node_exporter       ├ node_exporter
                                   ├ Prometheus ◀──────▶ ├ Prometheus        surveillance mutuelle
                                   ├ Alertmanager ◀────▶ ├ Alertmanager      cluster (port 9094)
                                   └ Grafana             └ Grafana

  Autres services sur les Pi : Minecraft (25565, ouvert à tous), site web (8000, réservé à Cloudflare)
```

## Les serveurs

| Rôle Ansible | Ce qu'il faisait |
|--------------|------------------|
| `common` | Paquets de base, mises à jour de sécurité automatiques |
| `users` | Trois comptes (`sramy`, `boulot`, `wsl`), mots de passe hachés dans le vault, groupe d'administration `wheel` |
| `hardening` | Limites de ressources (anti fork-bomb), `su` réservé à `wheel`, droits sur `/opt` |
| `ssh` | SSH sur le port **2002**, clés uniquement, algorithmes modernes, **Fail2ban** |
| `firewall` | nftables, tout fermé par défaut, avec des listes de réseaux de confiance |
| `node_exporter`, `prometheus`, `alertmanager` | Monitoring, binaires officiels lancés par systemd |
| `grafana` | Tableaux de bord, mot de passe administrateur dans le vault |
| `logwatch` | Rapport mensuel des journaux sur Discord |
| `backup` | Simple **rappel** mensuel sur Discord : il n'y avait pas de vraie sauvegarde |

Les applications vivaient dans `/opt`. Le serveur Minecraft était installé à la main.

## La surveillance mutuelle

Chaque Pi faisait tourner Prometheus et Alertmanager, et surveillait **les deux machines, elle-même comprise** :

- si rpi1 tombait, le Prometheus de rpi2 voyait `up == 0` pour rpi1 et alertait sur Discord, et inversement ;
- les deux Alertmanager formaient un cluster (port 9094) : une alerte vue des deux côtés n'était envoyée qu'une fois.

**Le trou** : si les deux tombaient ensemble (coupure de courant plus longue que l'onduleur, panne d'Internet), personne ne prévenait.

## Les ports ouverts

| Port | Service | Ouvert à |
|------|---------|----------|
| 2002/tcp | SSH | tout le monde |
| 3000/tcp | Grafana | réseaux de confiance (LAN) |
| 9090, 9093/tcp | Prometheus, Alertmanager | LAN et l'autre serveur |
| 9094/tcp+udp | Cluster Alertmanager | l'autre serveur |
| 9100/tcp | node_exporter | l'autre serveur |
| 25565/tcp | Minecraft | tout le monde |
| 8000/tcp | Site web | Cloudflare et LAN |

## Le poste de contrôle

Ansible tournait depuis WSL avec les secrets dans un vault chiffré (`ansible-vault`). Encore avant (2024-2025), il y avait onze playbooks lancés par un script `run_playbooks.sh` après une copie du dépôt dans `/etc/ansible` : voir [archive/ansible_config.txt](archive/ansible_config.txt) et [archive/manual_config.txt](archive/manual_config.txt).

## Pourquoi on l'a quittée

| Problème | Réponse dans l'architecture actuelle |
|----------|--------------------------------------|
| Des services exposés (Minecraft, site web) à surveiller et mettre à jour en permanence | Rien d'exposé, tout passe par Tailscale |
| Deux serveurs à maintenir, deux pare-feu, une surveillance croisée complexe | Un seul serveur, qui se surveille lui-même |
| Si les deux Pi tombaient ensemble, aucune alerte | Témoin externe healthchecks.io |
| Aucune vraie sauvegarde | Sauvegarde Borg chiffrée chaque nuit, copiée hors site |
| Services installés directement sur le système, mises à jour manuelles | Conteneurs Docker activables, Nextcloud mis à jour par AIO |
| Trois comptes, mots de passe hachés dans le vault, Fail2ban, SSH ouvert à tous sur un port non standard | Un seul compte, SSH par clé uniquement, joignable seulement depuis le LAN et Tailscale |

L'étape intermédiaire, une architecture segmentée avec DMZ, routeur OPNsense et VLAN, a été étudiée puis écartée : voir [architecture-exposee.md](architecture-exposee.md).
