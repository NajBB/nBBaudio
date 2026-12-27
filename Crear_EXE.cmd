@echo off
setlocal
pushd "%~dp0" || exit /b 1
title Crear Panel de audio
if not exist "nBBaudio.ico" goto error
if not exist "nBBaudio.py" goto error
set "UV="
if exist "%USERPROFILE%\.local\bin\uv.exe" set "UV=%USERPROFILE%\.local\bin\uv.exe"
if not defined UV for %%I in (uv.exe) do set "UV=%%~$PATH:I"
set "ENTORNO=%LOCALAPPDATA%\nBBaudio\compilar"
set "PY=%ENTORNO%\Scripts\python.exe"
if exist "%PY%" goto deps
echo Preparando un entorno separado para compilar...
if not defined UV goto normal
"%UV%" venv --python 3.12 --seed "%ENTORNO%"
if not errorlevel 1 goto deps
:normal
py -3 -m venv "%ENTORNO%"
if not errorlevel 1 goto deps
python -m venv "%ENTORNO%" || goto error
:deps
echo Instalando dependencias del compilador...
"%PY%" -m pip install --only-binary=:all: numpy capture-system-or-process-audio==1.4.2 pyinstaller || goto error
"%PY%" "nBBaudio.py" --verificar || goto error
echo Creando el ejecutable...
"%PY%" -m PyInstaller --clean --onefile --windowed --noupx --name nBBaudio --icon "%CD%\nBBaudio.ico" --add-data "%CD%\nBBaudio.ico;." --collect-all capture_system_or_process_audio --copy-metadata capture-system-or-process-audio --workpath "%ENTORNO%\trabajo" --specpath "%ENTORNO%" --distpath "%CD%\dist" "%CD%\nBBaudio.py" || goto error
echo Verificando las bibliotecas del ejecutable...
start "" /wait "%CD%\dist\nBBaudio.exe" --verificar
if errorlevel 1 goto error
echo Listo. Copia dist\nBBaudio.exe a otra PC con Windows 11 de la misma arquitectura.
explorer.exe "%CD%\dist"
popd
pause
exit /b 0
:error
echo No se completo la compilacion. Revisa el primer error de arriba.
echo Necesitas Internet y uv o Python con Tk instalado en Windows.
popd
pause
exit /b 1
