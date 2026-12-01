"""
Módulo de generación de voz (Text-to-Speech) con edge-tts.

Para cada idioma seleccionado, lee los archivos '<num>.txt' de
'work_dir/<folder_name>/' y genera el correspondiente '<num>.mp3'.

Idiomas sin voz disponible (ej: Vasco/Basque) se omiten con un warning.
"""

import os
import asyncio

try:
    import edge_tts
except ImportError as e:
    raise ImportError(
        "Falta la librería 'edge-tts'. Instálala con: pip install edge-tts"
    ) from e


# Configuración de la voz (ajustable)
RATE = "+0%"     # Velocidad
VOLUME = "+0%"   # Volumen
PITCH = "+0Hz"   # Tono

# Verificación de audio completo
TTS_ATTEMPTS = 3       # Intentos por sección
TTS_PARALELO = 4       # Secciones que se generan a la vez
MIN_COVERAGE = 0.95    # Fracción mínima del texto que debe haberse leído
# Si ningún intento llega a MIN_COVERAGE, se acepta el mejor si pasa de esto: en
# urdu Edge marca leído el 94-95 % de un texto que sí lee entero (no cuenta
# algunos signos), y la sección quedaba sin audio
MIN_COVERAGE_ACEPTABLE = 0.90
# Tiempo máximo por intento: a veces la conexión con Edge queda abierta sin
# mandar nada y, sin tope, el programa esperaba para siempre (pasó 2 horas)
TTS_TIEMPO_BASE = 90   # s
TTS_TIEMPO_POR_CARACTER = 0.05


def _log(progress_cb, msg):
    print(msg)
    if progress_cb:
        progress_cb(msg)


def _final_filename(num: str, titulo: str, suffix: str) -> str:
    """Construye el nombre del archivo final con música. Sirve para 'skip_existing'."""
    return f"{num}.{titulo}_{suffix}.mp3"


def _alnum_count(s: str) -> int:
    return sum(1 for c in s if c.isalnum())


_voces_cache = None


async def _alternativas(voice: str) -> list:
    """Otras voces de Edge del mismo idioma y país (primero las del mismo género).
    Algunas voces rechazan ciertos textos de forma intermitente («No audio was
    received»): p. ej. th-TH-PremwadeeNeural con partes de un guion que
    th-TH-NiwatNeural lee sin problema."""
    global _voces_cache
    if _voces_cache is None:
        try:
            _voces_cache = await edge_tts.list_voices()
        except Exception:
            _voces_cache = []
    propia = next((v for v in _voces_cache if v["ShortName"] == voice), None)
    if not propia:
        return []
    otras = [v for v in _voces_cache if v["Locale"] == propia["Locale"] and v["ShortName"] != voice]
    otras.sort(key=lambda v: v.get("Gender") != propia.get("Gender"))
    return [v["ShortName"] for v in otras]


async def _generate_audio(text: str, voice: str, output_path: str, progress_cb=None):
    """
    Genera el .mp3 con la voz del idioma y, si Edge no lo consigue tras
    TTS_ATTEMPTS intentos, con otra voz del mismo idioma.
    """
    try:
        await _generate_with_voice(text, voice, output_path, progress_cb, TTS_ATTEMPTS)
        return
    except RuntimeError as e:
        error = e
    for alternativa in await _alternativas(voice):
        _log(progress_cb, f"    [Aviso] La voz {voice} no pudo leer esta sección; "
                          f"se usa {alternativa}.")
        try:
            await _generate_with_voice(text, alternativa, output_path, progress_cb, 2)
            return
        except RuntimeError as e:
            error = e
    raise error


async def _generate_with_voice(text: str, voice: str, output_path: str, progress_cb, attempts: int):
    """
    Genera un .mp3 a partir de texto usando edge-tts.

    Edge TTS a veces devuelve el audio incompleto sin dar error. Para detectarlo
    se comparan las frases que el servicio dice haber leído con el texto de
    entrada; si falta más de un MIN_COVERAGE, se reintenta (con una espera
    creciente: muchos fallos son pasajeros).
    """
    expected = _alnum_count(text)
    coverage = 0.0
    intento = output_path + ".intento"
    mejor, mejor_cobertura = output_path + ".mejor", 0.0
    TTS_ATTEMPTS = attempts
    for attempt in range(1, TTS_ATTEMPTS + 1):
        if attempt > 1:
            await asyncio.sleep(3 * (attempt - 1))
        communicate = edge_tts.Communicate(
            text, voice, rate=RATE, volume=VOLUME, pitch=PITCH,
            boundary="SentenceBoundary",
        )
        leido = [0]

        async def escribir():
            with open(intento, "wb") as f:
                async for chunk in communicate.stream():
                    if chunk["type"] == "audio":
                        f.write(chunk["data"])
                    else:
                        leido[0] += _alnum_count(chunk.get("text", ""))

        limite = TTS_TIEMPO_BASE + TTS_TIEMPO_POR_CARACTER * len(text)
        try:
            await asyncio.wait_for(escribir(), limite)
        except asyncio.TimeoutError:
            last_error = f"Edge no respondió en {limite:.0f} s"
            _log(progress_cb, f"    [Aviso] {last_error} · reintento {attempt}/{TTS_ATTEMPTS}...")
            continue
        except Exception as e:
            # Fallos pasajeros del servicio (p. ej. "No audio was received")
            last_error = str(e)
            _log(progress_cb, f"    [Aviso] {e} · reintento {attempt}/{TTS_ATTEMPTS}...")
            continue
        spoken = leido[0]
        coverage = spoken / expected if expected else 1.0
        if coverage >= MIN_COVERAGE:
            os.replace(intento, output_path)
            if os.path.exists(mejor):
                os.remove(mejor)
            return
        if coverage > mejor_cobertura:
            mejor_cobertura = coverage
            os.replace(intento, mejor)
        last_error = f"audio incompleto ({coverage:.0%} del texto)"
        _log(progress_cb, f"    [Aviso] Audio incompleto ({coverage:.0%} del texto), "
                          f"reintento {attempt}/{TTS_ATTEMPTS}...")
    if os.path.exists(intento):
        os.remove(intento)
    if mejor_cobertura >= MIN_COVERAGE_ACEPTABLE:
        os.replace(mejor, output_path)
        _log(progress_cb, f"    [Aviso] Se usa el mejor intento ({mejor_cobertura:.0%} del texto según Edge)")
        return
    if os.path.exists(mejor):
        os.remove(mejor)
    if os.path.exists(output_path):
        os.remove(output_path)
    raise RuntimeError(f"Edge TTS falló tras {TTS_ATTEMPTS} intentos: {last_error}")


