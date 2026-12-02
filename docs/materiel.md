# Matériel et réseau actuel

État des lieux : réseau à plat, tout sur le LAN de la Freebox. Un seul serveur, rpi2 ; rien n'est exposé sur Internet, tout passe par Tailscale (voir [architecture-actuelle.md](architecture-actuelle.md)).

## Matériel

| Élément | Modèle | Notes |
|---------|--------|-------|
| Routeur | Freebox (routeur opérateur) | DHCP, DNS, accès Internet. Ne gère pas les VLAN 802.1Q : un seul réseau IP |
| Switch | TP-Link TL-SG108E, 8 ports Gigabit | Manageable (VLAN 802.1Q, QoS 802.1p, rate limit, IGMP snooping), sans ventilateur |
| rpi1 | `192.168.1.2` |
| rpi2 | `192.168.1.3` |
| PC | Non utilisé pour le moment | |
| Onduleur | Eaton Ellipse ECO 800 USB | 800 VA, off-line, interface USB |
| Prise connectée | Tapo P110 | Branchée sur l'onduleur, mesure la consommation des serveurs |
| Câblage | Ethernet Cat 6 | |

> Le TL-SG108E est un switch de niveau 2 : il transporte des VLAN mais ne route pas entre eux. Sa fonction utile ici est la **limitation de débit par port** : plafonner le trafic entrant sur le port de rpi2 borne son débit montant vers Internet, pour qu'une synchronisation Nextcloud ne sature pas la connexion de la maison. Sa QoS par priorité, elle, n'a pas d'effet : la file d'attente se forme dans la Freebox, pas dans le switch.

## Configuration du switch

- IP fixe : `192.168.1.41`
- Débit automatique, flow control désactivé, IGMP snooping activé
- Pas d'agrégation de liens (une prise par serveur suffit)
- QoS par port, priorité sur les ports 1 et 2
- Pas de VLAN pour l'instant : sans routeur capable de router entre VLAN, un seul VLAN aurait accès à Internet (détail dans [archive/pourquoi-pas-de-vlan.md](archive/pourquoi-pas-de-vlan.md))

## Plan d'adressage

| Machine | Adresse |
|---------|---------|
| Freebox | `192.168.1.254` |
| Switch | `192.168.1.41` |
| PC | `192.168.1.1` |
| rpi1 | `192.168.1.2` |
| rpi2 | `192.168.1.3` |

## Débit

La Freebox plafonne à 1 Gb/s descendant et 900 Mb/s montant : inutile de dimensionner le réseau local au-delà de 1 Gb/s pour l'instant. Le goulot d'étranglement est l'abonnement, pas le câblage.

## Ports de rpi2

Aucune redirection de port sur la Freebox. Depuis le LAN, seul le SSH répond ; tout le reste est sur Tailscale. Dans l'autre sens, rpi2 ne peut ouvrir aucune connexion vers le LAN, en IPv4 comme en IPv6 (sauf DNS et DHCP vers la Freebox, et Tailscale) : voir [ansible.md](ansible.md#ce-que-fait-le-rôle-firewall).

| Port | Service | Joignable depuis |
|------|---------|------------------|
| 22/tcp | SSH | LAN `192.168.1.0/24` (secours) et Tailscale |
| 443/tcp | Nextcloud | Tailscale (`tailscale serve`) |
| 8443/tcp | Administration Nextcloud AIO | Tailscale |
| 3000/tcp | Grafana | Tailscale |
| 25565/tcp | Minecraft | Tailscale |
| 9090, 9093, 9100, 9115, 8080, 11000 | Prometheus, Alertmanager, node_exporter, blackbox, AIO, Apache de Nextcloud | `127.0.0.1` uniquement |
