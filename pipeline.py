"""
Orquestador del pipeline de audioguías.

Lo usan la aplicación de escritorio (audioguias_app.py) y el servidor web
(audioguias_server.py). Procesa idioma por idioma (traducción → voz → mezcla),
así los primeros idiomas quedan listos antes y el avance se puede medir; al
final genera audioDatabase.js con los idiomas que terminaron bien.

Al terminar cada idioma comprueba que estén todos sus archivos: el TTS y la
mezcla solo registran los fallos de una sección y siguen, y sin esta
comprobación un idioma podría quedar incompleto sin que nadie lo note.

Callbacks:
    log(msg)                         una línea del registro
    avance(folder, estado, detalle)  estado de un idioma (ver ESTADOS)
    total(hechos, total)             idiomas terminados / seleccionados
    cancelado() -> bool              si devuelve True, se detiene en cuanto
                                     el paso en curso escriba en el registro
"""

import os
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor

from text_parser import parse_text_file
import translator as mod_translator
import tts_generator as mod_tts
import audio_mixer as mod_mixer
import js_generator as mod_js


# Los módulos también escriben con print(): en una consola de Windows que no
# está en UTF-8, un texto en tailandés o árabe haría fallar todo el idioma.
for _flujo in (sys.stdout, sys.stderr):
    if _flujo is not None and hasattr(_flujo, "reconfigure"):
        try:
            _flujo.reconfigure(errors="replace")
        except Exception:
            pass

PASOS = ("translate", "tts", "mix", "generate_js")

# Estados de un idioma
PENDIENTE, TRADUCIENDO, VOZ, MEZCLA, LISTO, REVISAR, INCOMPLETO, ERROR, SIN_VOZ = (
    "pendiente", "traduciendo", "voz", "mezcla", "listo", "revisar", "incompleto", "error", "sin voz")
# Terminados: tienen todos sus audios (REVISAR = con palabras dudosas en la traducción)
TERMINADOS = (LISTO, REVISAR)

OPCIONES_POR_DEFECTO = {
    "music_volume_db": mod_mixer.DEFAULT_MUSIC_VOLUME_DB,
    "fade_seconds": mod_mixer.DEFAULT_FADE_SECONDS,
    "skip_existing": True,
    "keep_intermediates": False,
    "js_base_url_prefix": "BASE_URL + ",
    "zip": False,
    "traductor": "madlad",          # "madlad" (local, MADLAD-400), "ollama" (local) o "google" (en línea)
    "modelo_ollama": "gemma3:4b",
    "modelo_respaldo": "qwen3:8b",  # rehace los trozos que el principal deja con palabras dudosas
    "revision": True,               # segunda pasada: el modelo corrige su traducción
    "idiomas_google": ["basque"],   # con Ollama, estos idiomas se traducen con Google
}


_motor_actual = None


def _motor_actual_limpiar():
    global _motor_actual
    _motor_actual = None


def interrumpir():
    """Para «Detener»: apaga ya el traductor local (si no, habría que esperar a
    que Ollama responda la petición en curso, que puede tardar minutos)."""
    motor = _motor_actual
    if motor is not None:
        motor.interrumpir()


class Cancelado(BaseException):
    """Hereda de BaseException para que los `except Exception` de los módulos
    (que registran el fallo de una sección y siguen) no la atrapen."""


def nombre_final(num, info, idioma):
    return f"{num}.{info['titulo']}_{idioma['suffix']}.mp3"


def faltantes(idioma, secciones, work_dir, ultimo_paso):
    """Números de sección cuyo archivo del último paso ejecutado no existe.
    Si ya existe el audio final, la sección está completa sea cual sea el paso."""
    carpeta = os.path.join(work_dir, idioma["folder_name"])
    faltan = []
    for num, info in secciones.items():
        if not info["contenido"]:
            continue
        if os.path.exists(os.path.join(carpeta, nombre_final(num, info, idioma))):
            continue
        intermedio = {"translate": f"{num}.txt", "tts": f"{num}.mp3"}.get(ultimo_paso)
        if intermedio and os.path.exists(os.path.join(carpeta, intermedio)):
            continue
        faltan.append(num)
    return faltan


def crear_zip(work_dir, zip_path):
    raiz = os.path.abspath(work_dir)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for carpeta, _, archivos in os.walk(raiz):
            for nombre in archivos:
                ruta = os.path.join(carpeta, nombre)
                if os.path.abspath(ruta) == os.path.abspath(zip_path):
                    continue
                if nombre.endswith(".mp3") or nombre == "audioDatabase.js":
                    zf.write(ruta, os.path.relpath(ruta, raiz))


