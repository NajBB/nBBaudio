<img src="docs/icono.png" width="96" alt="Bocina con un ojo celeste">

# nBBaudio · 1.0 Alpha

Real-time audio visualizer for Windows 11 featuring six music-reactive visual effects, experimental live wallpaper integration, and Firefox-specific audio capture.

Fondo animado que responde al audio de Firefox. Usa el primer monitor secundario en modo extendido o la pantalla principal si solo hay una.

| Izquierda | Centro | Derecha |
| --- | --- | --- |
| 36 barras de frecuencia | Aro de 36 luces celestes | Forma de onda |
| Figura estéreo | Espectrograma de seis segundos | Esfera con 36 ondas |

## El panel en acción

![Las seis visualizaciones mientras Firefox reproduce audio](docs/reproduccion.png)

<details>
<summary>Ver el panel en silencio</summary>

![El panel en reposo](docs/reposo.webp)

</details>

## Ejecutar desde el código fuente

En Windows 11 con Python 3.12 y Tk, abre PowerShell en la carpeta del proyecto y ejecuta estas líneas una por una.

```powershell
py -3.12 -m venv .venv
& ".\.venv\Scripts\python.exe" -m pip install -r requirements.txt
& ".\.venv\Scripts\python.exe" .\nBBaudio.py
```

Abre Firefox y reproduce audio. El programa analiza el sonido de todas sus pestañas, incluidos los videos. No utiliza el micrófono ni guarda grabaciones.

## Controles

- **Aplicar fondo** intenta colocar los efectos detrás de los iconos al iniciar.
- **Fondo alternativo** prueba otro método de integración con el escritorio.
- **Vista previa** muestra los efectos en una ventana que ocupa parte de la pantalla.
- **Copiar diagnóstico** copia datos de la versión de Windows, la posición y las clases de las ventanas del escritorio. Revisa el texto antes de compartirlo.
- **Minimizar** mantiene el panel activo. **Cerrar fondo** cierra la aplicación.

## Crear un ejecutable

Ejecuta `Crear_EXE.cmd` desde la carpeta extraída en Windows. Necesita Internet y uv o Python con Tk. El script crea un entorno de compilación en `%LOCALAPPDATA%\nBBaudio\compilar`. Si la comprobación de dependencias termina correctamente, encontrarás `dist\nBBaudio.exe`. El archivo local no está firmado.

## Limitaciones de la alpha

La integración depende de la versión del Explorador de Windows. En algunos equipos el visualizador solo aparece en Vista previa. Tras cambiar de monitor o reiniciar el Explorador, puede ser necesario cerrar y volver a abrir el panel. La fluidez depende del equipo y de la resolución.

Al informar de un fallo, incluye el modo seleccionado, la resolución y los pasos para reproducirlo.

## Licencia

Puedes usar, estudiar, modificar y compilar nBBaudio para uso personal y local.
Quedan prohibidos el uso comercial y el lucro directo o indirecto. Para compartir
el programa, utiliza el enlace oficial. Consulta los permisos y límites en
[LICENSE](LICENSE). Las dependencias conservan sus propias licencias.
