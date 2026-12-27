"""Panel de escritorio para una segunda pantalla (Windows 11)."""

import ctypes
import os
import colorsys
import math
from ctypes import wintypes
import sys
import threading
import time

try:
    import numpy as np
except ImportError:
    raise SystemExit("Falta NumPy. Ejecuta: python -m pip install numpy")

# Configuración del panel
COLOR_SUPERIOR = "#0D1C32"   # Azul oscuro, más visible
COLOR_INFERIOR = "#000000"   # Negro puro
COLOR_LINEAS = "#2B2D32"     # Gris discreto
GROSOR_LINEAS = 1            # En píxeles
COLUMNAS = 3
FILAS = 2

# Efecto 1: visualizador de audio
CUADRO_VISUALIZADOR = 0       # 0 = arriba a la izquierda; 1..5 = otros cuadros
CANTIDAD_BARRAS = 36
GRIS_BARRAS = 85              # Gris mínimo (0-255); máximo = blanco
PROCESO_AUDIO = "firefox.exe" # Solo se captura este programa y sus procesos hijos
SENSIBILIDAD_DB = 0.0         # Sube si el visualizador se mueve demasiado poco
FPS = 28
TAMANO_FFT = 4096
BLOQUE_AUDIO = 1024

# Efecto 2: aro de luces
CUADRO_ARO = 1                # 0..5, en orden de izquierda a derecha
CANTIDAD_LEDS = CANTIDAD_BARRAS
CUADRO_ONDA = 2  # Superior derecho


def configurar_dpi():
    """Usa coordenadas físicas aunque las pantallas tengan escalas distintas."""
    try:
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except AttributeError:
        pass
    try:
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:
            return
    except (AttributeError, OSError):
        pass
    ctypes.windll.user32.SetProcessDPIAware()


def segunda_pantalla():
    """Devuelve la posición y el tamaño del primer monitor no principal."""
    user32 = ctypes.windll.user32

    class MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    callback_type = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HANDLE, wintypes.HDC,
        ctypes.POINTER(wintypes.RECT), wintypes.LPARAM
    )
    user32.GetMonitorInfoW.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(MONITORINFO)
    ]
    user32.GetMonitorInfoW.restype = wintypes.BOOL
    user32.EnumDisplayMonitors.argtypes = [
        wintypes.HDC, ctypes.POINTER(wintypes.RECT),
        callback_type, wintypes.LPARAM
    ]
    user32.EnumDisplayMonitors.restype = wintypes.BOOL

    monitores = []

    @callback_type
    def enumerar(monitor, hdc, rect, datos):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(info)
        if user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            r = info.rcMonitor
            monitores.append((
                r.left, r.top, r.right - r.left, r.bottom - r.top,
                bool(info.dwFlags & 1)
            ))
        return True

    if not user32.EnumDisplayMonitors(None, None, enumerar, 0):
        raise RuntimeError("No se pudieron consultar las pantallas.")

    secundarios = [m for m in monitores if not m[4]]
    if not monitores:
        raise RuntimeError("Windows no detectó monitores activos.")
    if secundarios:
        return (*secundarios[0][:4], "Pantalla secundaria")
    return (*monitores[0][:4], "Pantalla principal")


def color_intermedio(inicio, fin, factor):
    """Interpola los canales RGB de dos colores hexadecimales."""
    a = [int(inicio[i:i+2], 16) for i in (1, 3, 5)]
    b = [int(fin[i:i+2], 16) for i in (1, 3, 5)]
    return "#" + "".join(
        f"{round(x + (y - x) * factor):02x}" for x, y in zip(a, b)
    )


def limites_cuadros(ancho, alto):
    """Calcula los seis rectángulos según la resolución actual."""
    return [
        (
            columna * ancho // COLUMNAS,
            fila * alto // FILAS,
            (columna + 1) * ancho // COLUMNAS,
            (fila + 1) * alto // FILAS,
        )
        for fila in range(FILAS)
        for columna in range(COLUMNAS)
    ]


