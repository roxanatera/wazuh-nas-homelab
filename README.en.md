![Mass file deletion detection on a NAS with Wazuh](docs/portada.png)

# Detecting mass file deletion on a NAS with Wazuh 5

[Español](README.md) · **English**

A home SIEM that monitors a NAS in real time and sends a Telegram alert when many files are deleted or modified in a short time, a common sign of ransomware, unauthorized access or human error.

## Problem

A home NAS holds a lot of data and usually nobody is watching it. **Goal:** detect the incident and get an alert on my phone, using hardware I already owned.

## Architecture

```mermaid
flowchart LR
    A["Raspberry Pi NAS<br/>Samba + Wazuh agent (FIM)"] -- "1517/TCP (TLS)" --> W["Repurposed laptop<br/>Wazuh 5 on Docker"]
    W -- HTTPS --> T[Telegram group]
    B["Nightly versioned backup<br/>(same laptop)"] -- "SSH, read-only" --> A
```

## Detections

| Alert | Condition | MITRE ATT&CK | Status |
|---|---|---|---|
| Mass changes | More than 20 files deleted or modified in 10 min | T1485, T1486 | ✅ Tested |
| Failed logins | More than 5 in 10 min | T1110 | ✅ Tested |
| NAS offline | Agent stops reporting (up to 25 min after a sudden power-off) | — | ✅ Tested by stopping the agent |

**Mass changes test:** I created 25 empty files in a test folder on the NAS and deleted them all at once. The agent detected the deletions, the monitor crossed its threshold and the alert reached Telegram.

![NAS monitoring dashboard](docs/panel.png)

The 26 deletions are the 25 files from this test plus one from an earlier check.

**Failed logins test:** repeated SSH attempts with a non-existent user triggered a Telegram alert reporting 14 failures in 10 minutes.

**NAS offline test:** I stopped the Wazuh agent on the NAS. The dashboard showed it as `disconnected` and the alert reached Telegram. A sudden power-off has not been tested.

## Who changed what

Wazuh FIM shows which file changed, not which Samba user did it. Samba's `vfs_full_audit` module now logs user, IP, action and path; the agent forwards those entries, and a custom Wazuh decoder maps them to searchable fields shown in a dedicated dashboard. The [setup script](scripts/crear_decodificador_samba.py) validates the decoder with Wazuh's Log test before activating it. File reads are discarded on purpose.

**Gotcha:** with `force user`, `%u` always returns the forced user. Use `%U` to log who actually signed in.

**Test:** creating, renaming and deleting a folder over the network showed up in the dashboard with user, IP and time.

![Per-user changes dashboard, user and IP hidden](docs/panel-samba.png)

*User and IP hidden for privacy.*

## Who watches the watcher?

The server runs its own Wazuh agent, but it cannot report its own shutdown. The NAS checks it every 5 minutes with [`vigila-servidor.sh`](scripts/vigila-servidor.sh), tells a powered-off machine from a Wazuh failure, and sends one Telegram alert per outage plus a recovery message.

**Test:** I stopped the Wazuh dashboard and received both the outage and the recovery messages.

## Versioned backup

Detection does not bring files back, so the server stores a nightly version of the NAS with [`nas-backup.sh`](scripts/nas-backup.sh), based on `rsync` and hard links.

- **Pull-based:** the NAS has no access to the backups, so whoever controls it cannot delete them from there.
- **Restricted SSH key:** read-only, one folder, only from the server's IP.
- **Retention:** every version for 14 days, weekly up to 8 weeks, monthly up to 6 months.
- **Safeguards:** it stops if the NAS looks empty or space is low, and keeps old versions if more than 20 files were deleted or modified.

**Status:** tested with simulated data, and the first real backup completed without errors. A file restored from it was byte-identical to the original (`cmp`).

## Design decisions

- **The SIEM runs outside the NAS**, so logs survive if the NAS is down or compromised.
- **No hashing of media files**, to avoid reading the whole disk on every scan.
- **Few alerts, with thresholds and throttling**, to prevent alert fatigue.
- **Minimal exposure:** the API listens on localhost only and legacy 4.x agent ports are closed.

## Limitations

- Wazuh alerts but does not prevent deletion; the backup is what allows recovery.
- The backup is in the same house as the NAS, so it does not cover theft or fire.
- Per-user tracking covers Samba only, not changes made over SSH or on the NAS itself, and does not trigger alerts yet.
- No alerts are sent if the home loses power or internet access.
- Whoever controls the server could stop the agent and delete the logs, since everything runs on one machine.
- Large legitimate deletions also trigger an alert.

## Contents

- [Installation guide (Spanish)](docs/instalacion.md)
- [Alert creation script](scripts/crear_avisos.py)
- [Samba audit decoder script](scripts/crear_decodificador_samba.py)
- [Per-user dashboard (Spanish)](dashboard/panel-samba.ndjson)
- [Server watchdog script](scripts/vigila-servidor.sh)
- [Versioned backup script](scripts/nas-backup.sh)
- [Dashboard (Spanish)](dashboard/panel-nas.ndjson)
