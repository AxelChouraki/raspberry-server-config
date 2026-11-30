# Installation manuelle

Ce qui se fait à la main, avant Ansible : installer Raspberry Pi OS sur le SSD. Tout le reste (SSH, pare-feu, Tailscale, Docker, services, sauvegarde) est automatisé : voir [ansible.md](ansible.md). Les notes d'origine sont dans [archive/manual_config.txt](archive/manual_config.txt).

## Installer rpi2 à neuf

Cette procédure **efface tout le SSD**. Avant de commencer, mettre de côté ce qu'on veut garder (le dossier du serveur Minecraft, par exemple).

### Disposition du disque

Une seule partition système sur tout le SSD (plus la petite partition de démarrage que crée Raspberry Pi OS). `/srv`, où vivent les services, est un simple dossier.

Pourquoi pas une partition séparée pour `/srv` : il faudrait réduire la partition système depuis un autre support après la première installation, une manipulation délicate. Les risques qu'elle couvrirait sont déjà maîtrisés :

- les données de Nextcloud sont dans un disque de 80 Go à taille fixe, elles ne peuvent pas remplir le SSD ;
- Prometheus est limité à 5 Go, et les journaux Docker à 30 Mo par conteneur ;
- une alerte prévient dès qu'un disque dépasse 85 %.

Si un jour une partition séparée devient utile, il faudra la créer et la monter sur `/srv` avant le premier déploiement.

### Principe

Une carte SD **temporaire** avec Raspberry Pi OS *avec bureau* sert à lancer Raspberry Pi Imager sur la Pi, qui écrit le système du serveur sur le SSD. La carte est retirée ensuite : au quotidien, la Pi démarre sur le SSD.

L'installation réseau du Pi 5 (Imager téléchargé par la Pi elle-même) a été essayée sans succès : elle ne se lance que si rien n'est démarrable, et même ainsi elle n'a pas démarré ici.

Ce qui reste à la main se limite à ce qu'Ansible ne peut pas faire : écrire le système sur le SSD, et la première connexion SSH.

### 1. Écrire le système sur le SSD

1. Sur le PC, avec **Raspberry Pi Imager** : écrire **Raspberry Pi OS (64-bit)**, version **avec bureau**, sur la carte SD. Aucun réglage particulier nécessaire.
2. Brancher sur rpi2 : **écran, clavier, souris, câble Ethernet** et la carte SD. Allumer : la Pi démarre sur la carte (elle passe avant le SSD dans l'ordre de démarrage d'usine).
3. Ouvrir un terminal et vérifier que le SSD est vu : `lsblk` doit afficher `nvme0n1` (environ 931 Go).

   S'il n'apparaît pas, c'est que le port PCIe n'est pas activé : une carte SD fraîchement écrite ne l'active pas pour un adaptateur NVMe non officiel. L'activer puis redémarrer :

   ```bash
   echo "dtparam=pciex1" | sudo tee -a /boot/firmware/config.txt
   sudo reboot
   ```

   Si `lsblk` ne le montre toujours pas, éteindre, débrancher l'alimentation et vérifier que la nappe est bien enfoncée des deux côtés (contacts dans le bon sens).
4. Lancer **Raspberry Pi Imager** (menu Accessoires) :
   - Appareil : **Raspberry Pi 5**
   - Système : **Raspberry Pi OS (other) > Raspberry Pi OS Lite (64-bit)**
   - Stockage : le **SSD NVMe** (environ 1 To : vérifier la taille, ne pas choisir la carte SD)
5. À la question « personnaliser les réglages », choisir **Modifier les réglages** :
   - **Général** :
     - nom d'hôte : `rpi2` ;
     - nom d'utilisateur : `sramy` ;
     - mot de passe : un mot de passe solide, rangé dans le gestionnaire de mots de passe. **C'est le mot de passe sudo** qu'Ansible demande à chaque lancement ;
     - Wi-Fi : **ne pas configurer** (Ethernet uniquement) ;
     - fuseau horaire `Europe/Paris`, clavier `fr`.
   - **Services** : activer SSH avec **« Utiliser un mot de passe pour l'authentification »**. La clé publique du PC sera envoyée depuis WSL à l'étape 2, et le premier déploiement Ansible coupera ensuite la connexion par mot de passe.
6. Écrire. Tout le SSD est effacé.
7. Éteindre (`sudo poweroff`), **retirer la carte SD**, rallumer. La Pi démarre sur le SSD. Le premier démarrage agrandit la partition système à tout le SSD et applique les réglages ; il peut redémarrer une fois. Compter quelques minutes.

La Pi reçoit l'adresse **192.168.1.3** grâce au bail DHCP fixe de la Freebox, lié à sa carte réseau. Sinon, la retrouver avec `sudo nmap -p 22 192.168.1.0/24` et corriger le bail sur la Freebox.

