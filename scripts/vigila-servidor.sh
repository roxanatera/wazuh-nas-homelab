#!/bin/bash
# La NAS comprueba que el servidor de Wazuh responde y avisa por Telegram si no.
#   vigila-servidor.sh instalar   configura la comprobación cada 5 minutos
#   vigila-servidor.sh comprobar  hace una comprobación ahora
set -u
umask 077
CONF=${VIGILA_CONF:-/etc/vigila-servidor.conf}
SERVIDOR=IP_SERVIDOR            # cámbialo por la IP del servidor de Wazuh
FALLOS=3                        # comprobaciones seguidas antes de avisar
ESTADO=/var/lib/vigila-servidor
TOKEN=""; CHAT=""
[ -r "$CONF" ] && . "$CONF"

avisar() {
    echo "$1"
    # El token va por la entrada estándar para que no se vea en la lista de procesos
    printf 'url = "https://api.telegram.org/bot%s/sendMessage"\n' "$TOKEN" |
        curl -fsS -m 20 -K - -o /dev/null --data-urlencode "chat_id=$CHAT" --data-urlencode "text=$1"
}
puerto() { timeout 5 bash -c "exec 3<>/dev/tcp/$SERVIDOR/$1" 2>/dev/null; }

problema() {  # no escribe nada si todo va bien
    local web
    web=$(curl -ks -m 15 -o /dev/null -w '%{http_code}' "https://$SERVIDOR/app/login")
    if [ "$web" != 000 ] && [ "$web" -lt 500 ] && puerto 1517; then return; fi
    if ping -c 2 -W 3 "$SERVIDOR" >/dev/null 2>&1; then
        echo "el portátil está encendido, pero Wazuh no responde"
    else
        echo "el portátil no responde. Puede estar apagado o sin red"
    fi
}

comprobar() {
    local p n
    mkdir -p "$ESTADO"
    n=$(cat "$ESTADO/fallos" 2>/dev/null || echo 0)
    p=$(problema)
    if [ -z "$p" ]; then
        echo 0 > "$ESTADO/fallos"
        if [ -e "$ESTADO/avisado" ]; then
            avisar "✅ El servidor de Wazuh vuelve a responder." && rm -f "$ESTADO/avisado"
        else
            echo "Todo bien."
        fi
        return 0
    fi
    n=$((n + 1)); echo "$n" > "$ESTADO/fallos"
    echo "Fallo $n: $p"
    if [ "$n" -ge "$FALLOS" ] && [ ! -e "$ESTADO/avisado" ]; then
        # Si Telegram falla no se marca como avisado y se reintenta la próxima vez
        avisar "🖥️ Atención: $p. Hasta que se arregle, puede que no lleguen avisos de la NAS ni se hagan copias." && touch "$ESTADO/avisado"
    fi
    return 0
}

instalar() {
    local t c
    [ "$(id -u)" = 0 ] || { echo "Ejecútalo como root."; exit 1; }
    command -v curl >/dev/null && command -v ping >/dev/null || { echo "Falta curl o ping."; exit 1; }
    read -rsp "Token del bot (no se verá): " t; echo
    read -rp "Número del grupo (con el signo menos): " c
    [[ $t =~ ^[0-9]+:[A-Za-z0-9_-]+$ && $c =~ ^-[0-9]+$ ]] || { echo "El token o el número no tienen el formato correcto."; exit 1; }
    TOKEN=$t; CHAT=$c
    avisar "👀 La Pi vigila ahora el servidor de Wazuh cada 5 minutos." || { echo "Telegram no acepta el token o el número. No he instalado nada."; exit 1; }
    printf 'TOKEN=%s\nCHAT=%s\n' "$t" "$c" > "$CONF" && chmod 600 "$CONF"
    install -m 700 "$0" /usr/local/sbin/vigila-servidor.sh
    cat > /etc/systemd/system/vigila-servidor.service <<'U'
[Unit]
Description=Comprueba que el servidor de Wazuh responde
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/vigila-servidor.sh comprobar
U
    cat > /etc/systemd/system/vigila-servidor.timer <<'U'
[Unit]
Description=Comprueba el servidor de Wazuh cada 5 minutos

[Timer]
OnBootSec=5min
OnUnitActiveSec=5min

[Install]
WantedBy=timers.target
U
    systemctl daemon-reload && systemctl enable vigila-servidor.timer && systemctl restart vigila-servidor.timer || exit 1
    systemctl start vigila-servidor.service
    comprobar
}

case ${1:-} in
    instalar) instalar ;; comprobar) comprobar ;;
    *) echo "Uso: $0 instalar | comprobar"; exit 1 ;;
esac
