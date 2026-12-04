# Utiliser le dépôt

## Vue d'ensemble

```
Internet ── Freebox ── LAN 192.168.1.0/24 ── rpi2
                                              ├─ pare-feu : tout fermé sauf
                                              │    · Tailscale (interface tailscale0)
                                              │    · SSH 22 depuis le LAN (secours)  
                                              ├─ Tailscale ── tailscale serve ──┐
                                              └─ Docker (tout sur 127.0.0.1) ◀──┘
                                                   monitoring · minecraft · nextcloud
```

- **Rien n'est exposé sur Internet** : aucune redirection de port sur la Freebox, pas de Cloudflare Tunnel. Une ouverture exceptionnelle se fait à la main et ne doit jamais entrer dans ce dépôt.
- **Tout passe par Tailscale**, y compris depuis la maison.
- **Les conteneurs n'écoutent que sur `127.0.0.1`.** `tailscale serve` les rend accessibles sur le réseau Tailscale, avec un certificat HTTPS valide.

L'architecture complète (services, pare-feu, sauvegardes, et pourquoi ces choix) est décrite dans [architecture-actuelle.md](architecture-actuelle.md). Ce document-ci explique comment l'installer et l'utiliser.

## Poste de contrôle : travailler directement dans WSL

Ansible ne tourne pas sous Windows : il lui faut un poste Linux, ici WSL. Le dépôt est **cloné dans le système de fichiers de WSL**, jamais lancé depuis `/mnt/c` :

- Ansible **ignore** un `ansible.cfg` situé dans un dossier accessible en écriture à tous, ce qui est le cas de tout ce qui se trouve sous `/mnt/c`.
- Les permissions Unix (clés SSH, fichier de secrets) y sont respectées, et les accès disque sont plus rapides.

### Les deux copies du dépôt, et comment elles se parlent

```
Windows (OneDrive)  ── git push ──▶  GitHub  ── git pull ──▶  WSL (~/raspberry-server-config)
on y modifie le dépôt                                          on y lance Ansible
                                                               + secrets.yml (jamais dans git)
```

On peut aussi tout modifier directement dans WSL (VS Code avec l'extension WSL, `code .`) : il n'y a alors plus besoin de la copie Windows.

### Installation du poste, une seule fois

Dans un terminal WSL (Ubuntu) :

```bash
# 1. Outils
sudo apt update
sudo apt install -y git pipx
pipx ensurepath                      # puis fermer et rouvrir le terminal
pipx install --include-deps ansible

# 2. Le dépôt
cd ~
git clone https://github.com/AxelChouraki/raspberry-server-config.git
cd ~/raspberry-server-config
ansible-galaxy collection install -r requirements.yml

# 3. Les secrets (absents de git) : créer le fichier depuis le modèle,
#    puis remplacer les valeurs d'exemple (voir « Secrets » plus bas)
cp secrets.example.yml group_vars/all/secrets.yml
chmod 600 group_vars/all/secrets.yml
nano group_vars/all/secrets.yml

# 4. Agent SSH : la passphrase de la clé n'est demandée qu'une fois par
#    démarrage de WSL, au lieu d'à chaque connexion d'Ansible
sudo apt install -y keychain
echo 'eval "$(keychain --eval --quiet id_rsa)"' >> ~/.bashrc
#    puis fermer et rouvrir le terminal : il demande la passphrase une fois

# 5. Vérifier la connexion (la clé SSH de WSL doit être autorisée sur la Pi)
ssh sramy@192.168.1.3 exit
ansible all -m ping
```

Une fois `secrets.yml` rempli, **en garder une copie dans le gestionnaire de mots de passe** : il n'existe nulle part ailleurs.

Sans l'agent SSH, Ansible peut échouer avec `Timeout waiting for privilege escalation prompt` : il rouvre parfois une connexion en cours de route, SSH demande alors la passphrase de la clé, et Ansible, qui attend la question de `sudo`, abandonne.

### À chaque modification

```bash
# Côté Windows, après avoir modifié le dépôt : commit et push (ou via Claude Code)
# Côté WSL :
cd ~/raspberry-server-config
git pull
ansible-playbook site.yml --check --diff   # voir ce qui va changer
ansible-playbook site.yml                  # appliquer
```

`git pull` ne touche jamais à `secrets.yml` : il est ignoré par git.

## Secrets

Les secrets vivent dans `group_vars/all/secrets.yml`, **non chiffré** mais **ignoré par git** : il ne quitte jamais WSL (sauf la copie de sauvegarde dans le gestionnaire de mots de passe). Pas de chiffrement avec `ansible-vault` : ces secrets ont peu de valeur (un webhook Discord, des URL de ping), et un mot de passe de plus à chaque lancement n'apporterait rien.

```bash
cp secrets.example.yml group_vars/all/secrets.yml
chmod 600 group_vars/all/secrets.yml             # lisible par toi seul
nano group_vars/all/secrets.yml                  # renseigner les vraies valeurs (et pour modifier ensuite)
```

| Secret | Obligatoire | Usage | Où le trouver |
|--------|-------------|-------|---------------|
| `discord_webhook_critical_url` | Oui* | Alertes critiques du serveur (salon `rpi-critical-alerting`) | Discord > paramètres du salon > Intégrations > Webhooks > copier l'URL (ou en créer un) |
| `discord_webhook_warning_url` | Oui* | Avertissements du serveur (salon `rpi-warning-alerting`) | Idem, dans l'autre salon |
| `discord_webhook_url` | Non* | Alertes du serveur si les deux précédents sont absents ; du projet bourse si `bourse_discord_webhook_url` est absent | Idem |
| `bourse_discord_webhook_url` | Non | Alertes du projet bourse, dans leur propre salon ([bourse.md](bourse.md)) | Idem |
| `healthchecks_watchdog_url` | Non | Témoin externe du monitoring | healthchecks.io, page du contrôle « rpi2 monitoring » |
| `backup_healthchecks_url` | Non | Témoin externe de la sauvegarde | healthchecks.io, page du contrôle « rpi2 sauvegarde » |
| `tailscale_authkey` | Non | Connexion automatique à Tailscale ; sinon `sudo tailscale up` à la main | Console Tailscale > Settings > Keys |

Ce qui n'est **pas** dans `secrets.yml` :

- **Le mot de passe de `sramy`** : choisi dans Raspberry Pi Imager à l'installation. Il sert pour `sudo` (Ansible le demande à chaque lancement : « BECOME password ») et pour une connexion locale avec écran et clavier. SSH, lui, n'accepte que la clé.
- **La passphrase de ta clé SSH** : elle protège la clé privée sur ton PC et n'est jamais envoyée au serveur.
- **Le mot de passe de Grafana** : au premier accès, `admin` / `admin`, et Grafana impose d'en choisir un nouveau.

## Lancer

```bash
ansible all -m ping                                        # test de connexion
ansible-playbook site.yml                 # tout
ansible-playbook site.yml --check --diff  # simulation
ansible-playbook site.yml --tags services # seulement les services Docker
ansible-playbook site.yml --tags firewall
```

Le mot de passe sudo est demandé à chaque lancement (`become_ask_pass` dans `ansible.cfg`).

Tags : `common`, `ssh`, `firewall`, `tailscale`, `docker`, `services`, `monitoring`, `minecraft`, `nextcloud`, `backup`.

### Premier déploiement sur une machine vierge

Après l'[installation à neuf](installation-manuelle.md#installer-rpi2-à-neuf) et la première connexion SSH (qui enregistre l'empreinte de la Pi), depuis WSL, dans le dépôt :