async def _process_language(idioma: dict, secciones: dict, work_dir: str,
                            progress_cb, skip_existing: bool):
    """Procesa todos los .txt de un idioma generando los .mp3."""
    folder = idioma["folder_name"]
    voice = idioma["voice"]
    suffix = idioma["suffix"]
    display = idioma["display_name"]

    folder_path = os.path.join(work_dir, folder)
    if not os.path.isdir(folder_path):
        _log(progress_cb, f"  [Aviso] Carpeta no existe: {folder_path}. Saltando {display}.")
        return

    if not voice:
        _log(progress_cb, f"  [Aviso] {display} no tiene voz TTS disponible. Saltando.")
        return

    _log(progress_cb, f"\n=== TTS · {display}  (voz: {voice}) ===")

    # Si tenemos secciones, iteramos por número para usarlo en el skip
    if secciones:
        items = list(secciones.items())
    else:
        # Fallback: leer del disco si no se pasaron secciones
        txt_files = [f for f in os.listdir(folder_path) if f.endswith(".txt")]
        txt_files.sort(
            key=lambda x: int(os.path.splitext(x)[0])
            if os.path.splitext(x)[0].isdigit()
            else 0
        )
        items = [(os.path.splitext(f)[0], None) for f in txt_files]

    pendientes = []
    for num, info in items:
        file_path = os.path.join(folder_path, f"{num}.txt")
        output_path = os.path.join(folder_path, f"{num}.mp3")

        # Si ya existe el audio FINAL con música, saltamos todo
        if info and skip_existing:
            final_audio = os.path.join(
                folder_path, _final_filename(num, info["titulo"], suffix)
            )
            if os.path.exists(final_audio):
                _log(progress_cb, f"  Sección {num}: audio final ya existe, se omite")
                continue

        if skip_existing and os.path.exists(output_path):
            _log(progress_cb, f"  {num}.mp3: ya existe, se omite")
            continue

        if not os.path.exists(file_path):
            _log(progress_cb, f"  [Aviso] No existe {file_path}. Saltando.")
            continue

        with open(file_path, "r", encoding="utf-8") as f:
            text = f.read().strip()

        if not text:
            _log(progress_cb, f"  {num}.txt: vacío, se omite")
            continue

        pendientes.append((num, text, output_path))

    # Varias secciones a la vez: Edge tarda lo mismo por petición y, una por una,
    # un guion de 17 secciones largas tomaba ~12 minutos por idioma
    limite = asyncio.Semaphore(TTS_PARALELO)

    async def una(num, text, output_path):
        async with limite:
            _log(progress_cb, f"  Generando {num}.mp3...")
            try:
                await _generate_audio(text, voice, output_path, progress_cb)
            except Exception as e:
                _log(progress_cb, f"  [Error] {num}.txt: {e}")

    await asyncio.gather(*(una(*p) for p in pendientes))


async def _run(idiomas_seleccionados, secciones, work_dir, progress_cb, skip_existing):
    for idioma in idiomas_seleccionados:
        await _process_language(idioma, secciones, work_dir, progress_cb, skip_existing)


def generate_tts(
    idiomas_seleccionados: list,
    secciones: dict = None,
    work_dir: str = "audios_finales",
    progress_cb=None,
    skip_existing: bool = True,
) -> None:
    """
    Punto de entrada síncrono para usar desde la GUI.

    Args:
        idiomas_seleccionados: lista de dicts del módulo languages
        secciones:             dict de text_parser.parse_text_file() (opcional)
                               Si se pasa, se usa para detectar si el audio final
                               ya existe y omitir TTS.
        work_dir:              carpeta raíz donde están las subcarpetas con los .txt
        progress_cb:           callable(msg) opcional
        skip_existing:         si True, no regenera .mp3 que ya existen
    """
    if not idiomas_seleccionados:
        _log(progress_cb, "No hay idiomas seleccionados para TTS.")
        return

    _log(progress_cb, f"Iniciando TTS para {len(idiomas_seleccionados)} idioma(s)...")
    asyncio.run(_run(
        idiomas_seleccionados, secciones, work_dir, progress_cb, skip_existing
    ))
    _log(progress_cb, "\nGeneración de TTS completada.")
