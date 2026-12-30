#!/usr/bin/env python3
"""Crea en Wazuh 5 el canal de Telegram y tres avisos para la NAS.
Ejecutar como root en el servidor de Wazuh. Se puede repetir sin duplicar nada."""
import base64, getpass, http.client, json, os, re, socket, ssl, subprocess, sys, urllib.error, urllib.request

BASE = "/opt/wazuh/wazuh-docker/single-node"
CANAL = "telegram-avisos-nas"
HOST = "wazuh.indexer"
AGENTE = "raspberry-pi"            # nombre del agente en Wazuh
CARPETA = "/media/Multimedia/"     # carpeta vigilada, con / al final


def salir(msg):
    sys.exit("ERROR: " + msg)


def telegram(token, metodo, datos=None):
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{metodo}",
        data=json.dumps(datos or {}).encode(),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return json.load(e)
    except (urllib.error.URLError, OSError):
        salir("no se pudo conectar con Telegram.")


def preparar():
    clave = None
    with open(f"{BASE}/config/credentials/indexer.env") as f:
        for linea in f:
            if linea.startswith("WAZUH_INDEXER_ADMIN_PASSWORD="):
                clave = linea.rstrip("\n").split("=", 1)[1]
    if not clave:
        salir("no encuentro la clave de admin de Wazuh.")
    ip = subprocess.run(
        ["docker", "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}",
         "single-node-wazuh.indexer"], capture_output=True, text=True).stdout.split()
    if not ip:
        salir("el contenedor single-node-wazuh.indexer no está en marcha.")
    ctx = ssl.create_default_context(cafile=f"{BASE}/config/root-ca/certs/root-ca.pem")
    auth = "Basic " + base64.b64encode(f"admin:{clave}".encode()).decode()
    return ip[0], 9200, ctx, auth


def api(con, metodo, ruta, cuerpo=None):
    ip, puerto, ctx, auth = con
    c = http.client.HTTPSConnection(HOST, puerto, timeout=60)
    c.sock = ctx.wrap_socket(socket.create_connection((ip, puerto), 60), server_hostname=HOST)
    c.request(metodo, ruta, json.dumps(cuerpo) if cuerpo is not None else None,
              {"Content-Type": "application/json", "Authorization": auth})
    r = c.getresponse()
    texto = r.read().decode()
    c.close()
    try:
        return r.status, json.loads(texto)
    except ValueError:
        return r.status, {"respuesta": texto}


def monitor(nombre, indice, filtros, minutos, limite, texto, pausa, chat, distintos=None):
    m = {
        "type": "monitor", "monitor_type": "query_level_monitor", "name": nombre, "enabled": True,
        "schedule": {"period": {"interval": 1, "unit": "MINUTES"}},
        "inputs": [{"search": {"indices": [indice], "query": {"size": 0, "query": {"bool": {
            "filter": [{"range": {"@timestamp": {"gte": f"now-{minutos}m"}}}] + filtros}}}}}],
        "triggers": [{"query_level_trigger": {
            "name": nombre, "severity": "1",
            "condition": {"script": {"lang": "painless",
                                     "source": f"ctx.results[0].hits.total.value > {limite}"}},
            "actions": [{
                "name": "Telegram", "destination_id": CANAL,
                "subject_template": {"lang": "mustache", "source": nombre},
                "message_template": {"lang": "mustache",
                                     "source": json.dumps({"chat_id": chat, "text": texto}, ensure_ascii=False)},
                "throttle_enabled": True, "throttle": {"value": pausa, "unit": "MINUTES"}}]}}]}
    if distintos:  # cuenta valores distintos de un campo en lugar de eventos
        m["inputs"][0]["search"]["query"]["aggs"] = {"distintos": {"cardinality": {"field": distintos}}}
        m["triggers"][0]["query_level_trigger"]["condition"]["script"]["source"] = \
            f"ctx.results[0].aggregations.distintos.value > {limite}"
    return m


