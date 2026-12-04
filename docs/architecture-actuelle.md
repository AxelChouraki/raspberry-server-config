# Architecture actuelle

> **C'est l'architecture en place depuis décembre 2026.** Les autres documents d'architecture décrivent [l'ancienne](architecture-ancienne.md) (deux Raspberry Pi qui se surveillaient) et [une version possible avec des services exposés](architecture-exposee.md) (DMZ, routeur, VLAN), non retenue. Les procédures (installer, déployer, configurer) sont dans [ansible.md](ansible.md).

## Le principe

- **Un seul serveur** : rpi2 (Raspberry Pi 5, 8 Go, SSD NVMe 1 To). rpi1 n'est plus utilisé.
- **Rien n'est exposé sur Internet** : aucune redirection de port sur la Freebox, pas de Cloudflare. Une ouverture exceptionnelle se fait à la main et n'entre jamais dans ce dépôt.
- **Tout passe par Tailscale**, même depuis la maison : PC, téléphone, et les éventuels invités.
- **Chaque service est un groupe de conteneurs Docker** qu'on active ou désactive dans `services_enabled` : `monitoring`, `nextcloud`, `minecraft`.
- **Tout est décrit dans Ansible**, sauf l'installation du système sur le SSD ([installation-manuelle.md](installation-manuelle.md)).

Pourquoi ce choix plutôt qu'une architecture segmentée : suivre les failles et les mises à jour d'outils exposés sur Internet demandait trop d'efforts pour un usage personnel. Sans rien d'exposé, il n'y a presque plus rien à isoler, et les vrais risques (perte de données, mise à jour oubliée) se traitent par les sauvegardes et les mises à jour automatiques. Détails dans [stockage-cloud.md](stockage-cloud.md#décision-retenue-novembre-2026).

## Le schéma

```
                        Internet
                            │
                     Freebox (192.168.1.254)       aucune redirection de port
                            │
           LAN 192.168.1.0/24 (switch TL-SG108E)
            │               │                │
       PC (.1)          rpi1 (.2)        rpi2 (.3) ─────────────────────────────────────┐
     Tailscale         inutilisé          │                                             │
                                          │  pare-feu nftables (table host_firewall)    │
                                          │                                             │
     Téléphone ── Tailscale ──────────────┤  tailscale0 ── tailscale serve              │
     (partout)                            │                  ├─ 443   → Nextcloud       │
                                          │                  ├─ 8443  → admin AIO       │
                                          │                  ├─ 3000  → Grafana         │
                                          │                  └─ 25565 → Minecraft       │
                                          │                        │                    │
                                          │                        ▼ 127.0.0.1          │
                                          │  Docker : monitoring · nextcloud · minecraft│
                                          └─────────────────────────────────────────────┘
```