def ejecutar(texto_path, music_path, idiomas, pasos, opciones, work_dir,
             log=print, avance=None, total=None, cancelado=None):
    """Corre los pasos marcados. Devuelve {'estados': {folder: (estado, detalle)},
    'js': ruta o None, 'zip': ruta o None, 'cancelado': bool}."""
    op = {**OPCIONES_POR_DEFECTO, **(opciones or {})}
    avance = avance or (lambda *a: None)
    total = total or (lambda *a: None)
    cancelado = cancelado or (lambda: False)

    def _log(msg):
        if cancelado():
            raise Cancelado()
        log(msg)

    estados = {i["folder_name"]: (PENDIENTE, "") for i in idiomas}

    def _estado(idioma, estado, detalle=""):
        estados[idioma["folder_name"]] = (estado, detalle)
        avance(idioma["folder_name"], estado, detalle)

    resultado = {"estados": estados, "js": None, "zip": None, "cancelado": False}
    skip = bool(op["skip_existing"])
    cleanup = not bool(op["keep_intermediates"])
    pasos_idioma = [p for p in ("translate", "tts", "mix") if pasos.get(p)]
    ultimo = pasos_idioma[-1] if pasos_idioma else None
    motor = None

    try:
        os.makedirs(work_dir, exist_ok=True)
        _log("=" * 60)
        _log(f"Idiomas: {len(idiomas)}  ·  Carpeta: {work_dir}")
        _log("Pasos: " + ", ".join(p for p in PASOS if pasos.get(p)))
        _log("=" * 60)

        _log("\nLeyendo el guion...")
        secciones = parse_text_file(texto_path)
        if not secciones:
            raise ValueError("El guion no tiene secciones con el formato '1 – TÍTULO' o '1. TÍTULO'.")
        _log(f"Secciones detectadas: {len(secciones)}")
        for num, info in secciones.items():
            _log(f"  [{num}] {info['titulo']}")

        if op["traductor"] == "ollama" and (pasos.get("translate") or pasos.get("generate_js")):
            import traductor_local
            _log("")
            global _motor_actual
            motor = traductor_local.Ollama(op["modelo_ollama"], log=log, respaldo=op["modelo_respaldo"],
                                           revisar=bool(op["revision"]))
            _motor_actual = motor
            motor.encender()
        elif op["traductor"] == "madlad" and (pasos.get("translate") or pasos.get("generate_js")):
            import traductor_madlad
            _log("")
            motor = traductor_madlad.Madlad(log=log)
            _motor_actual = motor
            motor.encender()
        # MADLAD traduce bien el euskera: la lista de idiomas con Google es solo para Ollama
        usar_google = (set(op["idiomas_google"] or [])
                       if motor is not None and op["traductor"] == "ollama" else set())

        musica = None
        if pasos.get("mix"):
            _log("\nCargando la música de fondo...")
            musica = mod_mixer.cargar_musica(music_path)
            dur = musica.shape[1] / mod_mixer.DEFAULT_SAMPLE_RATE
            _log(f"  {os.path.basename(music_path)} · {dur:.1f} s · "
                 f"volumen {op['music_volume_db']} dB · fade {op['fade_seconds']} s")

        def traducir(idioma):
            """Traduce un idioma. Corre en un hilo aparte: mientras un idioma genera
            la voz (Edge, en internet), Ollama ya traduce el siguiente."""
            folder = idioma["folder_name"]
            con_google = motor is None or folder in usar_google

            def con(m):
                # Con Ollama de respaldo, Google tiene un solo intento (sin esperas)
                return mod_translator.translate_sections(
                    secciones=secciones, idiomas_seleccionados=[idioma], work_dir=work_dir,
                    progress_cb=_log, skip_existing=skip, motor=m,
                    insistir=motor is None).get(folder, {})
            if not con_google:
                return con(motor)
            if motor is not None:
                _log(f"  {idioma['display_name']}: se traduce con Google (Configuración › Traducción)")
            try:
                return con(None)
            except Exception as e:
                if motor is None:
                    raise
                _log(f"  [Aviso] Google falló con {idioma['display_name']} ({e}); se traduce con {motor.modelo}")
                return con(motor)

        def necesita_trabajo(idioma):
            return bool(pasos_idioma) and not (
                not idioma["voice"] and ("tts" in pasos_idioma or "mix" in pasos_idioma))

        traduce = bool(pasos.get("translate"))
        ejecutor = ThreadPoolExecutor(1) if traduce else None
        futuros = {}

        def lanzar(k):
            if traduce and k < len(idiomas) and k not in futuros and necesita_trabajo(idiomas[k]):
                _estado(idiomas[k], TRADUCIENDO)
                futuros[k] = ejecutor.submit(traducir, idiomas[k])

        hechos = 0
        total(hechos, len(idiomas))
        try:
            for n, idioma in enumerate(idiomas, start=1):
                nombre = idioma["display_name"]
                k = n - 1
                try:
                    if not pasos_idioma:
                        _estado(idioma, LISTO)
                    elif not necesita_trabajo(idioma):
                        _log(f"\n[{n}/{len(idiomas)}] {nombre}: no tiene voz TTS, se omite.")
                        _estado(idioma, SIN_VOZ)
                    else:
                        avisos = {}
                        if traduce:
                            lanzar(k)
                            avisos = futuros.pop(k).result()
                        lanzar(k + 1)
                        _log(f"\n######## [{n}/{len(idiomas)}] {nombre} ########")
                        if pasos.get("tts"):
                            _estado(idioma, VOZ)
                            mod_tts.generate_tts(
                                idiomas_seleccionados=[idioma], secciones=secciones,
                                work_dir=work_dir, progress_cb=_log, skip_existing=skip)
                        if pasos.get("mix"):
                            _estado(idioma, MEZCLA)
                            mod_mixer.mix_with_music(
                                idiomas_seleccionados=[idioma], secciones=secciones,
                                music_path=music_path, work_dir=work_dir,
                                music_volume_db=float(op["music_volume_db"]),
                                fade_seconds=float(op["fade_seconds"]),
                                progress_cb=_log, skip_existing=skip,
                                cleanup_intermediates=cleanup, music_data=musica)
                        faltan = faltantes(idioma, secciones, work_dir, ultimo)
                        if faltan:
                            detalle = "Faltan las secciones " + ", ".join(faltan)
                            _log(f"  [Error] {nombre}: {detalle}")
                            _estado(idioma, INCOMPLETO, detalle)
                        elif avisos:
                            detalle = "; ".join(f"sección {n}: {', '.join(p[:4])}" for n, p in avisos.items())
                            _estado(idioma, REVISAR, "Palabras dudosas · " + detalle)
                        else:
                            _estado(idioma, LISTO)
                except Cancelado:
                    raise
                except Exception as e:
                    log(f"  [Error] {nombre}: {e}")
                    _estado(idioma, ERROR, str(e))
                    lanzar(k + 1)
                hechos += 1
                total(hechos, len(idiomas))
        finally:
            if ejecutor is not None:
                ejecutor.shutdown(wait=False, cancel_futures=True)

        if pasos.get("generate_js"):
            validos = [i for i in idiomas if estados[i["folder_name"]][0] in TERMINADOS]
            excluidos = [i["display_name"] for i in idiomas if i not in validos]
            _log("\n--- audioDatabase.js ---")
            if excluidos:
                _log("  No se incluyen (no terminaron bien): " + ", ".join(excluidos))
            if validos:
                js_path = os.path.join(work_dir, "audioDatabase.js")
                mod_js.generate_database(
                    secciones=secciones, idiomas_seleccionados=validos,
                    output_path=js_path, base_url_prefix=op["js_base_url_prefix"],
                    progress_cb=_log, motor=motor, usar_google=usar_google)
                resultado["js"] = js_path

        hay_listos = any(e in TERMINADOS for e, _ in estados.values())
        if op["zip"] and not hay_listos:
            _log("\nNo se crea el .zip: ningún idioma terminó bien.")
        elif op["zip"]:
            zip_path = os.path.abspath(work_dir).rstrip("\\/") + ".zip"
            _log(f"\nEmpaquetando {os.path.basename(zip_path)}...")
            crear_zip(work_dir, zip_path)
            resultado["zip"] = zip_path
            _log(f"  {os.path.getsize(zip_path) / (1024 * 1024):.1f} MB")

        _log("\n" + "=" * 60)
        _log("PROCESO COMPLETADO")
        _log("=" * 60)
    except Cancelado:
        resultado["cancelado"] = True
        log("\nProceso detenido por el usuario.")
    finally:
        _motor_actual_limpiar()
        if motor is not None:
            motor.apagar()
    return resultado
