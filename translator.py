"""
Módulo de traducción.

Traduce las secciones del guion a los idiomas seleccionados y guarda
cada sección como '<numero>.txt' dentro de 'work_dir/<folder_name>/'.

Uso desde la GUI:
    translate_sections(
        secciones={'1': {...}, '2': {...}},
        idiomas_seleccionados=[lang_dict, lang_dict, ...],
        work_dir='audios_finales',
        progress_cb=lambda msg: print(msg),
    )

`secciones` es la salida de text_parser.parse_text_file().
`idiomas_seleccionados` es una lista de dicts del módulo languages.
`progress_cb(msg)` es una función opcional para reportar progreso a la GUI.
"""

import os
import time

try:
    from deep_translator import GoogleTranslator
    from deep_translator.exceptions import TooManyRequests
except ImportError as e:
    raise ImportError(
        "Falta la librería 'deep-translator'. Instálala con: "
        "pip install deep-translator"
    ) from e


# Esperas (s) entre reintentos cuando Google devuelve 429
RETRY_WAITS_SECONDS = (15, 60, 180)
# Pausa tras cada traducción correcta, para no superar el límite de Google
PAUSE_BETWEEN_REQUESTS = 0.5


def _log(progress_cb, msg):
    """Reporta progreso al callback si existe, también a stdout."""
    print(msg)
    if progress_cb:
        progress_cb(msg)


def _final_filename(num: str, titulo: str, suffix: str) -> str:
    """Construye el nombre del archivo final con música. Sirve para 'skip_existing'."""
    return f"{num}.{titulo}_{suffix}.mp3"


def translate_with_retry(translator, text: str, progress_cb=None, insistir: bool = True) -> str:
    """
    Traduce `text` reintentando con espera creciente si Google responde
    'demasiadas peticiones' (429). Cualquier otro error se propaga.
    Si tras todos los reintentos sigue bloqueado, lanza la excepción.
    Con insistir=False no espera: hay un traductor local de respaldo y no vale
    la pena perder 4 minutos por sección esperando a Google.
    """
    for wait in (RETRY_WAITS_SECONDS if insistir else ()):
        try:
            result = translator.translate(text)
            time.sleep(PAUSE_BETWEEN_REQUESTS)
            return result
        except TooManyRequests:
            _log(progress_cb, f"  [Aviso] Google limita las peticiones; reintento en {wait}s...")
            time.sleep(wait)
    return translator.translate(text)


def translate_sections(
    secciones: dict,
    idiomas_seleccionados: list,
    work_dir: str = "audios_finales",
    progress_cb=None,
    skip_existing: bool = True,
    motor=None,
    insistir: bool = True,
) -> dict:
    """
    Traduce todas las secciones a todos los idiomas seleccionados.

    Args:
        secciones:             dict {numero: {'titulo': ..., 'contenido': ...}}
        idiomas_seleccionados: list de dicts con keys folder_name, lang_code, ...
        work_dir:              carpeta raíz donde se crean las subcarpetas por idioma
        progress_cb:           callable(msg) opcional para reportar progreso
        skip_existing:         si True, no retraduce secciones cuyo archivo final
                               (con música) ya existe; también omite los .txt que
                               ya existan
        motor:                 traductor local (traductor_local.Ollama) o None
                               para usar Google

    Devuelve {folder: {numero: [palabras dudosas]}} con lo que el motor local
    no pudo dejar limpio (vacío con Google).
    """
    os.makedirs(work_dir, exist_ok=True)
    if motor is not None:
        return _translate_local(secciones, idiomas_seleccionados, work_dir,
                                progress_cb, skip_existing, motor)

    total_idiomas = len(idiomas_seleccionados)
    _log(progress_cb, f"Iniciando traducción a {total_idiomas} idioma(s)...")

    for idx, idioma in enumerate(idiomas_seleccionados, start=1):
        folder = idioma["folder_name"]
        code = idioma["lang_code"]
        suffix = idioma["suffix"]
        display = idioma["display_name"]

        lang_dir = os.path.join(work_dir, folder)
        os.makedirs(lang_dir, exist_ok=True)

        _log(progress_cb, f"\n[{idx}/{total_idiomas}] Traduciendo a {display} ({code})...")

        try:
            translator = GoogleTranslator(source="auto", target=code)
        except Exception as e:
            _log(progress_cb, f"  [Error] No se pudo inicializar el traductor para {display}: {e}")
            continue

        for num, info in secciones.items():
            texto = info["contenido"]
            if not texto:
                continue

            output_file = os.path.join(lang_dir, f"{num}.txt")
            final_audio = os.path.join(lang_dir, _final_filename(num, info["titulo"], suffix))

            if skip_existing and os.path.exists(final_audio):
                _log(progress_cb, f"  Sección {num}: el audio final ya existe, se omite")
                continue
            if skip_existing and os.path.exists(output_file):
                _log(progress_cb, f"  Sección {num}: .txt ya existe, se omite")
                continue

            _log(progress_cb, f"  Traduciendo sección {num}...")
            try:
                texto_traducido = translate_with_retry(translator, texto, progress_cb, insistir)
            except Exception as e:
                # Abortamos en vez de guardar el original: si no, el TTS
                # leería el texto en español con la voz de otro idioma.
                raise RuntimeError(
                    f"Fallo traduciendo la sección {num} a {display}: {e}"
                ) from e
            if not texto_traducido:
                raise RuntimeError(
                    f"Traducción vacía en la sección {num} ({display})"
                )

            with open(output_file, "w", encoding="utf-8") as f:
                f.write(texto_traducido or "")

    _log(progress_cb, "\nTraducción completada.")
    return {}


