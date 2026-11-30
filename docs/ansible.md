# Utiliser le dépôt

## Vue d'ensemble

```
Internet ── Freebox ── LAN 192.168.1.0/24 ── rpi2
                                              ├─ pare-feu : tout fermé sauf
                                              │    · Tailscale (interface tailscale0)
                                              │    · SSH 2002 depuis le LAN (secours)
                                              ├─ Tailscale ── tailscale serve ──┐
                                              └─ Docker (tout sur 127.0.0.1) ◀──┘
                                                   monitoring · minecraft · nextcloud
```

- **Rien n'est exposé sur Internet** : aucune redirection de port sur la Freebox, pas de Cloudflare Tunnel. Une ouverture exceptionnelle se fait à la main et ne doit jamais entrer dans ce dépôt.
- **Tout passe par Tailscale**, y compris depuis la maison.
- **Les conteneurs n'écoutent que sur `127.0.0.1`.** `tailscale serve` les rend accessibles sur le réseau Tailscale, avec un certificat HTTPS valide.

## Poste de contrôle : travailler directement dans WSL

Ansible ne tourne pas nativement sous Windows. **Cloner le dépôt dans le système de fichiers de WSL** et travailler dedans :

```bash
git clone https://github.com/AxelChouraki/raspberry-server-config.git ~/raspberry-server-config
```

- Ansible **ignore** un `ansible.cfg` situé dans un dossier accessible en écriture à tous, ce qui est le cas de tout ce qui se trouve sous `/mnt/c`.
- Les permissions Unix (clés SSH, mot de passe du vault) sont respectées, et les accès disque sont plus rapides.
- OneDrive synchronise mal un dossier `.git`.

Pour éditer : VS Code avec l'extension WSL (`code .` depuis le terminal WSL). Le dossier reste visible depuis Windows via `\\wsl$\Ubuntu\home\<user>\raspberry-server-config`.

```bash
sudo apt update && sudo apt install pipx
pipx install --include-deps ansible
ansible-galaxy collection install -r requirements.yml
```

## Secrets

Les secrets vivent dans `group_vars/all/vault.yml`, chiffré avec `ansible-vault` et **ignoré par git** : en garder une copie ailleurs (gestionnaire de mots de passe).

```bash
cp vault.example.yml group_vars/all/vault.yml
nano group_vars/all/vault.yml                    # renseigner les vraies valeurs
ansible-vault encrypt group_vars/all/vault.yml
ansible-vault edit group_vars/all/vault.yml      # pour modifier ensuite
```

| Secret | Obligatoire | Usage |
|--------|-------------|-------|
| `vault_discord_webhook_url` | Oui | Alertes et rapports Logwatch |
| `vault_grafana_admin_password` | Oui | Compte `admin` de Grafana |
| `vault_user_passwords` | Oui | Hash des mots de passe (`mkpasswd --method=sha-512`, paquet `whois`) |
| `vault_tailscale_authkey` | Non | Connexion automatique à Tailscale ; sinon `sudo tailscale up` à la main |
| `vault_healthchecks_watchdog_url` | Non | Témoin externe du monitoring |
| `vault_healthchecks_backup_url` | Non | Témoin externe de la sauvegarde |

Pour ne pas retaper le mot de passe du vault : le mettre dans `.vault_pass` (ignoré par git, `chmod 600`) et lancer avec `--vault-password-file .vault_pass`.

## Lancer

```bash
ansible all -m ping                                        # test de connexion
ansible-playbook site.yml --ask-vault-pass                 # tout
ansible-playbook site.yml --ask-vault-pass --check --diff  # simulation
ansible-playbook site.yml --ask-vault-pass --tags services # seulement les services Docker
ansible-playbook site.yml --ask-vault-pass --tags firewall
```

Le mot de passe sudo est demandé à chaque lancement (`become_ask_pass` dans `ansible.cfg`).

Tags : `common`, `users`, `hardening`, `ssh`, `firewall`, `tailscale`, `docker`, `legacy_cleanup`, `logwatch`, `services`, `monitoring`, `minecraft`, `nextcloud`, `backup`.

### Premier déploiement sur une machine vierge

Sur une Raspberry Pi tout juste flashée (voir [installation-manuelle.md](installation-manuelle.md)), SSH écoute encore sur le port 22 et accepte les mots de passe :

```bash
ssh sramy@192.168.1.46        # une fois, pour enregistrer l'empreinte de l'hôte
ansible-playbook site.yml --ask-vault-pass --tags common,users,hardening,ssh,firewall -e ansible_port=22 --ask-pass
ansible-playbook site.yml --ask-vault-pass
```

La première commande s'arrête au socle : le rôle `ssh` bascule sur le port 2002 et coupe l'authentification par mot de passe. La seconde, comme tous les lancements suivants, passe par le port 2002 et la clé SSH. `--ask-pass` nécessite le paquet `sshpass`.

