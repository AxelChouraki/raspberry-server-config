#!/usr/bin/env python3
"""Métriques matérielles pour node_exporter (collecteur textfile).

Géré par Ansible (rôle monitoring). Lancé toutes les 5 minutes par
hardware-metrics.timer. Écrit <dossier>/hardware.prom :

- santé des disques NVMe (smartctl) : usure, alerte critique, réserve,
  erreurs, température, volume écrit ;
- ralentissement de la Raspberry Pi (vcgencmd get_throttled) : sous-tension,
  fréquence limitée, ralentissement thermique.

Usage : hardware-metrics.py /var/lib/node_exporter/textfile
"""

import json
import os
import subprocess
import sys
import tempfile

# Bits de `vcgencmd get_throttled` : (bit « maintenant », bit « depuis le
# démarrage », nom de la métrique).
THROTTLE_FLAGS = [
    (0, 16, "under_voltage"),       # alimentation trop faible
    (1, 17, "freq_capped"),         # fréquence du processeur plafonnée
    (2, 18, "throttled"),           # processeur ralenti
    (3, 19, "soft_temp_limit"),     # limite thermique douce atteinte (~80 °C)
]


def run(cmd):
    """Lance une commande ; renvoie sa sortie, ou None si elle est absente."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None


def nvme_metrics():
    lines = []
    scan = run(["smartctl", "--scan", "--json"])
    if not scan:
        return lines
    for dev in json.loads(scan).get("devices", []):
        if dev.get("type") != "nvme":
            continue
        out = run(["smartctl", "--all", "--json", dev["name"]])
        if not out:
            continue
        data = json.loads(out)
        log = data.get("nvme_smart_health_information_log")
        if not log:
            continue
        name = os.path.basename(dev["name"])
        model = data.get("model_name", "inconnu").replace('"', "")
        lbl = f'device="{name}"'
        passed = 1 if data.get("smart_status", {}).get("passed") else 0
        lines += [
            f'smart_device_info{{{lbl},model="{model}"}} 1',
            f"smart_device_passed{{{lbl}}} {passed}",
            f"smart_nvme_critical_warning{{{lbl}}} {log.get('critical_warning', 0)}",
            f"smart_nvme_percentage_used{{{lbl}}} {log.get('percentage_used', 0)}",
            f"smart_nvme_available_spare_percent{{{lbl}}} {log.get('available_spare', 100)}",
            f"smart_nvme_available_spare_threshold_percent{{{lbl}}} {log.get('available_spare_threshold', 0)}",
            f"smart_nvme_media_errors_total{{{lbl}}} {log.get('media_errors', 0)}",
            f"smart_nvme_temperature_celsius{{{lbl}}} {log.get('temperature', 0)}",
            # Une « unité » NVMe vaut 1000 blocs de 512 octets.
            f"smart_nvme_data_written_bytes_total{{{lbl}}} {log.get('data_units_written', 0) * 512000}",
            f"smart_nvme_power_on_hours_total{{{lbl}}} {log.get('power_on_hours', 0)}",
            f"smart_nvme_unsafe_shutdowns_total{{{lbl}}} {log.get('unsafe_shutdowns', 0)}",
        ]
    return lines


def throttle_metrics():
    out = run(["vcgencmd", "get_throttled"])
    if not out or "=" not in out:
        return []
    value = int(out.strip().split("=", 1)[1], 16)
    lines = []
    for now_bit, boot_bit, flag in THROTTLE_FLAGS:
        lines.append(f'rpi_throttled{{flag="{flag}"}} {(value >> now_bit) & 1}')
        lines.append(f'rpi_throttled_since_boot{{flag="{flag}"}} {(value >> boot_bit) & 1}')
    return lines


def main():
    outdir = sys.argv[1]
    lines = nvme_metrics() + throttle_metrics()
    # Écriture atomique : node_exporter ne lit jamais un fichier à moitié écrit.
    fd, tmp = tempfile.mkstemp(dir=outdir, prefix=".hardware.")
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(lines) + "\n")
    os.chmod(tmp, 0o644)
    os.replace(tmp, os.path.join(outdir, "hardware.prom"))


if __name__ == "__main__":
    main()