Adresses : voir [materiel.md](materiel.md#plan-dadressage).

## Comment on accède aux services

Chaque appareil autorisé fait partie du réseau Tailscale (le « tailnet » `mudpuppy-bicolor`). Tailscale chiffre les échanges de bout en bout (WireGuard) et donne à rpi2 le nom `rpi2.mudpuppy-bicolor.ts.net` (ou `rpi2` tout court), avec un vrai certificat HTTPS.

| Service | Adresse | Derrière |
|---------|---------|----------|
| Nextcloud | `https://rpi2.mudpuppy-bicolor.ts.net` | `127.0.0.1:11000` (Apache d'AIO) |
| Administration AIO | `https://rpi2.mudpuppy-bicolor.ts.net:8443` | `127.0.0.1:8080` |
| Grafana | `https://rpi2.mudpuppy-bicolor.ts.net:3000` | `127.0.0.1:3000` |
| Minecraft | `rpi2.mudpuppy-bicolor.ts.net:25565` | `127.0.0.1:25565` |
| SSH | `ssh sramy@rpi2` (Tailscale) ou `ssh sramy@192.168.1.3` (LAN, secours) | sshd, clé Ed25519 uniquement, échange de clés post-quantique ([détails](ansible.md#ssh-et-chiffrement)) |

Les conteneurs n'écoutent que sur `127.0.0.1` : même sans pare-feu, ils ne seraient pas joignables depuis le LAN. C'est `tailscale serve` qui les publie sur le tailnet. Seul Talk (port 3478, pour relayer les appels) est publié par AIO sur toutes les interfaces ; le pare-feu le rend injoignable depuis le LAN et Internet.

## Les services

### Nextcloud (AIO)

Nextcloud All-in-One : Ansible ne lance que le conteneur « maître », qui crée et met à jour lui-même les autres.

| Conteneur | Rôle |
|-----------|------|
| `nextcloud-aio-mastercontainer` | Chef d'orchestre : crée, met à jour et sauvegarde les autres ; interface d'administration |
| `nextcloud-aio-apache` | Porte d'entrée web : reçoit les requêtes de `tailscale serve` et les répartit |
| `nextcloud-aio-nextcloud` | Nextcloud lui-même (comptes, fichiers, partages, applications) |
| `nextcloud-aio-database` | Base PostgreSQL : tout ce qui n'est pas un fichier (comptes, partages, agendas, messages) |
| `nextcloud-aio-redis` | Cache et verrous de fichiers |
| `nextcloud-aio-notify-push` | Notifications instantanées vers les clients |
| `nextcloud-aio-imaginary` | Aperçus des photos |
| `nextcloud-aio-talk` | Appels Talk (signalisation et relais audio/vidéo) |

Trajet d'une requête : appareil → Tailscale → `tailscale serve` (443) → `apache` → `nextcloud` → `database` / `redis` / disque de 80 Go.

- **Les fichiers** vivent sur un disque virtuel de **80 Go** (`/srv/nextcloud/storage.img`, monté sur `/srv/nextcloud/storage`). Plein, il bloque Nextcloud sans toucher au reste du SSD. La taille se règle par `nextcloud_data_size` et peut s'agrandir sans arrêt.
- **Options retenues** : Talk (messagerie et appels) et Imaginary (aperçus des photos). Pas de suite Office ni de tableau blanc.
- **Clients** : navigateur, client Windows (fichiers virtuels), applications Android Nextcloud et Talk.

### Minecraft

Serveur Paper en **1.21.1** (version du monde importé), image `itzg/minecraft-server`, données dans `/srv/minecraft/data`. Il s'allume et s'éteint à la main (`docker start` / `docker stop minecraft`) : un déploiement ne le rallume pas, et il ne déclenche pas d'alerte quand il est éteint. Java est limité à 3 Go, le conteneur à 4 Go. Le plugin PrometheusExporter publie joueurs, TPS et mémoire pour le monitoring. Le monde n'est dans aucune sauvegarde automatique.

### Monitoring

Cinq conteneurs, sans port publié hors de la machine (réseau de l'hôte, `127.0.0.1`) :

```
node-exporter (capteurs) ──┐                                                     ┌─▶ Discord #rpi-critical-alerting
blackbox (ports, ping, DNS)┼─▶ prometheus (historique, règles) ─▶ alertmanager ─┼─▶ Discord #rpi-warning-alerting
                           │              │                                     └─▶ healthchecks.io (signal de vie, 1/h)
                           │              ▼
                           │          grafana (tableaux de bord)
```

Quatre tableaux de bord dans Grafana :

- **Santé du serveur** (écrit pour ce serveur, `roles/monitoring/files/dashboards/`) : alertes en cours, services Linux en échec ou relancés, minuteurs (sauvegarde...), disponibilité des services, santé de Prometheus et d'Alertmanager (configuration, règles en échec, envois ratés vers Discord), SSD et ralentissement de la Pi. C'est la page à ouvrir en premier.
- **Réseau** : connexion Internet (latence, coupures, DNS), Freebox (débits, trafic, appareils du réseau local) et Tailscale.
- **Services** : sauvegarde hors site, Nextcloud et Minecraft.
- **Node Exporter Full** (grafana.com) : le détail de la machine (processeur, mémoire, disques, réseau).

Chaque déploiement Ansible laisse un trait vertical sur les graphes des trois premiers.

node-exporter lit l'état des services systemd par D-Bus, et les fichiers écrits par des scripts lancés par des minuteurs (aucun conteneur en plus) : `hardware-metrics` toutes les 5 minutes (SSD, ralentissement de la Pi), `services-metrics` toutes les 2 minutes (Tailscale, Nextcloud, Freebox), la sauvegarde nocturne et `site.yml` (date des déploiements).

| Alerte | Quand |
|--------|-------|
| `ServiceDown` | Nextcloud ou Grafana ne répond plus depuis 5 min (pas Minecraft, allumé à la demande) |
| `DiskAlmostFull` | Un disque dépasse 85 % |
| `BackupTooOld` / `BackupTooBig` | Dernière copie hors site de plus de 30 h, ou dépôt de plus de 90 Go |
| `SsdCriticalWarning` / `SsdMediaErrors` | Le SSD signale un problème (SMART) ou des erreurs de lecture/écriture |
| `SsdWornOut` / `SsdTooHot` | SSD usé à 80 % de son endurance garantie, ou à plus de 80 °C pendant 10 min |
| `RpiThrottledByHeat` | La Pi se ralentit à cause de la chaleur depuis 5 min |
| `RpiUnderVoltage` | Sous-tension depuis le démarrage (alimentation trop faible) |
| `BoxUnreachable` / `InternetDown` / `DnsFailing` | La box, Internet ou un DNS ne répond plus (prévenu au retour de la connexion) |
| `TailscaleDown` | Le serveur n'est plus connecté à Tailscale |
| `BackupOffsiteFailed` / `GoogleDriveAlmostFull` | La dernière copie a échoué, ou moins de 5 Go libres sur Google Drive |
| `MinecraftLagging` | Minecraft sous 18 ticks par seconde depuis 10 min |
| `ServicesMetricsFailing` | Un relevé (Tailscale, Nextcloud, Freebox) échoue |
| Règles génériques | Température, mémoire, processeur... (`roles/monitoring/files/rules`) |

**Si la Pi entière tombe** (panne, coupure de courant, d'Internet), elle ne peut plus rien envoyer. C'est le rôle de **healthchecks.io** : Alertmanager lui envoie un signal de vie chaque heure ; s'il s'arrête, healthchecks.io prévient sur Discord.

## Le pare-feu

Une seule table nftables, `inet host_firewall`, remplacée d'un bloc à chaque déploiement sans toucher aux tables de Docker et de Tailscale (jamais de `flush ruleset`).

| Chaîne | Règle |
|--------|-------|
| **input** (vers la Pi) | Tout refusé, sauf : connexions établies, ICMP, interface Tailscale, SSH depuis le LAN (secours si Tailscale tombe), relais des conteneurs |
| **forward** (vers et depuis les conteneurs) | Aucune nouvelle connexion venant du LAN ou d'Internet vers un conteneur ; les conteneurs sortent vers Internet, pas vers le LAN |
| **output** (émis par la Pi) | Vers Internet : libre. Vers le LAN : refusé, sauf DNS et DHCP de la Freebox, ICMPv6, Tailscale et réponses SSH. Un conteneur compromis ne peut pas rebondir vers le PC |
| **prerouting** (relais) | Redirige les conteneurs qui contactent l'adresse Tailscale de la Pi vers le relais local (ci-dessous) |

Les réseaux du LAN (IPv4, préfixe IPv6 de la Freebox, `fe80::/64`) sont lus dans la table de routage à chaque déploiement : rien à renseigner. Avahi (mDNS, les noms en `.local`) est désactivé : il annonçait la Pi sur le LAN, les noms viennent de Tailscale.

**Le relais des conteneurs.** Nextcloud et Talk contactent leur propre adresse `rpi2.mudpuppy-bicolor.ts.net` depuis leur conteneur. Or `tailscale serve` n'accepte que les connexions arrivant par l'interface Tailscale. Le pare-feu redirige donc ces connexions vers le port local 8444, où un relais systemd (`tailscale-container-proxy`) les transmet à Tailscale depuis la Pi elle-même. Le chiffrement reste de bout en bout.

Détails et vérifications : [ansible.md](ansible.md#pare-feu).

## Les sauvegardes

```
04:00  AIO (Borg) : sauvegarde chiffrée de Nextcloud ─▶ /srv/backup/nextcloud-borg   (même SSD)
06:30  rclone : copie du dépôt Borg ──────────────────▶ Google Drive (rpi2-backup/)   (hors site)
```

- **Borg** chiffre la sauvegarde (AES-256) : Google ne voit que des blocs illisibles. Sans le mot de passe Borg, elle est perdue : il doit être gardé **hors de la Pi**.
- **Limites assumées** : Google Drive de 100 Go, d'où les 80 Go de Nextcloud. La Storage Box Hetzner est la meilleure option le jour où ça ne suffit plus ([stockage-cloud.md](stockage-cloud.md)).
- **Minecraft** : pas de sauvegarde automatique pour l'instant (archive zip à la main de `/srv/minecraft/data`).
- **Le système** n'est pas sauvegardé : il se réinstalle ([installation-manuelle.md](installation-manuelle.md)) puis se redéploie avec Ansible.

## Mises à jour

| Quoi | Comment |
|------|---------|
| Système (Raspberry Pi OS) | `unattended-upgrades` chaque jour pour la sécurité, mise à jour complète à chaque déploiement |
| Nextcloud et ses conteneurs | AIO, chaque nuit après la sauvegarde |
| Monitoring, Minecraft (images Docker) | Au déploiement, si l'image manque ; Paper reste en 1.21.1 |
| Plugins Minecraft | À la main (`/srv/minecraft/data/plugins`) |

## Ce qui n'est pas couvert

- **Une seule machine** : si rpi2 tombe, tout s'arrête jusqu'à la réinstallation. C'est le prix de la simplicité ; les données, elles, sont sauvegardées hors site.
- **Pas de service public** : un site web ou un serveur ouvert à tous demanderait une ouverture manuelle, ou l'[architecture exposée](architecture-exposee.md).
- **Les objets connectés** restent sur le même réseau que le PC (pas de VLAN).
