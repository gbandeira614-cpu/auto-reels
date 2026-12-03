# 🚀 Auto-Reels no GitHub Codespaces (Grátis - 60h/mês)

## Passo a passo (5 minutos)

### 1. Suba o projeto pro GitHub
```bash
# No seu terminal local (PowerShell/CMD):
cd C:\Users\brenda\ss7\auto-reels
git init
git add .
git commit -m "Auto-Reels Pipeline - ready for Codespaces"
# Crie repo no GitHub (público ou privado) e:
git remote add origin https://github.com/SEU_USUARIO/auto-reels.git
git push -u origin main
```

### 2. Abra no Codespaces
1. Acesse: `https://github.com/SEU_USUARIO/auto-reels`
2. Botão **Code** (verde) → aba **Codespaces** → **Create codespace on main**
3. Espera 2-3 min (builda container com Docker, FFmpeg, Python, deps)

### 3. Teste (terminal já abre pronto)
```bash
# Opção A: Com Docker (isolado, mais próximo da produção)
docker-compose -f docker-compose.codespaces.yml build
docker-compose -f docker-compose.codespaces.yml run --rm app python -m src.pipeline process "https://youtube.com/watch?v=SEU_VIDEO_ID" --config config_local.yaml --dry-run

# Opção B: Direto no container (mais rápido pra testar)
python -m src.pipeline process "https://youtube.com/watch?v=SEU_VIDEO_ID" --config config_local.yaml --dry-run
```

---

## O que já vem configurado

| Item | Configuração |
|------|--------------|
| **CPU** | 4 vCPU (3.5 dedicados ao app) |
| **RAM** | 16GB (14GB pro app) |
| **Storage** | Volumes persistentes (`work/`, `output/`, `queue.db`) |
| **Whisper** | `tiny` (int8) = ~10x mais rápido que `large-v3` |
| **Download** | 480p (arquivos 4x menores) |
| **Encode** | `veryfast` preset, CRF 26 |
| **Face/Zoom/Emoji** | Desligados (velocidade) |
| **Legendas** | Simples (não karaoke) |

---

## Tempo estimado por live (config de teste)

| Etapa | Live 1h | Live 4h |
|-------|---------|---------|
| Download | ~3 min | ~12 min |
| Scene detect | ~2 min | ~8 min |
| Whisper tiny | ~5 min | ~20 min |
| Compose | ~3 min | ~12 min |
| **Total** | **~13 min** | **~52 min** |

**60h/mês grátis = ~70 lives de 1h ou ~18 lives de 4h**

---

## Para processar de verdade (sem `--dry-run`)

```bash
# Gera Reels completos
python -m src.pipeline process "URL" --config config_local.yaml --max-highlights 5

# Saída em ./output/reel_*.mp4
# Baixe via VS Code: clique direito no arquivo → Download
```

---

## Dicas

### Aumentar qualidade depois que testar
Edite `config_local.yaml` no Codespaces:
```yaml
transcription:
  model: "base"        # tiny → base → small → medium → large-v3
composition:
  output:
    preset: "medium"   # veryfast → fast → medium → slow
    crf: 23            # 26 → 23 → 18 (menor = melhor)
  face_tracking:
    enabled: true      # liga face tracking
```

### Usar GPU (se disponível no Codespaces)
```yaml
transcription:
  device: "cuda"       # se GPU disponível
  compute_type: "float16"
```

### Persistência entre sessões
- Volumes `work/`, `output/`, `queue.db` sobrevivem a rebuilds
- Para resetar: delete a pasta `.devcontainer` local e reabra

---

## Troubleshooting

| Problema | Solução |
|----------|---------|
| `ffmpeg not found` | Rebuild: `docker-compose -f docker-compose.codespaces.yml build --no-cache` |
| Memória cheia | Reduza `max_highlights_per_live` para 3 |
| Whisper muito lento | Confirme `model: "tiny"` e `compute_type: "int8"` |
| Erro de permissão | Rode `chmod -R 777 work output` no terminal |

---

## Próximos passos

1. ✅ Teste com `--dry-run` (30 seg)
2. ✅ Teste 1 live curta completa (10-15 min)
3. 🔧 Ajuste qualidade no `config_local.yaml`
4. ☁️ Quando quiser produção: deploy Oracle Cloud (script `scripts/setup_oracle.sh`)

---

**Dúvida? Abre issue no repo ou me chama aqui.**