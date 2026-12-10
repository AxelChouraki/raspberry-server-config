# Projet bourse

Le service `bourse` déploie le dépôt privé [stock-market-analyzer](https://github.com/AxelChouraki/stock-market-analyzer) : l'outillage d'une expérience de bourse (journal de trades saisi dans Grafana, cours, P&L, alertes Discord, actualités). Sa documentation propre est dans ce dépôt-là (`docs/technique/exploitation.md`, ADR-030).

## Ce qui tourne

| Élément | Où | Accès |
|---------|----|-------|
| Dépôt, `.env`, sauvegardes | `/srv/bourse` (sauvegardes dans `/srv/bourse/backups`) | SSH |
| `bourse-postgres-1` | Base du projet, volume Docker `bourse_pgdata` | `127.0.0.1:5433` (tunnel SSH depuis le PC) |
| `bourse-worker-1` | Jobs planifiés : cours, actualités, forums, calculs, sauvegarde | — |
| `bourse-api-1` | API des formulaires de saisie | `127.0.0.1:8000`, publiée par `tailscale serve` : `https://rpi2.<tailnet>.ts.net:8000` |
| Grafana (monitoring) | Dossier *Bourse* : dashboards, formulaires (plugin Business Forms), alertes Discord | `https://rpi2.<tailnet>.ts.net:3000` |

Le projet n'a **pas** son propre Grafana sur la Pi : le rôle `monitoring` charge ses fichiers (source de données Postgres en lecture seule, dashboards, règles d'alerte, point de contact et politique Discord). Il n'utilise pas non plus le Postgres de Nextcloud AIO : il a le sien.

Tarif Fortuneo pris en compte dans les calculs : `bourse_tarif` (défaut `progress`, celui du compte-titres).

Mémoire plafonnée : worker 2 Go (modèle de sentiment, ~1 Go en pointe), API et Postgres 512 Mo. Image Docker d'environ 2 Go (PyTorch CPU).

## Mise en place (une fois)

1. **Secrets** : dans `group_vars/all/secrets.yml` (modèle : `secrets.example.yml`) :
   ```bash
   openssl rand -hex 24      # deux fois : bourse_postgres_password, bourse_grafana_db_password
   ```
   puis `bourse_discord_webhook_url` : le webhook d'un salon Discord dédié aux alertes du projet (Discord > paramètres du salon > *Intégrations* > *Webhooks* > *Nouveau webhook* > *Copier l'URL* ; vide : le salon de `discord_webhook_url`),
   et, facultatif, `bourse_eodhd_api_key` (clé gratuite EODHD). Ces mots de passe sont fixés au premier démarrage de la base : ne plus les changer ensuite sans suivre la doc du projet.
2. **Activer** : `bourse` dans `services_enabled` (`group_vars/all/main.yml`, déjà fait).
3. **Premier lancement**, depuis WSL :
   ```bash
   ansible-playbook site.yml --tags bourse,monitoring
   ```
   (`bourse` déploie le projet, `monitoring` le branche dans Grafana ; `--tags services` repasserait aussi sur Nextcloud et Minecraft.)
   Il s'arrête volontairement à la récupération du dépôt et affiche une **clé de déploiement** (créée sur la Pi, `/root/.ssh/bourse_deploy`). L'ajouter sur GitHub : dépôt *stock-market-analyzer* > *Settings* > *Deploy keys* > *Add deploy key*, coller la clé, **sans** cocher *Allow write access*.
4. **Relancer** la même commande. Le premier build de l'image prend une dizaine de minutes sur la Pi (PyTorch). Le worker applique les migrations et lance la collecte du soir dès son démarrage.
5. **Données initiales**, une seule fois :
   ```bash
   ssh sramy@rpi2
   cd /srv/bourse
   sudo docker compose exec worker bourse prices history    # 10 ans de cours, ~2 min
   sudo docker compose exec worker bourse sentiment score   # télécharge le modèle (~440 Mo)
   ```
6. **Reprendre le journal du PC** (s'il contient déjà des saisies) : sur le PC, `uv run bourse journal export -o journal.yaml` ; le copier sur la Pi (`scp journal.yaml sramy@rpi2:/tmp/`), puis
   `sudo docker compose cp /tmp/journal.yaml worker:/tmp/journal.yaml` et `sudo docker compose exec worker bourse journal load-yaml /tmp/journal.yaml --oui`.

## Vérifier

- Grafana > *Connections* > *Data sources* > *Bourse* : « Save & test » OK.
- Dossier *Bourse* : les dashboards ; *Saisie* affiche ses formulaires et un calcul (Calculateur de stop) répond.
- *Alerting* > *Alert rules* : « Contrôle du plan » et « Job sans succès récent » à l'état *Normal*.
- Dashboard *Santé* du dossier *Bourse* : les jobs du worker réussissent.
- Prometheus : la sonde `service="bourse"` répond (sinon, alerte `ServiceDown` sur Discord).

## Mettre à jour

Après un `git push` du dépôt bourse :

```bash
git pull && ansible-playbook site.yml --tags bourse,monitoring      # ou --tags bourse si grafana/provisioning/ n'a pas changé
```

Le `git pull` met à jour ce dépôt-ci (rôles Ansible) ; le rôle fait ensuite celui du dépôt bourse, reconstruit l'image si le code a changé (le worker applique les migrations à son démarrage) et recharge les fichiers de Grafana. Les dashboards seuls sont relus par Grafana chaque minute.

## Depuis le PC

La base n'écoute que sur la Pi. Pour la consulter (DBeaver) ou y lancer la CLI du PC (backtests) :

```bash
ssh -N -L 5433:127.0.0.1:5433 sramy@rpi2     # tunnel, à laisser ouvert
```

puis `127.0.0.1:5433`, base `bourse`, utilisateur `grafana_reader` (lecture seule) ou `bourse`.

## Sauvegardes

Le worker écrit chaque nuit `base_<date>.dump` et `journal_<date>.yaml` dans `/srv/bourse/backups` (30 jours), sur le même SSD : contre une erreur de saisie, pas contre une panne du disque. Pas de copie hors site : choix assumé pour ce petit projet.

## Désactiver

Retirer `bourse` de `services_enabled` puis `ansible-playbook site.yml --tags bourse,monitoring` : conteneurs arrêtés, API retirée de Tailscale, fichiers retirés de Grafana. La base (volume `bourse_pgdata`), le dépôt et les sauvegardes sont conservés.
