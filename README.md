# Audioguías · generador multilenguaje v3

Programa de escritorio para Windows que produce audioguías turísticas en hasta
42 idiomas a partir de un único guion en español: traducción, voz neuronal,
mezcla con música de fondo y `audioDatabase.js` para la app de la audioguía.

Se instala como un solo `Audioguias.exe` (no hace falta Python) y se actualiza
solo desde GitHub con el botón **Buscar actualización**.

## Instalación en un equipo nuevo

En PowerShell:

```powershell
irm https://raw.githubusercontent.com/kevinsoler313askdiscovery-sudo/Audioguide_Generator/master/instalar.ps1 | iex
```

`instalar.ps1` descarga el `.exe` de la última Release, comprueba su SHA-256,
lo deja en `%LOCALAPPDATA%\Programs\Audioguias` (no pide administrador), crea
los accesos directos en el escritorio y el menú Inicio, y lo abre. Se puede
volver a correr para reinstalar.

También vale descargar `Audioguias.exe` a mano desde la página de Releases y,
dentro del programa, usar **Configuración › Crear accesos directos**. La
primera vez Windows SmartScreen puede avisar porque el .exe no está firmado:
«Más información › Ejecutar de todas formas».

Requiere conexión a internet para la voz (Microsoft Edge TTS). La traducción
se hace en el propio equipo con MADLAD-400 (ver abajo); también puede hacerse
con Ollama o en línea con Google.

## Traducción con MADLAD-400 (por defecto)

