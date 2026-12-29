![Detección de borrado masivo en una NAS con Wazuh](docs/portada.png)

# Detección de borrado masivo en una NAS con Wazuh 5

![Wazuh](https://img.shields.io/badge/Wazuh-5.0.0-3595F9) ![Docker](https://img.shields.io/badge/Docker-Compose-2496ED) ![Raspberry Pi](https://img.shields.io/badge/Raspberry_Pi-arm64-C51A4A) ![Python](https://img.shields.io/badge/Python-3-3776AB)

**Español** · [English](README.en.md)

Un SIEM doméstico que vigila una NAS en tiempo real y avisa por Telegram cuando se borran o modifican muchos archivos en poco tiempo, una señal habitual de ransomware, de un acceso no autorizado o de un error humano.

## El problema

Una NAS casera guarda muchos datos y casi nunca tiene a nadie mirando. Si alguien borra o cifra los archivos, lo normal es enterarse cuando ya es tarde.

**Objetivo:** detectar el incidente y recibir el aviso en el móvil, con equipos que ya tenía.

## Arquitectura

```mermaid
flowchart LR
    subgraph NAS["Raspberry Pi (NAS)"]
        S[Samba] --> F[Archivos]
        F --> A[Agente Wazuh<br/>FIM en tiempo real]
    end
    subgraph SRV["Portátil reutilizado (Debian + Docker)"]
        M[Manager] --> I[Indexer]
        I --> D[Dashboard]
        I --> AL[Alerting]
    end
    A -- "1517/TCP (TLS)" --> M
    AL -- HTTPS --> T[Telegram]
    B[Copia nocturna<br/>con versiones] -- "SSH, solo lectura" --> F
    B -- HTTPS --> T
```

| Componente | Función |
|---|---|
| Raspberry Pi | NAS con Samba y agente de Wazuh |
| Portátil con Debian | Wazuh 5.0.0 en Docker (*single-node*) |
| Telegram | Avisos a un grupo mediante un bot |

## Detecciones

| Aviso | Condición | MITRE ATT&CK | Estado |
|---|---|---|---|
| Cambios masivos | Más de 20 archivos borrados o modificados en 10 min | [T1485](https://attack.mitre.org/techniques/T1485/), [T1486](https://attack.mitre.org/techniques/T1486/) | ✅ Probado |
| Accesos fallidos | Más de 5 en 10 min | [T1110](https://attack.mitre.org/techniques/T1110/) | ✅ Probado |
| NAS desconectada | El agente deja de comunicar (hasta 25 min si se apaga de golpe) | — | ✅ Probado parando el agente |

## Pruebas realizadas

### Cambios masivos

1. Creé 25 archivos vacíos en una carpeta de prueba dentro de la NAS.
2. Los borré todos a la vez.
3. El agente detectó los borrados, el monitor superó el umbral y el aviso llegó al grupo de Telegram.

```bash
mkdir /media/Multimedia/prueba-wazuh
touch /media/Multimedia/prueba-wazuh/{1..25}.txt
sleep 20
rm -r /media/Multimedia/prueba-wazuh
```

### Resultado en el panel

![Panel de vigilancia de la NAS](docs/panel.png)

Los 26 borrados son los 25 archivos de esta prueba y uno de una comprobación anterior.

### Accesos fallidos

Lancé varios intentos de SSH con un usuario inexistente. El aviso llegó a Telegram con 14 accesos fallidos en 10 minutos.

### NAS desconectada

Detuve el agente de Wazuh en la NAS. El panel pasó a mostrarla como `disconnected` y el aviso llegó a Telegram. No he probado un apagado brusco, en el que Wazuh tarda más en darla por desconectada.

## Quién cambia qué

El FIM de Wazuh indica qué archivo cambió, pero no qué usuario de Samba lo hizo. Para saberlo:

1. **Samba** registra cada operación con `vfs_full_audit`: usuario, IP, acción y ruta.
2. **El agente** envía esos registros, que ya están en el *journal* del sistema.
3. **Un decodificador propio** los traduce a campos de Wazuh (`user.name`, `source.ip`, `event.action`, `file.path`).
4. **Un panel en español** muestra la actividad por usuario, el equipo de origen y quién ha borrado qué.

[`crear_decodificador_samba.py`](scripts/crear_decodificador_samba.py) lo instala por API y antes lo valida con el *Log test* de Wazuh: si alguna prueba falla, no lo activa. Las lecturas de archivos se descartan a propósito, por privacidad y para no llenar el panel.

**Detalle importante:** si el recurso usa `force user`, la variable `%u` devuelve siempre ese usuario. Hay que usar `%U` para registrar a quien inicia sesión.

**Prueba:** creé, renombré y borré una carpeta por la red, y las tres acciones aparecieron en el panel con el usuario, la IP y la hora.

![Panel de cambios por usuario, con usuario e IP ocultos](docs/panel-samba.png)

*Usuario e IP ocultos por privacidad.*

## ¿Quién vigila al vigilante?

El servidor también tiene su propio agente de Wazuh, pero si se apaga no puede avisar de ello. Por eso la NAS comprueba cada 5 minutos que responde, con [`vigila-servidor.sh`](scripts/vigila-servidor.sh):

- Distingue entre **equipo apagado** y **Wazuh caído**.
- Avisa por Telegram tras 3 fallos seguidos, una sola vez por caída, y de nuevo cuando se recupera.

**Prueba:** detuve el panel de Wazuh y llegaron a Telegram tanto el aviso de caída como el de recuperación.

## Copia de seguridad con versiones

Detectar un borrado no devuelve los archivos. Por eso el servidor guarda cada noche una versión de la NAS con [`nas-backup.sh`](scripts/nas-backup.sh), basado en `rsync` y enlaces duros: lo que no cambia no vuelve a ocupar espacio.

- **El servidor va a buscar los datos.** La NAS no tiene acceso a las copias, así que quien la controle no puede borrarlas desde ella.
- **Clave SSH limitada:** solo lectura, una sola carpeta y solo desde la IP del servidor.
- **Retención:** todas las versiones de 14 días, una por semana hasta 8 semanas y una por mes hasta 6 meses.
- **Carpetas excluidas:** se puede dejar fuera lo que sea fácil de volver a conseguir, para ahorrar espacio.
- **Protecciones:** se detiene si la NAS aparece vacía o falta espacio, y no elimina versiones antiguas si detecta más de 20 archivos borrados o modificados.
- **Avisos por Telegram** si algo falla o hay cambios masivos, y un resumen semanal.

**Estado:** probado con datos simulados (primera copia, sin cambios, borrado masivo, NAS vacía, falta de espacio, origen inaccesible y limpieza de versiones). La primera copia real se completó sin errores y se probó a recuperar un archivo: comparado con el original (`cmp`), era idéntico.

## Decisiones de diseño

- **El SIEM está fuera de la NAS.** Si la NAS cae o alguien la controla, los registros siguen a salvo en otro equipo.
- **Sin hash en los archivos multimedia.** Se vigilan tamaño, fecha y permisos, para no obligar a la Raspberry Pi a leer todo el disco en cada escaneo.
- **Pocos avisos, con umbral y pausa.** Demasiadas alertas acaban ignorándose.
- **Superficie mínima.** La API solo escucha en local y los puertos para agentes 4.x están cerrados.

## Limitaciones

- Wazuh avisa, pero **no impide** el borrado. Para recuperar los archivos está la copia de seguridad.
- La copia está en la misma casa que la NAS: no protege frente a robo o incendio.
- El registro por usuario solo cubre Samba, no los cambios hechos por SSH o en la propia NAS, y de momento es solo de consulta: no genera avisos.
- Si falla internet o la luz en casa, no llegan avisos: ninguno de los dos equipos puede enviarlos.
- Quien controle el servidor podría parar el agente y borrar los registros, porque todo está en el mismo equipo.
- Un borrado grande y legítimo también genera un aviso.

## Contenido

| Ruta | Descripción |
|---|---|
| [`docs/instalacion.md`](docs/instalacion.md) | Instalación paso a paso |
| [`scripts/crear_avisos.py`](scripts/crear_avisos.py) | Crea el canal de Telegram y los avisos por API |
| [`scripts/crear_decodificador_samba.py`](scripts/crear_decodificador_samba.py) | Decodificador de la auditoría de Samba |
| [`scripts/vigila-servidor.sh`](scripts/vigila-servidor.sh) | La NAS avisa si el servidor de Wazuh no responde |
| [`scripts/nas-backup.sh`](scripts/nas-backup.sh) | Copia nocturna con versiones y avisos |
| [`dashboard/panel-nas.ndjson`](dashboard/panel-nas.ndjson) | Panel de vigilancia en español |
| [`dashboard/panel-samba.ndjson`](dashboard/panel-samba.ndjson) | Panel de cambios por usuario en español |

## Próximos pasos

- [x] Probar los avisos de accesos fallidos y desconexión
- [x] Automatizar la copia de seguridad con versiones y probar la recuperación de un archivo
- [x] Registrar qué usuario de Samba hace cada cambio
- [x] Instalar el agente en el propio servidor
- [x] Avisar desde la NAS si el servidor deja de responder

## Seguridad

El repositorio no contiene tokens, contraseñas ni certificados. Los scripts piden el token al ejecutarse. El de avisos lo guarda en la configuración del canal de Wazuh, y el de copias en `/etc/nas-backup.conf`, que solo puede leer root.
