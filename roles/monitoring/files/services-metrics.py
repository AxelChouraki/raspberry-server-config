#!/usr/bin/env python3
"""Métriques de Tailscale, Nextcloud et de la Freebox pour node_exporter.

Géré par Ansible (rôle monitoring). Lancé toutes les 2 minutes par
services-metrics.timer. Chaque source écrit son propre fichier
(<dossier>/<source>.prom) ; si elle échoue, son fichier ne contient plus que
services_metrics_success{collector="<source>"} 0 (pas de valeurs périmées).

Usage :
  services-metrics /var/lib/node_exporter/textfile   # relevé
  services-metrics --freebox-register                 # une seule fois : autoriser l'accès à la Freebox

Configuration : /etc/services-metrics/config.json (écrit par Ansible).
"""

import hashlib
import hmac
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime

CONFIG_PATH = "/etc/services-metrics/config.json"
TIMEOUT = 20


# --- Outils -------------------------------------------------------------------

def esc(value):
    """Valeur de label Prometheus : antislash, guillemets et retours échappés."""
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def labels(**kw):
    if not kw:
        return ""
    return "{" + ",".join(f'{k}="{esc(v)}"' for k, v in kw.items()) + "}"


class Metrics:
    """Accumule les lignes d'un fichier .prom (HELP/TYPE une seule fois)."""

    def __init__(self):
        self.lines = []
        self.seen = set()

    def add(self, metric, value, help_text, kind="gauge", /, **lbl):
        if value is None:
            return
        if metric not in self.seen:
            self.seen.add(metric)
            self.lines.append(f"# HELP {metric} {help_text}")
            self.lines.append(f"# TYPE {metric} {kind}")
        value = float(value)
        text = str(int(value)) if value.is_integer() else repr(value)
        self.lines.append(f"{metric}{labels(**lbl)} {text}")


def write_prom(outdir, name, lines):
    """Écriture atomique : node_exporter ne lit jamais un fichier à moitié écrit."""
    fd, tmp = tempfile.mkstemp(dir=outdir, prefix=f".{name}.")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.chmod(tmp, 0o644)
    os.replace(tmp, os.path.join(outdir, f"{name}.prom"))


def http_json(url, data=None, headers=None):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers=headers or {})
    if body is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return json.load(resp)


def parse_time(value):
    """Date RFC 3339 de Go (nanosecondes possibles) -> secondes Unix, ou None."""
    if not value or value.startswith("0001-"):
        return None
    value = value.replace("Z", "+00:00")
    if "." in value:
        head, rest = value.split(".", 1)
        frac = "".join(c for c in rest if c.isdigit())
        tz = rest[len(frac):]
        value = f"{head}.{frac[:6]}{tz}"
    try:
        return datetime.fromisoformat(value).timestamp()
    except ValueError:
        return None


# --- Tailscale ----------------------------------------------------------------

def collect_tailscale(m, _conf):
    out = subprocess.run(["tailscale", "status", "--json"], capture_output=True,
                         text=True, timeout=TIMEOUT)
    status = json.loads(out.stdout)
    m.add("tailscale_up", status.get("BackendState") == "Running",
          "1 si la machine est connectée au réseau Tailscale.")
    m.add("tailscale_health_warnings", len(status.get("Health") or []),
          "Nombre d'avertissements de santé signalés par Tailscale.")
    now = time.time()
    for peer in (status.get("Peer") or {}).values():
        name = (peer.get("DNSName") or "").split(".")[0] or peer.get("HostName", "?")
        lbl = {"name": name, "os": peer.get("OS", "")}
        online = bool(peer.get("Online"))
        m.add("tailscale_peer_online", online, "1 si l'appareil est en ligne sur le tailnet.", **lbl)
        seen = now if online else parse_time(peer.get("LastSeen"))
        m.add("tailscale_peer_last_seen_timestamp_seconds", seen,
              "Dernière fois que l'appareil a été vu en ligne.", name=name)
        if peer.get("Active"):
            # Connexion directe (adresse connue) ou via un relais DERP, plus lent.
            m.add("tailscale_peer_direct", bool(peer.get("CurAddr")),
                  "1 si la connexion active avec l'appareil est directe, 0 si elle passe par un relais.",
                  name=name)
        m.add("tailscale_peer_received_bytes_total", peer.get("RxBytes", 0),
              "Octets reçus de l'appareil.", "counter", name=name)
        m.add("tailscale_peer_sent_bytes_total", peer.get("TxBytes", 0),
              "Octets envoyés à l'appareil.", "counter", name=name)


# --- Nextcloud (application serverinfo) ---------------------------------------