### 2. Première connexion depuis WSL

**Le principe.** Ansible se connecte à la Pi en SSH avec une clé, jamais avec un mot de passe. Or la Pi neuve ne connaît encore aucune clé : elle accepte seulement le mot de passe choisi dans Imager. On utilise donc ce mot de passe **une seule fois** pour déposer sur la Pi la clé publique de WSL (`ssh-copy-id`). Cette commande ne désactive rien : le mot de passe marche toujours après. C'est le premier déploiement Ansible, plus tard, qui coupe la connexion par mot de passe.

Dans un terminal WSL :

1. Oublier l'empreinte de l'ancienne installation (elle change à chaque installation ; sinon SSH refuse la connexion en croyant à une usurpation) :

   ```bash
   ssh-keygen -R 192.168.1.3
   ```

2. Afficher la clé publique de WSL :

   ```bash
   cat ~/.ssh/id_*.pub
   ```

   WSL a normalement déjà une clé (celle qui finit par `sramy@DESKTOP-3BOSF8C`, déjà listée dans `ssh_authorized_keys` de `group_vars/all/main.yml`). Si la commande ne trouve aucun fichier, voir « Si WSL n'a pas de clé » plus bas.

3. Déposer cette clé sur la Pi. Répondre `yes` à la question sur l'empreinte, puis taper le mot de passe de sramy choisi dans Imager :

   ```bash
   ssh-copy-id sramy@192.168.1.3
   ```

4. Vérifier que la connexion se fait maintenant **sans** demander de mot de passe :

   ```bash
   ssh sramy@192.168.1.3 exit
   ```

**Si WSL n'a pas de clé** (nouveau PC, WSL réinstallé) : en créer une avec `ssh-keygen -t ed25519` (Entrée à chaque question), puis faire les étapes 3 et 4. Ajouter aussi son contenu (`cat ~/.ssh/id_ed25519.pub`) à `ssh_authorized_keys` dans `group_vars/all/main.yml`. Sinon, Ansible ne la garderait pas dans la liste des clés autorisées.

Ensuite : [premier déploiement avec Ansible](ansible.md#premier-déploiement-sur-une-machine-vierge). C'est lui qui **coupe la connexion SSH par mot de passe** (seules les clés de `ssh_authorized_keys` restent acceptées) et qui met tout le système à jour. Redémarrer la Pi après (`ssh sramy@192.168.1.3 sudo reboot`), puis vérifier que le mot de passe est bien refusé :

```bash
ssh -o PubkeyAuthentication=no sramy@192.168.1.3
```

La réponse attendue est `Permission denied (publickey)`. Le mot de passe de sramy ne sert plus alors qu'à `sudo`.

### En cas de panne du serveur

Pas de système de secours : si le SSD ne démarre plus, on refait cette installation (carte SD temporaire) puis un déploiement Ansible. **Le SSD est alors effacé**, d'où l'importance des sauvegardes : Nextcloud est copié chaque nuit sur Google Drive ; le dossier Minecraft (`/srv/minecraft/data`) se sauvegarde à part (archive zip).

## Vérifier le durcissement SSH

```bash
ssh-audit 192.168.1.3
```

À lancer depuis WSL. Les algorithmes déployés par le rôle `ssh` suivent ses recommandations.

## SSD en PCIe Gen 3 (non appliqué)

Le port PCIe de la Pi 5 fonctionne en Gen 2 (environ 450 Mo/s) ; `dtparam=pciex1_gen=3` dans `/boot/firmware/config.txt` le passe en Gen 3 (environ 900 Mo/s), sans certification officielle.

Pour voir ce que le SSD supporte et la vitesse actuelle :

```bash
sudo lspci -vv | grep -E "Non-Volatile|LnkCap:|LnkSta:"
```

Sur la ligne du SSD (« Non-Volatile memory controller ») : `LnkCap` donne la vitesse maximale du SSD (8GT/s = Gen 3, 16GT/s = Gen 4), `LnkSta` la vitesse utilisée (5GT/s = Gen 2).

Non appliqué : les services sont utilisés à travers le réseau (1 Gb/s, soit environ 110 Mo/s au mieux), déjà bien en dessous des 450 Mo/s du Gen 2. Le gain serait invisible, pour un peu plus de chaleur avec un refroidissement passif.

## Refroidissement

Refroidissement passif pour l'instant. La Pi 5 ralentit d'elle-même vers 80-85 °C. Surveiller la température dans Grafana (tableau « Node Exporter Full ») ; l'alerte `HostPhysicalComponentTooHot` prévient en cas de surchauffe. Pour savoir si la Pi a déjà ralenti :

```bash
vcgencmd measure_temp
vcgencmd get_throttled    # 0x0 = jamais ralentie
```

Si elle ralentit sous charge (Minecraft notamment), le ventilateur officiel (« Active Cooler », quelques euros) règle le problème.
