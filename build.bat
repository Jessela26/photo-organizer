@echo off
cd /d "%~dp0"
echo ============================================
echo   Photo Organizer - Build Standalone EXE
echo ============================================
echo.
echo   Output : dist\Photo Organizer\Photo Organizer.exe
echo   Size   : 1-3 GB  (PyTorch + Transformers are large)
echo   Time   : 10-30 minutes
echo.
echo   NOTE: PyInstaller currently supports Python up to 3.12.
echo   If you are on Python 3.14 and the build fails, install
echo   Python 3.12 separately, recreate a venv with it, run
echo   install.bat, then run this script again.
echo.
pause

REM ── Install / upgrade PyInstaller ────────────────────────────────────────
pip install -q --upgrade pyinstaller
if errorlevel 1 (
    echo.
    echo ERROR: Could not install PyInstaller.
    echo Run install.bat first, then try again.
    pause
    exit /b 1
)

REM ── Ensure data folder exists (required for --add-data) ──────────────────
if not exist "data"        mkdir data
if not exist "data\models" mkdir data\models

REM ── Build ────────────────────────────────────────────────────────────────
pyinstaller ^
  --noconfirm ^
  --clean ^
  --onedir ^
  --windowed ^
  --name "Photo Organizer" ^
  --add-data "data;data" ^
  --hidden-import customtkinter ^
  --hidden-import PIL._tkinter_finder ^
  --hidden-import PIL.Image ^
  --hidden-import PIL.ImageOps ^
  --hidden-import cv2 ^
  --hidden-import numpy ^
  --hidden-import transformers ^
  --hidden-import torch ^
  --hidden-import geopy ^
  --hidden-import geopy.geocoders ^
  --hidden-import geopy.geocoders.nominatim ^
  --hidden-import requests ^
  --hidden-import tqdm ^
  --collect-all customtkinter ^
  --collect-all transformers ^
  --collect-all torch ^
  --collect-all torchvision ^
  --collect-binaries cv2 ^
  main.py

if errorlevel 1 (
    echo.
    echo ============================================
    echo   BUILD FAILED - see errors above
    echo ============================================
    echo.
    echo Common fixes:
    echo   1. Run install.bat first to install all packages
    echo   2. Try Python 3.12 if you are on Python 3.14
    echo   3. Run:  pip install --upgrade pyinstaller
    echo.
    pause
    exit /b 1
)

echo.
echo ============================================
echo   Build complete!
echo.
echo   EXE:   dist\Photo Organizer\Photo Organizer.exe
echo.
echo   To share: copy the entire folder
echo             dist\Photo Organizer\
echo             to another Windows PC and run the .exe there.
echo   No Python installation needed on the target machine.
echo ============================================
pause