def main():
    guardado = {}
    if os.path.exists("/etc/nas-backup.conf"):  # reutiliza los datos de la copia de seguridad
        with open("/etc/nas-backup.conf") as f:
            guardado = dict(x.strip().split("=", 1) for x in f if "=" in x)
    token = guardado.get("TOKEN") or getpass.getpass("Pega el token del bot (no se verá) y pulsa Intro: ").strip()
    if not re.fullmatch(r"\d+:[A-Za-z0-9_-]+", token):
        salir("eso no parece un token de BotFather.")
    chat = guardado.get("CHAT") or input("Número del grupo (con el signo menos): ").strip()
    if not re.fullmatch(r"-\d+", chat):
        salir("el número del grupo debe empezar por el signo menos.")
    r = telegram(token, "sendMessage", {"chat_id": chat, "text": "Configurando los avisos de Wazuh..."})
    if not r.get("ok"):
        salir("Telegram dice: " + str(r.get("description")))
    print("OK  Telegram responde")

    con = preparar()
    canal = {"name": "Telegram - Avisos NAS", "description": "Grupo de Telegram", "config_type": "webhook",
             "is_enabled": True, "webhook": {
                 "url": f"https://api.telegram.org/bot{token}/sendMessage", "method": "POST",
                 "header_params": {"Content-Type": "application/json"}}}
    ruta = "/_plugins/_notifications/configs"
    estado, _ = api(con, "GET", f"{ruta}/{CANAL}")
    if estado == 200:
        estado, r = api(con, "PUT", f"{ruta}/{CANAL}", {"config": canal})
    elif estado == 404:
        estado, r = api(con, "POST", ruta, {"config_id": CANAL, "config": canal})
    else:
        salir(f"Wazuh respondió {estado} al consultar el canal.")
    if estado not in (200, 201):
        salir(f"no se pudo crear el canal ({estado}): " + json.dumps(r).replace(token, "***"))
    print("OK  Canal de Telegram")

    avisos = [
        monitor("NAS - Accesos fallidos", "wazuh-findings-v5-*",
                [{"term": {"event.action": "authentication-failure"}}], 10, 5,
                "🔐 Accesos fallidos: {{ctx.results.0.hits.total.value}} en los últimos 10 minutos. "
                "Revisa el panel Vigilancia de la NAS.", 10, chat),
        monitor("NAS - Cambios masivos", "wazuh-findings-v5-*",
                [{"terms": {"event.action": ["deleted", "modified"]}},
                 {"prefix": {"file.path": CARPETA}}], 10, 20,
                "🚨 Cambios masivos en la NAS: {{ctx.results.0.aggregations.distintos.value}} archivos borrados o "
                "modificados en los últimos 10 minutos. Si no has sido tú, desconecta la Pi de la red.", 10, chat, "file.path"),
        monitor("NAS - Pi desconectada", "wazuh-metrics-agents*",
                [{"term": {"wazuh.agent.name": AGENTE}},
                 {"term": {"wazuh.agent.status": "disconnected"}}], 15, 0,
                "📡 La Raspberry Pi ha dejado de comunicarse con Wazuh. Comprueba que está encendida "
                "y conectada.", 360, chat),
    ]
    ruta = "/_plugins/_alerting/monitors"
    for m in avisos:
        estado, r = api(con, "POST", ruta + "/_search",
                        {"size": 1, "query": {"match_phrase": {"monitor.name": m["name"]}}})
        if estado not in (200, 404):
            salir(f"no se pudieron consultar los avisos ({estado}): {json.dumps(r)}")
        hallados = r.get("hits", {}).get("hits", []) if estado == 200 else []
        if hallados:
            estado, r = api(con, "PUT", f"{ruta}/{hallados[0]['_id']}", m)
        else:
            estado, r = api(con, "POST", ruta, m)
        if estado not in (200, 201):
            salir(f"no se pudo crear '{m['name']}' ({estado}): {json.dumps(r)}")
        ident = r.get("_id") or hallados[0]["_id"]
        estado, r = api(con, "POST", f"{ruta}/{ident}/_execute?dryrun=true")
        fallo = r.get("error") or r.get("input_results", {}).get("error") or any(
            t.get("error") for t in r.get("trigger_results", {}).values())
        if estado != 200 or fallo:
            print(f"!!  {m['name']}: creado, pero falla al ejecutarse: {json.dumps(r)}")
        else:
            print(f"OK  {m['name']}")
    print("\nTerminado.")


if __name__ == "__main__":
    main()
