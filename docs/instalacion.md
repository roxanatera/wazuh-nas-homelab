# Instalación

Sustituye `IP_SERVIDOR` por la IP fija del servidor de Wazuh. Los comandos se ejecutan como root.

## 1. Servidor (Debian con Docker)

Requisitos: 4 núcleos, 8 GB de RAM y 50 GB libres.

```bash
echo "vm.max_map_count=262144" > /etc/sysctl.d/99-wazuh-max-map-count.conf
sysctl --system
mkdir -m 700 /opt/wazuh && cd /opt/wazuh
git clone https://github.com/wazuh/wazuh-docker.git -b v5.0.0
cd wazuh-docker/single-node
```

Limita los puertos: API solo en local y sin puertos para agentes 4.x.

```bash
sed -i -e 's/"55000:55000"/"127.0.0.1:55000:55000"/' -e '/"1514:1514"/d' -e '/"1515:1515"/d' docker-compose.yml
```

Prepara los certificados y las contraseñas según la [guía oficial](https://documentation.wazuh.com/current/deployment-options/docker/wazuh-container.html), con `--agent-san IP_SERVIDOR`. Después:

```bash
docker compose up -d
docker compose ps
```

## 2. Agente en la NAS

Crea en el servidor un token de un solo uso:

```bash
docker compose exec wazuh.manager /var/wazuh-manager/bin/wazuh-manager-authd --create-enrollment-token --address IP_SERVIDOR --max-uses 1 --ttl 1h
```

Añade en la NAS el [repositorio de Wazuh](https://documentation.wazuh.com/current/installation-guide/wazuh-agent/wazuh-agent-package-linux.html) e instala el agente:

```bash
WAZUH_ENROLLMENT_TOKEN='TOKEN' WAZUH_AGENT_NAME='raspberry-pi' apt-get install -y wazuh-agent
systemctl daemon-reload
systemctl enable --now wazuh-agent
apt-mark hold wazuh-agent
```

## 3. Vigilancia de archivos

En `/var/ossec/etc/ossec.conf`, dentro de `<syscheck>`:

```xml
<directories realtime="yes" check_sum="no">/media/Multimedia</directories>
```

```bash
systemctl restart wazuh-agent
grep -E '\((6016|6012)\)' /var/ossec/logs/ossec.log
```

## 4. Avisos por Telegram

1. Crea un bot con @BotFather y añádelo a un grupo.
2. Envía `/start@usuario_del_bot` en el grupo y consulta su número con el método `getUpdates` de la API de Telegram.
3. Ajusta `AGENTE` y `CARPETA` en `scripts/crear_avisos.py` y ejecútalo en el servidor:

```bash
python3 scripts/crear_avisos.py
```

## 5. Panel

En Wazuh: **Dashboards Management → Saved objects → Import** y elige `dashboard/panel-nas.ndjson`. Si tu carpeta no es `/media/Multimedia`, cámbiala antes en el archivo.

## 6. Copia de seguridad

En el servidor, crea una clave solo para las copias y muestra la línea que hay que autorizar:

```bash
ssh-keygen -t ed25519 -N "" -f /root/.ssh/nas_backup
echo "from=\"IP_SERVIDOR\",restrict,command=\"/usr/bin/rrsync -ro /media/Multimedia\" $(cat /root/.ssh/nas_backup.pub)"
```

Añade esa línea completa a `~/.ssh/authorized_keys` en la NAS y comprueba el acceso desde el servidor:

```bash
rsync -e "ssh -i /root/.ssh/nas_backup" --list-only usuario@IP_NAS:/
```

Ajusta `ORIGEN` y `DISCO` en `scripts/nas-backup.sh`. Si cambias `DISCO`, cambia también `RequiresMountsFor`. Después:

```bash
bash scripts/nas-backup.sh instalar
nas-backup.sh estado
```

## 7. Registrar qué usuario de Samba hace cada cambio

Cada persona necesita su propio usuario de Samba. En la NAS, haz una copia de `/etc/samba/smb.conf` y añade esto dentro del recurso compartido:

```ini
vfs objects = full_audit
full_audit:prefix = %U|%I|%S
full_audit:success = unlinkat renameat mkdirat openat
full_audit:failure = none
full_audit:facility = local5
full_audit:priority = notice
```

```bash
testparm -s
systemctl restart smbd
journalctl -t smbd_audit --since "10 min ago"
```

En el servidor de Wazuh, instala el decodificador:

```bash
python3 scripts/crear_decodificador_samba.py
```

Unos minutos después, haz un cambio en la NAS e importa `dashboard/panel-samba.ndjson`.

## 8. Vigilar el propio servidor

Instala también el agente en el servidor de Wazuh, repitiendo el paso 2 con otro nombre de agente.

Después, ajusta `SERVIDOR` en `scripts/vigila-servidor.sh`, cópialo a la NAS y ejecútalo allí como root:

```bash
bash vigila-servidor.sh instalar
```