[MADLAD-400](https://huggingface.co/google/madlad400-3b-mt) es un modelo de
traducción de Google, de código abierto (Apache 2.0, permite uso comercial),
con más de 400 idiomas: cubre los 42 del programa. Corre dentro del propio
programa con [CTranslate2](https://github.com/OpenNMT/CTranslate2): no hay que
instalar nada, no tiene límites y no se bloquea.

- La primera vez descarga el modelo (versión int8 de
  `Nextcloud-AI/madlad400-3b-mt-ct2-int8`, unos 3 GB) en
  `%LOCALAPPDATA%\Audioguias\modelos`.
- Con tarjeta NVIDIA traduce un idioma completo en unos 30 segundos (Ollama
  tardaba de 5 a 15 minutos). Necesita cuBLAS 12: usa el que trae Ollama si
  está instalado y, si no, lo baja del paquete oficial de NVIDIA en PyPI. Sin
  tarjeta NVIDIA traduce con el procesador, mucho más lento.
- Se traduce por trozos de un párrafo (hasta 350 caracteres). Oración por
  oración se salta menos texto, pero en japonés inventaba frases.
- Si un trozo sale con palabras de otra escritura o en bucle, se rehace
  oración por oración y luego con muestreo; lo que quede va a **Revisar**.
- El formato de entrada es delicado: «▁», la etiqueta `<2xx>`, el texto y
  `</s>`. Sin el «▁» inicial las frases cortas salían mal («I love pizza!» →
  «eu a...»); sin `</s>` el modelo seguía escribiendo de más.

Comparado el 2026-11-30 en este equipo (RTX 3060 Ti): árabe y euskera salen
bien (el euskera con Ollama era malo); en japonés a veces se salta una frase.
Algunos títulos cortos salen mal (en urdu, «Mercado de amuletos» → «mercado de
milagros»): conviene revisarlos antes de publicar.

## Traducción con Ollama (alternativa)

En **Configuración › Traducción** se puede elegir [Ollama](https://ollama.com).
Se recomienda una tarjeta gráfica con 8 GB; sin ella funciona, pero mucho más
lento.

- **Modelo principal: `gemma3:4b`** (3,3 GB). Cabe entero en 8 GB de GPU, es
  rápido y entiende bien el sentido.
- **Respaldo: `qwen3:8b`** (5,2 GB). Rehace solo los trozos donde gemma deja
  palabras de otro idioma (pasa en khmer).
- **Segunda pasada de revisión** (activada): el modelo compara su traducción con
  el original y la corrige. Casi duplica el tiempo de traducción.
- **Idiomas con Google** (por defecto, euskera, que los modelos locales
  traducen mal): un solo intento; si Google bloquea, se traduce con Ollama.

Comparación hecha el 2026-11-30 con este equipo (RTX 3060 Ti de 8 GB):
`gemma3:12b` no cabe en la tarjeta y es 3 a 5 veces más lento; `qwen3:8b`
solo cometía errores graves de sentido en árabe.

1. Instalar Ollama (una vez por equipo):

   ```powershell
   winget install Ollama.Ollama
   ```

2. En **Configuración › Traducción**, **Comprobar Ollama**:
   - **Descargar** los modelos que falten.
   - **Que Ollama no arranque con Windows**: quita el acceso directo que deja
     el instalador en la carpeta de inicio.
   - **Cerrar el Ollama abierto ahora**, si quedó abierto desde la instalación.

**Ollama solo consume mientras se traduce.** El programa lo enciende oculto al
empezar a generar y, al terminar, le pide soltar los modelos de la tarjeta
gráfica y lo cierra. **Detener** lo apaga al instante. Si el programa se cierra
o se cae a mitad, Windows cierra Ollama con él (el proceso va en un *Job* con
`KILL_ON_JOB_CLOSE`). Si Ollama ya estaba abierto por fuera, el programa lo usa
pero no lo cierra.

Cómo se traduce:

- Cada sección se parte en trozos de hasta 1.500 caracteres (párrafos
  completos). Con secciones enteras de 4.000 caracteres, en árabe una petición
  pasaba de 5 minutos.
- Hay un tope de lo que el modelo puede escribir y se detectan los bucles: sin
  tope, en euskera llegó a repetir «diren izan…» 25 minutos. Si hay bucle, se
  pide de nuevo con otros ajustes.
- Si quedan palabras en otra escritura (inglés dentro del japonés, chino dentro
  del tailandés…), se reintenta y luego se prueba con el modelo de respaldo. Lo
  que no se arregla deja el idioma en **Revisar**, con las palabras en la tabla.
  Esos idiomas sí entran en `audioDatabase.js`.
- Mientras un idioma genera la voz, Ollama ya traduce el siguiente.

Los títulos de `audioDatabase.js` se traducen todos juntos, con el comienzo del
guion como contexto. En idiomas asiáticos pueden traer nombres mal transcritos:
conviene revisarlos antes de publicar. En euskera, khmer y otros idiomas
minoritarios, la traducción local conviene que la revise un hablante nativo.

## Voz

Se generan 4 secciones a la vez (antes, una por una: unos 12 minutos por
idioma con un guion largo; ahora, alrededor de 1).

Cada intento tiene un tiempo máximo (90 s más 0,05 s por carácter): la
conexión con Edge a veces queda abierta sin mandar nada y el programa se quedaba
esperando para siempre (pasó 2 horas con el chino).

Edge TTS a veces rechaza un texto con una voz concreta («No audio was
received») o lo lee incompleto; le ha pasado de forma intermitente a la voz
tailandesa femenina. Cada sección se intenta 3 veces con esperas crecientes y,
si sigue fallando, se genera con otra voz del mismo idioma (en tailandés,
th-TH-NiwatNeural). El registro indica cuándo se usó la voz alternativa.

Si ningún intento llega al 95 % del texto según Edge, se usa el mejor si pasa
del 90 %: en urdu Edge da por leído el 95 % de un texto que lee entero (no
cuenta algunos signos) y la sección quedaba sin audio.

## Uso

**Generar**

1. **Guion y música.** El guion es un `.txt` en UTF-8 con una sección por
   bloque (`1 – TÍTULO` o `1. TÍTULO`, en mayúsculas, y su texto debajo); se muestran las secciones
   detectadas y las que no tienen texto. La música puede ser .mp3, .wav, .m4a,
   .ogg o .flac; si la voz dura más, se repite con fundido. **Proyecto** es el
   nombre de la subcarpeta de salida (por defecto, la carpeta del guion si este
   se llama `texto.txt`).
2. **Pasos y opciones.** Traducción, voz, mezcla y `audioDatabase.js`; volumen
   de la música (dB) y fade-out. «Omitir lo ya generado» retoma una audioguía a
   medias; «Conservar intermedios» deja los `.txt` y la voz sin música.
3. **Idiomas.** Botones Todos / Ninguno.
4. **GENERAR.** Se procesa idioma por idioma (traducción → voz → mezcla) y al
   final `audioDatabase.js`. La tabla muestra el estado de cada idioma:
   - **Listo**: todas sus secciones tienen audio.
   - **Incompleto**: faltan secciones (el detalle dice cuáles); se vuelve a
     generar con «Omitir lo ya generado» y solo se rehace lo que falta.
   - **Revisar**: tiene todos sus audios, pero la traducción dejó palabras
     dudosas (se muestran en la tabla).
   - **Error**: el idioma falló (p. ej. Google bloqueó la traducción); los
     demás siguen.

   `audioDatabase.js` incluye los idiomas en **Listo** y **Revisar**. **Detener**
   termina en cuanto acaba la petición en curso (las esperas por el límite de
   Google pueden tardar hasta 3 minutos).

Resultado, en `<carpeta de salida>/<proyecto>/`:

```
grand_palace/
├── audioDatabase.js
├── english/
│   ├── 1.introduccion_bienvenida_en.mp3
│   └── ...
└── japanese/
    └── ...
```

y, si se marcó, `grand_palace.zip` al lado.

**Configuración**

- Carpeta de salida (por defecto `Documentos\Audioguias`).
- Traducción: MADLAD-400 (local, por defecto), Ollama (local) o Google (en
  línea), y el modelo de Ollama.
- Prefijo de las URL en `audioDatabase.js` (por defecto `BASE_URL + `).
- Tema oscuro o claro.
- Versión, **Buscar actualización** y buscar al abrir el programa.

La primera vez el programa abre en Configuración. Cada selección se guarda en
cuanto cambia (en el registro de Windows, `HKCU\Software\ASKDISCOVERY`) y se
recupera al abrir; las actualizaciones no la tocan. Para probar sin tocar esos
ajustes: `set AUDIOGUIAS_PERFIL=Prueba` antes de abrir el programa.

## Versiones y actualización

La versión está en `VERSION` (`X.Y.Z`). Cada versión publicada es una Release
de GitHub con etiqueta `vX.Y.Z` y dos archivos: `Audioguias.exe` y
`Audioguias.exe.sha256`.

**Buscar actualización** consulta la última Release. Si es más nueva,
**Actualizar**:

1. Descarga el `.exe` nuevo junto al actual y comprueba tamaño y SHA-256.
2. Renombra el actual a `Audioguias.exe.old` y pone el nuevo en su lugar.
3. Abre la versión nueva y se cierra; la nueva borra el `.old`.

No se puede actualizar mientras se genera una audioguía.

**Para publicar una versión** (en el equipo de desarrollo):

1. Cambia `VERSION`, por ejemplo a `3.1.0`.
2. Haz commit y luego:

```bash
git tag v3.1.0 && git push origin master --tags
```

El workflow `.github/workflows/publicar.yml` construye el `.exe` en Windows,
comprueba que la etiqueta coincida con `VERSION` y crea la Release. Unos
minutos después, «Buscar actualización» la encuentra en todos los equipos.

## Desarrollo

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt -r requirements-build.txt
.venv\Scripts\python audioguias_app.py          # abre el programa desde el código
.\build.ps1 -Python .venv\Scripts\python.exe    # crea dist\Audioguias.exe
```

| Archivo | Qué hace |
|---|---|
| `audioguias_app.py` | Interfaz de escritorio (PySide6) |
| `pipeline.py` | Orquesta los pasos idioma por idioma y comprueba que no falte nada |
| `text_parser.py` | Divide el guion en secciones y normaliza los títulos |
| `translator.py` | Traducción con Google (`deep-translator`) o con el motor local |
| `traductor_madlad.py` | MADLAD-400 con CTranslate2: descarga, traduce y reintenta |
| `traductor_local.py` | Ollama: lo enciende y apaga, traduce, revisa y reintenta |
| `tts_generator.py` | Voz con Edge TTS; reintenta si el audio sale incompleto |
| `audio_mixer.py` | Mezcla con Pedalboard + numpy: volumen, fade-out, limitador, MP3 64 kbps mono 44,1 kHz |
| `js_generator.py` | `audioDatabase.js` con los títulos traducidos |
| `languages.py` | Los 42 idiomas: carpeta, nombre nativo, código y voz |
| `actualizacion.py` | Versión y actualización desde GitHub Releases |
| `instalar.ps1` | Instalador para equipos nuevos |
| `build.ps1` | Construye el `.exe` con PyInstaller |
| `recursos/` | Ícono y gráficos de la interfaz |

### Versión web (anterior)

`audioguias_server.py` sigue funcionando (Flask, `python audioguias_server.py`
→ `http://127.0.0.1:8000`) y usa el mismo `pipeline.py`. No se incluye en el
`.exe`.
