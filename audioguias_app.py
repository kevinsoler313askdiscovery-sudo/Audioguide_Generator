"""
Audioguías · aplicación de escritorio (PySide6).

Prepara y corre el pipeline (pipeline.py) desde una ventana: guion, música,
pasos, idiomas, avance por idioma y registro en vivo. Cada selección se guarda
en cuanto cambia (registro de Windows, QSettings) y se recupera al abrir; por
eso sobrevive a las actualizaciones del .exe.

Configuración tiene la carpeta de salida, el prefijo de audioDatabase.js, el
tema y la versión con «Buscar actualización» (actualizacion.py).

Ejecuta:
    python audioguias_app.py
Para probar sin tocar los ajustes guardados:
    set AUDIOGUIAS_PERFIL=Prueba
"""

import os
import re
import subprocess
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView, QAbstractScrollArea, QAbstractSpinBox, QApplication, QButtonGroup,
    QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar,
    QPushButton, QScrollArea, QSizePolicy, QSlider, QStackedWidget, QTableWidget,
    QTableWidgetItem, QTabBar, QVBoxLayout, QWidget, QDialog, QDialogButtonBox,
)

import actualizacion
import pipeline
import traductor_local
from languages import as_dicts
from text_parser import parse_text_file

NOMBRE_APP = "Audioguías"
RECURSOS = actualizacion.raiz_recursos() / "recursos"
PERFIL = os.environ.get("AUDIOGUIAS_PERFIL", "Audioguias")
IDIOMAS = as_dicts()
CARPETA_SALIDA_POR_DEFECTO = str(Path.home() / "Documents" / "Audioguias")


# =====================================================================
# Sistema visual: el de Procesamiento OCR (planos con aros de 1 px, radios de
# 6 px en controles y 8 px en tarjetas, sin sombras) con los colores de la
# marca: degradado #F200C6 → #971EE8 en la acción principal y morado en las
# casillas; el magenta va en foco, avance y antetítulos.
# =====================================================================
TEMAS = {
    "oscuro": {
        "fondo": "#0c0a14", "card": "#13101e", "panel": "#1c1829", "barra": "#0c0a14",
        "borde": "#2a2438", "borde_fuerte": "#3b3350",
        "texto": "#e7e3ef", "titulo": "#ffffff", "texto_sub": "#a39bb5",
        "acento": "#e05ad0", "marca": "#971EE8", "marca_hover": "#8216cf", "marca_off": "#3a2550",
        "ante": "#f04fd6", "off": "#5d5470", "hover": "#1c1829", "scroll": "#3b3350",
        "log_fondo": "#08060e", "log_texto": "#e7e3ef",
        "ok": ("#0b2a1d", "#4ade80"), "warn": ("#2e2108", "#fbbf24"), "error": ("#33101a", "#ff8a95"),
        "gris": ("#1c1829", "#a39bb5"), "info": ("#2a1040", "#e9a8ff"),
    },
    "claro": {
        "fondo": "#f8f7fb", "card": "#ffffff", "panel": "#f2eff8", "barra": "#ffffff",
        "borde": "#e6e1ef", "borde_fuerte": "#cfc7dd",
        "texto": "#231d30", "titulo": "#120d1c", "texto_sub": "#6b6280",
        "acento": "#b000a8", "marca": "#8a17d8", "marca_hover": "#7412b8", "marca_off": "#dcc6f2",
        "ante": "#c4009f", "off": "#ada5bd", "hover": "#f2eff8", "scroll": "#cfc7dd",
        "log_fondo": "#120d1c", "log_texto": "#e7e3ef",
        "ok": ("#e7f6ec", "#15803d"), "warn": ("#fdf3dc", "#a16207"), "error": ("#fde8ea", "#b3121f"),
        "gris": ("#f2eff8", "#6b6280"), "info": ("#f6e8ff", "#8a17d8"),
    },
}
DEGRADADO = "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #F200C6, stop:1 #971EE8)"
DEGRADADO_HOVER = "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #d400ad, stop:1 #8216cf)"


def _recurso(nombre):
    return (RECURSOS / nombre).as_posix()


def estilo(nombre_tema):
    t = TEMAS[nombre_tema]
    pills = "".join(
        f'QLabel#pill[tipo="{k}"] {{ background: {t[k][0]}; color: {t[k][1]}; }}\n'
        for k in ("ok", "warn", "error", "gris", "info"))
    return f"""
QMainWindow, QScrollArea, #contenido {{ background: {t['fondo']}; }}
QWidget {{ color: {t['texto']}; font-family: "Segoe UI"; font-size: 13px; }}
QToolTip {{ background: {t['card']}; color: {t['texto']}; border: 1px solid {t['borde_fuerte']};
            border-radius: 6px; padding: 6px 8px; }}

QFrame#nav {{ background: {t['card']}; border-right: 1px solid {t['borde']}; }}
QLabel#navApp {{ color: {t['titulo']}; font-size: 15px; font-weight: 700; }}
QLabel#navAppSub {{ color: {t['texto_sub']}; font-size: 12px; }}
QLabel#navTitulo {{ color: {t['off']}; font-size: 10px; font-weight: 600;
                    padding: 22px 22px 8px 22px; }}
QPushButton#navBoton {{ text-align: left; padding: 8px 10px; margin: 1px 12px; border: none;
    border-radius: 6px; background: transparent; color: {t['texto_sub']}; font-weight: 500; }}
QPushButton#navBoton:hover {{ background: {t['panel']}; color: {t['titulo']}; }}
QPushButton#navBoton:checked {{ background: {t['panel']}; color: {t['titulo']}; font-weight: 600; }}
QLabel#navPie {{ color: {t['off']}; font-size: 11px; padding: 0 22px; }}
QPushButton#navNueva {{ margin: 0 18px; padding: 4px 8px; border: none; border-radius: 11px;
    background: {t['info'][0]}; color: {t['info'][1]}; font-size: 11px; font-weight: 600; }}

QFrame#topbar {{ background: {t['barra']}; border-bottom: 1px solid {t['borde']}; }}
QLabel#pageTitulo {{ color: {t['titulo']}; font-size: 20px; font-weight: 700; }}
QLabel#pageSub {{ color: {t['texto_sub']}; font-size: 12px; }}

QFrame#card {{ background: {t['card']}; border: 1px solid {t['borde']}; border-radius: 8px; }}
QFrame#aviso {{ background: {t['info'][0]}; border: 1px solid {t['borde']}; border-radius: 8px; }}
QLabel#antetitulo {{ color: {t['ante']}; font-size: 10px; font-weight: 600; }}
QLabel#titulo {{ color: {t['titulo']}; font-size: 17px; font-weight: 700; }}
QLabel#sub {{ color: {t['texto_sub']}; font-size: 12px; }}
QLabel#subtitulo {{ color: {t['titulo']}; font-weight: 600; }}
QLabel#pill {{ border-radius: 11px; padding: 3px 10px; font-size: 11px; font-weight: 600; }}
{pills}

QPushButton {{ padding: 6px 12px; border: 1px solid {t['borde_fuerte']}; border-radius: 6px;
               background: transparent; color: {t['texto']}; font-weight: 500; }}
QPushButton:hover {{ background: {t['hover']}; color: {t['titulo']}; }}
QPushButton:pressed {{ background: {t['panel']}; }}
QPushButton:disabled {{ color: {t['off']}; border-color: {t['borde']}; }}
QPushButton#primario {{ background: {DEGRADADO}; color: #ffffff; border: none; padding: 9px 22px;
                        font-size: 14px; font-weight: 700; }}
QPushButton#primario:hover {{ background: {DEGRADADO_HOVER}; }}
QPushButton#primario:disabled {{ background: {t['marca_off']}; color: {t['off']}; }}

QLineEdit, QDoubleSpinBox, QComboBox {{ background: {t['fondo']}; border: 1px solid {t['borde_fuerte']};
    border-radius: 6px; padding: 5px 8px; min-height: 20px; color: {t['texto']};
    selection-background-color: {t['marca']}; selection-color: #ffffff; }}
QLineEdit:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border: 1px solid {t['acento']}; }}
QLineEdit[readOnly="true"] {{ background: {t['panel']}; border: 1px solid {t['borde']}; }}
QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right; width: 24px;
    border: none; background: transparent; }}
QComboBox::down-arrow {{ image: url({_recurso('flecha_abajo.svg')}); width: 10px; height: 10px; }}
QComboBox QAbstractItemView {{ background: {t['card']}; border: 1px solid {t['borde_fuerte']};
    selection-background-color: {t['panel']}; selection-color: {t['titulo']}; outline: none; }}
QDoubleSpinBox {{ padding-right: 22px; }}
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ subcontrol-origin: border; width: 20px;
    border: none; background: transparent; }}
QDoubleSpinBox::up-button {{ subcontrol-position: top right; margin-top: 3px; }}
QDoubleSpinBox::down-button {{ subcontrol-position: bottom right; margin-bottom: 3px; }}
QDoubleSpinBox::up-arrow {{ image: url({_recurso('flecha_arriba.svg')}); width: 9px; height: 9px; }}
QDoubleSpinBox::down-arrow {{ image: url({_recurso('flecha_abajo.svg')}); width: 9px; height: 9px; }}

QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 14px; height: 14px; border-radius: 4px;
    border: 1px solid {t['borde_fuerte']}; background: {t['fondo']}; }}
QCheckBox::indicator:hover {{ border-color: {t['acento']}; }}
QCheckBox::indicator:checked {{ background: {t['marca']}; border-color: {t['marca']};
    image: url({_recurso('check.svg')}); }}
QCheckBox:disabled {{ color: {t['off']}; }}

QProgressBar {{ border: none; background: {t['borde']}; border-radius: 3px; max-height: 6px; }}
QProgressBar::chunk {{ background: {DEGRADADO}; border-radius: 3px; }}

QTableWidget {{ background: {t['card']}; alternate-background-color: {t['fondo']};
    border: 1px solid {t['borde']}; border-radius: 8px; gridline-color: transparent; }}
QTableWidget::item {{ padding: 0 6px; border-bottom: 1px solid {t['borde']}; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{ background: {t['card']}; border: none; border-bottom: 1px solid {t['borde']};
    padding: 8px 6px; color: {t['texto_sub']}; font-weight: 600; font-size: 12px; }}

QPlainTextEdit {{ background: {t['log_fondo']}; color: {t['log_texto']}; border: 1px solid {t['borde']};
    border-radius: 6px; font-family: Consolas, "Cascadia Mono", monospace; font-size: 12px;
    padding: 8px 12px; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {t['scroll']}; border-radius: 4px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {t['scroll']}; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{
    background: none; border: none; height: 0; width: 0; }}
QMessageBox {{ background: {t['card']}; }}
"""


