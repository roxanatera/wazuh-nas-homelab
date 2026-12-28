#!/usr/bin/env python3
"""Enseña a Wazuh 5 a leer la auditoría de Samba (vfs_full_audit).
Ejecutar como root en el servidor de Wazuh. Se puede repetir."""
import base64, http.client, json, socket, ssl, subprocess, sys, time

BASE = "/opt/wazuh/wazuh-docker/single-node"
HOST = "wazuh.indexer"
CM = "/_plugins/_content_manager"
RAIZ, SAMBA = "decoder/core-wazuh-message/0", "decoder/samba-audit/0"
INICIO = "<~>smbd_audit[<process.pid>]: <user.name>|<source.ip>|<_share>|"


def meta(titulo, texto):
    return {"title": titulo, "author": "Home lab", "description": texto, "documentation": "",
            "references": ["https://www.samba.org/samba/docs/current/man-html/vfs_full_audit.8.html"]}


def accion(operacion, nombre):
    return {"check": [{"event.original": f'contains("|{operacion}|ok|")'}],
            "map": [{"event.action": nombre}]}


DEC_RAIZ = {"name": RAIZ, "enabled": True, "metadata": meta("Wazuh message decoder", "Decodificador raíz."),
            "normalize": [{"map": [{"_tmp_json": "parse_json($event.original)"}]}]}
DEC_SAMBA = {
    "name": SAMBA, "enabled": True, "metadata": meta("Samba audit", "Quién cambia qué en la NAS."),
    "parents": [RAIZ],
    "check": [{"event.original": 'contains("smbd_audit[")'}],
    # Las lecturas (openat|ok|r) no coinciden con ningún patrón y se descartan a propósito
    "parse|event.original": [
        INICIO + "renameat|ok|<file.path>|<file.target_path>",
        INICIO + "unlinkat|ok|<file.path>",
        INICIO + "mkdirat|ok|<file.path>",
        INICIO + "openat|ok|w|<file.path>"],
    "normalize": [
        {"map": [{"event.kind": "event"}, {"event.category": "array_append(file)"},
                 {"event.dataset": "samba-audit"}, {"event.outcome": "success"}, {"service.type": "samba"}]},
        accion("renameat", "renombrar"), accion("unlinkat", "borrar"),
        accion("mkdirat", "crear-carpeta"), accion("openat", "escribir")]}

L = "Dec 28 11:22:15 nas smbd_audit[586091]: usuario1|192.0.2.10|Media|"
D = "/media/Multimedia/"
PRUEBAS = [
    (L + f"renameat|ok|{D}prueba-samba|{D}prueba-samba2", "renombrar", D + "prueba-samba"),
    (L + f"unlinkat|ok|{D}Peliculas/El niño (2014).mkv", "borrar", D + "Peliculas/El niño (2014).mkv"),
    (L + f"mkdirat|ok|{D}Nueva carpeta", "crear-carpeta", D + "Nueva carpeta"),
    (L + f"openat|ok|w|{D}notas.txt", "escribir", D + "notas.txt"),
    (L + f"openat|ok|r|{D}notas.txt", None, None)]


def salir(msg):
    sys.exit("ERROR: " + msg)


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
    return ip[0], 9200, ctx, "Basic " + base64.b64encode(f"admin:{clave}".encode()).decode()


def api(con, metodo, ruta, cuerpo=None, bien=(200, 201)):
    ip, puerto, ctx, auth = con
    c = http.client.HTTPSConnection(HOST, puerto, timeout=120)
    c.sock = ctx.wrap_socket(socket.create_connection((ip, puerto), 120), server_hostname=HOST)
    c.request(metodo, ruta, json.dumps(cuerpo) if cuerpo is not None else None,
              {"Content-Type": "application/json", "Authorization": auth})
    r = c.getresponse()
    texto = r.read().decode()
    c.close()
    if r.status not in bien:
        salir(f"{metodo} {ruta} respondió {r.status}: {texto[:1500]}")
    return json.loads(texto)