class AnalizadorEspectro:
    """Calcula la energía en bandas logarítmicas, sin guardar audio."""

    def __init__(self, frecuencia_muestreo, canales):
        self.canales = canales
        self.buffer = np.zeros((TAMANO_FFT, canales), dtype=np.float32)
        self.ventana = np.hanning(TAMANO_FFT).astype(np.float32)
        self.normalizacion = 2.0 / self.ventana.sum()
        frecuencias = np.fft.rfftfreq(TAMANO_FFT, 1.0 / frecuencia_muestreo)
        limite = min(16000.0, frecuencia_muestreo * 0.47)
        bordes = np.geomspace(40.0, limite, CANTIDAD_BARRAS + 1)
        self.bandas = []
        for bajo, alto in zip(bordes[:-1], bordes[1:]):
            inicio = max(1, int(np.searchsorted(frecuencias, bajo)))
            fin = max(inicio + 1, int(np.searchsorted(frecuencias, alto)))
            self.bandas.append((inicio, min(fin, len(frecuencias))))

    def analizar(self, datos):
        muestras = np.frombuffer(datos, dtype=np.int16)
        if muestras.size < self.canales:
            return np.zeros(CANTIDAD_BARRAS)
        muestras = muestras[:muestras.size // self.canales * self.canales]
        muestras = muestras.reshape(-1, self.canales).astype(np.float32) / 32768.0
        n = min(len(muestras), TAMANO_FFT)
        self.buffer[:-n] = self.buffer[n:]
        self.buffer[-n:] = muestras[-n:]
        señal = self.buffer - self.buffer.mean(axis=0)
        espectro = np.fft.rfft(señal * self.ventana[:, None], axis=0)
        # Energía estéreo: evita cancelar frecuencias en contrafase.
        magnitud = np.sqrt(np.mean(np.abs(espectro) ** 2, axis=1))
        magnitud *= self.normalizacion
        picos = np.array([
            magnitud[a:b].max() if b > a else 0.0 for a, b in self.bandas
        ])
        db = 20.0 * np.log10(np.maximum(picos, 1e-8)) + SENSIBILIDAD_DB
        return np.clip((db + 65.0) / 52.0, 0.0, 1.0)


def raices_de_proceso(procesos, nombre):
    """Selecciona las raíces del árbol de la aplicación sin duplicar sus hijos."""
    pids = {pid for pid, padre, exe in procesos if exe.casefold() == nombre.casefold()}
    return tuple(sorted(
        pid for pid, padre, exe in procesos if pid in pids and padre not in pids
    ))


def obtener_pids_audio():
    """Identifica Firefox mediante la lista local de procesos de Windows."""
    kernel32 = ctypes.windll.kernel32

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)
    ]
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = kernel32.Process32FirstW.argtypes
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    snapshot = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)
    if snapshot is None or snapshot == ctypes.c_void_p(-1).value:
        raise RuntimeError("No se pudo obtener la lista de procesos.")

    procesos = []
    entrada = PROCESSENTRY32W()
    entrada.dwSize = ctypes.sizeof(entrada)
    try:
        valido = kernel32.Process32FirstW(snapshot, ctypes.byref(entrada))
        while valido:
            procesos.append((
                entrada.th32ProcessID,
                entrada.th32ParentProcessID,
                entrada.szExeFile,
            ))
            valido = kernel32.Process32NextW(snapshot, ctypes.byref(entrada))
    finally:
        kernel32.CloseHandle(snapshot)

    return raices_de_proceso(procesos, PROCESO_AUDIO)


class AudioSistema:
    """Captura exclusivamente el árbol de procesos de Firefox mediante WASAPI."""

    def __init__(self, cspa):
        self.cspa = cspa
        self.detener = threading.Event()
        self.candado = threading.Lock()
        self.niveles = np.zeros(CANTIDAD_BARRAS)
        self.instante = 0.0
        self.onda = np.zeros(BLOQUE_AUDIO)
        self.estereo = np.zeros((BLOQUE_AUDIO,2))
        self.hilo = None
        self.estado = "Esperando Firefox"

    def iniciar(self):
        self.hilo = threading.Thread(target=self._capturar, daemon=True)
        self.hilo.start()

    def cerrar(self):
        self.detener.set()

    def esperar_cierre(self):
        if self.hilo:
            self.hilo.join(timeout=2.0)

    def obtener_niveles(self):
        with self.candado:
            if time.monotonic() - self.instante > 0.35:
                return np.zeros(CANTIDAD_BARRAS), np.zeros(BLOQUE_AUDIO), np.zeros((BLOQUE_AUDIO,2))
            return self.niveles.copy(), self.onda.copy(), self.estereo.copy()

    def _limpiar(self):
        with self.candado:
            self.niveles = np.zeros(CANTIDAD_BARRAS)
            self.instante = 0.0

    def _capturar(self):
        ultimo_mensaje = None
        RATE = 48000
        CANALES = 2
        while not self.detener.is_set():
            try:
                pids = obtener_pids_audio()
                if not pids:
                    mensaje = f"Esperando a {PROCESO_AUDIO}..."
                    if mensaje != ultimo_mensaje:
                        self.estado = mensaje
                        ultimo_mensaje = mensaje
                    self._limpiar()
                    self.detener.wait(1.0)
                    continue

                # No existe ninguna alternativa de captura del audio general.
                # Se incluyen los hijos para cubrir las pestañas y el proceso de audio.
                objetivos = [self.cspa.process(pid, scope="tree") for pid in pids]
                objetivo = objetivos[0] if len(objetivos) == 1 else objetivos
                convertidor = self.cspa.OutputConverter(
                    rate=RATE, channels=CANALES, sample_format="i16"
                )
                analizador = AnalizadorEspectro(RATE, CANALES)
                with self.cspa.capture(
                    objetivo, output_converter=convertidor, silence_on_idle=True
                ) as flujo:
                    mensaje = f"Captura exclusiva de {PROCESO_AUDIO}: PID {pids}"
                    if mensaje != ultimo_mensaje:
                        self.estado = mensaje
                        ultimo_mensaje = mensaje
                    revisar_en = time.monotonic() + 1.5
                    while not self.detener.is_set():
                        if time.monotonic() >= revisar_en:
                            if obtener_pids_audio() != pids:
                                break
                            revisar_en = time.monotonic() + 1.5
                        try:
                            resultado = flujo.read(frames=BLOQUE_AUDIO, timeout_ms=200)
                        except TimeoutError:
                            continue
                        for bloque in resultado.blocks:
                            datos = bloque.to_bytes()
                            if datos:
                                niveles = analizador.analizar(datos)
                                tramo = analizador.buffer[-BLOQUE_AUDIO:]
                                onda = tramo.mean(axis=1)
                                # Si los canales se cancelan, mostrar el de mayor energía.
                                energia = (tramo**2).mean(axis=0)
                                if (onda**2).mean() < .05*energia.max():
                                    onda = tramo[:, energia.argmax()].copy()
                                with self.candado:
                                    self.estereo = tramo.copy()
                                    self.onda = onda
                                    self.niveles = niveles
                                    self.instante = time.monotonic()
            except Exception as error:
                mensaje = f"No se pudo capturar {PROCESO_AUDIO}: {error}"
                if mensaje != ultimo_mensaje:
                    self.estado = mensaje
                    ultimo_mensaje = mensaje
            finally:
                self._limpiar()
            self.detener.wait(1.0)