def paleta(nombre_tema):
    t = TEMAS[nombre_tema]
    p = QPalette()
    for rol, color in [
        (QPalette.Window, t["fondo"]), (QPalette.WindowText, t["texto"]),
        (QPalette.Base, t["card"]), (QPalette.AlternateBase, t["panel"]),
        (QPalette.Text, t["texto"]), (QPalette.Button, t["card"]),
        (QPalette.ButtonText, t["texto"]), (QPalette.Highlight, t["marca"]),
        (QPalette.HighlightedText, "#ffffff"), (QPalette.ToolTipBase, t["card"]),
        (QPalette.ToolTipText, t["texto"]), (QPalette.PlaceholderText, t["texto_sub"]),
        (QPalette.Link, t["acento"]),
    ]:
        p.setColor(rol, QColor(color))
    for rol in (QPalette.Text, QPalette.WindowText, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, rol, QColor(t["off"]))
    return p


# =====================================================================
# Piezas de la interfaz
# =====================================================================
ESTADOS = {
    pipeline.PENDIENTE: ("Pendiente", "gris"),
    pipeline.TRADUCIENDO: ("Traduciendo", "info"),
    pipeline.VOZ: ("Generando voz", "info"),
    pipeline.MEZCLA: ("Mezclando", "info"),
    pipeline.LISTO: ("Listo", "ok"),
    pipeline.INCOMPLETO: ("Incompleto", "warn"),
    pipeline.SIN_VOZ: ("Sin voz", "warn"),
    pipeline.REVISAR: ("Revisar", "warn"),
    pipeline.ERROR: ("Error", "error"),
}


def pill(texto, tipo):
    lbl = QLabel(texto, objectName="pill")
    lbl.setProperty("tipo", tipo)
    lbl.setAlignment(Qt.AlignCenter)
    return lbl


def tipo_pill(lbl, texto, tipo):
    lbl.setText(texto)
    lbl.setProperty("tipo", tipo)
    lbl.style().unpolish(lbl)
    lbl.style().polish(lbl)


def tarjeta(ante, titulo, sub=None):
    marco = QFrame(objectName="card")
    caja = QVBoxLayout(marco)
    caja.setContentsMargins(22, 18, 22, 20)
    caja.setSpacing(10)
    caja.addWidget(QLabel(ante.upper(), objectName="antetitulo"))
    caja.addWidget(QLabel(titulo, objectName="titulo"))
    if sub:
        s = QLabel(sub, objectName="sub")
        s.setWordWrap(True)
        caja.addWidget(s)
    caja.addSpacing(4)
    return marco, caja


def fila(*widgets, estirar=None):
    caja = QHBoxLayout()
    caja.setSpacing(8)
    for w in widgets:
        if w is None:
            caja.addStretch(1)
        elif isinstance(w, int):
            caja.addSpacing(w)
        else:
            caja.addWidget(w, 1 if w is estirar else 0)
    return caja


class SinRueda(QObject):
    """La rueda del ratón nunca cambia una selección (listas, números,
    deslizadores, pestañas): sobre ellos solo desplaza la página."""

    TIPOS = (QComboBox, QAbstractSpinBox, QSlider, QTabBar)

    def eventFilter(self, obj, evento):
        if evento.type() == QEvent.Wheel and isinstance(obj, self.TIPOS):
            w = obj.parentWidget()
            while w is not None and not isinstance(w, QAbstractScrollArea):
                w = w.parentWidget()
            if w is not None:
                QApplication.sendEvent(w.viewport(), evento)
            return True
        return False


def nombre_proyecto(guion):
    """'grand_palace/texto.txt' → 'grand_palace'; 'ayutthaya.txt' → 'ayutthaya'."""
    p = Path(guion)
    nombre = p.parent.name if p.stem.lower() in ("texto", "guion", "script") else p.stem
    return limpiar_nombre(nombre)


def limpiar_nombre(nombre):
    return re.sub(r'[<>:"/\\|?*]+', "_", nombre).strip(" .")


def duracion_audio(ruta):
    try:
        from pedalboard.io import AudioFile
        with AudioFile(ruta) as f:
            return f.duration
    except Exception:
        return None


def formato_duracion(seg):
    m, s = divmod(int(round(seg)), 60)
    return f"{m}:{s:02d} min"


# =====================================================================
# Trabajo en segundo plano
# =====================================================================
class Senales(QObject):
    log = Signal(str)
    avance = Signal(str, str, str)
    total = Signal(int, int)
    fin = Signal(object)
    fallo = Signal(str)
    progreso = Signal(int, int)


def en_segundo_plano(funcion, senales, *args):
    """Hilo daemon: si se cierra la ventana a mitad de una espera larga (p. ej.
    el reintento de Google), el programa no se queda colgado."""
    def correr():
        try:
            senales.fin.emit(funcion(*args))
        except Exception as e:
            senales.fallo.emit(str(e))
    threading.Thread(target=correr, daemon=True).start()


