@echo off
chcp 65001 >nul
title Upload Auto-Reels para GitHub

echo ==========================================
echo   UPLOAD AUTO-REELS PARA GITHUB
echo ==========================================
echo.
echo Este script so funciona se voce ja tiver:
echo 1. Git instalado (winget install Git.Git)
echo 2. Repo criado no GitHub (github.com/new -> auto-reels)
echo 3. Feito login no GitHub (gh auth login OU token)
echo.
pause

cd /d C:\Users\brenda\ss7\auto-reels

echo.
echo [1/5] Inicializando git...
git init

echo.
echo [2/5] Adicionando arquivos...
git add .

echo.
echo [3/5] Commit...
git commit -m "Auto-Reels Pipeline - Codespaces ready"

echo.
echo [4/5] Conectando ao GitHub...
git remote remove origin 2>nul
git remote add origin https://github.com/gbandeira614-cpu/auto-reels.git

echo.
echo [5/5] Enviando (push)...
echo Se pedir usuario/senha:
echo   Usuario: gbandeira614-cpu
echo   Senha: seu PERSONAL ACCESS TOKEN (nao a senha do GitHub)
echo   Como criar token: GitHub Settings > Developer settings > Personal access tokens > Classic
git push -u origin main

echo.
echo ==========================================
echo   PRONTO! Verifique em:
echo   https://github.com/gbandeira614-cpu/auto-reels
echo ==========================================
echo.
echo Proximos passos:
echo 1. Acesse o link acima
echo 2. Botao Code > Codespaces > Create codespace on main
echo 3. No terminal: cd /workspaces/auto-reels && python -m src.pipeline process "URL" --config config_local.yaml --dry-run
echo.
pause