"""
Traducción local con MADLAD-400 (Google, Apache 2.0): un modelo entrenado solo
para traducir, con más de 400 idiomas (todos los del programa).

Corre dentro del propio programa con CTranslate2: no hay que instalar nada
aparte. El modelo (versión int8 de Nextcloud, unos 3 GB) se descarga la primera
vez en %LOCALAPPDATA%/Audioguias/modelos. Usa la tarjeta gráfica si hay una
NVIDIA; si no, el procesador (mucho más lento).

Misma interfaz que traductor_local.Ollama: encender, apagar, interrumpir,
traducir_varios y traducir_titulos.
"""

import html
import os
import re
import threading
import urllib.request
from pathlib import Path

from traductor_local import problemas, se_repite

REPO = "Nextcloud-AI/madlad400-3b-mt-ct2-int8"
ARCHIVOS = ("config.json", "shared_vocabulary.json", "spiece.model", "model.bin")
NOMBRE = "MADLAD-400 3B"
CARPETA = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Audioguias" / "modelos" / "madlad400-3b"

TROZO = 350        # caracteres por trozo: el modelo se entrenó con textos cortos
LOTE = 16          # trozos que se traducen a la vez en la tarjeta gráfica
HAZ = 4            # beam search: algo más lento, pero mejor que traducir a la primera

# Códigos del programa que MADLAD escribe distinto
ETIQUETAS = {"zh-CN": "zh", "zh-TW": "zh_Hant", "tl": "fil", "iw": "he"}


def instalado(carpeta=CARPETA):
    return all((Path(carpeta) / a).exists() for a in ARCHIVOS)


