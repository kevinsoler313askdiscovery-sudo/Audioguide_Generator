"""
Traducción local con Ollama (modelo por defecto: qwen3:8b).

Ollama solo debe consumir recursos mientras el programa traduce:
    · El programa NO deja Ollama abierto: si no está corriendo, lo enciende
      oculto (`ollama serve`) al empezar y lo apaga al terminar.
    · El proceso se mete en un Job de Windows con KILL_ON_JOB_CLOSE: si el
      programa se cierra o se cae, Windows apaga Ollama y sus subprocesos.
    · Al terminar se pide a Ollama que suelte el modelo de la memoria
      (keep_alive = 0) aunque el Ollama no lo haya encendido el programa.
    · Si Ollama ya estaba abierto por fuera (p. ej. la bandeja de Ollama),
      se usa pero no se cierra.

Cada sección se traduce entera (con contexto) y se revisa: si quedan palabras
en otra escritura (inglés dentro del japonés, chino dentro del tailandés…) o
la respuesta se cortó, se vuelve a pedir hasta REINTENTOS veces y se queda la
mejor. Lo que no se pudo arreglar se devuelve como aviso para revisar a mano.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

URL = "http://127.0.0.1:11434"
MODELO_POR_DEFECTO = "qwen3:8b"
PARALELO = 2          # secciones a la vez (con 4, un modelo de 8B no cabe en 8 GB de GPU)
CONTEXTO = 8192       # tokens por sección (texto + traducción; el tailandés gasta muchos)
ESPERA = 300          # segundos máximos por petición
FALLOS_MOTOR = 3      # intentos si el motor de Ollama se cae o no responde
REINTENTOS = 2
MANTENER = "15m"      # el modelo queda cargado entre idiomas mientras se genera la voz

ACCESO_INICIO = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / \
    "Programs" / "Startup" / "Ollama.lnk"

# Nombre en inglés para el modelo (los modelos siguen mejor las instrucciones en inglés)
NOMBRES = {
    "en": "English", "ar": "Modern Standard Arabic", "eu": "Basque", "bn": "Bengali",
    "ca": "Catalan", "hr": "Croatian", "cs": "Czech", "da": "Danish", "nl": "Dutch",
    "tl": "Filipino (Tagalog)", "fr": "French", "gl": "Galician", "de": "German", "el": "Greek",
    "hi": "Hindi", "hu": "Hungarian", "id": "Indonesian", "it": "Italian", "ja": "Japanese",
    "km": "Khmer", "ko": "Korean", "ms": "Malay", "zh-CN": "Simplified Chinese (Mainland China)",
    "zh-TW": "Traditional Chinese (Taiwan)", "ne": "Nepali", "no": "Norwegian Bokmål",
    "fa": "Persian (Farsi)", "pl": "Polish", "pt": "Brazilian Portuguese", "ru": "Russian",
    "sr": "Serbian in Cyrillic script", "sl": "Slovenian", "sw": "Swahili", "sv": "Swedish",
    "ta": "Tamil", "th": "Thai", "tr": "Turkish", "uk": "Ukrainian", "ur": "Urdu",
    "vi": "Vietnamese", "es": "Spanish",
}

# Escrituras válidas por idioma (primer término del nombre Unicode de cada letra).
# Los idiomas que no están aquí usan el alfabeto latino.
ESCRITURAS = {
    "ar": {"ARABIC"}, "fa": {"ARABIC"}, "ur": {"ARABIC"}, "bn": {"BENGALI"}, "el": {"GREEK"},
    "hi": {"DEVANAGARI"}, "ne": {"DEVANAGARI"}, "km": {"KHMER"}, "ko": {"HANGUL"},
    "ja": {"CJK", "HIRAGANA", "KATAKANA", "KATAKANA-HIRAGANA", "IDEOGRAPHIC"},
    "zh-CN": {"CJK", "IDEOGRAPHIC"}, "zh-TW": {"CJK", "IDEOGRAPHIC"}, "ru": {"CYRILLIC"}, "uk": {"CYRILLIC"},
    "sr": {"CYRILLIC"}, "ta": {"TAMIL"}, "th": {"THAI"},
}

SISTEMA = (
    "You are a professional translator of tourist audio guides. Translate the user's text from "
    "Spanish into {lengua}. Rules: translate everything; do not omit, summarize or add anything; "
    "keep the same paragraphs and line breaks; keep a warm spoken tone for listeners; write place "
    "names and local terms the way {lengua} speakers normally write them; never leave English or "
    "Spanish words untranslated; output only the translation, with no notes, quotes or explanations."
)
SISTEMA_TITULOS = (
    " The input is a numbered list of section titles: return the same numbered list in "
    "{lengua}, one title per line, same numbering."
)


class ErrorOllama(Exception):
    pass


# ---------------------------------------------------------------------
# Revisión de la traducción
# ---------------------------------------------------------------------
def _escritura(c):
    try:
        return unicodedata.name(c).split(" ")[0]
    except ValueError:
        return ""


def _tramos(texto):
    """Tramos seguidos de letras de una misma escritura: «Bangkokの未来» →
    [('LATIN', 'Bangkok'), ('HIRAGANA', 'の'), ('CJK', '未来')]. Sirve también
    para idiomas sin espacios (japonés, chino, tailandés, khmer)."""
    tramos, actual, esc = [], "", None
    for c in texto:
        e = _escritura(c) if c.isalpha() else None
        if e and e == esc:
            actual += c
            continue
        if actual:
            tramos.append((esc, actual))
        actual, esc = (c, e) if e else ("", None)
    if actual:
        tramos.append((esc, actual))
    return tramos


def problemas(texto, original, codigo):
    """Palabras que no deberían estar: otras escrituras, o palabras latinas que
    no vienen del original (nombres como Bangkok o Wat Arun sí valen)."""
    validas = ESCRITURAS.get(codigo, {"LATIN"})
    palabras = {p for p in re.findall(r"[^\W\d_]+", original.lower()) if len(p) >= 3}

    def viene_del_original(t):
        # «Khlong» vale por «khlongs»; «osaic» no vale por «mosaicos»
        t = t.lower()
        return any(p.startswith(t) or t.startswith(p) for p in palabras)

    raras = set()
    for esc, tramo in _tramos(texto):
        if esc in validas:
            continue
        if esc == "LATIN":
            # En un idioma sin alfabeto latino, hasta dos letras sueltas («สุreย») delatan un error
            if len(tramo) >= 2 and not viene_del_original(tramo):
                raras.add(tramo)
        else:
            raras.add(tramo)
    if "<think>" in texto:
        raras.add("<think>")
    return sorted(raras)


# ---------------------------------------------------------------------
# Proceso de Ollama
# ---------------------------------------------------------------------
def ejecutable():
    candidatos = [shutil.which("ollama"),
                  os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama.exe")]
    return next((c for c in candidatos if c and os.path.exists(c)), None)


def _pedir(ruta, datos=None, timeout=10):
    req = urllib.request.Request(URL + ruta, json.dumps(datos).encode() if datos is not None else None,
                                 {"Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=timeout)


def version():
    try:
        with _pedir("/api/version", timeout=2) as r:
            return json.load(r).get("version")
    except (urllib.error.URLError, OSError, ValueError):
        return None


def modelos():
    with _pedir("/api/tags") as r:
        return [m["name"] for m in json.load(r).get("models", [])]


def tiene_modelo(modelo):
    nombres = modelos()
    return modelo in nombres or (":" not in modelo and f"{modelo}:latest" in nombres)


def inicio_automatico():
    return ACCESO_INICIO.exists()


def desactivar_inicio_automatico():
    ACCESO_INICIO.unlink(missing_ok=True)


def procesos_externos():
    """PIDs de Ollama abiertos por fuera del programa (bandeja o servidor)."""
    if sys.platform != "win32":
        return []
    r = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    pids = []
    for linea in r.stdout.splitlines():
        partes = [p.strip('"') for p in linea.split('","')]
        if len(partes) > 1 and partes[0].lower() in ("ollama.exe", "ollama app.exe"):
            pids.append(int(partes[1]))
    return pids


def cerrar_externos():
    for pid in procesos_externos():
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)


def _job_que_mata_al_cerrar(proceso):
    """Mete el proceso en un Job de Windows que se mata al cerrarse su handle,
    es decir, cuando este programa termina (aunque sea a la fuerza)."""
    import ctypes
    from ctypes import wintypes

    class IO(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ulonglong) for n in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class Basica(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class Extendida(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", Basica), ("IoInfo", IO),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    job = k32.CreateJobObjectW(None, None)
    if not job:
        return None
    info = Extendida()
    info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    k32.SetInformationJobObject(wintypes.HANDLE(job), 9, ctypes.byref(info), ctypes.sizeof(info))
    k32.AssignProcessToJobObject(wintypes.HANDLE(job), wintypes.HANDLE(int(proceso._handle)))
    return job


class Ollama:
    """Ollama para una ejecución: encender() → traducir… → apagar()."""

    def __init__(self, modelo=MODELO_POR_DEFECTO, log=print):
        self.modelo = (modelo or MODELO_POR_DEFECTO).strip()
        self.log = log
        self.proceso = None
        self.job = None

    # ----- encendido y apagado -----
    def encender(self, requerir_modelo=True):
        if version():
            self.log(f"Ollama ya estaba abierto; se usa y se deja como estaba.")
        else:
            exe = ejecutable()
            if not exe:
                raise ErrorOllama("Ollama no está instalado. Instálalo desde ollama.com "
                                  "(o con: winget install Ollama.Ollama), o elige Google en Configuración.")
            entorno = {**os.environ, "OLLAMA_NUM_PARALLEL": str(PARALELO), "OLLAMA_FLASH_ATTENTION": "1",
                       "OLLAMA_KV_CACHE_TYPE": "q8_0", "OLLAMA_HOST": "127.0.0.1:11434"}
            self.log("Encendiendo Ollama…")
            self.proceso = subprocess.Popen(
                [exe, "serve"], env=entorno, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if sys.platform == "win32":
                try:
                    self.job = _job_que_mata_al_cerrar(self.proceso)
                except Exception:
                    self.job = None
            for _ in range(60):
                if version():
                    break
                if self.proceso.poll() is not None:
                    raise ErrorOllama("Ollama se cerró al arrancar.")
                time.sleep(0.5)
            else:
                self.apagar()
                raise ErrorOllama("Ollama no respondió al encenderlo.")
        if requerir_modelo and not tiene_modelo(self.modelo):
            self.apagar()
            raise ErrorOllama(f"Falta el modelo {self.modelo}. Descárgalo en Configuración › Traducción.")
        self.log(f"Traductor: Ollama · {self.modelo}")

    def apagar(self):
        """Suelta el modelo de la memoria y, si Ollama lo encendió el programa, lo cierra."""
        try:
            with _pedir("/api/generate", {"model": self.modelo, "keep_alive": 0}, timeout=15):
                pass
        except Exception:
            pass
        if self.proceso is not None:
            if self.job is not None:
                import ctypes
                ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(self.job))  # mata Ollama y su runner
                self.job = None
            if self.proceso.poll() is None:
                self.proceso.terminate()
            try:
                self.proceso.wait(10)
            except subprocess.TimeoutExpired:
                self.proceso.kill()
            self.proceso = None
            self.log("Ollama apagado.")

    def __enter__(self):
        self.encender()
        return self

    def __exit__(self, *_):
        self.apagar()

    # ----- traducción -----
    def _chat(self, sistema, texto, temperatura=0.2, extra=None):
        mensajes = [{"role": "system", "content": sistema}, {"role": "user", "content": texto}]
        if extra:
            mensajes += extra
        datos = {"model": self.modelo, "messages": mensajes, "stream": False, "think": False,
                 "keep_alive": MANTENER,
                 "options": {"temperature": temperatura, "top_p": 0.9, "num_ctx": CONTEXTO}}
        # Si el motor del modelo se cae (falta de memoria, etc.) Ollama lo vuelve
        # a cargar en la petición siguiente: se reintenta antes de rendirse.
        for intento in range(1, FALLOS_MOTOR + 1):
            try:
                with _pedir("/api/chat", datos, timeout=ESPERA) as r:
                    res = json.load(r)
                break
            except urllib.error.HTTPError as e:
                error = f"Ollama respondió {e.code}: {e.read().decode(errors='ignore')[:200]}"
            except (urllib.error.URLError, OSError) as e:
                error = f"Ollama no respondió: {e}"
            if intento == FALLOS_MOTOR:
                raise ErrorOllama(error)
            self.log(f"  [Aviso] {error[:120]} · reintento {intento}/{FALLOS_MOTOR - 1}")
            time.sleep(5)
        salida = re.sub(r"<think>.*?</think>", "", res["message"]["content"], flags=re.S)
        salida = salida.replace("/no_think", "").replace("/think", "").strip()
        return salida, res.get("done_reason", "stop")

    def traducir(self, texto, codigo):
        """Devuelve (traducción, palabras_dudosas). Reintenta si algo falla."""
        lengua = NOMBRES.get(codigo, codigo)
        sistema = SISTEMA.format(lengua=lengua)
        mejor, mejor_malas = None, None
        extra = None
        for intento in range(REINTENTOS + 1):
            salida, fin = self._chat(sistema, texto, 0.2 if intento == 0 else 0.4, extra)
            malas = problemas(salida, texto, codigo)
            if fin != "stop":
                malas = malas + ["(respuesta cortada)"]
            if mejor is None or len(malas) < len(mejor_malas):
                mejor, mejor_malas = salida, malas
            if not malas:
                break
            extra = [{"role": "assistant", "content": salida},
                     {"role": "user", "content":
                         f"These words are not in {lengua}: {', '.join(malas[:20])}. Translate the whole "
                         f"text again into {lengua}, translating or transliterating those words. "
                         "Output only the translation."}]
        return mejor, mejor_malas

    def traducir_varios(self, textos, codigo):
        """Traduce varios textos a la vez (PARALELO peticiones). Misma salida que traducir()."""
        with ThreadPoolExecutor(PARALELO) as ex:
            return list(ex.map(lambda t: self.traducir(t, codigo), textos))

    def traducir_titulos(self, titulos, codigo, contexto=""):
        """`contexto`: comienzo del guion, para que el modelo sepa de qué tratan
        los títulos (sin él, «BIENVENIDA» llegó a transcribirse en japonés)."""
        lengua = NOMBRES.get(codigo, codigo)
        # En mayúsculas el modelo los trata como siglas o nombres: se pasan a tipo
        # oración y, si el original venía en mayúsculas, se devuelven en mayúsculas
        mayusculas = [t.isupper() for t in titulos]
        titulos = [t.capitalize() if m else t for t, m in zip(titulos, mayusculas)]
        resultado = self._traducir_titulos(titulos, codigo, lengua, contexto)
        return [r.upper() if m else r for r, m in zip(resultado, mayusculas)]

    def _traducir_titulos(self, titulos, codigo, lengua, contexto):
        lista = "\n".join(f"{i}. {t}" for i, t in enumerate(titulos, 1))
        if contexto:
            lista = (f"Context (do not translate): these are the section titles of a tourist audio guide "
                     f"that begins like this: «{contexto[:600]}»\n\nTitles:\n{lista}")
        # Se queda con la respuesta que tenga menos títulos sospechosos: con otra
        # escritura mezclada o demasiado largos (el modelo a veces copia texto).
        mejor, mejor_malos = None, None
        for intento in range(REINTENTOS + 1):
            salida, _ = self._chat(SISTEMA.format(lengua=lengua) + SISTEMA_TITULOS.format(lengua=lengua),
                                   lista, 0.2 if intento == 0 else 0.4)
            lineas = [re.sub(r"^\s*\d+\s*[.)]\s*", "", l).strip()
                      for l in salida.splitlines() if re.match(r"^\s*\d+\s*[.)]", l)]
            if len(lineas) != len(titulos):
                continue
            malos = sum(1 for t, l in zip(titulos, lineas)
                        if problemas(l, t + " " + contexto, codigo) or len(l) > 3 * len(t) + 20)
            if mejor is None or malos < mejor_malos:
                mejor, mejor_malos = lineas, malos
            if not malos:
                break
        if mejor is not None:
            return mejor
        # Último recurso: uno por uno
        return [self.traducir(t, codigo)[0].splitlines()[0] for t in titulos]

    # ----- descarga del modelo -----
    def descargar_modelo(self, progreso=None):
        """progreso(estado, hecho, total)."""
        with _pedir("/api/pull", {"model": self.modelo, "stream": True}, timeout=3600) as r:
            for linea in r:
                if not linea.strip():
                    continue
                d = json.loads(linea)
                if "error" in d:
                    raise ErrorOllama(d["error"])
                if progreso:
                    progreso(d.get("status", ""), d.get("completed", 0), d.get("total", 0))


def estado(modelo):
    """Resumen para Configuración. Si Ollama está cerrado lo enciende un momento
    para ver los modelos y lo vuelve a apagar."""
    info = {"instalado": ejecutable() is not None, "abierto_por_fuera": version() is not None,
            "version": None, "inicio_automatico": inicio_automatico(), "modelo": modelo,
            "modelo_descargado": None}
    if not info["instalado"] and not info["abierto_por_fuera"]:
        return info
    o = Ollama(modelo, log=lambda m: None)
    o.encender(requerir_modelo=False)
    try:
        info["version"] = version()
        info["modelo_descargado"] = tiene_modelo(modelo)
    finally:
        if o.proceso is not None:
            o.apagar()
    return info