def collect_nextcloud(m, conf):
    host = conf.get("host")
    if not host:
        out = subprocess.run(["tailscale", "status", "--json"], capture_output=True,
                             text=True, timeout=TIMEOUT)
        host = json.loads(out.stdout)["Self"]["DNSName"].rstrip(".")
    url = (conf["url"].rstrip("/")
           + "/ocs/v2.php/apps/serverinfo/api/v1/info?format=json&skipApps=false&skipUpdate=false")
    data = http_json(url, headers={"NC-Token": conf["token"], "Host": host,
                                   "OCS-APIRequest": "true"})["ocs"]["data"]
    nc = data.get("nextcloud", {})
    system = nc.get("system", {})
    storage = nc.get("storage", {})
    shares = nc.get("shares", {})
    m.add("nextcloud_info", 1, "Version de Nextcloud.", version=system.get("version", "?"))
    m.add("nextcloud_users_total", storage.get("num_users"), "Comptes utilisateur.")
    m.add("nextcloud_files_total", storage.get("num_files"), "Fichiers stockés.")
    m.add("nextcloud_storages_total", storage.get("num_storages"), "Espaces de stockage.")
    for period, key in (("5m", "last5minutes"), ("1h", "last1hour"), ("24h", "last24hours")):
        m.add("nextcloud_active_users", data.get("activeUsers", {}).get(key),
              "Utilisateurs actifs sur la période.", period=period)
    for kind, key in (("user", "num_shares_user"), ("group", "num_shares_groups"),
                      ("link", "num_shares_link"), ("federated", "num_fed_shares_sent")):
        m.add("nextcloud_shares", shares.get(key), "Partages par type.", type=kind)
    apps = system.get("apps") or {}
    m.add("nextcloud_apps_installed", apps.get("num_installed"), "Applications installées.")
    m.add("nextcloud_apps_updates_available", apps.get("num_updates_available"),
          "Mises à jour d'applications disponibles.")
    db = (data.get("server") or {}).get("database") or {}
    m.add("nextcloud_database_size_bytes", db.get("size"), "Taille de la base de données.")


# --- Freebox (API locale de Freebox OS) ----------------------------------------

def freebox_base(conf):
    info = http_json(conf["url"].rstrip("/") + "/api_version")
    major = str(info["api_version"]).split(".")[0]
    return f"{conf['url'].rstrip('/')}{info.get('api_base_url', '/api/')}v{major}", info


def freebox_session(base, conf, app_token):
    challenge = http_json(f"{base}/login/")["result"]["challenge"]
    password = hmac.new(app_token.encode(), challenge.encode(), hashlib.sha1).hexdigest()
    res = http_json(f"{base}/login/session/", {"app_id": conf["app_id"], "password": password})
    return {"X-Fbx-App-Auth": res["result"]["session_token"]}


def fbx_get(base, path, auth):
    """Résultat d'un appel, ou None si refusé ou indisponible sur ce modèle."""
    try:
        res = http_json(f"{base}/{path}", headers=auth)
    except OSError:
        return None
    return res.get("result") if res.get("success") else None