def celeste(valor, b):
    return "#" + "".join(f"{round(valor*(1-d*b)):02x}" for d in (.48,.12,0))


class AroDeLuces:
    """Una luz por barra, desde arriba en sentido horario."""
    def __init__(self, canvas):
        self.canvas = canvas
        self.rectangulo = None
        self.luces = []

    def animar(self, niveles, rectangulo):
        if self.rectangulo != rectangulo:
            self.rectangulo = rectangulo
            self.canvas.delete("aro")
            self.luces.clear()
            x1, y1, x2, y2 = rectangulo
            radio = min(x2-x1, y2-y1)*.375
            for i in range(CANTIDAD_LEDS):
                a = math.tau*i/CANTIDAD_LEDS
                x = (x1+x2)/2 + radio*math.sin(a)
                y = (y1+y2)/2 - radio*math.cos(a)
                capas = []
                for escala in (1.46, 1.2, 1.):
                    r = radio*math.sin(math.pi/CANTIDAD_LEDS)*.66*escala
                    capas.append(self.canvas.create_oval(
                        x-r, y-r, x+r, y+r, outline="", tags="aro"))
                self.luces.append(capas)
        # Curva en S: amplifica las diferencias de altura en la zona media.
        brillo = niveles**2.3 / (niveles**2.3 + (1-niveles)**2.3)
        for capas, b in zip(self.luces, brillo):
            for item, valor in zip(capas, (14+43*b*b, 17+102*b*b, 23+232*b)):
                self.canvas.itemconfigure(item, fill=celeste(valor,b))


class Osciloscopio:
    """Muestra 21,3 ms de audio a 48 kHz, sin sintetizar la forma de onda."""
    def __init__(self, canvas):
        self.canvas = canvas
        self.linea = canvas.create_line(0, 0, 1, 0, fill="#465062", capstyle="round")
        self.tono = None
        self.eje = np.linspace(0., 1., CANTIDAD_BARRAS)
        self.tiempos = np.linspace(.055, .945, BLOQUE_AUDIO)
        self.escala = .16

    def animar(self, muestras, niveles, rectangulo):
        x1, y1, x2, y2 = rectangulo
        ancho, alto = x2-x1, y2-y1
        pico = float(np.max(np.abs(muestras)))
        self.escala = max(.065, pico, self.escala*.96)
        puntos = np.empty((BLOQUE_AUDIO, 2))
        puntos[:, 0] = x1 + ancho*self.tiempos
        puntos[:, 1] = (y1+y2)/2 - muestras*(.38*alto/self.escala)
        color = "#465062"
        pesos = niveles**3
        suma = float(pesos.sum())
        if pico > .0002 and suma > 1e-8:
            # Analogía visual sobre las bandas logarítmicas, de rojo a violeta.
            destino = .76*float(pesos @ self.eje)/suma
            self.tono = destino if self.tono is None else .65*self.tono+.35*destino
            rgb = colorsys.hsv_to_rgb(self.tono, .83, 1.)
            color = "#" + "".join(f"{round(c*255):02x}" for c in rgb)
        else:
            self.tono = None
        self.canvas.coords(self.linea, *puntos.ravel().tolist())
        self.canvas.itemconfigure(self.linea, fill=color, width=max(1.5, alto*.0045))