Ensuite, faire les [étapes manuelles](#étapes-manuelles-une-seule-fois).

## Activer ou désactiver un service

Dans `group_vars/all/main.yml` :

```yaml
services_enabled:
  - monitoring
  - minecraft
  - nextcloud
```

Retirer un nom puis lancer `ansible-playbook site.yml --ask-vault-pass --tags services` arrête le service et le retire de Tailscale. **Les données sont conservées** : le remettre dans la liste le redémarre tel quel.

| Service | Accès (via Tailscale) | Données |
|---------|-----------------------|---------|
| `monitoring` | Grafana : `https://rpi2.<tailnet>.ts.net:3000` | Volumes Docker `monitoring_*` |
| `minecraft` | Serveur : `rpi2.<tailnet>.ts.net:25565` | `/srv/minecraft/data` |
| `nextcloud` | Nextcloud : `https://rpi2.<tailnet>.ts.net` · administration AIO : `https://rpi2.<tailnet>.ts.net:8443` | `/srv/nextcloud/storage` (disque de 80 Go) |

`<tailnet>` est le nom de ton réseau Tailscale (console Tailscale > DNS).

Pour ajouter un service : créer un rôle sur le modèle de `minecraft` (un `compose.yml`, des ports publiés uniquement sur `127.0.0.1`, une publication via `tailscale serve`), puis l'ajouter à `site.yml`.

## Pare-feu

### Le piège de Docker

Docker contourne les pare-feux classiques. Quand un port est publié (`-p 8080:80`), Docker ajoute ses propres règles qui redirigent le trafic vers le conteneur. Pour le noyau, ce trafic ne vise plus la machine mais la *traverse* : il passe par la chaîne `forward`, que ufw ou une configuration nftables classique (chaîne `input` seulement) ne filtrent pas. Un conteneur publié sur `0.0.0.0` est alors joignable depuis tout le réseau, pare-feu ou pas.

De plus, l'ancienne configuration commençait par `flush ruleset`, qui efface **toutes** les règles nftables de la machine, y compris celles de Docker et de Tailscale.

### Ce que fait le rôle `firewall`

Trois protections qui se recouvrent :

1. **Notre propre table nftables** (`inet host_firewall`), remplacée de façon atomique à chaque déploiement, sans toucher aux tables de Docker, Tailscale et Fail2ban. Avec nftables, un paquet doit être accepté par toutes les tables qui le voient : un refus dans la nôtre est définitif, même si Docker l'accepte dans la sienne.
   - **input** (vers la machine) : tout refusé, sauf connexions établies, boucle locale, ICMP, **interface Tailscale**, et **SSH depuis le LAN** (porte de secours).
   - **forward** (vers les conteneurs) : toute nouvelle connexion venant de `eth0` ou `wlan0` est refusée. Même un conteneur publié par erreur sur toutes les interfaces reste injoignable.
2. **Docker publie sur `127.0.0.1` par défaut** (`"ip": "127.0.0.1"` dans `/etc/docker/daemon.json`), et chaque service le précise explicitement.
3. **`systemctl stop nftables`** ne supprime plus que notre table (surcharge systemd), au lieu de tout effacer.

Qui a accès à quoi via Tailscale se règle dans les [règles d'accès de Tailscale](#qui-a-accès-à-quoi).

### Vérifier après un déploiement

Depuis le PC, sur le LAN :

```bash
nmap -p- 192.168.1.46
```

Seul le port **2002** (SSH) doit apparaître ouvert. Tout autre port signale un problème.

## Tailscale

### WireGuard ou Tailscale ?

Tailscale **utilise WireGuard** : le chiffrement est le même. La différence est tout ce qu'il automatise autour.

| | WireGuard seul | Tailscale |
|---|---|---|
| Port à ouvrir sur la box | Oui (UDP, muet sans clé) | **Aucun** : chaque appareil se connecte vers l'extérieur, Tailscale aide les appareils à se joindre directement |
| Clés | Générées et distribuées à la main | Gérées automatiquement |
| Ajouter ou retirer quelqu'un | Créer ou supprimer sa configuration | Une invitation, un clic |
| Droits par personne | À écrire dans le pare-feu | Règles d'accès dans la console |
| HTTPS pour les services | À gérer soi-même | `tailscale serve`, certificat fourni |
| Confiance | Soi seul | Tailscale coordonne les clés, sans voir le trafic, chiffré de bout en bout |

Le compte qui sert à se connecter à Tailscale donne accès au réseau : **activer la double authentification** sur ce compte.

### Mise en place (une fois)

1. Créer un compte sur tailscale.com (plan Personal, gratuit).
2. Console > **DNS** : activer **MagicDNS** et **HTTPS Certificates** (indispensable pour `tailscale serve` en HTTPS).
3. Connecter le serveur, au choix :
   - mettre une clé d'authentification dans le vault (`vault_tailscale_authkey`, console > Settings > Keys) avant de lancer `site.yml` ;
   - ou lancer `sudo tailscale up --hostname=rpi2` sur le serveur, ouvrir le lien affiché, puis relancer `site.yml` pour publier les services.
4. Console > Machines > rpi2 : **désactiver l'expiration de la clé** (sinon le serveur se déconnecte au bout de 180 jours).
5. Installer Tailscale sur son PC et son téléphone, avec le même compte.

### Qui a accès à quoi

Pour donner accès à quelqu'un : console > Machines > rpi2 > **Share**. La personne installe Tailscale avec son propre compte et ne voit que cette machine. Puis limiter ce qu'elle peut joindre dans la politique d'accès (console > Access controls). Exemple, à adapter :

```json
{
  "groups": {
    "group:famille": ["maman@example.com"],
    "group:amis": ["copain@example.com"]
  },
  "hosts": {
    "rpi2": "100.x.y.z"
  },
  "acls": [
    { "action": "accept", "src": ["autogroup:admin"], "dst": ["*:*"] },
    { "action": "accept", "src": ["group:famille"], "dst": ["rpi2:443"] },
    { "action": "accept", "src": ["group:amis"], "dst": ["rpi2:25565"] }
  ]
}
```

Remplacer `100.x.y.z` par l'adresse Tailscale de rpi2 (`tailscale ip -4`). Vérifier le comportement avec la documentation de Tailscale, notamment pour les personnes invitées par partage, et tester depuis un appareil invité.

## Monitoring

Le service `monitoring` contient :

| Composant | Rôle |
|-----------|------|
| Prometheus | Collecte les métriques, évalue les règles d'alerte, garde 30 jours (5 Go max) |
| node_exporter | Métriques de la machine (CPU, RAM, disques, température, réseau) |
| blackbox | Vérifie que Grafana, Nextcloud et Minecraft répondent |
| Alertmanager | Envoie les alertes sur Discord, et le signal de vie au témoin externe |
| Grafana | Tableau de bord « Node Exporter Full » préinstallé |

Pas de cAdvisor (métriques par conteneur) : gourmand sur une Pi. `docker stats` répond au besoin ponctuel.

Alertes propres à ce serveur, en plus des règles génériques :

- **ServiceDown** : un service activé ne répond plus depuis 5 minutes ;
- **DiskAlmostFull** : un disque, dont celui de Nextcloud, est rempli à plus de 85 % ;
- **BackupTooOld** : aucune copie hors site réussie depuis 30 h ;
- **BackupTooBig** : le dépôt de sauvegarde dépasse 90 Go (limite Google Drive : 100 Go).

Prometheus et Alertmanager n'ont pas d'interface publiée. Pour les consulter : `ssh -p 2002 -L 9090:127.0.0.1:9090 sramy@192.168.1.46`, puis `http://localhost:9090` dans le navigateur.

### Témoin externe (healthchecks.io)

Un serveur ne peut pas signaler sa propre panne. Le service gratuit healthchecks.io attend un signal régulier et prévient quand il s'arrête.

1. Créer un compte sur healthchecks.io.
2. Créer un contrôle **« rpi2 monitoring »** : période 1 minute, délai de grâce 5 minutes. Copier son URL de ping dans `vault_healthchecks_watchdog_url`.
3. Créer un contrôle **« rpi2 sauvegarde »** : période 1 jour, délai de grâce 2 heures. Copier son URL dans `vault_healthchecks_backup_url`.
4. Ajouter une intégration **Discord** (Integrations) et l'activer pour les deux contrôles.
5. Relancer `site.yml`.

Comment ça marche : une alerte `Watchdog` est toujours active dans Prometheus, et Alertmanager l'envoie chaque minute au contrôle « monitoring ». Si le signal s'arrête (serveur éteint, monitoring planté, Internet coupé), healthchecks.io prévient sur Discord. Le script de sauvegarde, lui, appelle le contrôle « sauvegarde » à chaque réussite. Rien n'entre sur le serveur : c'est lui qui appelle.

## Nextcloud

### Données plafonnées à 80 Go

Les données de Nextcloud vivent dans un fichier disque de 80 Go (`/srv/nextcloud/storage.img`), formaté et monté comme une partition sur `/srv/nextcloud/storage`. Nextcloud ne peut pas le dépasser, et l'alerte `DiskAlmostFull` prévient à 85 %.

Pourquoi 80 et pas 100 : la sauvegarde garde un historique (versions des jours et mois précédents), elle pèse donc plus que les données du jour. 20 Go de marge laissent tenir l'ensemble dans les 100 Go de Google Drive.

Pour agrandir : augmenter `nextcloud_data_size` et relancer `site.yml`. Le disque s'agrandit à chaud. Réduire n'est pas géré.

Pour répartir l'espace entre les personnes : quotas par utilisateur dans Nextcloud (Paramètres d'administration > Comptes).

### Première configuration d'AIO

1. Ouvrir `https://rpi2.<tailnet>.ts.net:8443` et noter le mot de passe affiché (dans le gestionnaire de mots de passe).
2. Domaine : saisir `rpi2.<tailnet>.ts.net`.
3. Conteneurs optionnels : désactiver ce qui n'est pas utile sur une Pi (Talk, Office, recherche plein texte).
4. Sauvegarde : emplacement `/srv/backup/nextcloud-borg`. **Noter le mot de passe de chiffrement Borg hors de la maison** : sans lui, la sauvegarde est illisible.
5. Activer la sauvegarde quotidienne à **04:00** (avant la copie hors site de 06:30) et les mises à jour automatiques.
6. Démarrer, puis se connecter à `https://rpi2.<tailnet>.ts.net`.

## Sauvegarde hors site (Google Drive)

Chaque nuit à 06:30, le rôle `backup` copie le dépôt Borg d'AIO vers Google Drive avec rclone. Le dépôt est déjà chiffré par Borg : Google ne voit que des blocs illisibles.

Configuration de rclone, une seule fois, sur le serveur :

```bash
sudo rclone config
```

1. `n` (nouveau remote), nom **`gdrive`**, type **Google Drive**.
2. Laisser client_id et client_secret vides, scope **`drive`**.
3. « Use web browser to automatically authenticate? » : **`n`** (le serveur n'a pas de navigateur). rclone affiche une commande `rclone authorize "drive" "..."` : la lancer sur le PC (rclone installé), valider dans le navigateur, et recopier le jeton obtenu dans le terminal du serveur.
4. Lancer une première copie : `sudo /usr/local/sbin/backup-offsite`.

Limites assumées (voir [stockage-cloud.md](stockage-cloud.md#décision-retenue-novembre-2026)) : 100 Go au total, pas de protection contre l'effacement au-delà de la corbeille de 30 jours, dépendance au compte Google. Le jour où ça ne suffit plus, une Storage Box Hetzner accepte directement la sauvegarde distante d'AIO.

Restaurer : récupérer le dépôt (`rclone copy gdrive:rpi2-backup/nextcloud-borg /srv/backup/nextcloud-borg`), puis utiliser la restauration de l'interface d'AIO, avec le mot de passe Borg.

## Minecraft

- Les joueurs se connectent à `rpi2.<tailnet>.ts.net:25565`, avec Tailscale installé (partage de la machine, voir plus haut). Ça fonctionne avec Minecraft Java sur PC, pas sur console.
- Console du serveur : `docker exec -it minecraft rcon-cli`.
- Tous les joueurs apparaissent avec l'adresse `127.0.0.1` (ils passent par `tailscale serve`) : bannir par IP ne sert à rien, utiliser la liste blanche (`whitelist add <pseudo>`).
- Réglages (type de serveur, version, mémoire, `server.properties`) : variables `minecraft_*` dans `roles/minecraft/defaults/main.yml`.

## Variables utiles

Chaque rôle documente ses variables dans `roles/<rôle>/defaults/main.yml`. Ce qui est propre à ce serveur est surchargé dans `group_vars/all/main.yml`.

| Variable | Effet |
|----------|-------|
| `services_enabled` | Services Docker à faire tourner |
| `nextcloud_data_size` | Taille du disque de données de Nextcloud |
| `minecraft_memory` | Mémoire Java du serveur Minecraft |
| `ssh_port` | Port de sshd |
| `firewall_ssh_sources` | Réseaux autorisés en SSH direct (hors Tailscale) |
| `firewall_external_interfaces` | Interfaces physiques, d'où aucune connexion ne peut atteindre les conteneurs |
| `backup_offsite_enabled`, `backup_rclone_remote`, `backup_rclone_path` | Sauvegarde hors site |
| `users_list` | Comptes à créer (`group_vars/all/users.yml`) |

## Historique

- **Novembre 2026** : passage à un seul serveur (rpi2) avec des services Docker activables, Tailscale pour tout accès, pare-feu réécrit pour cohabiter avec Docker et Tailscale. La surveillance mutuelle entre deux Pi et le monitoring installé hors Docker sont retirés (rôle `legacy_cleanup`).
- **Novembre 2026** : conversion des 11 playbooks d'origine en rôles, secrets dans un vault, historique git nettoyé des hash de mots de passe.

**État de validation** : syntaxe du playbook et rendu des templates vérifiés en local. Rien n'a encore été exécuté sur le serveur : faire le premier passage avec `--check --diff`, en gardant une session SSH ouverte à côté.
