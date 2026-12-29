#!/bin/bash
# Copia de la NAS con versiones por fecha. Se ejecuta como root en el servidor.
#   nas-backup.sh instalar   configura los avisos y la copia de cada noche
#   nas-backup.sh copiar     hace una copia ahora
#   nas-backup.sh estado     muestra las versiones y el espacio
set -u -o pipefail
export LC_ALL=C.UTF-8
umask 077
CONF=${NAS_BACKUP_CONF:-/etc/nas-backup.conf}

DISCO=/mnt/backup
ORIGEN=usuario@IP_NAS:/          # cámbialo por tu usuario y la IP de la NAS
SSH="ssh -i /root/.ssh/nas_backup -o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=30"
DIAS=14; SEMANAS=8; MESES=6     # versiones que se conservan
LIBRE_GB=15                     # espacio que siempre se deja libre
AVISO_CAMBIOS=20                # avisa si se borran o cambian más archivos
EXCLUIR=()                      # carpetas que no se copian, p. ej. (Descargas Temporal)
TOKEN=""; CHAT=""
[ -r "$CONF" ] && . "$CONF"
DEST=$DISCO/nas
PARCIAL=$DEST/.parcial

avisar() {
    echo "$1"
    [ -n "$TOKEN" ] && [ -n "$CHAT" ] || return 0
    # El token va por la entrada estándar para que no se vea en la lista de procesos
    printf 'url = "https://api.telegram.org/bot%s/sendMessage"\n' "$TOKEN" |
        curl -fsS -m 20 --retry 3 -K - -o /dev/null --data-urlencode "chat_id=$CHAT" --data-urlencode "text=$1" ||
        echo "No se pudo enviar el aviso a Telegram"
}
fallo() { avisar "❌ Copia de la NAS: $1"; exit 1; }
versiones() { find "$DEST" -mindepth 1 -maxdepth 1 -type d -name '20??-??-??_????' -printf '%f\n' 2>/dev/null | sort; }
libre() { df -B1 --output=avail "$DISCO" | tail -1 | tr -d ' '; }
humano() { numfmt --to=iec "$1"; }

limpiar() {  # conserva las diarias recientes, una por semana y una por mes
    local v dia sem mes hoy edad
    declare -A vs vm
    hoy=$(date +%s)
    while read -r v; do
        dia=${v%_*}
        edad=$(( (hoy - $(date -d "$dia" +%s)) / 86400 ))
        sem=$(date -d "$dia" +%G-%V); mes=${dia%-*}
        [ "$edad" -le "$DIAS" ] && { vs[$sem]=1; vm[$mes]=1; continue; }
        [ "$edad" -le $((SEMANAS * 7)) ] && [ -z "${vs[$sem]:-}" ] && { vs[$sem]=1; vm[$mes]=1; continue; }
        [ "$edad" -le $((MESES * 31)) ] && [ -z "${vm[$mes]:-}" ] && { vm[$mes]=1; continue; }
        echo "Elimino la versión antigua $v"
        rm -rf -- "${DEST:?}/$v"
    done < <(versiones | sort -r)
}

