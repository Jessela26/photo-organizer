@echo off
echo =============================================
echo  Photo Organizer - Dependency Installer
echo =============================================
echo.

REM Check for Python
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python not found.
    echo Please install Python 3.11 or 3.12 from https://python.org and re-run this script.
    pause
    exit /b 1
)

echo Python version:
python --version
echo.

echo Installing dependencies (this may take several minutes on first run)...
echo PyTorch and the CLIP model are large downloads - please be patient.
echo.

python -m pip install --upgrade pip

REM ── Step 1: numpy 2.x
echo [1/4] Installing numpy...
pip install "numpy>=2.2.0"
if errorlevel 1 (
    echo ERROR: numpy install failed.
    pause
    exit /b 1
)

REM ── Step 2: PyTorch CPU  (needed for CLIP scene analysis only)
echo [2/4] Installing PyTorch (CPU)...
pip install "torch>=2.5.0" "torchvision>=0.20.0" --index-url https://download.pytorch.org/whl/cpu
if errorlevel 1 (
    echo PyTorch stable not found, trying nightly...
    pip install torch torchvision --index-url https://download.pytorch.org/whl/nightly/cpu
    if errorlevel 1 (
        echo ERROR: PyTorch install failed.
        pause
        exit /b 1
    )
)

REM ── Step 3: HuggingFace transformers (CLIP scene analysis)
echo [3/4] Installing transformers...
pip install "transformers>=4.44.2"
if errorlevel 1 (
    echo ERROR: transformers install failed.
    pause
    exit /b 1
)

REM ── Step 4: Remaining packages
REM    Face recognition now uses OpenCV's built-in YuNet+SFace models.
REM    No facenet-pytorch / TensorFlow / deepface needed.
echo [4/4] Installing remaining packages...
pip install "customtkinter>=5.2.2" "Pillow>=10.4.0" ^
    "geopy>=2.4.1" "requests>=2.32.3" ^
    "opencv-python>=4.10.0.84" "tqdm>=4.66.5"
if errorlevel 1 (
    echo ERROR: One or more packages failed to install.
    pause
    exit /b 1
)

REM Clean up facenet-pytorch if a previous install left it (causes noisy warnings)
pip uninstall facenet-pytorch -y >nul 2>&1

echo.
echo =============================================
echo  Installation complete!
echo  Run "launch.bat" to start the app.
echo =============================================
pause
