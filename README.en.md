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

## Design decisions

- **The SIEM runs outside the NAS**, so logs survive if the NAS is down or compromised.
- **No hashing of media files**, to avoid reading the whole disk on every scan.
- **Few alerts, with thresholds and throttling**, to prevent alert fatigue.
- **Minimal exposure:** the API listens on localhost only and legacy 4.x agent ports are closed.

## Limitations

- It alerts but does not prevent deletion or restore files; backups are still required.
- It shows what changed, not which Samba user did it.
- No alerts are sent if the server or the internet connection is down.
- Large legitimate deletions also trigger an alert.

## Contents

- [Installation guide (Spanish)](docs/instalacion.md)
- [Alert creation script](scripts/crear_avisos.py)
- [Dashboard (Spanish)](dashboard/panel-nas.ndjson)
