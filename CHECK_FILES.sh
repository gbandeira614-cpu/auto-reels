#!/bin/bash
# Rode isso no terminal do Codespaces:
cd /workspaces/auto-reels
echo "=== Pasta atual ==="
pwd
echo ""
echo "=== Conteudo ==="
ls -la
echo ""
echo "=== Tem src/? ==="
ls -la src/ 2>/dev/null || echo "NAO EXISTE src/"
echo ""
echo "=== Tem pyproject.toml? ==="
ls -la pyproject.toml 2>/dev/null || echo "NAO EXISTE pyproject.toml"