class Espectrograma:
    """Seis segundos de bandas logarítmicas. La última columna está a la derecha."""
    def __init__(self, canvas):
        self.c = canvas
        self.item = canvas.create_image(0,0,anchor="nw")
        self.imagen = None
        self.historia = np.zeros((CANTIDAD_BARRAS,120),dtype=np.uint8)
        self.ultimo = time.monotonic()
        self.picos = np.zeros(CANTIDAD_BARRAS)
        self.tamano = None
        v = np.linspace(0,1,256)
        self.paleta = np.stack([np.interp(v,[0,.28,.65,1],c) for c in
                                [(5,18,68,228),(12,42,145,249),(22,65,192,255)]],axis=1).astype('uint8')

    def animar(self, niveles, rect, ahora):
        import tkinter as tk
        np.maximum(self.picos,niveles,out=self.picos)
        x1,y1,x2,y2 = rect
        w,h = max(1,x2-x1),max(1,y2-y1)
        pasos = int((ahora-self.ultimo)*20)
        if getattr(self,"origen",None)!=(x1,y1):
            self.origen = x1,y1
            self.c.coords(self.item,x1,y1)
        if pasos < 1 and self.tamano == (w,h):
            return
        if pasos > 0:
            self.ultimo += pasos/20
            n = min(120,pasos)
            self.historia[:,:-n] = self.historia[:,n:].copy()
            self.historia[:,-n:] = 0
            self.historia[:,-1] = 255*self.picos[::-1]**1.45
            self.picos.fill(0)
        if self.tamano != (w,h):
            self.tamano = w,h
            # Escalar en Tk en lugar de convertir todo el cuadro en Python.
            self.zx,self.zy = max(1,w//120),max(1,h//CANTIDAD_BARRAS)
            self.sw,self.sh = math.ceil(w/self.zx),math.ceil(h/self.zy)
            self.xx = np.arange(self.sw)*119//max(1,self.sw-1)
            self.yy = np.arange(self.sh)*(CANTIDAD_BARRAS-1)//max(1,self.sh-1)
            self.mini = tk.PhotoImage(master=self.c,width=self.sw,height=self.sh)
            self.imagen = tk.PhotoImage(master=self.c,width=w,height=h)
            self.c.itemconfigure(self.item,image=self.imagen)
        # Un solo mapa de píxeles evita crear miles de objetos en el lienzo.
        datos = self.paleta[self.historia[self.yy[:,None],self.xx]]
        ppm = f"P6\n{self.sw} {self.sh}\n255\n".encode("ascii")+datos.tobytes()
        self.mini.configure(data=ppm,format="PPM")
        self.c.tk.call(str(self.imagen),"copy",str(self.mini),"-zoom",self.zx,self.zy,
                       "-to",0,0,w,h)


class FiguraEstereo:
    """Canal izquierdo en horizontal y derecho en vertical."""
    def __init__(self, canvas):
        self.c = canvas
        self.linea = canvas.create_line(0,0,0,0,fill="#BCCFDA",capstyle="round")
        self.escala = .12

    def animar(self, canales, rect):
        x1,y1,x2,y2 = rect
        tramo = canales[-640:].astype(float)
        tramo -= tramo.mean(axis=0)
        self.escala = max(.035, self.escala*.965, float(np.max(np.abs(tramo))))
        tramo *= .365*min(x2-x1,y2-y1)/self.escala
        tramo[:,0] += (x1+x2)/2
        tramo[:,1] = (y1+y2)/2-tramo[:,1]
        self.c.coords(self.linea,*tramo.ravel().tolist())
        self.c.itemconfigure(self.linea,width=max(1.,(y2-y1)*.0027))


class EsferaOndas:
    """Cada banda controla la deformación y la luz de su propia circunferencia."""
    def __init__(self, canvas):
        self.c = canvas
        self.aros = [canvas.create_line(0,0,0,0,joinstyle="round")
                     for _ in range(CANTIDAD_BARRAS)]
        self.nucleo = canvas.create_oval(0,0,0,0,outline="")
        a = np.linspace(0,math.tau,101)
        self.xy = np.stack((np.cos(a),np.sin(a)),axis=1)
        i = np.arange(CANTIDAD_BARRAS)[:,None]
        self.base = np.linspace(.093,.464,CANTIDAD_BARRAS)[:,None]
        self.forma = a*(3+i//6)+i*.23
        self.detalle = a*(6+i//5)-i*.14
        self.fase = np.zeros_like(self.base)
        self.ultimo = time.monotonic()

    def animar(self, niveles, rect, ahora):
        x,y,x2,y2 = rect
        lado = min(x2-x,y2-y)
        centro = np.array([(x2+x)/2,(y2+y)/2])
        dt = max(0.,min(.1,ahora-self.ultimo))
        self.ultimo = ahora
        b = niveles[:,None]
        self.fase = (self.fase+dt*(1.4+4*b)) % math.tau
        onda = .72*np.sin(self.forma+self.fase)+.28*np.sin(self.detalle-self.fase)
        # Conserva un espacio mínimo incluso cuando dos bandas se deforman en sentidos opuestos.
        radios = self.base+.026*b**1.4*onda
        margen = .005 * np.arange(CANTIDAD_BARRAS)[:,None]
        radios = np.maximum.accumulate(radios-margen,axis=0)+margen
        puntos = centro+lado*radios[:,:,None]*self.xy
        for item,curva,nivel in zip(self.aros,puntos,niveles):
            self.c.coords(item,*curva.ravel().tolist())
            self.c.itemconfigure(item,fill=color_intermedio("#213246","#A8E6FF",float(nivel)),
                                 width=max(1.,lado*.0023))
        energia = float(np.sqrt(np.mean(b*b)))
        r = lado*(.044+.015*energia)
        cx,cy = centro
        self.c.coords(self.nucleo,cx-r,cy-r,cx+r,cy+r)
        self.c.itemconfigure(self.nucleo,fill=color_intermedio("#779AAF","#F0FCFF",energia))


class Escritorio:
    """Conecta únicamente nuestra ventana al fondo de Explorer."""
    def __init__(self):
        u = ctypes.WinDLL("user32", use_last_error=True)
        H, D, I, S = wintypes.HWND, wintypes.DWORD, ctypes.c_int, wintypes.LPCWSTR
        def api(nombre, resultado, *tipos):
            fn = getattr(u, nombre)
            fn.argtypes, fn.restype = tipos, resultado
            setattr(self, nombre, fn)
        api("FindWindowW", H, S, S)
        api("FindWindowExW", H, H, H, S, S)
        api("GetAncestor", H, H, D)
        api("GetWindowThreadProcessId",D,H,ctypes.POINTER(D))
        api("GetWindowRect",I,H,ctypes.POINTER(wintypes.RECT))
        api("GetClientRect",I,H,ctypes.POINTER(wintypes.RECT))
        api("ShowWindow",I,H,I)
        api("RedrawWindow",I,H,ctypes.POINTER(wintypes.RECT),H,D)
        api("GetWindow",H,H,D)
        api("GetClassNameW",I,H,wintypes.LPWSTR,I)
        api("GetParent", H, H)
        api("IsWindow", I, H)
        api("IsWindowVisible", I, H)
        api("GetWindowLongW", ctypes.c_long, H, I)
        api("SetWindowLongW", ctypes.c_long, H, I, ctypes.c_long)
        api("SetParent", H, H, H)
        api("SetWindowPos", I, H, H, I,I,I,I,D)
        api("ScreenToClient", I, H, ctypes.POINTER(wintypes.POINT))
        api("SetLayeredWindowAttributes", I, H, D, ctypes.c_ubyte, D)
        api("SendMessageTimeoutW", ctypes.c_ssize_t, H,D,wintypes.WPARAM,
            wintypes.LPARAM,D,D,ctypes.POINTER(ctypes.c_size_t))
        self.hwnd = self.padre = None
        self.error = ""
        self.host = None
        api("CreateWindowExW",H,D,S,S,D,I,I,I,I,H,H,H,H)
        api("DestroyWindow",I,H)

    def buscar(self):
        prog = self.FindWindowW("Progman", None)
        if not prog:
            raise RuntimeError("No se encontró el escritorio de Windows.")
        resultado = ctypes.c_size_t()
        # Explorer no ofrece una API pública para hospedar fondos animados.
        self.SendMessageTimeoutW(prog,0x052C,0xD,1,2,1200,ctypes.byref(resultado))
        for _ in range(12):
            # En el escritorio elevado, WorkerW es hijo de Progman.
            vista = self.FindWindowExW(prog,None,"SHELLDLL_DefView",None)
            fondo = self.FindWindowExW(prog,None,"WorkerW",None)
            if vista and fondo:
                return prog, vista
            # Diseño clásico: WorkerW es hermano y está detrás de los iconos.
            actual = None
            for _ in range(2048):
                actual = self.FindWindowExW(None,actual,None,None)
                if not actual:
                    break
                if self.FindWindowExW(actual,None,"SHELLDLL_DefView",None):
                    fondo = self.FindWindowExW(None,actual,"WorkerW",None)
                    if fondo and self.IsWindowVisible(fondo):
                        return fondo, None
                    break
            time.sleep(.08)
        raise RuntimeError("Explorer no ofrece una capa de fondo compatible. "
                           "Cierra otros fondos animados y vuelve a intentarlo.")

    def colocar(self, ventana, rect, modo, capas=None):
        # Tras SetParent, GetAncestor(GA_ROOT) devolvería una ventana de
        # Explorer. Se conserva siempre el identificador original de Tk.
        if not self.hwnd:
            hwnd = self.GetAncestor(ventana.winfo_id(),2)
            pid = wintypes.DWORD()
            self.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
            if not hwnd or pid.value != os.getpid():
                raise RuntimeError("No se identificó la ventana propia del panel.")
            self.hwnd = hwnd
            self.estilos = {k:self.GetWindowLongW(hwnd,k) for k in (-16,-20)}
        hwnd = self.hwnd
        if not self.IsWindow(hwnd):
            raise RuntimeError("Se perdió la ventana. Reinicia el panel.")
        padre, vista = None, None
        nombre = "Vista previa"
        if modo:
            padre, vista = capas or self.buscar()
            nombre = "Fondo · WorkerW"
            if vista:
                if modo == 2:
                    padre = self.FindWindowExW(padre,None,"WorkerW",None)
                    vista = None
                else:
                    nombre = "Fondo · Progman"
            elif modo == 2:
                nombre = "Fondo · WorkerW directo"
            if not padre or not self.IsWindowVisible(padre):
                raise RuntimeError("Capa no visible. Prueba el otro modo.")
        x,y,w,h = rect
        if not modo:
            x,y,w,h = x+w//6,y+h//6,w*2//3,h*2//3
            nombre = "Vista previa · ventana"
        punto = wintypes.POINT(x,y)
        if padre and not self.ScreenToClient(padre,ctypes.byref(punto)):
            raise RuntimeError("No se pudo situar el panel.")
        if padre:
            rc = wintypes.RECT()
            if self.GetClientRect(padre,ctypes.byref(rc)) and (
                punto.x<0 or punto.y<0 or punto.x+w>rc.right or punto.y+h>rc.bottom):
                raise RuntimeError("La capa no cubre el monitor. Prueba el otro modo.")

        def estilo(k, valor):
            ctypes.set_last_error(0)
            if not self.SetWindowLongW(hwnd,k,valor) and ctypes.get_last_error():
                raise ctypes.WinError(ctypes.get_last_error())

        anterior = self.host
        self.ShowWindow(hwnd,0)
        if not padre:
            self.SetParent(hwnd,None)
            if self.GetAncestor(hwnd,2)!=hwnd:
                raise RuntimeError("No se pudo recuperar la vista previa.")
            estilo(-16,self.estilos[-16])
            estilo(-20,self.estilos[-20])
            self.host = None
        else:
            # Mantener Tk opaco. Solo el contenedor nativo del escritorio
            # elevado necesita composición. WorkerW clásico no la necesita.
            destino = padre
            nuevo = None
            if modo == 1:
                ex = 0x08000080 | (0x80020 if vista else 0)
                nuevo = self.CreateWindowExW(ex,"Static","PanelAudioHost",
                                             0x46000000,punto.x,punto.y,w,h,
                                             padre,None,None,None)
                if not nuevo:
                    raise ctypes.WinError(ctypes.get_last_error())
                if vista and not self.SetLayeredWindowAttributes(nuevo,0,255,2):
                    error = ctypes.get_last_error()
                    self.DestroyWindow(nuevo)
                    raise ctypes.WinError(error)
                destino = nuevo
            estilo(-16,(self.estilos[-16] & ~0x80CF0000)|0x40000000)
            estilo(-20,(self.estilos[-20] & ~0xC0020)|0x08000080)
            self.SetParent(hwnd,destino)
            if self.GetParent(hwnd)!=destino:
                if nuevo:
                    self.DestroyWindow(nuevo)
                raise RuntimeError("Windows no permitió acoplar el fondo.")
            self.host = nuevo
        if anterior and self.IsWindow(anterior) and self.GetParent(hwnd)!=anterior:
            self.DestroyWindow(anterior)
        self.padre = padre
        self.nombre = nombre
        self.posicion = (self.host or hwnd,vista,punto.x,punto.y,w,h,0x70)
        self.recolocar()

    def recolocar(self):
        if not self.SetWindowPos(*self.posicion):
            raise ctypes.WinError(ctypes.get_last_error())
        if self.host:
            w,h = self.posicion[4:6]
            if not self.SetWindowPos(self.hwnd,None,0,0,w,h,0x70):
                raise ctypes.WinError(ctypes.get_last_error())
        self.ShowWindow(self.hwnd,8)
        self.RedrawWindow(self.hwnd,None,None,0x185)

    def informe(self):
        def describir(h):
            if not h:
                return "ausente"
            clase = ctypes.create_unicode_buffer(100)
            self.GetClassNameW(h,clase,100)
            r = wintypes.RECT()
            self.GetWindowRect(h,ctypes.byref(r))
            return (f"{clase.value} {r.right-r.left}x{r.bottom-r.top} "
                    f"({r.left},{r.top}) visible={self.IsWindowVisible(h)} "
                    f"ex={self.GetWindowLongW(h,-20)&0xffffffff:08X}")
        prog = self.FindWindowW("Progman",None)
        datos = [f"Windows {sys.getwindowsversion().build}",self.diagnostico(),
                 "Último error: "+(self.error or "ninguno"),
                 "Tk: "+describir(self.hwnd),"Contenedor: "+describir(self.host),
                 "Destino: "+describir(self.padre),"Explorer: "+describir(prog)]
        for padre in dict.fromkeys([prog,self.padre]):
            if padre:
                hijo = self.GetWindow(padre,5)
                for _ in range(15):
                    if not hijo:
                        break
                    datos.append("  "+describir(hijo))
                    hijo = self.GetWindow(hijo,2)
        return "\n".join(datos)

    def diagnostico(self):
        r = wintypes.RECT()
        if not self.IsWindow(self.hwnd) or not self.GetWindowRect(self.hwnd,ctypes.byref(r)):
            return "Ventana perdida. Reinicia el panel."
        estado = self.nombre if self.IsWindowVisible(self.hwnd) else "Oculto"
        return f"{estado}  ·  {r.right-r.left} × {r.bottom-r.top}  ·  ({r.left}, {r.top})"


def main():
    if sys.platform != "win32":
        raise SystemExit("Este panel está diseñado para Windows.")

    configurar_dpi()
    try:
        x, y, ancho, alto, nombre_pantalla = segunda_pantalla()
    except RuntimeError as error:
        raise SystemExit(str(error))

    import tkinter as tk
    try:
        import capture_system_or_process_audio as cspa
    except ImportError as error:
        raise SystemExit(
            "Falta la librería de captura por programa. Ejecuta: "
            "python -m pip install capture-system-or-process-audio\n"
            + str(error)
        )

    if "--verificar" in sys.argv:
        prueba = tk.Tk()
        prueba.withdraw()
        cspa.OutputConverter(rate=48000,channels=2,sample_format="i16")
        AnalizadorEspectro(48000,2).analizar(bytes(4096))
        Escritorio()
        prueba.destroy()
        return

    audio = AudioSistema(cspa)
    from tkinter import messagebox
    control = tk.Tk()
    control.withdraw()
    control.title("nBBaudio · 1.0 Alpha")
    icono = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nBBaudio.ico")
    if os.path.isfile(icono):
        control.iconbitmap(default=icono)
    control.configure(bg="#0D1C32")
    control.resizable(False,False)
    ventana = tk.Toplevel(control)
    ventana.withdraw()
    ventana.title("Panel")
    ventana.configure(bg=COLOR_INFERIOR)
    ventana.overrideredirect(True)
    ventana.geometry(f"{ancho*2//3}x{alto*2//3}+0+0")

    canvas = tk.Canvas(
        ventana, bg=COLOR_INFERIOR, bd=0, highlightthickness=0
    )
    canvas.pack(fill="both", expand=True)

    tamano_fondo = None
    def dibujar_panel(event):
        nonlocal tamano_fondo
        if tamano_fondo == (event.width,event.height):
            return
        tamano_fondo = event.width,event.height
        canvas.delete("degradado")
        canvas.delete("divisiones")
        w, h = max(1, event.width), max(1, event.height)
        # El degradado solo tiene 51 pasos de azul.
        for i in range(64):
            color = color_intermedio(COLOR_SUPERIOR,COLOR_INFERIOR,i/63)
            canvas.create_rectangle(0,i*h//64,w,(i+1)*h//64,outline="",
                                    fill=color,tags="degradado")
        canvas.tag_lower("degradado")

        # Las divisiones se recalculan al cambiar el tamaño del panel.
        for columna in range(1, COLUMNAS):
            x_linea = columna * w // COLUMNAS
            canvas.create_line(
                x_linea, 0, x_linea, h,
                fill=COLOR_LINEAS, width=GROSOR_LINEAS, tags="divisiones"
            )
        for fila in range(1, FILAS):
            y_linea = fila * h // FILAS
            canvas.create_line(
                0, y_linea, w, y_linea,
                fill=COLOR_LINEAS, width=GROSOR_LINEAS, tags="divisiones"
            )
        canvas.tag_raise("divisiones")

    # Las barras son elementos reutilizables, no se crean en cada fotograma.
    barras = [
        canvas.create_rectangle(0, 0, 0, 0, fill="#555555", outline="", tags="barras")
        for _ in range(CANTIDAD_BARRAS)
    ]
    niveles_visuales = np.zeros(CANTIDAD_BARRAS)
    aro = AroDeLuces(canvas)
    onda = Osciloscopio(canvas)
    figura = FiguraEstereo(canvas)
    espectrograma = Espectrograma(canvas)
    esfera = EsferaOndas(canvas)

    ultimo_audio = time.monotonic()
    def animar():
        nonlocal ultimo_audio
        objetivo, muestras, canales = audio.obtener_niveles()
        ahora = time.monotonic()
        if np.any(objetivo) or np.any(canales):
            ultimo_audio = ahora
        elif ahora-ultimo_audio>6.5:
            ventana.after(125,animar)
            return
        # Ataque rápido y caída más suave.
        respuesta = np.where(objetivo > niveles_visuales, 0.60, 0.16)
        niveles_visuales[:] += (objetivo - niveles_visuales) * respuesta
        w, h = max(1, canvas.winfo_width()), max(1, canvas.winfo_height())
        cuadros = limites_cuadros(w, h)
        x1, y1, x2, y2 = cuadros[CUADRO_VISUALIZADOR]
        ancho, alto = x2 - x1, y2 - y1
        margen_x = ancho * 0.10
        paso = (ancho - 2 * margen_x) / CANTIDAD_BARRAS
        ancho_barra = max(1, paso * 0.64)
        base = y1 + alto * 0.83
        altura_maxima = alto * 0.66
        for i, (barra, nivel) in enumerate(zip(barras, niveles_visuales)):
            centro = x1 + margen_x + paso * (i + 0.5)
            altura = max(2, altura_maxima * nivel)
            gris = round(GRIS_BARRAS + (255 - GRIS_BARRAS) * nivel)
            color = f"#{gris:02x}{gris:02x}{gris:02x}"
            canvas.coords(barra, centro - ancho_barra / 2, base - altura,
                          centro + ancho_barra / 2, base)
            canvas.itemconfigure(barra, fill=color)
        aro.animar(niveles_visuales, cuadros[CUADRO_ARO])
        onda.animar(muestras, objetivo, cuadros[CUADRO_ONDA])
        ahora = time.monotonic()
        figura.animar(canales, cuadros[3])
        espectrograma.animar(objetivo, cuadros[4], ahora)
        esfera.animar(niveles_visuales, cuadros[5], ahora)
        ventana.after(max(1, round(1000 / FPS)), animar)

    def cerrar(event=None):
        audio.cerrar()
        control.destroy()
        if escritorio.host and escritorio.IsWindow(escritorio.host):
            escritorio.DestroyWindow(escritorio.host)

    canvas.bind("<Configure>", dibujar_panel)
    control.protocol("WM_DELETE_WINDOW", cerrar)
    ventana.protocol("WM_DELETE_WINDOW", cerrar)
    estado = tk.StringVar(value="Esperando audio de Firefox")
    tk.Label(control,text="nBBaudio",bg="#0D1C32",fg="#DCF4FF",
             font=("Segoe UI",15,"bold")).pack(pady=(18,3))
    tk.Label(control,text=f"{nombre_pantalla}  ·  {ancho} × {alto}",
             bg="#0D1C32",fg="#91B8CA").pack()
    tk.Label(control,textvariable=estado,wraplength=320,bg="#0D1C32",
             fg="#BBDFFF").pack(padx=18,pady=12)
    info = tk.StringVar()
    tk.Label(control,textvariable=info,bg="#0D1C32",fg="#99DFFF",
             wraplength=380).pack(padx=12,pady=(0,12))
    escritorio = Escritorio()
    solicitud = 0
    buscando = False
    def cambiar(modo):
        nonlocal solicitud, buscando
        solicitud += 1
        turno = solicitud
        buscando = bool(modo)
        resultado = []

        def localizar():
            try:
                resultado.append(escritorio.buscar())
            except Exception as error:
                resultado.append(error)

        def aplicar():
            nonlocal buscando, ultimo_audio
            if turno != solicitud:
                return
            if modo and not resultado:
                control.after(50,aplicar)
                return
            buscando = False
            ultimo_audio = time.monotonic()
            try:
                if modo and isinstance(resultado[0],Exception):
                    raise RuntimeError(str(resultado[0]))
                escritorio.colocar(ventana,(x,y,ancho,alto),modo,resultado[0] if modo else None)
                control.after(350,lambda: escritorio.recolocar() if turno==solicitud else None)
                info.set(escritorio.diagnostico())
            except (RuntimeError,OSError) as exc:
                if not modo:
                    raise
                escritorio.error = str(exc)
                if modo == 1:
                    cambiar(2)
                    return
                escritorio.colocar(ventana,(x,y,ancho,alto),0)
                messagebox.showwarning("Se abrió la vista previa",str(exc),parent=control)
            control.lift()

        if modo:
            info.set("Conectando con el escritorio…")
            threading.Thread(target=localizar,daemon=True).start()
        aplicar()

    opciones = tk.Frame(control,bg="#0D1C32")
    opciones.pack(padx=14,pady=(0,10))
    for modo,etiqueta in enumerate(("Vista previa","Aplicar fondo","Fondo alternativo")):
        tk.Button(opciones,text=etiqueta,command=lambda m=modo:cambiar(m),
                  bg="#275371",fg="white",relief="flat",padx=9,pady=7).pack(side="left",padx=4)
    botones = tk.Frame(control,bg="#0D1C32")
    botones.pack(padx=18,pady=(0,18))
    def copiar():
        control.clipboard_clear()
        control.clipboard_append(escritorio.informe())
        info.set("Diagnóstico copiado. Pégalo con Ctrl + V.")
    for texto, fn in (("Minimizar",control.iconify),("Copiar diagnóstico",copiar),("Cerrar fondo",cerrar)):
        tk.Button(botones,text=texto,command=fn,relief="flat",bg="#23435B",
                  fg="white",padx=12,pady=6).pack(side="left",padx=5)

    def comprobar():
        if not buscando:
            info.set(escritorio.diagnostico())
        estado.set(audio.estado)
        control.after(1500,comprobar)

    def error_tk(tipo, valor, traza):
        messagebox.showerror("Panel de audio",str(valor),parent=control)
        cerrar()

    control.report_callback_exception = error_tk
    ventana.bind("<Escape>", lambda event: control.lift())
    try:
        ventana.deiconify()
        if not ventana.winfo_viewable():
            ventana.wait_visibility()
        ventana.update_idletasks()
        cambiar(1)
        audio.iniciar()
        animar()
        control.deiconify()
        control.lift()
        comprobar()
        control.mainloop()
    finally:
        audio.cerrar()
        audio.esperar_cierre()


if __name__ == "__main__":
    try:
        main()
    except (Exception,SystemExit) as error:
        if sys.platform != "win32":
            raise
        ctypes.windll.user32.MessageBoxW(None,str(error),"Panel de audio",0x10)
        sys.exit(1)