# =====================================================================
# Ventana
# =====================================================================
class Ventana(QMainWindow):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.ajustes = QSettings("ASKDISCOVERY", PERFIL)
        self.version = actualizacion.version_local()
        self.cancelar = threading.Event()
        self.corriendo = False
        self.actualizando = False
        self.info_actualizacion = None
        self.ultima_salida = None
        self.secciones = {}
        self.filas_idioma = {}

        self.setWindowTitle(f"{NOMBRE_APP} {self.version}")
        self.setWindowIcon(QIcon(_recurso("icono.png")))
        self.resize(1180, 860)
        self.setMinimumSize(980, 640)

        raiz = QWidget()
        caja = QHBoxLayout(raiz)
        caja.setContentsMargins(0, 0, 0, 0)
        caja.setSpacing(0)
        caja.addWidget(self._crear_nav())
        self.paginas = QStackedWidget()
        self.paginas.addWidget(self._pagina("Generar audioguías",
                                            "Guion en español → traducción, voz, música y audioDatabase.js",
                                            self._crear_generar()))
        self.paginas.addWidget(self._pagina("Configuración", "Valores de este equipo y versión del programa",
                                            self._crear_configuracion()))
        caja.addWidget(self.paginas, 1)
        self.setCentralWidget(raiz)

        self._cargar_ajustes()
        self.aplicar_tema(self.ajustes.value("tema", "oscuro"))
        primera_vez = not self.ajustes.value("configurado", False, type=bool)
        self.aviso_inicial.setVisible(primera_vez)
        self.ir_a(1 if primera_vez else 0)
        if self.ajustes.value("buscar_al_abrir", True, type=bool) and actualizacion.es_ejecutable():
            QTimer.singleShot(1500, lambda: self.buscar_actualizacion(silencioso=True))

    # ---------------- estructura ----------------
    def _crear_nav(self):
        nav = QFrame(objectName="nav")
        nav.setFixedWidth(232)
        caja = QVBoxLayout(nav)
        caja.setContentsMargins(0, 22, 0, 18)
        caja.setSpacing(0)

        marca = QHBoxLayout()
        marca.setContentsMargins(22, 0, 22, 0)
        logo = QLabel()
        logo.setPixmap(QIcon(_recurso("icono.png")).pixmap(QSize(36, 36)))
        marca.addWidget(logo)
        marca.addSpacing(10)
        textos = QVBoxLayout()
        textos.setSpacing(0)
        textos.addWidget(QLabel(NOMBRE_APP, objectName="navApp"))
        textos.addWidget(QLabel("Generador multilenguaje", objectName="navAppSub"))
        marca.addLayout(textos)
        marca.addStretch(1)
        caja.addLayout(marca)

        caja.addWidget(QLabel("SECCIONES", objectName="navTitulo"))
        self.grupo_nav = QButtonGroup(self)
        self.botones_nav = []
        for i, texto in enumerate(("Generar", "Configuración")):
            b = QPushButton(texto, objectName="navBoton")
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, i=i: self.ir_a(i))
            self.grupo_nav.addButton(b)
            self.botones_nav.append(b)
            caja.addWidget(b)
        caja.addStretch(1)

        self.boton_nueva = QPushButton("", objectName="navNueva")
        self.boton_nueva.setCursor(Qt.PointingHandCursor)
        self.boton_nueva.clicked.connect(lambda: self.ir_a(1))
        self.boton_nueva.hide()
        caja.addWidget(self.boton_nueva)
        caja.addSpacing(10)
        caja.addWidget(QLabel(f"Versión {self.version}", objectName="navPie"))
        return nav

    def _pagina(self, titulo, sub, contenido):
        pagina = QWidget()
        caja = QVBoxLayout(pagina)
        caja.setContentsMargins(0, 0, 0, 0)
        caja.setSpacing(0)
        barra = QFrame(objectName="topbar")
        barra.setFixedHeight(68)
        b = QVBoxLayout(barra)
        b.setContentsMargins(32, 10, 32, 10)
        b.setSpacing(0)
        b.addWidget(QLabel(titulo, objectName="pageTitulo"))
        b.addWidget(QLabel(sub, objectName="pageSub"))
        caja.addWidget(barra)
        desplazable = QScrollArea()
        desplazable.setWidgetResizable(True)
        desplazable.setFrameShape(QFrame.NoFrame)
        contenido.setObjectName("contenido")
        desplazable.setWidget(contenido)
        caja.addWidget(desplazable, 1)
        return pagina

    def ir_a(self, i):
        self.paginas.setCurrentIndex(i)
        self.botones_nav[i].setChecked(True)

    # ---------------- Generar ----------------
    def _crear_generar(self):
        w = QWidget()
        caja = QVBoxLayout(w)
        caja.setContentsMargins(32, 24, 32, 32)
        caja.setSpacing(16)

        # 1. Guion y música
        marco, c = tarjeta("Paso 1", "Guion y música",
                           "El guion es un .txt en UTF-8 con una sección por bloque: «1 – TÍTULO» o «1. TÍTULO» y su texto debajo.")
        self.campo_guion = QLineEdit(readOnly=True, placeholderText="Elige el guion (.txt)")
        b = QPushButton("Elegir…")
        b.clicked.connect(self.elegir_guion)
        c.addLayout(fila(QLabel("Guion", objectName="subtitulo"), self.campo_guion, b, estirar=self.campo_guion))
        self.info_guion = QLabel(objectName="sub")
        self.info_guion.setWordWrap(True)
        self.info_guion.setTextInteractionFlags(Qt.TextSelectableByMouse)
        c.addWidget(self.info_guion)

        self.campo_musica = QLineEdit(readOnly=True, placeholderText="Elige la música de fondo (.mp3, .wav, .m4a, .ogg, .flac)")
        b = QPushButton("Elegir…")
        b.clicked.connect(self.elegir_musica)
        c.addLayout(fila(QLabel("Música", objectName="subtitulo"), self.campo_musica, b, estirar=self.campo_musica))
        self.info_musica = QLabel(objectName="sub")
        c.addWidget(self.info_musica)

        self.campo_proyecto = QLineEdit(placeholderText="Nombre de la audioguía")
        self.campo_proyecto.textEdited.connect(self._proyecto_editado)
        c.addLayout(fila(QLabel("Proyecto", objectName="subtitulo"), self.campo_proyecto, estirar=self.campo_proyecto))
        self.info_salida = QLabel(objectName="sub")
        self.info_salida.setWordWrap(True)
        c.addWidget(self.info_salida)
        caja.addWidget(marco)

        # 2. Pasos y opciones
        marco, c = tarjeta("Paso 2", "Pasos y opciones",
                           "«Omitir lo ya generado» retoma una audioguía a medias sin repetir lo que ya está.")
        self.casillas_paso = {}
        nombres = {"translate": "1 · Traducción", "tts": "2 · Voz (TTS)",
                   "mix": "3 · Mezcla con música", "generate_js": "4 · audioDatabase.js"}
        filas_pasos = []
        for clave in pipeline.PASOS:
            cb = QCheckBox(nombres[clave])
            cb.toggled.connect(self._guardar_generar)
            self.casillas_paso[clave] = cb
            filas_pasos.append(cb)
            filas_pasos.append(24)
        c.addLayout(fila(*filas_pasos, None))

        self.volumen = QDoubleSpinBox(minimum=-40, maximum=0, singleStep=1, decimals=1, suffix=" dB")
        self.fade = QDoubleSpinBox(minimum=0, maximum=30, singleStep=0.5, decimals=1, suffix=" s")
        for s in (self.volumen, self.fade):
            s.setFixedWidth(110)
            s.valueChanged.connect(self._guardar_generar)
        c.addLayout(fila(QLabel("Volumen de la música"), self.volumen, 24,
                         QLabel("Fade-out al final"), self.fade, None))
        self.omitir = QCheckBox("Omitir lo ya generado")
        self.intermedios = QCheckBox("Conservar intermedios (.txt y voz sin música)")
        self.hacer_zip = QCheckBox("Crear también un .zip")
        for cb in (self.omitir, self.intermedios, self.hacer_zip):
            cb.toggled.connect(self._guardar_generar)
        c.addLayout(fila(self.omitir, 24, self.intermedios, 24, self.hacer_zip, None))
        caja.addWidget(marco)

        # 3. Idiomas
        marco, c = tarjeta("Paso 3", "Idiomas")
        todos = QPushButton("Todos")
        ninguno = QPushButton("Ninguno")
        todos.clicked.connect(lambda: self._marcar_idiomas(True))
        ninguno.clicked.connect(lambda: self._marcar_idiomas(False))
        self.cuenta_idiomas = QLabel(objectName="sub")
        c.addLayout(fila(todos, ninguno, 12, self.cuenta_idiomas, None))
        rejilla = QGridLayout()
        rejilla.setHorizontalSpacing(18)
        rejilla.setVerticalSpacing(8)
        self.casillas_idioma = {}
        columnas = 4
        for i, idioma in enumerate(IDIOMAS):
            cb = QCheckBox(idioma["display_name"])
            cb.setToolTip(f"{idioma['folder_name']} · voz {idioma['voice'] or 'ninguna'}")
            cb.toggled.connect(self._guardar_generar)
            self.casillas_idioma[idioma["folder_name"]] = cb
            rejilla.addWidget(cb, i // columnas, i % columnas)
        c.addLayout(rejilla)
        caja.addWidget(marco)

        # Acciones
        self.boton_generar = QPushButton("GENERAR", objectName="primario")
        self.boton_generar.setCursor(Qt.PointingHandCursor)
        self.boton_generar.clicked.connect(self.generar)
        self.boton_detener = QPushButton("Detener")
        self.boton_detener.setEnabled(False)
        self.boton_detener.clicked.connect(self.detener)
        self.boton_abrir = QPushButton("Abrir carpeta del resultado")
        self.boton_abrir.clicked.connect(self.abrir_resultado)
        caja.addLayout(fila(self.boton_generar, self.boton_detener, None, self.boton_abrir))

        # 4. En proceso
        marco, c = tarjeta("Paso 4", "En proceso")
        self.barra = QProgressBar(textVisible=False)
        self.barra.setRange(0, 1)
        self.barra.setValue(0)
        self.estado_general = QLabel("Sin ejecutar", objectName="sub")
        c.addWidget(self.barra)
        c.addWidget(self.estado_general)
        self.tabla = QTableWidget(0, 3)
        self.tabla.setHorizontalHeaderLabels(["Idioma", "Estado", "Detalle"])
        self.tabla.verticalHeader().hide()
        self.tabla.setAlternatingRowColors(True)
        self.tabla.setSelectionMode(QAbstractItemView.NoSelection)
        self.tabla.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tabla.setFocusPolicy(Qt.NoFocus)
        self.tabla.setShowGrid(False)
        self.tabla.verticalHeader().setDefaultSectionSize(34)
        cab = self.tabla.horizontalHeader()
        cab.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        cab.setSectionResizeMode(1, QHeaderView.Fixed)
        cab.setSectionResizeMode(2, QHeaderView.Stretch)
        self.tabla.setColumnWidth(1, 140)
        self.tabla.setMinimumHeight(220)
        c.addWidget(self.tabla)
        self.log = QPlainTextEdit(readOnly=True)
        self.log.setMaximumBlockCount(20000)
        self.log.setMinimumHeight(260)
        c.addWidget(self.log)
        caja.addWidget(marco)
        return w

    # ---------------- Configuración ----------------
    def _crear_configuracion(self):
        w = QWidget()
        caja = QVBoxLayout(w)
        caja.setContentsMargins(32, 24, 32, 32)
        caja.setSpacing(16)

        self.aviso_inicial = QFrame(objectName="aviso")
        a = QVBoxLayout(self.aviso_inicial)
        a.setContentsMargins(22, 16, 22, 16)
        a.addWidget(QLabel("Primera vez en este equipo", objectName="subtitulo"))
        t = QLabel("Revisa la carpeta donde se guardarán las audioguías y el prefijo de audioDatabase.js. "
                   "Puedes cambiarlos cuando quieras; se recuerdan al abrir el programa.", objectName="sub")
        t.setWordWrap(True)
        a.addWidget(t)
        listo = QPushButton("Listo, ir a Generar")
        listo.clicked.connect(self._terminar_configuracion_inicial)
        a.addLayout(fila(listo, None))
        caja.addWidget(self.aviso_inicial)

        marco, c = tarjeta("Carpetas", "Dónde se guardan las audioguías",
                           "Cada audioguía queda en una subcarpeta con el nombre del proyecto, con una carpeta por idioma.")
        self.campo_salida = QLineEdit(readOnly=True)
        b = QPushButton("Elegir…")
        b.clicked.connect(self.elegir_salida)
        abrir = QPushButton("Abrir")
        abrir.clicked.connect(lambda: self._abrir_carpeta(self.campo_salida.text()))
        c.addLayout(fila(self.campo_salida, b, abrir, estirar=self.campo_salida))
        caja.addWidget(marco)

        marco, c = tarjeta("Traducción", "Con qué se traduce",
                           "MADLAD-400 es un traductor de Google de código abierto que corre dentro del programa: "
                           "gratis, sin límites y sin instalar nada (la primera vez baja unos 3 GB). "
                           "Ollama traduce en este equipo con modelos de IA, gratis y sin límites; usa la tarjeta "
                           "gráfica solo mientras traduce: el programa lo enciende al empezar y lo apaga al terminar. "
                           "El modelo principal traduce; el de respaldo rehace los trozos donde el principal deja "
                           "palabras de otro idioma. Google es gratis y en línea, pero bloquea si se le piden muchas "
                           "traducciones.")
        self.combo_traductor = QComboBox()
        self.combo_traductor.addItem("MADLAD-400, en este equipo", "madlad")
        self.combo_traductor.addItem("Ollama, en este equipo", "ollama")
        self.combo_traductor.addItem("Google, en línea", "google")
        self.combo_traductor.setFixedWidth(220)
        self.combo_traductor.currentIndexChanged.connect(self._traductor_cambiado)
        self.campo_modelo = QLineEdit()
        self.campo_modelo.setFixedWidth(160)
        self.campo_modelo.setToolTip("Nombre del modelo en Ollama, por ejemplo gemma3:4b o qwen3:8b")
        self.campo_modelo.editingFinished.connect(self._modelo_cambiado)
        self.etiqueta_modelo = QLabel("Modelo")
        self.campo_respaldo = QLineEdit()
        self.campo_respaldo.setFixedWidth(160)
        self.campo_respaldo.setToolTip("Rehace los trozos con palabras dudosas. Vacío: sin respaldo")
        self.campo_respaldo.editingFinished.connect(self._modelo_cambiado)
        self.etiqueta_respaldo = QLabel("Respaldo")
        c.addLayout(fila(self.combo_traductor, 16, self.etiqueta_modelo, self.campo_modelo, 16,
                         self.etiqueta_respaldo, self.campo_respaldo, None))
        self.casilla_revision = QCheckBox("Segunda pasada de revisión (más calidad, casi el doble de tiempo)")
        self.casilla_revision.toggled.connect(lambda v: self.ajustes.setValue("revision", v))
        self.boton_google = QPushButton("Elegir…")
        self.boton_google.clicked.connect(self.elegir_idiomas_google)
        self.info_google = QLabel(objectName="sub")
        self.info_google.setWordWrap(True)
        self.fila_google = QWidget()
        fg = QHBoxLayout(self.fila_google)
        fg.setContentsMargins(0, 0, 0, 0)
        fg.addWidget(QLabel("Con Google"))
        fg.addWidget(self.boton_google)
        fg.addWidget(self.info_google, 1)
        c.addWidget(self.casilla_revision)
        c.addWidget(self.fila_google)

        self.panel_ollama = QWidget()
        po = QVBoxLayout(self.panel_ollama)
        po.setContentsMargins(0, 4, 0, 0)
        po.setSpacing(8)
        self.boton_comprobar = QPushButton("Comprobar Ollama")
        self.boton_comprobar.clicked.connect(self.comprobar_ollama)
        self.pill_ollama = pill("Sin comprobar", "gris")
        self.pill_modelo = pill("Modelo: sin comprobar", "gris")
        po.addLayout(fila(self.boton_comprobar, 8, self.pill_ollama, self.pill_modelo, None))
        self.boton_descargar_modelo = QPushButton("Descargar el modelo")
        self.boton_descargar_modelo.clicked.connect(self.descargar_modelo)
        self.boton_descargar_modelo.hide()
        self.boton_inicio = QPushButton("Que Ollama no arranque con Windows")
        self.boton_inicio.clicked.connect(self.desactivar_inicio_ollama)
        self.boton_inicio.hide()
        self.boton_cerrar_ollama = QPushButton("Cerrar el Ollama abierto ahora")
        self.boton_cerrar_ollama.clicked.connect(self.cerrar_ollama_externo)
        self.boton_cerrar_ollama.hide()
        po.addLayout(fila(self.boton_descargar_modelo, self.boton_inicio, self.boton_cerrar_ollama, None))
        self.barra_modelo = QProgressBar(textVisible=False)
        self.barra_modelo.hide()
        po.addWidget(self.barra_modelo)
        self.info_ollama = QLabel(objectName="sub")
        self.info_ollama.setWordWrap(True)
        self.info_ollama.setTextInteractionFlags(Qt.TextSelectableByMouse)
        po.addWidget(self.info_ollama)
        c.addWidget(self.panel_ollama)
        self.info_madlad = QLabel(objectName="sub")
        self.info_madlad.setWordWrap(True)
        c.addWidget(self.info_madlad)
        caja.addWidget(marco)

        marco, c = tarjeta("audioDatabase.js", "Prefijo de las URL",
                           "Lo que va delante de cada ruta en el .js. Con «BASE_URL + » la constante BASE_URL "
                           "se define en la app de la audioguía; también puede ser una URL entre comillas.")
        self.campo_prefijo = QLineEdit()
        self.campo_prefijo.editingFinished.connect(
            lambda: self.ajustes.setValue("js_prefijo", self.campo_prefijo.text()))
        self.ejemplo_prefijo = QLabel(objectName="sub")
        self.campo_prefijo.textChanged.connect(self._actualizar_ejemplo_prefijo)
        c.addWidget(self.campo_prefijo)
        c.addWidget(self.ejemplo_prefijo)
        caja.addWidget(marco)

        marco, c = tarjeta("Apariencia", "Tema")
        self.combo_tema = QComboBox()
        self.combo_tema.addItem("Oscuro", "oscuro")
        self.combo_tema.addItem("Claro", "claro")
        self.combo_tema.setFixedWidth(160)
        self.combo_tema.currentIndexChanged.connect(lambda: self.aplicar_tema(self.combo_tema.currentData()))
        c.addLayout(fila(self.combo_tema, None))
        caja.addWidget(marco)

        marco, c = tarjeta("Programa", f"Versión {self.version}",
                           "Las versiones nuevas se publican en GitHub. Al actualizar, el programa se reinicia; "
                           "los ajustes y las audioguías generadas no se tocan.")
        self.boton_buscar = QPushButton("Buscar actualización")
        self.boton_buscar.clicked.connect(lambda: self.buscar_actualizacion(silencioso=False))
        self.boton_actualizar = QPushButton("Actualizar", objectName="primario")
        self.boton_actualizar.hide()
        self.boton_actualizar.clicked.connect(self.actualizar)
        self.estado_version = pill("Sin comprobar", "gris")
        c.addLayout(fila(self.boton_buscar, self.boton_actualizar, 8, self.estado_version, None))
        self.barra_descarga = QProgressBar(textVisible=False)
        self.barra_descarga.hide()
        c.addWidget(self.barra_descarga)
        self.notas_version = QLabel(objectName="sub")
        self.notas_version.setWordWrap(True)
        self.notas_version.hide()
        c.addWidget(self.notas_version)
        self.buscar_al_abrir = QCheckBox("Buscar actualizaciones al abrir el programa")
        self.buscar_al_abrir.toggled.connect(lambda v: self.ajustes.setValue("buscar_al_abrir", v))
        c.addWidget(self.buscar_al_abrir)
        if actualizacion.es_ejecutable():
            accesos = QPushButton("Crear accesos directos (escritorio y menú Inicio)")
            accesos.clicked.connect(self.crear_accesos)
            c.addLayout(fila(accesos, None))
        else:
            nota = QLabel("Se está ejecutando desde el código: para actualizar usa git pull.", objectName="sub")
            c.addWidget(nota)
        caja.addWidget(marco)
        caja.addStretch(1)
        return w

    # ---------------- ajustes ----------------
    def _cargar_ajustes(self):
        a = self.ajustes
        self._cargando = True
        self.campo_salida.setText(a.value("carpeta_salida", CARPETA_SALIDA_POR_DEFECTO))
        self.campo_prefijo.setText(a.value("js_prefijo", pipeline.OPCIONES_POR_DEFECTO["js_base_url_prefix"]))
        self._actualizar_ejemplo_prefijo()
        self.buscar_al_abrir.setChecked(a.value("buscar_al_abrir", True, type=bool))
        if not a.value("modelos_v303", False, type=bool):
            # Hasta la 3.0.2 el predeterminado era qwen3:8b solo; pasa a gemma3:4b + respaldo
            if a.value("modelo_ollama", "") in ("", "qwen3:8b"):
                a.setValue("modelo_ollama", traductor_local.MODELO_POR_DEFECTO)
                a.setValue("modelo_respaldo", traductor_local.RESPALDO_POR_DEFECTO)
            a.setValue("modelos_v303", True)
        self.campo_modelo.setText(a.value("modelo_ollama", traductor_local.MODELO_POR_DEFECTO))
        self.campo_respaldo.setText(a.value("modelo_respaldo", traductor_local.RESPALDO_POR_DEFECTO))
        self.casilla_revision.setChecked(a.value("revision", True, type=bool))
        self._mostrar_idiomas_google()
        if not a.value("traductor_v310", False, type=bool):
            # Desde la 3.1.0 se traduce con MADLAD-400 por defecto
            a.setValue("traductor", "madlad")
            a.setValue("traductor_v310", True)
        i = self.combo_traductor.findData(a.value("traductor", "madlad"))
        self.combo_traductor.setCurrentIndex(max(i, 0))
        self._traductor_cambiado()
        for clave, cb in self.casillas_paso.items():
            cb.setChecked(a.value(f"paso_{clave}", True, type=bool))
        self.volumen.setValue(float(a.value("volumen", pipeline.OPCIONES_POR_DEFECTO["music_volume_db"])))
        self.fade.setValue(float(a.value("fade", pipeline.OPCIONES_POR_DEFECTO["fade_seconds"])))
        self.omitir.setChecked(a.value("omitir", True, type=bool))
        self.intermedios.setChecked(a.value("intermedios", False, type=bool))
        self.hacer_zip.setChecked(a.value("zip", False, type=bool))
        guardados = a.value("idiomas", None)
        marcados = (set(i["folder_name"] for i in IDIOMAS) if guardados is None
                    else set(x for x in str(guardados).split(",") if x))
        for folder, cb in self.casillas_idioma.items():
            cb.setChecked(folder in marcados)
        guion = a.value("guion", "")
        if guion and os.path.exists(guion):
            self._poner_guion(guion, conservar_proyecto=True)
        musica = a.value("musica", "")
        if musica and os.path.exists(musica):
            self._poner_musica(musica)
        self.campo_proyecto.setText(a.value("proyecto", self.campo_proyecto.text()))
        self._cargando = False
        self._guardar_generar()
        self._actualizar_salida()

    def _guardar_generar(self, *_):
        if getattr(self, "_cargando", False):
            return
        a = self.ajustes
        for clave, cb in self.casillas_paso.items():
            a.setValue(f"paso_{clave}", cb.isChecked())
        a.setValue("volumen", self.volumen.value())
        a.setValue("fade", self.fade.value())
        a.setValue("omitir", self.omitir.isChecked())
        a.setValue("intermedios", self.intermedios.isChecked())
        a.setValue("zip", self.hacer_zip.isChecked())
        a.setValue("idiomas", ",".join(self._idiomas_marcados_folders()))
        n = len(self._idiomas_marcados_folders())
        self.cuenta_idiomas.setText(f"{n} de {len(IDIOMAS)} marcados")
        mezcla = self.casillas_paso["mix"].isChecked()
        self.volumen.setEnabled(mezcla)
        self.fade.setEnabled(mezcla)

    def _terminar_configuracion_inicial(self):
        self.ajustes.setValue("configurado", True)
        self.aviso_inicial.hide()
        self.ir_a(0)

    def aplicar_tema(self, nombre):
        nombre = nombre if nombre in TEMAS else "oscuro"
        self.ajustes.setValue("tema", nombre)
        self.app.setPalette(paleta(nombre))
        self.app.setStyleSheet(estilo(nombre))
        i = self.combo_tema.findData(nombre)
        if i != self.combo_tema.currentIndex():
            self.combo_tema.blockSignals(True)
            self.combo_tema.setCurrentIndex(i)
            self.combo_tema.blockSignals(False)

    def _actualizar_ejemplo_prefijo(self):
        self.ejemplo_prefijo.setText(
            f"Ejemplo: url: {self.campo_prefijo.text()}'english/1.introduccion_en.mp3'")

    # ---------------- archivos ----------------
    def _carpeta_inicial(self, clave):
        actual = self.ajustes.value(clave, "")
        return str(Path(actual).parent) if actual else str(Path.home())

    def elegir_guion(self):
        ruta, _ = QFileDialog.getOpenFileName(self, "Elegir guion", self._carpeta_inicial("guion"),
                                              "Guion (*.txt);;Todos los archivos (*)")
        if ruta:
            self._poner_guion(ruta)

    def _poner_guion(self, ruta, conservar_proyecto=False):
        self.campo_guion.setText(os.path.normpath(ruta))
        self.ajustes.setValue("guion", ruta)
        try:
            self.secciones = parse_text_file(ruta)
        except UnicodeDecodeError:
            self.secciones = {}
            self.info_guion.setText("⚠ El archivo no está en UTF-8. Guárdalo como UTF-8 y vuelve a elegirlo.")
            return
        except OSError as e:
            self.secciones = {}
            self.info_guion.setText(f"⚠ No se pudo leer: {e}")
            return
        if not self.secciones:
            self.info_guion.setText("⚠ No se encontró ninguna sección: cada una debe empezar con una línea «1 – TÍTULO» o «1. TÍTULO».")
        else:
            vacias = [n for n, s in self.secciones.items() if not s["contenido"]]
            lineas = [f"{n}. {s['titulo_crudo']}" for n, s in self.secciones.items()]
            texto = f"{len(self.secciones)} secciones: " + "  ·  ".join(lineas)
            if vacias:
                texto += f"\n⚠ Sin texto (se omiten): {', '.join(vacias)}"
            self.info_guion.setText(texto)
        if not conservar_proyecto or not self.campo_proyecto.text():
            self.campo_proyecto.setText(nombre_proyecto(ruta))
            self._proyecto_editado()

    def elegir_musica(self):
        ruta, _ = QFileDialog.getOpenFileName(self, "Elegir música de fondo", self._carpeta_inicial("musica"),
                                              "Audio (*.mp3 *.wav *.m4a *.ogg *.flac);;Todos los archivos (*)")
        if ruta:
            self._poner_musica(ruta)

    def _poner_musica(self, ruta):
        self.campo_musica.setText(os.path.normpath(ruta))
        self.ajustes.setValue("musica", ruta)
        dur = duracion_audio(ruta)
        self.info_musica.setText(f"Duración: {formato_duracion(dur)} · si la voz es más larga, la música se repite"
                                 if dur else "⚠ No se pudo leer el audio.")

    def elegir_salida(self):
        ruta = QFileDialog.getExistingDirectory(self, "Carpeta de salida", self.campo_salida.text())
        if ruta:
            self.campo_salida.setText(os.path.normpath(ruta))
            self.ajustes.setValue("carpeta_salida", self.campo_salida.text())
            self._actualizar_salida()

    def _proyecto_editado(self, *_):
        self.ajustes.setValue("proyecto", self.campo_proyecto.text())
        self._actualizar_salida()

    def carpeta_proyecto(self):
        nombre = limpiar_nombre(self.campo_proyecto.text())
        return os.path.join(self.campo_salida.text(), nombre) if nombre else None

    def _actualizar_salida(self):
        destino = self.carpeta_proyecto()
        if not destino:
            self.info_salida.setText("Ponle un nombre a la audioguía.")
            return
        ya = os.path.isdir(destino) and any(os.scandir(destino))
        self.info_salida.setText(f"Se guarda en {destino}" + (
            "  ·  ya existe: con «Omitir lo ya generado» se retoma" if ya else ""))

    def _abrir_carpeta(self, ruta):
        if ruta and os.path.isdir(ruta):
            os.startfile(ruta)
        else:
            QMessageBox.information(self, NOMBRE_APP, "La carpeta todavía no existe.")

    def abrir_resultado(self):
        self._abrir_carpeta(self.ultima_salida or self.carpeta_proyecto())

    def _idiomas_marcados_folders(self):
        return [f for f, cb in self.casillas_idioma.items() if cb.isChecked()]

    def _marcar_idiomas(self, valor):
        self._cargando = True
        for cb in self.casillas_idioma.values():
            cb.setChecked(valor)
        self._cargando = False
        self._guardar_generar()

    # ---------------- ejecución ----------------
    def _validar(self, pasos, idiomas):
        if not any(pasos.values()):
            return "Marca al menos un paso."
        if not idiomas:
            return "Marca al menos un idioma."
        guion = self.campo_guion.text()
        if not guion or not os.path.exists(guion):
            return "Elige el guion."
        if not self.secciones:
            return "El guion no tiene secciones: cada una empieza con «1 – TÍTULO» o «1. TÍTULO»."
        if pasos["mix"] and not (self.campo_musica.text() and os.path.exists(self.campo_musica.text())):
            return "Elige la música de fondo (o desmarca la mezcla)."
        if not self.carpeta_proyecto():
            return "Ponle un nombre a la audioguía."
        if not self.campo_salida.text():
            return "Elige la carpeta de salida en Configuración."
        return None

    def generar(self):
        if self.corriendo or self.actualizando:
            return
        if self.campo_guion.text() and os.path.exists(self.campo_guion.text()):
            self._poner_guion(self.campo_guion.text(), conservar_proyecto=True)
        pasos = {k: cb.isChecked() for k, cb in self.casillas_paso.items()}
        marcados = set(self._idiomas_marcados_folders())
        idiomas = [i for i in IDIOMAS if i["folder_name"] in marcados]
        problema = self._validar(pasos, idiomas)
        if problema:
            QMessageBox.warning(self, NOMBRE_APP, problema)
            return
        destino = self.carpeta_proyecto()
        opciones = {
            "music_volume_db": self.volumen.value(),
            "fade_seconds": self.fade.value(),
            "skip_existing": self.omitir.isChecked(),
            "keep_intermediates": self.intermedios.isChecked(),
            "js_base_url_prefix": self.campo_prefijo.text(),
            "zip": self.hacer_zip.isChecked(),
            "traductor": self.combo_traductor.currentData(),
            "modelo_ollama": self._modelos()[0],
            "modelo_respaldo": self.campo_respaldo.text().strip(),
            "revision": self.casilla_revision.isChecked(),
            "idiomas_google": self._idiomas_google(),
        }

        self.tabla.setRowCount(0)
        self.filas_idioma = {}
        for idioma in idiomas:
            r = self.tabla.rowCount()
            self.tabla.insertRow(r)
            self.tabla.setItem(r, 0, QTableWidgetItem(idioma["display_name"]))
            caja = QWidget()
            h = QHBoxLayout(caja)
            h.setContentsMargins(6, 4, 6, 4)
            p = pill(*ESTADOS[pipeline.PENDIENTE])
            h.addWidget(p)
            h.addStretch(1)
            self.tabla.setCellWidget(r, 1, caja)
            self.tabla.setItem(r, 2, QTableWidgetItem(""))
            self.filas_idioma[idioma["folder_name"]] = (r, p)
        self.log.clear()
        self.barra.setRange(0, len(idiomas))
        self.barra.setValue(0)
        self.estado_general.setText("Empezando…")
        self.ultima_salida = destino
        self.cancelar.clear()
        self._en_marcha(True)

        s = Senales(self)
        s.log.connect(self.log.appendPlainText)
        s.avance.connect(self._avance_idioma)
        s.total.connect(self._avance_total)
        s.fin.connect(self._terminado)
        s.fallo.connect(self._fallo)
        self._senales = s
        en_segundo_plano(
            lambda: pipeline.ejecutar(
                self.campo_guion.text(), self.campo_musica.text(), idiomas, pasos, opciones, destino,
                log=s.log.emit, avance=s.avance.emit, total=s.total.emit,
                cancelado=self.cancelar.is_set),
            s)

    def _en_marcha(self, valor):
        self.corriendo = valor
        self.boton_generar.setEnabled(not valor)
        self.boton_detener.setEnabled(valor)
        self.boton_detener.setText("Detener")
        self.boton_actualizar.setEnabled(not valor)

    def detener(self):
        self.cancelar.set()
        self.boton_detener.setEnabled(False)
        self.boton_detener.setText("Deteniendo…")
        self.estado_general.setText("Deteniendo…")
        threading.Thread(target=pipeline.interrumpir, daemon=True).start()

    def _avance_idioma(self, folder, estado, detalle):
        if folder not in self.filas_idioma:
            return
        r, p = self.filas_idioma[folder]
        tipo_pill(p, *ESTADOS.get(estado, (estado, "gris")))
        self.tabla.item(r, 2).setText(detalle)
        self.tabla.item(r, 2).setToolTip(detalle)
        if estado in (pipeline.TRADUCIENDO, pipeline.VOZ, pipeline.MEZCLA):
            self.tabla.scrollToItem(self.tabla.item(r, 0))
            nombre = self.tabla.item(r, 0).text()
            self.estado_general.setText(f"{ESTADOS[estado][0]} · {nombre}")

    def _avance_total(self, hechos, total):
        self.barra.setRange(0, max(total, 1))
        self.barra.setValue(hechos)

    def _terminado(self, resultado):
        self._en_marcha(False)
        estados = [e for e, _ in resultado["estados"].values()]
        ok = sum(1 for e in estados if e in pipeline.TERMINADOS)
        revisar = estados.count(pipeline.REVISAR)
        malos = len(estados) - ok
        if resultado["cancelado"]:
            self.estado_general.setText(f"Detenido · {ok} idioma(s) listos")
            return
        texto = f"Terminado · {ok} de {len(estados)} idiomas listos"
        if revisar:
            texto += f" · {revisar} para revisar"
        if malos:
            texto += f" · {malos} con problemas (ver la tabla)"
        if resultado.get("js"):
            texto += " · audioDatabase.js creado"
        self.estado_general.setText(texto)
        QApplication.alert(self)

    def _fallo(self, mensaje):
        self._en_marcha(False)
        self.estado_general.setText("Error: " + mensaje)
        self.log.appendPlainText(f"\n[ERROR] {mensaje}")
        QMessageBox.critical(self, NOMBRE_APP, mensaje)

    # ---------------- actualización ----------------
    def buscar_actualizacion(self, silencioso):
        self.boton_buscar.setEnabled(False)
        if not silencioso:
            tipo_pill(self.estado_version, "Consultando GitHub…", "gris")
        s = Senales(self)
        s.fin.connect(lambda info: self._resultado_busqueda(info, silencioso))
        s.fallo.connect(lambda msg: self._error_busqueda(msg, silencioso))
        self._senales_busqueda = s
        en_segundo_plano(actualizacion.buscar, s)

    def _resultado_busqueda(self, info, silencioso):
        self.boton_buscar.setEnabled(True)
        self.info_actualizacion = info
        if info["hay_nueva"]:
            tipo_pill(self.estado_version, f"Versión {info['remota']} disponible", "info")
            self.boton_nueva.setText(f"Nueva versión {info['remota']}")
            self.boton_nueva.show()
            if actualizacion.es_ejecutable():
                self.boton_actualizar.setText(f"Actualizar a {info['remota']}")
                self.boton_actualizar.show()
                self.boton_actualizar.setEnabled(not self.corriendo)
            if info["notas"]:
                self.notas_version.setText(info["notas"][:1200])
                self.notas_version.show()
        else:
            tipo_pill(self.estado_version, f"Al día · última publicada {info['remota'] or '—'}", "ok")
            self.boton_nueva.hide()
            self.boton_actualizar.hide()

    def _error_busqueda(self, mensaje, silencioso):
        self.boton_buscar.setEnabled(True)
        tipo_pill(self.estado_version, "No se pudo comprobar", "warn")
        self.estado_version.setToolTip(mensaje)
        if not silencioso:
            QMessageBox.warning(self, NOMBRE_APP, mensaje)

    def actualizar(self):
        if self.corriendo:
            QMessageBox.information(self, NOMBRE_APP, "Espera a que termine la generación en curso.")
            return
        info = self.info_actualizacion
        if not info or not info["hay_nueva"]:
            return
        self.actualizando = True
        self.boton_actualizar.setEnabled(False)
        self.boton_buscar.setEnabled(False)
        self.boton_generar.setEnabled(False)
        self.barra_descarga.setRange(0, max(info["tamano"], 1))
        self.barra_descarga.setValue(0)
        self.barra_descarga.show()
        tipo_pill(self.estado_version, f"Descargando {info['remota']}…", "info")
        s = Senales(self)
        s.progreso.connect(lambda hecho, total: self.barra_descarga.setValue(hecho))
        s.fin.connect(self._actualizado)
        s.fallo.connect(self._error_actualizar)
        self._senales_actualizar = s
        en_segundo_plano(lambda: actualizacion.instalar(info, s.progreso.emit), s)

    def _actualizado(self, exe):
        tipo_pill(self.estado_version, "Reiniciando…", "ok")
        QMessageBox.information(self, NOMBRE_APP,
                                f"Se instaló la versión {self.info_actualizacion['remota']}. El programa se reinicia.")
        actualizacion.reiniciar(exe)
        # quit() en Qt 6 cierra las ventanas: closeEvent no debe frenarlo
        self.actualizando = False
        self.app.quit()

    def _error_actualizar(self, mensaje):
        self.actualizando = False
        self.barra_descarga.hide()
        self.boton_actualizar.setEnabled(True)
        self.boton_buscar.setEnabled(True)
        self.boton_generar.setEnabled(True)
        tipo_pill(self.estado_version, "No se pudo actualizar", "error")
        QMessageBox.warning(self, NOMBRE_APP, mensaje)

    def crear_accesos(self):
        exe = sys.executable.replace("'", "''")
        carpeta = str(Path(sys.executable).parent).replace("'", "''")
        script = (
            "$s = New-Object -ComObject WScript.Shell; "
            "foreach ($d in @([Environment]::GetFolderPath('Desktop'), "
            "(Join-Path $env:APPDATA 'Microsoft\\Windows\\Start Menu\\Programs'))) { "
            f"$l = $s.CreateShortcut((Join-Path $d '{NOMBRE_APP}.lnk')); "
            f"$l.TargetPath = '{exe}'; $l.WorkingDirectory = '{carpeta}'; "
            f"$l.IconLocation = '{exe},0'; $l.Save() }}")
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                           capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode == 0:
            QMessageBox.information(self, NOMBRE_APP, "Accesos directos creados en el escritorio y el menú Inicio.")
        else:
            QMessageBox.warning(self, NOMBRE_APP, "No se pudieron crear:\n" + (r.stderr or r.stdout))

    # ---------------- cierre ----------------
    # ---------------- Ollama ----------------
    def _traductor_cambiado(self, *_):
        es_ollama = self.combo_traductor.currentData() == "ollama"
        self.ajustes.setValue("traductor", self.combo_traductor.currentData())
        for w in (self.etiqueta_modelo, self.campo_modelo, self.etiqueta_respaldo, self.campo_respaldo,
                  self.casilla_revision, self.fila_google, self.panel_ollama):
            w.setVisible(es_ollama)
        es_madlad = self.combo_traductor.currentData() == "madlad"
        self.info_madlad.setVisible(es_madlad)
        if es_madlad:
            import traductor_madlad
            self.info_madlad.setText(
                "Modelo descargado en " + str(traductor_madlad.CARPETA) if traductor_madlad.instalado()
                else "El modelo (unos 3 GB) se descarga al generar por primera vez. Con tarjeta NVIDIA "
                     "traduce un idioma en menos de un minuto; sin ella, en el procesador, mucho más lento.")

    def _modelos(self):
        principal = self.campo_modelo.text().strip() or traductor_local.MODELO_POR_DEFECTO
        respaldo = self.campo_respaldo.text().strip()
        return [principal] + ([respaldo] if respaldo and respaldo != principal else [])

    def _modelo_cambiado(self):
        modelo = self.campo_modelo.text().strip() or traductor_local.MODELO_POR_DEFECTO
        self.campo_modelo.setText(modelo)
        respaldo = self.campo_respaldo.text().strip()
        cambio = (modelo != self.ajustes.value("modelo_ollama", traductor_local.MODELO_POR_DEFECTO)
                  or respaldo != self.ajustes.value("modelo_respaldo", traductor_local.RESPALDO_POR_DEFECTO))
        self.ajustes.setValue("modelo_ollama", modelo)
        self.ajustes.setValue("modelo_respaldo", respaldo)
        if cambio:
            tipo_pill(self.pill_modelo, "Modelos: sin comprobar", "gris")
            self.boton_descargar_modelo.hide()

    def _idiomas_google(self):
        guardado = self.ajustes.value("idiomas_google", "basque")
        return [f for f in str(guardado or "").split(",") if f]

    def _mostrar_idiomas_google(self):
        nombres = [i["display_name"] for i in IDIOMAS if i["folder_name"] in self._idiomas_google()]
        self.info_google.setText(", ".join(nombres) if nombres else "Ninguno: todo con Ollama")

    def elegir_idiomas_google(self):
        dialogo = QDialog(self)
        dialogo.setWindowTitle("Idiomas que se traducen con Google")
        caja = QVBoxLayout(dialogo)
        nota = QLabel("Para los idiomas que los modelos locales traducen mal (p. ej. euskera). "
                      "Si Google bloquea, se traducen con Ollama.")
        nota.setWordWrap(True)
        caja.addWidget(nota)
        rejilla = QGridLayout()
        marcados = set(self._idiomas_google())
        casillas = {}
        for k, idioma in enumerate(IDIOMAS):
            cb = QCheckBox(idioma["display_name"])
            cb.setChecked(idioma["folder_name"] in marcados)
            casillas[idioma["folder_name"]] = cb
            rejilla.addWidget(cb, k // 4, k % 4)
        caja.addLayout(rejilla)
        botones = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        botones.accepted.connect(dialogo.accept)
        botones.rejected.connect(dialogo.reject)
        caja.addWidget(botones)
        if dialogo.exec() == QDialog.Accepted:
            self.ajustes.setValue("idiomas_google", ",".join(f for f, cb in casillas.items() if cb.isChecked()))
            self._mostrar_idiomas_google()

    def comprobar_ollama(self):
        if self.corriendo:
            QMessageBox.information(self, NOMBRE_APP, "Espera a que termine la generación en curso.")
            return
        self._modelo_cambiado()
        self.boton_comprobar.setEnabled(False)
        tipo_pill(self.pill_ollama, "Comprobando…", "gris")
        s = Senales(self)
        s.fin.connect(self._estado_ollama)
        s.fallo.connect(self._error_ollama)
        self._senales_ollama = s
        en_segundo_plano(traductor_local.estado, s, self._modelos())

    def _estado_ollama(self, info):
        self.boton_comprobar.setEnabled(True)
        if not info["instalado"] and not info["abierto_por_fuera"]:
            tipo_pill(self.pill_ollama, "No instalado", "error")
            tipo_pill(self.pill_modelo, "Modelo: —", "gris")
            self.info_ollama.setText("Instala Ollama desde ollama.com, o en PowerShell: winget install Ollama.Ollama. "
                                     "Después vuelve a comprobar.")
            return
        tipo_pill(self.pill_ollama, f"Ollama {info['version'] or ''}".strip(), "ok")
        faltan = info["faltan"]
        if not faltan:
            tipo_pill(self.pill_modelo, " y ".join(info["modelos"]) + " descargados", "ok")
            self.boton_descargar_modelo.hide()
        else:
            tipo_pill(self.pill_modelo, "Falta " + " y ".join(faltan), "warn")
            self.boton_descargar_modelo.setText("Descargar " + " y ".join(faltan))
            self.boton_descargar_modelo.show()
        avisos = []
        self.boton_inicio.setVisible(info["inicio_automatico"])
        if info["inicio_automatico"]:
            avisos.append("Ollama está configurado para arrancar con Windows y quedarse abierto. "
                          "Si lo quitas, solo se enciende mientras este programa traduce.")
        self.boton_cerrar_ollama.setVisible(info["abierto_por_fuera"])
        if info["abierto_por_fuera"]:
            avisos.append("Ahora mismo hay un Ollama abierto por fuera del programa: el programa lo usa, "
                          "pero no lo cierra al terminar.")
        if not avisos:
            avisos.append("Todo listo: Ollama está cerrado y el programa lo enciende solo al traducir.")
        self.info_ollama.setText("\n".join(avisos))

    def _error_ollama(self, mensaje):
        self.boton_comprobar.setEnabled(True)
        self.boton_descargar_modelo.setEnabled(True)
        self.barra_modelo.hide()
        tipo_pill(self.pill_ollama, "Error", "error")
        self.info_ollama.setText(mensaje)

    def descargar_modelo(self):
        modelos = self._modelos()
        modelo = " y ".join(modelos)
        self.boton_descargar_modelo.setEnabled(False)
        self.boton_comprobar.setEnabled(False)
        self.barra_modelo.setRange(0, 0)
        self.barra_modelo.show()
        self.info_ollama.setText(f"Descargando {modelo}… puede tardar varios minutos.")
        s = Senales(self)
        s.progreso.connect(self._progreso_modelo)
        s.fin.connect(lambda _: (self.barra_modelo.hide(), self.boton_descargar_modelo.setEnabled(True),
                                 self.comprobar_ollama()))
        s.fallo.connect(self._error_ollama)
        self._senales_modelo = s

        def descargar():
            o = traductor_local.Ollama(modelos[0], log=lambda m: None)
            o.encender(requerir_modelo=False)
            try:
                for m in modelos:
                    if not traductor_local.tiene_modelo(m):
                        o.modelo = m
                        o.descargar_modelo(lambda estado, hecho, total: s.progreso.emit(hecho, total))
            finally:
                o.apagar()
        en_segundo_plano(descargar, s)

    def _progreso_modelo(self, hecho, total):
        if total:
            self.barra_modelo.setRange(0, 1000)
            self.barra_modelo.setValue(int(1000 * hecho / total))
            self.info_ollama.setText(f"Descargando… {hecho / 1e9:.2f} de {total / 1e9:.2f} GB")

    def desactivar_inicio_ollama(self):
        r = QMessageBox.question(self, NOMBRE_APP,
                                 "Se quitará el acceso directo de Ollama de la carpeta de inicio de Windows, así "
                                 "Ollama no arranca al prender el equipo. El programa lo seguirá encendiendo "
                                 "cuando traduzca. ¿Continuar?")
        if r == QMessageBox.Yes:
            traductor_local.desactivar_inicio_automatico()
            self.comprobar_ollama()

    def cerrar_ollama_externo(self):
        if self.corriendo:
            QMessageBox.information(self, NOMBRE_APP, "Espera a que termine la generación en curso.")
            return
        r = QMessageBox.question(self, NOMBRE_APP, "Se cerrará Ollama (y su ícono de la bandeja). ¿Continuar?")
        if r == QMessageBox.Yes:
            traductor_local.cerrar_externos()
            QTimer.singleShot(1500, self.comprobar_ollama)

    def closeEvent(self, evento):
        if self.actualizando:
            evento.ignore()
            return
        if self.corriendo:
            r = QMessageBox.question(self, NOMBRE_APP,
                                     "Hay una generación en curso. Si cierras, se detiene; lo ya generado se "
                                     "conserva y se puede retomar. ¿Cerrar?")
            if r != QMessageBox.Yes:
                evento.ignore()
                return
            self.cancelar.set()
        evento.accept()


def main():
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ASKDISCOVERY.Audioguias")
        except Exception:
            pass
    actualizacion.limpiar_restos()
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName(NOMBRE_APP)
    app.setWindowIcon(QIcon(_recurso("icono.ico")))
    filtro = SinRueda(app)
    app.installEventFilter(filtro)
    v = Ventana(app)
    v.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
