@echo off
cd /d "%~dp0"

REM ── Quick dependency check ────────────────────────────────────────────────
REM Tries to import the key packages. If any are missing, runs a silent install
REM before starting the app. Passes --upgrade only when you run with /update.

python -c "import customtkinter, PIL, cv2, transformers, torch, geopy, numpy" >nul 2>&1
if errorlevel 1 (
    echo One or more packages are missing. Installing now...
    echo.
    call :install_packages
    echo.
)

REM ── Optional upgrade mode: launch.bat /update ─────────────────────────────
if /i "%1"=="/update" (
    echo Checking for package updates...
    call :install_packages
    echo Done. Starting app...
    echo.
)

REM ── Launch ────────────────────────────────────────────────────────────────
python main.py
if errorlevel 1 (
    echo.
    echo Something went wrong. Try running install.bat for a full reinstall.
    pause
)
goto :eof

REM ── Shared install routine ────────────────────────────────────────────────
:install_packages
    python -m pip install -q --upgrade pip
    pip install -q "numpy>=2.2.0"
    pip install -q "torch>=2.5.0" "torchvision>=0.20.0" --index-url https://download.pytorch.org/whl/cpu
    pip install -q facenet-pytorch --no-deps
    pip install -q "transformers>=4.44.2" "customtkinter>=5.2.2" "Pillow>=10.4.0" ^
        "geopy>=2.4.1" "requests>=2.32.3" "opencv-python>=4.10.0.84" "tqdm>=4.66.5"
    pip uninstall facenet-pytorch -y >nul 2>&1
goto :eof
