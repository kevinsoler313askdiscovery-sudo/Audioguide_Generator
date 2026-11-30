"""
Versión del programa y actualización desde GitHub Releases.

· La versión instalada está en VERSION (dentro del .exe, en la carpeta temporal
  de PyInstaller).
· Cada versión publicada es una Release con etiqueta vX.Y.Z y dos archivos:
  Audioguias.exe y Audioguias.exe.sha256. Las crea el workflow
  .github/workflows/publicar.yml al subir la etiqueta.
· Actualizar = descargar el .exe nuevo junto al actual, comprobar tamaño y
  SHA-256, renombrar el actual a .old (Windows deja renombrar un .exe en uso),
  poner el nuevo en su lugar y reiniciar. El .old se borra al abrir la versión
  nueva. Los ajustes (registro de Windows) y las audioguías generadas no se tocan.

Uso desde la terminal:
    python actualizacion.py            # informa si hay versión nueva
"""

import hashlib
import json
import os
import re
import ssl
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO = "kevinsoler313askdiscovery-sudo/Audioguide_Generator"
# AUDIOGUIAS_URL_ACTUALIZACION solo sirve para probar la actualización contra
# un servidor local que imita la respuesta de GitHub.
URL_ULTIMA = os.environ.get("AUDIOGUIAS_URL_ACTUALIZACION",
                            f"https://api.github.com/repos/{REPO}/releases/latest")
NOMBRE_EXE = "Audioguias.exe"
ETIQUETA = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
CABECERAS = {"User-Agent": "Audioguias-actualizador", "Accept": "application/vnd.github+json"}


class ErrorActualizacion(Exception):
    pass


def raiz_recursos():
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def version_local():
    try:
        return (raiz_recursos() / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "0.0.0"


def tupla(version):
    m = ETIQUETA.match(version.strip())
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def es_ejecutable():
    return bool(getattr(sys, "frozen", False))


def _contexto_ssl():
    """Certificados de certifi (van dentro del .exe, los usa también la voz);
    los del sistema no siempre se cargan en un programa empaquetado."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _abrir(url, timeout):
    if url.startswith("http://"):
        contexto = None
    else:
        contexto = _contexto_ssl()
    try:
        return urllib.request.urlopen(urllib.request.Request(url, headers=CABECERAS), timeout=timeout,
                                      context=contexto)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise ErrorActualizacion("Todavía no hay ninguna versión publicada en GitHub.")
        if e.code == 403:
            raise ErrorActualizacion("GitHub limitó las consultas. Prueba de nuevo en un rato.")
        raise ErrorActualizacion(f"GitHub respondió {e.code}.")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        motivo = getattr(e, "reason", e)
        raise ErrorActualizacion(f"No se pudo conectar con GitHub ({motivo}). Revisa la conexión a internet.")


def buscar():
    """{'local', 'remota', 'hay_nueva', 'url', 'tamano', 'url_sha', 'notas'}."""
    with _abrir(URL_ULTIMA, 15) as r:
        datos = json.load(r)
    remota = datos.get("tag_name", "").lstrip("v")
    archivos = {a["name"]: a for a in datos.get("assets", [])}
    exe = archivos.get(NOMBRE_EXE)
    local = version_local()
    return {
        "local": local,
        "remota": remota,
        "hay_nueva": tupla(remota) > tupla(local) and exe is not None,
        "url": exe["browser_download_url"] if exe else None,
        "tamano": exe["size"] if exe else 0,
        "url_sha": archivos.get(NOMBRE_EXE + ".sha256", {}).get("browser_download_url"),
        "notas": datos.get("body") or "",
    }


def _descargar(info, destino, progreso=None):
    h = hashlib.sha256()
    hecho = 0
    with _abrir(info["url"], 60) as r, open(destino, "wb") as f:
        while True:
            bloque = r.read(256 * 1024)
            if not bloque:
                break
            f.write(bloque)
            h.update(bloque)
            hecho += len(bloque)
            if progreso:
                progreso(hecho, info["tamano"])
    if info["tamano"] and hecho != info["tamano"]:
        raise ErrorActualizacion("La descarga quedó incompleta. Prueba de nuevo.")
    if info.get("url_sha"):
        with _abrir(info["url_sha"], 30) as r:
            esperado = r.read().decode("ascii", "ignore").split()[0].strip().lower()
        if h.hexdigest() != esperado:
            raise ErrorActualizacion("El archivo descargado no coincide con su SHA-256. Prueba de nuevo.")


def instalar(info, progreso=None):
    """Deja el .exe nuevo en el lugar del actual y devuelve su ruta."""
    if not es_ejecutable():
        raise ErrorActualizacion("Se está ejecutando desde el código: actualiza con git pull.")
    exe = Path(sys.executable)
    nuevo = exe.with_name(exe.name + ".nuevo")
    viejo = exe.with_name(exe.name + ".old")
    try:
        _descargar(info, nuevo, progreso)
    except BaseException:
        nuevo.unlink(missing_ok=True)
        raise
    try:
        viejo.unlink(missing_ok=True)
    except OSError:
        raise ErrorActualizacion(f"No se pudo borrar {viejo.name}. Cierra otras copias del programa.")
    try:
        os.replace(exe, viejo)
    except OSError as e:
        nuevo.unlink(missing_ok=True)
        raise ErrorActualizacion(f"No se pudo reemplazar el programa: {e}")
    try:
        os.replace(nuevo, exe)
    except OSError as e:
        os.replace(viejo, exe)
        raise ErrorActualizacion(f"No se pudo reemplazar el programa: {e}")
    return exe


def reiniciar(exe):
    """Abre una instancia nueva e independiente (PyInstaller no reutiliza la
    carpeta temporal de esta) y deja que el llamador cierre la actual."""
    entorno = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    subprocess.Popen([str(exe)], env=entorno, close_fds=True,
                     creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))


def limpiar_restos():
    """Borra el .old y una descarga a medias que hayan quedado junto al .exe."""
    if not es_ejecutable():
        return
    exe = Path(sys.executable)
    for resto in (exe.with_name(exe.name + ".old"), exe.with_name(exe.name + ".nuevo")):
        try:
            resto.unlink(missing_ok=True)
        except OSError:
            pass


if __name__ == "__main__":
    try:
        r = buscar()
    except ErrorActualizacion as e:
        raise SystemExit(str(e))
    print(f"Instalada: {r['local']}  ·  Publicada: {r['remota']}")
    print("Hay una versión nueva." if r["hay_nueva"] else "Está al día.")