def descargar(progreso=None, carpeta=CARPETA):
    """Descarga el modelo desde Hugging Face. progreso(texto) opcional."""
    carpeta = Path(carpeta)
    carpeta.mkdir(parents=True, exist_ok=True)
    for archivo in ARCHIVOS:
        destino = carpeta / archivo
        if destino.exists():
            continue
        url = f"https://huggingface.co/{REPO}/resolve/main/{archivo}"
        parcial = destino.with_suffix(destino.suffix + ".part")
        with urllib.request.urlopen(url, timeout=60) as r, open(parcial, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            hecho, ultimo = 0, -1
            while bloque := r.read(1 << 20):
                f.write(bloque)
                hecho += len(bloque)
                pct = int(hecho * 100 / total) if total else 0
                if progreso and pct != ultimo and total > 10_000_000:
                    ultimo = pct
                    progreso(f"Descargando {NOMBRE}: {pct}% de {total / 1e9:.1f} GB")
        os.replace(parcial, destino)


def _carpetas_cuda():
    """Donde puede estar cuBLAS 12, que CTranslate2 necesita para la tarjeta:
    la copia del programa o la que trae Ollama."""
    locales = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    return [CARPETA.parent / "cuda", locales / "Programs" / "Ollama" / "lib" / "ollama" / "cuda_v12"]


def _cuda_disponible():
    for c in _carpetas_cuda():
        if (c / "cublas64_12.dll").exists() and (c / "cublasLt64_12.dll").exists():
            return c
    return None


def descargar_cuda(progreso=None):
    """Baja cuBLAS 12 de PyPI (paquete oficial de NVIDIA) y deja sus DLL en
    modelos/cuda. Solo hace falta en equipos sin Ollama."""
    import json
    import zipfile
    destino = CARPETA.parent / "cuda"
    destino.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen("https://pypi.org/pypi/nvidia-cublas-cu12/json", timeout=30) as r:
        datos = json.load(r)
    rueda = next(u for u in datos["urls"] if u["filename"].endswith("win_amd64.whl"))
    temporal = destino / "cublas.whl.part"
    with urllib.request.urlopen(rueda["url"], timeout=60) as r, open(temporal, "wb") as f:
        total, hecho, ultimo = rueda["size"], 0, -1
        while bloque := r.read(1 << 20):
            f.write(bloque)
            hecho += len(bloque)
            pct = hecho * 100 // total
            if progreso and pct != ultimo:
                ultimo = pct
                progreso(f"Descargando las librerías de NVIDIA: {pct}% de {total / 1e9:.1f} GB")
    with zipfile.ZipFile(temporal) as z:
        for nombre in z.namelist():
            if nombre.lower().endswith(".dll"):
                with z.open(nombre) as o, open(destino / Path(nombre).name, "wb") as f:
                    f.write(o.read())
    temporal.unlink()


def _trozos(texto):
    """Párrafos, y los largos partidos por oraciones en trozos de hasta TROZO
    caracteres. Devuelve [(indice_parrafo, trozo)] para rearmar los párrafos."""
    salida = []
    for i, parrafo in enumerate(p.strip() for p in texto.split("\n")):
        if not parrafo:
            continue
        actual = ""
        for oracion in re.split(r"(?<=[.!?…;:])\s+", parrafo):
            if actual and len(actual) + 1 + len(oracion) > TROZO:
                salida.append((i, actual))
                actual = oracion
            else:
                actual = f"{actual} {oracion}".strip()
        if actual:
            salida.append((i, actual))
    return salida


class Madlad:
    def __init__(self, log=print, carpeta=CARPETA):
        self.log = log
        self.carpeta = Path(carpeta)
        self.modelo = NOMBRE
        self._traductor = None
        self._tokens = None
        self._parar = threading.Event()
        self._candado = threading.Lock()

    # -------------------------------------------------------------- ciclo de vida
    def encender(self, requerir_modelo=True):
        import ctranslate2
        import sentencepiece

        if not instalado(self.carpeta):
            self.log(f"Descargando {NOMBRE} (unos 3 GB, solo la primera vez)...")
            descargar(self.log, self.carpeta)
        gpu = ctranslate2.get_cuda_device_count() > 0
        if gpu:
            cuda = _cuda_disponible()
            if cuda is None:
                try:
                    descargar_cuda(self.log)
                    cuda = _cuda_disponible()
                except Exception as e:
                    self.log(f"  [Aviso] No se pudieron bajar las librerías de NVIDIA ({e})")
            if cuda is None:
                gpu = False
            else:
                os.environ["PATH"] = f"{cuda}{os.pathsep}{os.environ.get('PATH', '')}"
                os.add_dll_directory(str(cuda))
        self._traductor = ctranslate2.Translator(
            str(self.carpeta), device="cuda" if gpu else "cpu",
            compute_type="int8_float16" if gpu else "int8")
        self._tokens = sentencepiece.SentencePieceProcessor(model_file=str(self.carpeta / "spiece.model"))
        self.log(f"Traductor: {NOMBRE} en {'la tarjeta gráfica' if gpu else 'el procesador (lento)'}")

    def apagar(self):
        with self._candado:
            self._traductor = None
            self._tokens = None

    def interrumpir(self):
        self._parar.set()

    def __enter__(self):
        self.encender()
        return self

    def __exit__(self, *_):
        self.apagar()

    # -------------------------------------------------------------- traducción
    def _etiqueta(self, codigo):
        return f"<2{ETIQUETAS.get(codigo, codigo)}>"

    def _traducir_lista(self, textos, codigo, **ajustes):
        if self._parar.is_set():
            raise RuntimeError("Traducción detenida")
        if self._traductor is None:
            raise RuntimeError("El traductor no está encendido")
        etiqueta = self._etiqueta(codigo)
        # Igual que el tokenizador original: «▁», etiqueta, texto y </s>. Sin el
        # «▁» inicial las frases cortas salen mal («I love pizza!» → «eu a...») y
        # sin </s> el modelo sigue escribiendo («…la capital del mundo»)
        entradas = [self._tokens.encode(f"{etiqueta} {t}", out_type=str) + ["</s>"] for t in textos]
        opciones = dict(beam_size=HAZ, max_batch_size=LOTE, max_decoding_length=512,
                        repetition_penalty=1.1, no_repeat_ngram_size=0)
        opciones.update(ajustes)
        with self._candado:
            resultados = self._traductor.translate_batch(entradas, **opciones)
        salida = []
        for r in resultados:
            texto = html.unescape(self._tokens.decode(r.hypotheses[0])).strip()
            salida.append(texto)
        return salida

    def _traducir_trozos(self, trozos, codigo):
        """Traduce y, si un trozo sale con palabras de otra escritura o en bucle,
        lo rehace oración por oración y luego con muestreo."""
        traducidos = self._traducir_lista(trozos, codigo)
        for i, (orig, trad) in enumerate(zip(trozos, traducidos)):
            if not (problemas(trad, orig, codigo) or se_repite(trad) or not trad):
                continue
            oraciones = [o for o in re.split(r"(?<=[.!?…;:])\s+", orig) if o]
            nuevo = " ".join(self._traducir_lista(oraciones, codigo))
            if problemas(nuevo, orig, codigo) or se_repite(nuevo):
                otro = " ".join(self._traducir_lista(oraciones, codigo, beam_size=1,
                                                     sampling_topk=10, sampling_temperature=0.7))
                if len(problemas(otro, orig, codigo)) < len(problemas(nuevo, orig, codigo)):
                    nuevo = otro
            if len(problemas(nuevo, orig, codigo)) <= len(problemas(trad, orig, codigo)):
                traducidos[i] = nuevo
        return traducidos

    def traducir(self, texto, codigo):
        return self.traducir_varios([texto], codigo)[0][0]

    def traducir_varios(self, textos, codigo, revisar=None, origen="Spanish"):
        """[(traduccion, palabras_dudosas)] en el mismo orden que `textos`.
        Todos los trozos de todas las secciones van juntos a la tarjeta."""
        partes = [_trozos(t) for t in textos]
        planos = [trozo for p in partes for _, trozo in p]
        traducidos = iter(self._traducir_trozos(planos, codigo)) if planos else iter(())
        salida = []
        for texto, p in zip(textos, partes):
            parrafos = {}
            for indice, _ in p:
                parrafos.setdefault(indice, []).append(next(traducidos))
            junto = "\n".join(" ".join(v) for _, v in sorted(parrafos.items()))
            salida.append((junto, problemas(junto, texto, codigo)))
        return salida

    def traducir_titulos(self, titulos, codigo, contexto=""):
        """Los títulos vienen en mayúsculas; el modelo traduce mejor en minúsculas.
        Se traducen uno por uno y se devuelven en mayúsculas donde la escritura las tiene."""
        def suave(t):
            return " | ".join(p.strip().capitalize() for p in t.split("|"))
        traducidos = self._traducir_lista([suave(t) for t in titulos], codigo)
        salida = []
        for original, t in zip(titulos, traducidos):
            t = t.replace(" | ", " · ").replace("|", "·").strip()
            if not t or se_repite(t, 8, 3):
                t = original
            salida.append(t.upper() if original.isupper() else t)
        return salida
