@echo off
setlocal
cd /d "%~dp0\.."

echo ============================================================
echo  AI Voice Studio - Isolated RVC Environment Setup (.venv_rvc)
echo ============================================================
echo Main app uses Python 3.14 (.venv). RVC requires Python 3.10-3.12.
echo.

set "PY_BIN="
for %%V in (3.11 3.10 3.12) do (
    py -%%V --version >nul 2>&1
    if not errorlevel 1 (
        set "PY_BIN=py -%%V"
        goto :found_py
    )
)

echo [ERROR] Python 3.10, 3.11, or 3.12 was not found on this system.
echo Install Python 3.11 via WinGet:
echo   winget install Python.Python.3.11
echo Then re-run this script.
pause
exit /b 1

:found_py
echo Using %PY_BIN% to create .venv_rvc ...
%PY_BIN% -m venv ".venv_rvc"
if errorlevel 1 exit /b 1

if exist "D:\" (
  if not exist "D:\hf_cache" mkdir "D:\hf_cache"
  set "PIP_CACHE_DIR=D:\hf_cache\pip"
)

".\.venv_rvc\Scripts\python.exe" -m pip install --upgrade pip
echo Installing PyTorch (CUDA 12.1) + rvc-python ...
".\.venv_rvc\Scripts\python.exe" -m pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu121
".\.venv_rvc\Scripts\python.exe" -m pip install rvc-python

echo.
echo [DONE] Isolated RVC environment is ready at .venv_rvc
echo Next: Place your licensed RVC v2 .pth (and optional .index) model in:
echo   assets\voice_models\^<model_name^>\
pause
