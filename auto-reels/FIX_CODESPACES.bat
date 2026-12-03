@echo off
chcp 65001 >nul
echo ==========================================
echo   CORRECAO CODESPACES - RODE NO TERMINAL
echo ==========================================
echo.
echo Copie e cole esta linha INTEIRA no terminal do Codespaces:
echo.
echo cd /workspaces/auto-reels && pip install -e . && python -m src.pipeline process "https://www.youtube.com/watch?v=kVy8zSfuRc0" --config config_local.yaml --dry-run
echo.
echo Ou rode os comandos separados:
echo   cd /workspaces/auto-reels
echo   pip install -e .
echo   python -m src.pipeline process "https://www.youtube.com/watch?v=kVy8zSfuRc0" --config config_local.yaml --dry-run
echo.
pause