copiar() {
    local ult enlace=() n sim bytes nueva perdidos=0 rc total
    [ "${SIN_MONTAJE:-}" = 1 ] || mountpoint -q "$DISCO" || fallo "el disco $DISCO no está montado."
    mkdir -p "$DEST" || fallo "no puedo escribir en $DEST."
    exec 9>"$DEST/.bloqueo"
    flock -n 9 || { echo "Ya hay una copia en marcha."; exit 0; }
    ult=$(versiones | tail -1)
    [ -n "$ult" ] && enlace=(--link-dest="$DEST/$ult")
    mkdir -p "$PARCIAL"
    local op=(-aH --numeric-ids --delete --partial --exclude=/lost+found "${EXCLUIR[@]/#/--exclude=/}" -e "$SSH" "${enlace[@]}")

    sim=$(rsync -n --stats --no-h "${op[@]}" "$ORIGEN" "$PARCIAL/" 2>&1)
    rc=$?
    [ $rc = 0 ] || [ $rc = 24 ] || { echo "$sim"; fallo "no puedo leer la Pi (error $rc). ¿Está encendida?"; }
    n=$(sed -nE 's/^Number of files:.*reg: ([0-9,]+).*/\1/p' <<<"$sim" | tr -d ,)
    [ "${n:-0}" -gt 0 ] || fallo "la NAS aparece vacía. No copio nada y conservo las versiones anteriores."
    bytes=$(sed -nE 's/^Total transferred file size: ([0-9,]+).*/\1/p' <<<"$sim" | tr -d ,)
    [ -n "$bytes" ] || fallo "no pude calcular el tamaño de la copia."
    [ $((bytes + LIBRE_GB * 1024 ** 3)) -le "$(libre)" ] ||
        fallo "no hay espacio. Hacen falta $(humano "$bytes") y quedan $(humano "$(libre)"). No borro ninguna versión."
    echo "Archivos: $n. Por copiar: $(humano "$bytes")."

    rsync "${op[@]}" "$ORIGEN" "$PARCIAL/"
    rc=$?
    [ $rc = 0 ] || [ $rc = 24 ] || fallo "se interrumpió (error $rc). La próxima vez continuará donde se quedó."
    nueva=$(date +%F_%H%M)
    [ ! -e "$DEST/$nueva" ] || fallo "ya existe la versión $nueva."
    mv -T "$PARCIAL" "$DEST/$nueva" || fallo "no pude cerrar la versión $nueva."
    sync

    if [ -n "$ult" ]; then
        perdidos=$(comm -z -23 <(find "$DEST/$ult" -type f -printf '%i %P\0' | sort -z) \
            <(find "$DEST/$nueva" -type f -printf '%i %P\0' | sort -z) | tr -dc '\0' | wc -c)
    fi
    total=$(versiones | wc -l)
    if [ "$perdidos" -gt "$AVISO_CAMBIOS" ]; then
        avisar "⚠️ Copia de la NAS: $perdidos archivos borrados o modificados desde la anterior. Si no has sido tú, recupéralos de la versión $ult. No he eliminado versiones antiguas."
    else
        limpiar
        total=$(versiones | wc -l)
        if [ -z "$ult" ] || [ "$(date +%u)" = 7 ]; then
            avisar "✅ Copia de la NAS correcta: $n archivos, $total versiones guardadas, $(humano "$(libre)") libres."
        fi
    fi
    echo "Copia $nueva terminada. Cambiados o borrados: $perdidos. Versiones: $total."
}

estado() {
    echo "Versiones:"; versiones | sed 's/^/  /'
    [ -d "$PARCIAL" ] && echo "  (hay una copia sin terminar)"
    echo "Libre en $DISCO: $(humano "$(libre)")"
    systemctl list-timers nas-backup.timer --no-pager 2>/dev/null | head -2
}

instalar() {
    local t c
    [ "$(id -u)" = 0 ] || { echo "Ejecútalo como root."; exit 1; }
    command -v rsync >/dev/null && command -v curl >/dev/null || { echo "Falta rsync o curl."; exit 1; }
    read -rsp "Token del bot (no se verá): " t; echo
    read -rp "Número del grupo (con el signo menos): " c
    [[ $t =~ ^[0-9]+:[A-Za-z0-9_-]+$ && $c =~ ^-[0-9]+$ ]] || { echo "El token o el número no tienen el formato correcto."; exit 1; }
    printf 'TOKEN=%s\nCHAT=%s\n' "$t" "$c" > "$CONF" && chmod 600 "$CONF"
    install -m 700 "$0" /usr/local/sbin/nas-backup.sh
    cat > /etc/systemd/system/nas-backup.service <<'U'
[Unit]
Description=Copia de la NAS con versiones
Wants=network-online.target
After=network-online.target
RequiresMountsFor=/mnt/backup

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/nas-backup.sh copiar
Nice=10
IOSchedulingClass=idle
U
    cat > /etc/systemd/system/nas-backup.timer <<'U'
[Unit]
Description=Copia de la NAS cada noche

[Timer]
OnCalendar=*-*-* 03:30:00
Persistent=true

[Install]
WantedBy=timers.target
U
    systemctl daemon-reload && systemctl enable --now nas-backup.timer || exit 1
    TOKEN=$t; CHAT=$c
    avisar "🗄️ Copias de la NAS configuradas: cada noche a las 03:30."
}

case ${1:-} in
    instalar) instalar ;; copiar) copiar ;; estado) estado ;;
    *) echo "Uso: $0 instalar | copiar | estado"; exit 1 ;;
esac
