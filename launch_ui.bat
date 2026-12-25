@echo off
setlocal
cd /d "%~dp0"

if exist "D:\" (
  if not exist "D:\hf_cache" mkdir "D:\hf_cache"
  set "HF_HOME=D:\hf_cache"
  set "HUGGINGFACE_HUB_CACHE=D:\hf_cache\hub"
  set "TORCH_HOME=D:\hf_cache\torch"
)

echo Starting Neural Cut AI Studio on http://127.0.0.1:7861 ...
".\.venv\Scripts\python.exe" "app\server.py"
if errorlevel 1 (
  echo.
  echo Something went wrong. Check the error message above.
  pause
)
