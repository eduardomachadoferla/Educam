@echo off
cd /d "%~dp0"
py -3.12 --version >nul 2>&1
if errorlevel 1 (
 echo Python 3.12 nao encontrado.
 pause
 exit /b 1
)
py -3.12 -c "import cv2, PIL, tkinter, imageio_ffmpeg; imageio_ffmpeg.get_ffmpeg_exe()" >nul 2>&1
if errorlevel 1 (
 echo Instalando bibliotecas do EduCam 2.0...
 py -3.12 -m pip install -r requirements.txt
 if errorlevel 1 (
  echo Falha na instalacao. Verifique a internet.
  pause
  exit /b 1
 )
)
py -3.12 educam.py
if errorlevel 1 pause