def en_borrador(con, tipo, campo):
    r = api(con, "POST", f"/wazuh-threatintel-{tipo}/_search",
            {"size": 500, "query": {"term": {"space.name": "draft"}}})
    res = {}
    for h in r["hits"]["hits"]:
        doc = h["_source"]["document"]
        res[doc["name"] if campo == "name" else doc["metadata"]["title"]] = doc["id"]
    return res


def integracion(con, hay, titulo, categoria):
    if titulo in hay:
        return hay[titulo]
    return api(con, "POST", CM + "/integrations", {"resource": {
        "metadata": meta(titulo, "Auditoría de Samba en la NAS."), "category": categoria, "enabled": True}})["message"]


def decodificador(con, hay, integ, recurso):
    if recurso["name"] in hay:
        api(con, "PUT", f"{CM}/decoders/{hay[recurso['name']]}", {"integration": integ, "resource": recurso})
        return hay[recurso["name"]]
    return api(con, "POST", CM + "/decoders", {"integration": integ, "resource": recurso})["message"]


def promover(con, espacio):
    time.sleep(3)  # deja que el índice se refresque
    cambios = api(con, "GET", f"{CM}/promote?space={espacio}")["changes"]
    if any(cambios.values()):
        api(con, "POST", CM + "/promote", {"space": espacio, "changes": cambios})


def comprobar(con):
    time.sleep(3)
    mal = 0
    for linea, act, ruta in PRUEBAS:
        r = api(con, "POST", CM + "/logtest", {"space": "test", "queue": 1, "location": "journald",
                                                 "event": linea, "trace_level": "NONE"})
        msg = r.get("message")
        norm = msg.get("normalization", {}) if isinstance(msg, dict) else {}
        if norm.get("status") == "error" or "output" not in norm:
            salir("la prueba no se pudo ejecutar: " + json.dumps(r, ensure_ascii=False)[:1500])
        o = norm["output"]
        ev = o.get("event", {})
        if act is None:
            ok, texto = ev.get("dataset") != "samba-audit", "lectura ignorada"
        else:
            ok = (ev.get("action") == act and o.get("user", {}).get("name") == "usuario1"
                  and o.get("file", {}).get("path") == ruta and o.get("source", {}).get("ip") == "192.0.2.10"
                  and norm.get("validation", {}).get("valid", True))
            texto = act
        print(("OK  " if ok else "MAL ") + "prueba: " + texto)
        if not ok:
            mal += 1
            print(json.dumps(norm, ensure_ascii=False)[:1500])
    return mal == 0


def main():
    con = preparar()
    decos = en_borrador(con, "decoders", "name")
    ajenos = set(decos) - {RAIZ, SAMBA}
    if ajenos:
        salir("ya tienes otros decodificadores en Draft (" + ", ".join(sorted(ajenos)) + "). No toco nada.")
    integ = en_borrador(con, "integrations", "title")
    nucleo = integracion(con, integ, "custom-core", "unclassified")
    samba = integracion(con, integ, "samba-audit", "system-activity")
    raiz = decodificador(con, decos, nucleo, DEC_RAIZ)
    decodificador(con, decos, samba, DEC_SAMBA)
    api(con, "PUT", CM + "/policy/draft", {"resource": {
        "metadata": meta("Politica propia", "Contenido propio del laboratorio."), "root_decoder": raiz,
        "enabled": True, "index_unclassified_events": False, "index_discarded_events": False}})
    print("OK  Decodificador creado")
    promover(con, "draft")
    if not comprobar(con):
        salir("alguna prueba ha fallado. No lo he activado; tu Wazuh sigue como antes.")
    promover(con, "test")
    print("OK  Activado. Espera unos 3 minutos y haz un cambio en la NAS.")


if __name__ == "__main__":
    main()