```bash
ansible-playbook site.yml --check --diff   # simulation
ansible-playbook site.yml                  # pour de vrai
```

Ansible demande le « **BECOME password** » : le mot de passe de `sramy` choisi dans Imager (pour `sudo`).

En simulation, Docker et Tailscale ne sont pas encore installés : les étapes qui en dépendent peuvent échouer, c'est normal. Regarder surtout le pare-feu et SSH.

Le déploiement met aussi tout le système à jour. Redémarrer la Pi ensuite : `ssh sramy@192.168.1.3 sudo reboot`. Les lancements suivants signalent quand un redémarrage est conseillé.

### Ordre de mise en place

1. **Console Tailscale** : MagicDNS et certificats HTTPS ([détails](#mise-en-place-une-fois)).
2. **healthchecks.io** : créer les deux contrôles et l'intégration Discord ([détails](#témoin-externe-healthchecksio)).
3. **Secrets** : créer `group_vars/all/secrets.yml` avec le webhook Discord et les deux URL de ping ([détails](#secrets)).
4. **Installer rpi2 à neuf** : [procédure](installation-manuelle.md#installer-rpi2-à-neuf).
5. **Déployer depuis WSL** : [premier déploiement](#premier-déploiement-sur-une-machine-vierge). Il installe Tailscale, Docker et les services, mais ne peut pas encore les publier sur Tailscale.
6. **Connecter rpi2 à Tailscale** (si `tailscale_authkey` n'est pas renseignée) : sur la Pi, `sudo tailscale up --hostname=rpi2`, ouvrir le lien affiché et valider ; dans la console Tailscale, désactiver l'expiration de la clé de rpi2. Puis, depuis WSL, publier les services : `ansible-playbook site.yml --tags tailscale,services`.
7. **Nextcloud AIO** : [première configuration](#première-configuration-daio).
8. **rclone** : [connexion à Google Drive](#sauvegarde-hors-site-google-drive).
9. **Vérifier** : `nmap -p- 192.168.1.3` depuis le PC ne montre que le port 22.

## Activer ou désactiver un service

Dans `group_vars/all/main.yml` :

```yaml
services_enabled:
  - monitoring
  - minecraft
  - nextcloud
```

Retirer un nom puis lancer `ansible-playbook site.yml --tags services` arrête le service et le retire de Tailscale. **Les données sont conservées** : le remettre dans la liste le redémarre tel quel.

| Service | Accès (via Tailscale) | Données |
|---------|-----------------------|---------|
| `monitoring` | Grafana : `https://rpi2.<tailnet>.ts.net:3000` | Volumes Docker `monitoring_*` |
| `minecraft` | Serveur : `rpi2.<tailnet>.ts.net:25565` | `/srv/minecraft/data` |
| `nextcloud` | Nextcloud : `https://rpi2.<tailnet>.ts.net` · administration AIO : `https://rpi2.<tailnet>.ts.net:8443` | `/srv/nextcloud/storage` (disque de 80 Go) |

`<tailnet>` est le nom de ton réseau Tailscale (console Tailscale > DNS).

Pour ajouter un service : créer un rôle sur le modèle de `minecraft` (un `compose.yml`, des ports publiés uniquement sur `127.0.0.1`, une publication via `tailscale serve`), puis l'ajouter à `site.yml`.

## SSH et chiffrement

- **Connexion par clé uniquement**, clés **Ed25519**. La liste `ssh_authorized_keys` (dans `group_vars/all/main.yml`) est **exclusive** : une clé qui n'y est pas est retirée de la Pi au déploiement. Toujours y garder la clé du poste qui déploie.
- **Échange de clés post-quantique** : `mlkem768x25519-sha256` (ML-KEM, standard du NIST) en premier, puis `sntrup761x25519` pour les clients plus anciens (OpenSSH de WSL et de Windows). Une conversation SSH enregistrée aujourd'hui ne pourra pas être déchiffrée par un futur ordinateur quantique.
- **Clé d'hôte** de la Pi : Ed25519 uniquement.
- **Sauvegardes** : Borg chiffre en AES-256 (symétrique), sans RSA ni courbe elliptique ; un ordinateur quantique n'y change rien en pratique. Le point faible est le mot de passe Borg : le garder hors de la Pi.

### Remplacer une clé SSH

1. Sur le PC (PowerShell), créer la clé, avec une passphrase :
   ```powershell
   ssh-keygen -t ed25519 -C "sramy@<nom-du-pc>"
   ```
2. La copier dans WSL (qui utilise la même clé) :
   ```bash
   cp /mnt/c/Users/sramy/.ssh/id_ed25519 /mnt/c/Users/sramy/.ssh/id_ed25519.pub ~/.ssh/ && chmod 600 ~/.ssh/id_ed25519
   ```
3. **Ajouter** sa ligne (`cat ~/.ssh/id_ed25519.pub`) à `ssh_authorized_keys`, **sans retirer l'ancienne**, puis commit, push, `git pull` et `ansible-playbook site.yml --tags ssh`.
4. Vérifier que la nouvelle clé suffit :
   ```bash
   ssh -i ~/.ssh/id_ed25519 -o IdentitiesOnly=yes sramy@rpi2 exit
   ```
5. Seulement ensuite, retirer l'ancienne clé de la liste et redéployer `--tags ssh` : elle est supprimée de la Pi. Supprimer aussi l'ancienne clé privée du PC et de WSL.

## Pare-feu

### Le piège de Docker

Docker contourne les pare-feux classiques. Quand un port est publié (`-p 8080:80`), Docker ajoute ses propres règles qui redirigent le trafic vers le conteneur. Pour le noyau, ce trafic ne vise plus la machine mais la *traverse* : il passe par la chaîne `forward`, que ufw ou une configuration nftables classique (chaîne `input` seulement) ne filtrent pas. Un conteneur publié sur `0.0.0.0` est alors joignable depuis tout le réseau, pare-feu ou pas.

De plus, l'ancienne configuration commençait par `flush ruleset`, qui efface **toutes** les règles nftables de la machine, y compris celles de Docker et de Tailscale.

### Ce que fait le rôle `firewall`

Quatre protections qui se recouvrent :

1. **Notre propre table nftables** (`inet host_firewall`), remplacée de façon atomique à chaque déploiement, sans toucher aux tables de Docker et de Tailscale. Avec nftables, un paquet doit être accepté par toutes les tables qui le voient : un refus dans la nôtre est définitif, même si Docker l'accepte dans la sienne.
   - **input** (vers la machine) : tout refusé, sauf connexions établies, boucle locale, ICMP, **interface Tailscale**, **SSH depuis le LAN** (porte de secours), et les **conteneurs vers le relais de `tailscale serve`** (voir ci-dessous).
   - **prerouting** (relais des conteneurs) : Nextcloud et Talk contactent leur propre adresse `rpi2.<tailnet>.ts.net` depuis leur conteneur. Or `tailscale serve` n'accepte que les connexions arrivant par l'interface `tailscale0`, et celles d'un conteneur arrivent par son interface Docker : elles étaient refusées, et la création d'une conversation Talk échouait. Le pare-feu redirige donc ces connexions (port 443) vers le port local 8444, où un relais systemd (`tailscale-container-proxy`, rôle `tailscale`) les transmet à `tailscaled` depuis la machine elle-même. Le chiffrement reste de bout en bout avec le certificat Tailscale. Test, sur la Pi : `sudo docker exec nextcloud-aio-nextcloud curl -sS -o /dev/null -w "%{http_code}\n" https://rpi2.<tailnet>.ts.net/` doit répondre `200` ou `302`.
   - **forward** (trafic qui traverse la machine, vers et depuis les conteneurs) : toute nouvelle connexion venant de `eth0` ou `wlan0` est refusée. Même un conteneur publié par erreur sur toutes les interfaces reste injoignable. Le reste est accepté : les conteneurs doivent pouvoir sortir vers Internet (mises à jour, téléchargements). Les accès aux services, eux, ne passent pas par cette chaîne : `tailscale serve` les contacte sur `127.0.0.1`, depuis la machine elle-même.
   - **output** et **forward** (vers le LAN) : ni le serveur ni ses conteneurs ne peuvent **ouvrir** de connexion vers le LAN, en IPv4 comme en IPv6. Un conteneur compromis ne peut donc pas rebondir vers le PC ou rpi1. Les réponses aux connexions venues du LAN (SSH, Ansible) passent toujours. Les réseaux du LAN sont **détectés à chaque déploiement** dans la table de routage (`192.168.1.0/24`, le préfixe IPv6 donné par la Freebox, `fe80::/64`) : rien à renseigner. Exceptions : les serveurs DNS, le DHCP et le ping de la Freebox (sonde du monitoring), l'ICMPv6 (indispensable à IPv6), et Tailscale, qui parle en direct aux machines du tailnet présentes sur le LAN (UDP, port source 41641).
4. **mDNS désactivé** : Avahi (les noms en `.local`) est arrêté par le rôle `common`. Il annonçait la machine sur le LAN sans servir à rien ici : les noms viennent de Tailscale.
2. **Docker publie sur `127.0.0.1` par défaut** (`"ip": "127.0.0.1"` dans `/etc/docker/daemon.json`), et chaque service le précise explicitement.
3. **`systemctl stop nftables`** ne supprime plus que notre table (surcharge systemd), au lieu de tout effacer.

Qui a accès à quoi via Tailscale se règle dans les [règles d'accès de Tailscale](#qui-a-accès-à-quoi).

### Vérifier après un déploiement

Depuis le PC, sur le LAN :

```bash
nmap -p- 192.168.1.3
```

Seul le port **22** (SSH) doit apparaître ouvert. Tout autre port signale un problème.

Puis, sur la Pi, vérifier que le LAN est fermé en sortie mais qu'Internet répond :

```bash
curl -m 5 http://192.168.1.254     # doit échouer (« Connection refused »)
curl -sI https://debian.org | head -1   # doit répondre
```

### Si un service doit contacter le LAN

Par exemple une sauvegarde vers rpi1 : le plus simple est de passer par Tailscale (adresse `rpi1` ou `100.x.y.z`), qui n'est pas bloqué. En dernier recours, `firewall_lan_block: false` lève tout le blocage.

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
   - mettre une clé d'authentification dans `secrets.yml` (`tailscale_authkey`, console > Settings > Keys) avant de lancer `site.yml` ;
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
| blackbox | Vérifie que Grafana, Nextcloud et Minecraft répondent ; ping de la box et d'Internet, temps de réponse DNS |
| Alertmanager | Envoie les alertes sur Discord, et le signal de vie au témoin externe |
| Grafana | Tableaux de bord « Santé du serveur », « Réseau », « Services » et « Node Exporter Full » |

S'y ajoutent des scripts lancés par des minuteurs systemd, qui écrivent leurs mesures dans `/var/lib/node_exporter/textfile` (lu par node_exporter) puis s'arrêtent : rien ne tourne entre deux relevés.

| Script | Fréquence | Mesures |
|--------|-----------|---------|
| `hardware-metrics` | 5 min | SSD (smartctl), ralentissement de la Pi |
| `services-metrics` | 2 min | Tailscale, Nextcloud, Freebox (voir plus bas) |
| `backup-offsite` | chaque nuit | Sauvegarde : résultat, durée, taille, espace libre sur Google Drive |
| `site.yml` | à chaque déploiement | Date et tags du déploiement (annotations de Grafana) |

Pas de cAdvisor (métriques par conteneur) : gourmand sur une Pi. `docker stats` répond au besoin ponctuel.

Alertes propres à ce serveur, en plus des règles génériques :

- **ServiceDown** : un service activé ne répond plus depuis 5 minutes ;
- **DiskAlmostFull** : un disque, dont celui de Nextcloud, est rempli à plus de 85 % ;
- **BackupTooOld** : aucune copie hors site réussie depuis 30 h ;
- **BackupTooBig** : le dépôt de sauvegarde dépasse 90 Go (limite Google Drive : 100 Go) ;
- **BackupOffsiteFailed** : la dernière copie hors site a échoué ;
- **GoogleDriveAlmostFull** : moins de 5 Go libres sur Google Drive (partagé avec Gmail et Photos) ;
- **BoxUnreachable**, **InternetDown**, **DnsFailing** : la box, Internet ou un DNS ne répond plus (envoyées au retour de la connexion : Discord est injoignable pendant la coupure) ;
- **TailscaleDown** : le serveur n'est plus connecté à Tailscale ;
- **ServicesMetricsFailing** : un relevé de `services-metrics` échoue ;
- **MinecraftLagging** : Minecraft tombe sous 18 ticks par seconde (le jeu saccade).

Minecraft, allumé et éteint à la main, ne déclenche ni **ServiceDown** ni « cible injoignable » (label `on_demand="true"` dans Prometheus).

Prometheus et Alertmanager n'ont pas d'interface publiée. Pour les consulter : `ssh -L 9090:127.0.0.1:9090 sramy@192.168.1.3`, puis `http://localhost:9090` dans le navigateur.

### Alertes Discord

Les alertes arrivent dans **deux salons**, selon leur gravité :

| Salon | Webhook | Alertes |
|-------|---------|---------|
| `rpi-critical-alerting` | `discord_webhook_critical_url` | `critical` : service tombé, SSD en danger, sauvegarde trop vieille, disque plein... À garder avec les notifications. |
| `rpi-warning-alerting` | `discord_webhook_warning_url` | `warning` et `info` : chaleur, charge, avertissements. Peut être mis en sourdine et consulté de temps en temps. |

Mise en place : créer un serveur Discord dédié aux alertes, les deux salons, un webhook par salon (paramètres du salon > Intégrations > Webhooks), mettre les URL dans `secrets.yml`, puis `ansible-playbook site.yml --tags monitoring`. Pour un autre projet, ajouter un salon et son propre webhook.

Sur healthchecks.io, faire pointer l'intégration Discord vers `rpi-critical-alerting` : quand elle parle, c'est que la Pi entière ou la sauvegarde est tombée.

Une alerte est renvoyée toutes les 3 h tant qu'elle dure, et un message « résolu » part quand elle s'arrête.

### Tableaux de bord

- **Santé du serveur** : la vue d'ensemble (alertes en cours, services Linux en échec, minuteurs, disponibilité des services, santé du monitoring, matériel). Fichier `roles/monitoring/files/dashboards/sante-serveur.json`, copié tel quel. Une modification faite dans Grafana est possible mais **écrasée au déploiement suivant** : pour la garder, l'exporter (Partager > Exporter > JSON) et remplacer le fichier du dépôt.
- **Réseau** : connexion Internet (latence, coupures sur 24 h, disponibilité sur 30 jours, DNS), Freebox (débits, trafic de la maison, températures, appareils du réseau local) et Tailscale (appareils en ligne, connexion directe ou par relais).
- **Services** : sauvegarde hors site (dernière copie, durée, espace Google Drive), Nextcloud (fichiers, utilisateurs actifs, disque) et Minecraft (joueurs, TPS, mémoire).
- **Node Exporter Full** : le détail de la machine, téléchargé depuis grafana.com (`monitoring_grafana_dashboards`). Sa section « Systemd » est remplie depuis l'activation du collecteur systemd.

Les trois premiers sont dans `roles/monitoring/files/dashboards/`. Des liens en haut de chacun permettent de passer de l'un à l'autre.

**Déploiements** : chaque `ansible-playbook site.yml` réussi laisse un trait violet vertical sur les graphes de ces trois tableaux de bord (survoler le trait affiche les tags utilisés). Pratique pour voir si un changement a fait monter la mémoire ou la température. C'est automatique : `site.yml` écrit la date du déploiement dans une métrique, que Grafana affiche.

### Santé du SSD et chaleur de la Pi

Toutes les 5 minutes, le script `/usr/local/sbin/hardware-metrics` (minuteur `hardware-metrics.timer`) relève l'état du SSD avec `smartctl` (usure, alerte critique, erreurs, température, volume écrit) et le ralentissement de la Pi avec `vcgencmd get_throttled`. node_exporter les transmet à Prometheus ; les alertes `Ssd*` et `Rpi*` partent sur Discord. Seuils : `monitoring_ssd_wear_warning_percent` (80) et `monitoring_ssd_temperature_warning_celsius` (80).

Pour voir les mesures à la main, sur la Pi :

```bash
sudo /usr/local/sbin/hardware-metrics /var/lib/node_exporter/textfile && cat /var/lib/node_exporter/textfile/hardware.prom
sudo smartctl -a /dev/nvme0      # rapport complet du SSD
```

Dans Grafana : menu **Explore**, puis taper par exemple `smart_nvme_percentage_used` ou `rpi_throttled`.

### Tailscale, Nextcloud et Freebox

Toutes les 2 minutes, le script `/usr/local/sbin/services-metrics` (minuteur `services-metrics.timer`) relève :

- **Tailscale** (`tailscale status`) : connexion du serveur, appareils du tailnet en ligne, connexion directe ou par relais ;
- **Nextcloud** (application *serverinfo*, intégrée) : version, fichiers, utilisateurs actifs, partages, mises à jour d'applications. Ansible crée un jeton d'accès sur la Pi (`/etc/services-metrics/nextcloud-token`) et le déclare à Nextcloud : rien à faire ;
- **Freebox** (API locale de Freebox OS) : état et débits de la ligne, trafic, températures, appareils du réseau local. **Une autorisation à donner une seule fois**, ci-dessous.

Chaque source a son fichier (`tailscale.prom`, `nextcloud.prom`, `freebox.prom`) : une source en panne n'empêche pas les autres. Configuration : `/etc/services-metrics/config.json`, écrite par Ansible. Pour désactiver une source : `monitoring_tailscale_metrics`, `monitoring_nextcloud_metrics` ou `monitoring_freebox_metrics` à `false`.

**Autoriser l'accès à la Freebox** (une fois, après le premier déploiement) :

1. Être à côté de la Freebox (Freebox Server).
2. Sur la Pi :
   ```bash
   sudo services-metrics --freebox-register
   ```
3. Valider la demande « Monitoring rpi2 » **sur la Freebox** dans les 3 minutes : sur l'écran du Freebox Server (flèche droite puis OK), ou dans l'application Freebox Connect pour les modèles sans écran. Le terminal affiche « Accès accordé ».
4. Depuis WSL, redéployer pour activer le relevé : `ansible-playbook site.yml --tags monitoring`.
5. Vérifier sur la Pi :
   ```bash
   sudo systemctl start services-metrics.service && cat /var/lib/node_exporter/textfile/freebox.prom
   ```

Le jeton est enregistré dans `/etc/services-metrics/freebox-token` (lisible par root seul). L'application apparaît dans Freebox OS (Paramètres de la Freebox > Gestion des accès > Applications), d'où elle peut être révoquée. Elle n'a besoin d'aucune permission particulière : la liste des appareils du réseau local peut toutefois en demander une selon le modèle ; si elle manque dans Grafana, cocher les permissions de l'application à cet endroit. Le dialogue passe par `mafreebox.freebox.fr`, une adresse publique interceptée par la box : le blocage du LAN par le pare-feu ne le gêne pas.

En cas de problème : `sudo journalctl -u services-metrics -n 20`.

### Témoin externe (healthchecks.io)

Un serveur ne peut pas signaler sa propre panne. Le service gratuit healthchecks.io attend un signal régulier et prévient quand il s'arrête.

1. Créer un compte sur healthchecks.io.
2. Créer un contrôle **« rpi2 monitoring »** : planning *Simple*, période **1 heure**, délai de grâce **1 heure** (une panne est signalée au plus tard 2 h après). La période doit correspondre à `monitoring_watchdog_interval` (1 h par défaut). Copier son URL de ping (`https://hc-ping.com/<uuid>`) dans `healthchecks_watchdog_url` (`secrets.yml`).
3. Créer un contrôle **« rpi2 sauvegarde »** : planning *Cron*, expression `30 6 * * *`, fuseau `Europe/Paris`, délai de grâce **4 heures** (la première copie, complète, peut être longue). Copier son URL dans `backup_healthchecks_url`.
4. Ajouter une intégration **Discord** (Integrations) et l'activer pour les deux contrôles.
5. Relancer `site.yml`.

Un contrôle neuf n'alerte pas tant qu'il n'a pas reçu son premier signal : on peut le créer avant le déploiement sans fausse alerte.

Comment ça marche : une alerte `Watchdog` est toujours active dans Prometheus, et Alertmanager l'envoie toutes les heures au contrôle « monitoring ». Si le signal s'arrête (serveur éteint, monitoring planté, Internet coupé), healthchecks.io prévient sur Discord. Le script de sauvegarde, lui, appelle le contrôle « sauvegarde » à chaque réussite. Rien n'entre sur le serveur : c'est lui qui appelle.

## Nextcloud

### Données plafonnées à 80 Go

Les données de Nextcloud vivent dans un fichier disque de 80 Go (`/srv/nextcloud/storage.img`), formaté et monté comme une partition sur `/srv/nextcloud/storage`. Nextcloud ne peut pas le dépasser, et l'alerte `DiskAlmostFull` prévient à 85 %.

Pourquoi 80 et pas 100 : la sauvegarde garde un historique (versions des jours et mois précédents), elle pèse donc plus que les données du jour. 20 Go de marge laissent tenir l'ensemble dans les 100 Go de Google Drive.

Pour agrandir : augmenter `nextcloud_data_size` et relancer `site.yml`. Le disque s'agrandit à chaud. Réduire n'est pas géré.

Pour répartir l'espace entre les personnes : quotas par utilisateur dans Nextcloud (Paramètres d'administration > Comptes).

### Première configuration d'AIO

Depuis le PC, **connecté à Tailscale** (l'icône Tailscale de Windows doit indiquer « Connected »). Le tailnet est `mudpuppy-bicolor`, donc les adresses sont `https://rpi2.mudpuppy-bicolor.ts.net:8443` (administration AIO) et `https://rpi2.mudpuppy-bicolor.ts.net` (Nextcloud).

Trois mots de passe sont donnés en route : les ranger au fur et à mesure dans le gestionnaire de mots de passe.

| N° | Mot de passe | Sert à |
|----|--------------|--------|
| 1 | Phrase de passe d'AIO | Se connecter à l'administration AIO (port 8443) |
| 2 | Compte `admin` de Nextcloud | Administrer Nextcloud |
| 3 | Chiffrement Borg | Lire les sauvegardes : **sans lui, elles sont perdues** |

1. Ouvrir `https://rpi2.<tailnet>.ts.net:8443`. AIO affiche une **phrase de passe** (plusieurs mots, **mot de passe n° 1**) : la ranger, puis cliquer sur le bouton de connexion et la saisir.
   - Si la page de connexion s'affiche directement sans avoir montré la phrase de passe, la lire sur la Pi :
     ```bash
     sudo docker exec nextcloud-aio-mastercontainer grep password /mnt/docker-aio-config/data/configuration.json
     ```
   - Juste après la connexion, AIO peut redémarrer pour se mettre à jour : la page affiche alors une **erreur 502**. Attendre une minute et recharger.
2. Domaine : saisir `rpi2.<tailnet>.ts.net` (sans `https://`), puis valider.
3. Conteneurs optionnels : cocher **Imaginary** (aperçus des photos, léger) et **Talk**, décocher le reste. Chaque option est un conteneur qui tourne en permanence et occupe de la mémoire même inutilisé. Office et Whiteboard ne sont pas retenus ; Office, en plus, devrait joindre Nextcloud par son adresse Tailscale depuis la Pi, ce qui n'est pas vérifié. La recherche plein texte et l'antivirus sont trop lourds pour une Pi. Pour Talk, la messagerie fonctionne ; les appels audio et vidéo ne sont pas encore testés à travers Tailscale.
4. Fuseau horaire : `Europe/Paris`.
5. **Download and start containers** : 10 à 20 minutes au premier lancement. AIO affiche ensuite le **mot de passe du compte `admin`** de Nextcloud (**n° 2**) : le ranger.
6. Section **Backup and restore** : emplacement `/srv/backup/nextcloud-borg`, valider, puis **Create backup**. AIO affiche le **mot de passe de chiffrement Borg** (**n° 3**) : le ranger dans le gestionnaire de mots de passe. Sans lui, la sauvegarde est illisible.
7. Section **Daily backup and automatic updates** : heure **04:00** (avant la copie hors site de 06:30), cocher les mises à jour automatiques. Pendant la sauvegarde, Nextcloud est arrêté quelques minutes.
8. Se connecter à `https://rpi2.<tailnet>.ts.net` avec `admin`, puis créer son compte personnel (menu en haut à droite > Comptes) pour l'usage quotidien.

Si un conteneur reste en erreur dans AIO, sur la Pi :

```bash
sudo docker ps -a --format "table {{.Names}}\t{{.Status}}"      # état des conteneurs
sudo docker logs --tail 50 nextcloud-aio-mastercontainer          # messages d'AIO
```

### Revenir dans l'interface AIO plus tard

Une fois Nextcloud démarré, AIO bloque la connexion directe par la phrase de passe (« The direct login is blocked since Nextcloud is running »). Pour y entrer :

1. Se connecter à Nextcloud avec le compte `admin`.
2. Menu en haut à droite > **Paramètres d'administration** > section **Nextcloud All-in-One** (colonne de gauche) > bouton d'ouverture de l'interface AIO.

En dernier recours, sur la Pi, `sudo docker stop nextcloud-aio-apache` débloque la connexion directe (Nextcloud est alors coupé jusqu'au redémarrage des conteneurs depuis AIO).

### Connecter le client Nextcloud du PC

Le PC doit être connecté à Tailscale : sans lui, le client ne synchronise pas (il reprend tout seul au retour de Tailscale).

Pour remplacer un ancien compte (ancien serveur) dans le client Nextcloud pour Windows :

1. **Sauver ce qui compte** : copier hors du dossier `Nextcloud` (par exemple dans `Bureau\ancien-nextcloud`) les fichiers à garder. Ceux marqués d'un **nuage** dans l'explorateur sont des fichiers virtuels : leur contenu n'est pas sur le PC, il était sur l'ancien serveur. Ne pas copier `.sync_*.db` ni `.nextcloudsync.log` (fichiers internes du client).
2. Client Nextcloud (icône près de l'horloge) > nom du compte > **Supprimer le compte**. Les fichiers locaux ne sont pas effacés.
3. **Ajouter un compte** : serveur `https://rpi2.<tailnet>.ts.net`, puis se connecter dans le navigateur avec son **compte personnel** (pas `admin`).
4. Dossier local : choisir un dossier **vide** (par exemple `C:\Users\<nom>\Nextcloud`, après avoir vidé l'ancien). Cocher **fichiers virtuels** pour ne télécharger un fichier qu'à son ouverture.
5. Copier les fichiers sauvés à l'étape 1 dans ce dossier : ils partent vers le serveur.

## Sauvegarde hors site (Google Drive)

Chaque nuit à 06:30, le rôle `backup` copie le dépôt Borg d'AIO vers Google Drive avec rclone. Le dépôt est déjà chiffré par Borg : Google ne voit que des blocs illisibles.

Configuration de rclone, une seule fois. Il faut deux terminaux : un sur la Pi, un PowerShell sur le PC (la Pi n'a pas de navigateur pour se connecter à Google).

1. **Sur le PC** (PowerShell), installer rclone, puis fermer et rouvrir PowerShell :

   ```powershell
   winget install Rclone.Rclone
   ```

2. **Sur la Pi**, lancer la configuration (avec `sudo` : la sauvegarde tourne en root, la configuration va dans `/root/.config/rclone/`) :

   ```bash
   sudo rclone config
   ```

   Répondre aux questions dans l'ordre :

   | Question | Réponse |
   |----------|---------|
   | `n/s/q>` | `n` (nouveau remote) |
   | `name>` | `gdrive` |
   | `Storage>` | `drive` (Google Drive) |
   | `client_id>` et `client_secret>` | Entrée (vide) |
   | `scope>` | `drive.file` : rclone ne voit que les fichiers qu'il a créés, pas le reste du Drive |
   | `service_account_file>` | Entrée (vide) |
   | `Edit advanced config?` | `n` |
   | `Use web browser to automatically authenticate?` | `n` |

   rclone affiche alors une commande `rclone authorize "drive" "..."`.

3. **Sur le PC**, copier cette commande en entier dans PowerShell et la lancer. Le navigateur s'ouvre : choisir son compte Google et autoriser. PowerShell affiche un long jeton entre deux lignes `--->` et `<---` : le copier.

4. **Sur la Pi**, coller le jeton à la question `config_token>`, puis :

   | Question | Réponse |
   |----------|---------|
   | `Configure this as a Shared Drive?` | `n` |
   | `Keep this "gdrive" remote?` | `y` |
   | `n/s/q>` | `q` (quitter) |

5. **Sur la Pi**, vérifier l'accès, puis lancer une première copie :

   ```bash
   sudo rclone lsd gdrive:                        # ne doit pas afficher d'erreur
   sudo systemctl start backup-offsite.service    # première copie (attend la fin)
   sudo journalctl -u backup-offsite.service -n 20
   ```

   La copie arrive dans le dossier `rpi2-backup/nextcloud-borg` du Google Drive. Le contrôle « rpi2 sauvegarde » de healthchecks.io passe au vert.

Limites assumées (voir [stockage-cloud.md](stockage-cloud.md#décision-retenue-novembre-2026)) : 100 Go au total, pas de protection contre l'effacement au-delà de la corbeille de 30 jours, dépendance au compte Google. Le jour où ça ne suffit plus, une Storage Box Hetzner accepte directement la sauvegarde distante d'AIO.

Restaurer : récupérer le dépôt (`rclone copy gdrive:rpi2-backup/nextcloud-borg /srv/backup/nextcloud-borg`), puis utiliser la restauration de l'interface d'AIO, avec le mot de passe Borg.

## Minecraft

- Les joueurs se connectent à `rpi2.<tailnet>.ts.net:25565`, avec Tailscale installé (partage de la machine, voir plus haut). Ça fonctionne avec Minecraft Java sur PC, pas sur console.
- **Allumer / éteindre** le serveur, sur la Pi (ou depuis le PC avec `ssh -t sramy@rpi2 sudo docker stop minecraft`) :
  ```bash
  sudo docker stop minecraft     # éteindre (libère environ 2 Go de mémoire)
  sudo docker start minecraft    # rallumer (prêt en une trentaine de secondes)
  ```
  Éteint, il le reste après un redémarrage de la Pi et après un déploiement Ansible (qui ne le rallume que si sa configuration a changé). Il ne déclenche pas d'alerte : il est dans `monitoring_services_on_demand`. Pour le retirer complètement (conteneur et publication Tailscale), l'enlever de `services_enabled`.
- Console du serveur : `docker exec -it minecraft rcon-cli`.
- **Métriques** (tableau de bord « Services ») : le plugin [PrometheusExporter](https://github.com/sladkoff/minecraft-prometheus-exporter) est téléchargé par l'image au démarrage (`minecraft_metrics`, variable `PLUGINS`) et publie joueurs, TPS et mémoire sur `127.0.0.1:9940`. Comme le `.jar` de Paper, il n'a pas besoin d'être sauvegardé : il est retéléchargé s'il manque. Il fonctionne avec Paper, Spigot et dérivés, pas avec un serveur Vanilla. Pour en ajouter d'autres : `minecraft_plugins` (liste d'URL).
- Tous les joueurs apparaissent avec l'adresse `127.0.0.1` (ils passent par `tailscale serve`) : bannir par IP ne sert à rien, utiliser la liste blanche (`whitelist add <pseudo>`).
- Réglages (type de serveur, version, mémoire, `server.properties`) : variables `minecraft_*` dans `roles/minecraft/defaults/main.yml` et `group_vars/all/main.yml` (Paper par défaut).

**Reprendre un serveur existant** (dossier zippé) : le conteneur utilise `/srv/minecraft/data` comme dossier du serveur. Le monde, les plugins et `server.properties` qui s'y trouvent sont repris tels quels ; seul le `.jar` de Paper est téléchargé par l'image, qui choisit aussi la bonne version de Java.

1. Dans `group_vars/all/main.yml`, mettre `minecraft_version` à la version exacte du monde (ex. `"1.21.1"`), sinon le monde serait mis à jour vers la dernière version, sans retour possible. Commit, push, et `git pull` dans WSL.
2. **Sur le PC** (PowerShell), envoyer l'archive dans le dossier personnel de la Pi :
   ```powershell
   scp C:\chemin\vers\serveur.zip sramy@rpi2:~/
   ```
3. **Sur la Pi**, regarder comment l'archive est rangée :
   ```bash
   unzip -l ~/serveur.zip | head -20
   ```
   Si les fichiers (`world/`, `server.properties`...) sont dans un sous-dossier, en tenir compte à l'étape 5.
4. **Sur la Pi**, arrêter le serveur et mettre de côté le dossier actuel (le monde créé au premier déploiement) :
   ```bash
   cd /srv/minecraft && sudo docker compose stop
   sudo mv /srv/minecraft/data /srv/minecraft/data.avant-import
   sudo mkdir /srv/minecraft/data
   ```
5. **Sur la Pi**, décompresser et rendre les fichiers au compte du serveur (uid 1000) :
   ```bash
   sudo unzip ~/serveur.zip -d /srv/minecraft/data
   sudo chown -R 1000:1000 /srv/minecraft/data
   ls /srv/minecraft/data     # doit montrer world/, server.properties... directement
   ```
   Si l'archive avait un sous-dossier, déplacer son contenu dans `data/` (`sudo mv /srv/minecraft/data/<sous-dossier>/* /srv/minecraft/data/`).
6. **Depuis WSL**, appliquer la version et redémarrer le serveur :
   ```bash
   ansible-playbook site.yml --tags minecraft
   ```
7. **Sur la Pi**, suivre le démarrage (`Done` = prêt, Ctrl+C pour quitter) :
   ```bash
   sudo docker logs -f minecraft
   ```
   Se connecter en jeu. Si tout va bien, supprimer `/srv/minecraft/data.avant-import` et `~/serveur.zip`.

**Sauvegarde** : le monde Minecraft n'est **dans aucune sauvegarde automatique** (celle d'AIO ne couvre que Nextcloud). Pour l'instant, le faire à la main : zipper `/srv/minecraft/data`, de préférence serveur arrêté.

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
| `firewall_lan_block` | Interdire au serveur d'ouvrir des connexions vers le LAN (réseaux détectés automatiquement) |
| `firewall_lan_blocked` | Réseaux à bloquer en plus de ceux détectés |
| `backup_offsite_enabled`, `backup_rclone_remote`, `backup_rclone_path` | Sauvegarde hors site |
| `ssh_authorized_keys` | Clés publiques autorisées à se connecter en SSH |
| `monitoring_internet_ping_targets`, `monitoring_internet_dns_servers` | Serveurs publics sondés (ping, DNS) ; la box est ajoutée automatiquement |
| `monitoring_tailscale_metrics`, `monitoring_nextcloud_metrics`, `monitoring_freebox_metrics` | Relevés du script `services-metrics` |
| `minecraft_metrics`, `minecraft_plugins` | Plugin de métriques et plugins supplémentaires de Minecraft |

## Historique

- **Novembre 2026** : passage à un seul serveur (rpi2) avec des services Docker activables, Tailscale pour tout accès, pare-feu réécrit pour cohabiter avec Docker et Tailscale. Réinstallation à neuf de rpi2. Dépôt réduit à 9 rôles (retrait de `users`, `hardening`, `logwatch`, Fail2ban), un seul compte, SSH sur le port 22.
- **Novembre 2026** : conversion des 11 playbooks d'origine en rôles, secrets dans un vault, historique git nettoyé des hash de mots de passe.

**État de validation** : syntaxe du playbook et rendu des templates vérifiés en local. Rien n'a encore été exécuté sur le serveur : faire le premier passage avec `--check --diff`, en gardant une session SSH ouverte à côté.