def collect_freebox(m, conf):
    with open(conf["token_file"]) as f:
        app_token = f.read().strip()
    base, info = freebox_base(conf)
    auth = freebox_session(base, conf, app_token)
    try:
        m.add("freebox_info", 1, "Modèle et version de l'API de la Freebox.",
              model=info.get("box_model_name") or info.get("device_type", "?"),
              api_version=info.get("api_version", "?"))

        conn = fbx_get(base, "connection/", auth) or {}
        m.add("freebox_connection_up", conn.get("state") == "up",
              "1 si la connexion Internet de la Freebox est établie.",
              media=conn.get("media", "?"), type=conn.get("type", "?"))
        m.add("freebox_connection_received_bytes_total", conn.get("bytes_down"),
              "Octets reçus d'Internet depuis la dernière connexion.", "counter")
        m.add("freebox_connection_sent_bytes_total", conn.get("bytes_up"),
              "Octets envoyés vers Internet depuis la dernière connexion.", "counter")
        m.add("freebox_connection_rate_bytes", conn.get("rate_down"),
              "Débit instantané (octets/s).", direction="down")
        m.add("freebox_connection_rate_bytes", conn.get("rate_up"),
              "Débit instantané (octets/s).", direction="up")
        m.add("freebox_connection_bandwidth_bits", conn.get("bandwidth_down"),
              "Débit maximal de la ligne (bits/s).", direction="down")
        m.add("freebox_connection_bandwidth_bits", conn.get("bandwidth_up"),
              "Débit maximal de la ligne (bits/s).", direction="up")

        if conn.get("media") == "ftth":
            ftth = fbx_get(base, "connection/ftth/", auth) or {}
            m.add("freebox_ftth_signal", ftth.get("sfp_has_signal"), "1 si la fibre reçoit un signal.")
            if ftth.get("sfp_has_power_report"):
                m.add("freebox_ftth_power_dbm", ftth.get("sfp_pwr_rx", 0) / 100,
                      "Puissance optique (dBm).", direction="rx")
                m.add("freebox_ftth_power_dbm", ftth.get("sfp_pwr_tx", 0) / 100,
                      "Puissance optique (dBm).", direction="tx")
        elif conn.get("media") == "xdsl":
            xdsl = fbx_get(base, "connection/xdsl/", auth) or {}
            for direction in ("down", "up"):
                stats = xdsl.get(direction) or {}
                m.add("freebox_xdsl_rate_kbits", stats.get("rate"), "Débit synchronisé (kbit/s).",
                      direction=direction)
                m.add("freebox_xdsl_snr_db", (stats.get("snr_10") or 0) / 10,
                      "Marge de bruit (dB).", direction=direction)
                m.add("freebox_xdsl_attenuation_db", (stats.get("attn_10") or 0) / 10,
                      "Atténuation (dB).", direction=direction)
                m.add("freebox_xdsl_crc_errors_total", stats.get("crc"), "Erreurs CRC.", "counter",
                      direction=direction)

        system = fbx_get(base, "system/", auth) or {}
        m.add("freebox_uptime_seconds", system.get("uptime_val"), "Temps depuis le démarrage de la Freebox.")
        if system.get("firmware_version"):
            m.add("freebox_firmware_info", 1, "Version du micrologiciel.",
                  version=system["firmware_version"])
        # Anciens modèles : champs temp_* et fan_rpm ; récents : listes sensors et fans.
        for key, value in system.items():
            if key.startswith("temp_") and isinstance(value, (int, float)):
                m.add("freebox_temperature_celsius", value, "Température (°C).", sensor=key[5:])
        for sensor in system.get("sensors") or []:
            m.add("freebox_temperature_celsius", sensor.get("value"), "Température (°C).",
                  sensor=sensor.get("name") or sensor.get("id", "?"))
        if isinstance(system.get("fan_rpm"), (int, float)):
            m.add("freebox_fan_rpm", system["fan_rpm"], "Vitesse du ventilateur.", fan="fan")
        for fan in system.get("fans") or []:
            m.add("freebox_fan_rpm", fan.get("value"), "Vitesse du ventilateur.",
                  fan=fan.get("name") or fan.get("id", "?"))

        hosts = fbx_get(base, "lan/browser/pub/", auth)
        if hosts is not None:
            m.add("freebox_lan_hosts_active", sum(1 for h in hosts if h.get("active")),
                  "Appareils actifs sur le réseau local.")
            for h in hosts:
                if not h.get("persistent") and not h.get("active"):
                    continue
                lbl = {"name": h.get("primary_name") or h.get("id", "?"),
                       "type": h.get("host_type", "other")}
                m.add("freebox_lan_host_active", bool(h.get("active")),
                      "1 si l'appareil est actif sur le réseau local.", **lbl)
                m.add("freebox_lan_host_last_activity_timestamp_seconds", h.get("last_activity"),
                      "Dernière activité de l'appareil.", **lbl)
    finally:
        try:
            http_json(f"{base}/login/logout/", {}, auth)
        except OSError:
            pass


def freebox_register(conf):
    """Demande un jeton d'application : à valider sur la Freebox elle-même."""
    base, _ = freebox_base(conf)
    res = http_json(f"{base}/login/authorize/", {
        "app_id": conf["app_id"], "app_name": "Monitoring rpi2",
        "app_version": "1.0", "device_name": os.uname().nodename,
    })["result"]
    print("Valide la demande sur la Freebox : écran du Freebox Server (flèche droite puis OK),")
    print("ou application Freebox Connect pour les modèles sans écran. 3 minutes maximum...")
    for _ in range(90):
        status = http_json(f"{base}/login/authorize/{res['track_id']}")["result"]["status"]
        if status != "pending":
            break
        time.sleep(2)
    if status != "granted":
        sys.exit(f"Accès non accordé (état : {status}). Relancer la commande.")
    os.makedirs(os.path.dirname(conf["token_file"]), mode=0o700, exist_ok=True)
    fd = os.open(conf["token_file"], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(res["app_token"] + "\n")
    print(f"Accès accordé : jeton enregistré dans {conf['token_file']}.")


# --- Programme principal --------------------------------------------------------

COLLECTORS = {
    "tailscale": collect_tailscale,
    "nextcloud": collect_nextcloud,
    "freebox": collect_freebox,
}


def main():
    with open(CONFIG_PATH) as f:
        config = json.load(f)
    if sys.argv[1:] == ["--freebox-register"]:
        freebox_register(config["freebox"])
        return
    outdir = sys.argv[1]
    for name, collect in COLLECTORS.items():
        path = os.path.join(outdir, f"{name}.prom")
        if name not in config.get("collectors", []):
            if os.path.exists(path):
                os.remove(path)
            continue
        m = Metrics()
        start = time.time()
        try:
            collect(m, config.get(name, {}))
            ok = 1
        except Exception as exc:  # une source en panne ne bloque pas les autres
            print(f"{name} : {exc!r}", file=sys.stderr)
            m = Metrics()
            ok = 0
        m.add("services_metrics_success", ok, "1 si la source a pu être relevée.", collector=name)
        m.add("services_metrics_duration_seconds", round(time.time() - start, 3),
              "Durée du relevé.", collector=name)
        write_prom(outdir, name, m.lines)


if __name__ == "__main__":
    main()
