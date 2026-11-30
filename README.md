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
puede hacerse en el propio equipo con Ollama (ver abajo) o en línea con Google.

## Traducción con Ollama (local y gratis)

Por defecto se traduce en el equipo con [Ollama](https://ollama.com) y el
modelo `qwen3:8b` (Apache 2.0, uso comercial permitido): sin límites, sin
cuentas y sin bloqueos. Se recomienda una tarjeta gráfica con 8 GB; sin ella
funciona, pero un tour tarda horas.

1. Instalar Ollama (una vez por equipo):

   ```powershell
   winget install Ollama.Ollama
   ```

2. En **Configuración › Traducción**, **Comprobar Ollama**:
   - **Descargar qwen3:8b** si falta (unos 5 GB).
   - **Que Ollama no arranque con Windows**: quita el acceso directo que deja
     el instalador en la carpeta de inicio.
   - **Cerrar el Ollama abierto ahora**, si quedó abierto desde la instalación.

**Ollama solo consume mientras se traduce.** El programa lo enciende oculto al
empezar a generar y, al terminar, le pide soltar el modelo de la tarjeta
gráfica y lo cierra. Si el programa se cierra o se cae a mitad, Windows cierra
Ollama con él (el proceso va en un *Job* con `KILL_ON_JOB_CLOSE`). Si Ollama ya
estaba abierto por fuera, el programa lo usa pero no lo cierra.

Cada sección se traduce entera, para que el modelo tenga contexto, y se revisa:
si quedan palabras en otra escritura (inglés dentro del japonés, chino dentro
del tailandés…) o la respuesta se corta, se vuelve a pedir. Lo que no se arregla
deja el idioma en **Revisar**, con las palabras en la tabla. Esos idiomas sí
entran en `audioDatabase.js`.

Los títulos de `audioDatabase.js` se traducen todos juntos, con el comienzo del
guion como contexto. Con `qwen3:8b` el texto de las secciones sale bien, pero
los títulos en japonés, tailandés y otros idiomas asiáticos pueden traer nombres
mal transcritos (por ejemplo «Grand Paradise» por «Gran Palacio»): conviene
revisarlos antes de publicar.

Para probar otro modelo (por ejemplo `gemma3:12b`) basta con escribir su nombre
en **Modelo** y descargarlo. Google sigue disponible en la misma opción.

## Voz

Edge TTS a veces rechaza un texto con una voz concreta («No audio was
received») o lo lee incompleto; le ha pasado de forma intermitente a la voz
tailandesa femenina. Cada sección se intenta 3 veces con esperas crecientes y,
si sigue fallando, se genera con otra voz del mismo idioma (en tailandés,
th-TH-NiwatNeural). El registro indica cuándo se usó la voz alternativa.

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
- Traducción: Ollama (local) o Google (en línea), y el modelo de Ollama.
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
| `traductor_local.py` | Ollama: lo enciende y apaga, traduce, revisa y reintenta |
| `tts_generator.py` | Voz con Edge TTS; reintenta si el audio sale incompleto |
| `audio_mixer.py` | Mezcla con Pedalboard + numpy: volumen, fade-out, limitador, MP3 320 kbps |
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