def _translate_local(secciones, idiomas_seleccionados, work_dir, progress_cb,
                     skip_existing, motor):
    """Igual que con Google, pero cada sección va entera al modelo local y
    varias secciones se traducen a la vez."""
    avisos = {}
    total_idiomas = len(idiomas_seleccionados)
    for idx, idioma in enumerate(idiomas_seleccionados, start=1):
        folder, code = idioma["folder_name"], idioma["lang_code"]
        lang_dir = os.path.join(work_dir, folder)
        os.makedirs(lang_dir, exist_ok=True)
        _log(progress_cb, f"\n[{idx}/{total_idiomas}] Traduciendo a {idioma['display_name']} "
                          f"({code}) con {motor.modelo}...")

        pendientes = []
        for num, info in secciones.items():
            if not info["contenido"]:
                continue
            output_file = os.path.join(lang_dir, f"{num}.txt")
            final_audio = os.path.join(lang_dir, _final_filename(num, info["titulo"], idioma["suffix"]))
            if skip_existing and os.path.exists(final_audio):
                _log(progress_cb, f"  Sección {num}: el audio final ya existe, se omite")
            elif skip_existing and os.path.exists(output_file):
                _log(progress_cb, f"  Sección {num}: .txt ya existe, se omite")
            else:
                pendientes.append(num)

        if code == "es":
            # El guion ya está en español: se usa tal cual
            for num in pendientes:
                with open(os.path.join(lang_dir, f"{num}.txt"), "w", encoding="utf-8") as f:
                    f.write(secciones[num]["contenido"])
            continue

        if pendientes:
            _log(progress_cb, f"  Secciones {', '.join(pendientes)}...")
            t0 = time.time()
            resultados = motor.traducir_varios([secciones[n]["contenido"] for n in pendientes], code)
            for num, (texto, dudosas) in zip(pendientes, resultados):
                if not texto:
                    raise RuntimeError(f"Traducción vacía en la sección {num} ({idioma['display_name']})")
                with open(os.path.join(lang_dir, f"{num}.txt"), "w", encoding="utf-8") as f:
                    f.write(texto)
                if dudosas:
                    avisos.setdefault(folder, {})[num] = dudosas
                    _log(progress_cb, f"  [Aviso] Sección {num}: revisar {', '.join(dudosas[:8])}")
            _log(progress_cb, f"  Listo en {time.time() - t0:.0f} s")

    _log(progress_cb, "\nTraducción completada.")
    return avisos
