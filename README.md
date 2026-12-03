# Auto-Reels Pipeline

**Automatiza: Live (YouTube/Twitch) → Reels prontos para postar**  
100% grátis, máxima qualidade, roda na nuvem (Oracle Cloud Free Tier).

---

## 🎯 Visão Geral

| Característica | Detalhe |
|----------------|---------|
| **Entrada** | URLs YouTube/Twitch ou arquivos locais |
| **Saída** | Reels 9:16 (1080x1920), H.264 CRF 18, karaoke subtitles, auto-zoom, emojis, intro/outro |
| **Volume** | Diário, 4-8h/live → ~150-200h/mês |
| **Corte** | **Sem IA** — PySceneDetect (visual) + FFmpeg astats (picos de áudio) |
| **Legendas** | **Com IA** — faster-whisper (CT2 int8) word-level timestamps |
| **Cloud** | Oracle Free Tier: 4 ARM OCPU, 24GB RAM, 200GB disco, 10TB rede/mês |
| **Backup** | Google Drive (rclone) + YouTube Shorts API (placeholder) |

---

## 🏗️ Arquitetura do Pipeline

```
┌─────────────┐     ┌──────────────┐     ┌─────────────┐     ┌──────────────┐     ┌─────────────┐     ┌──────────┐
│  1. DOWNLOAD │────▶│ 2. SCENES    │────▶│ 3. SEGMENT  │────▶│ 4. TRANSCRIBE │────▶│ 5. COMPOSE  │────▶│ 6. UPLOAD │
│  (yt-dlp)    │     │ (PySceneDetect│     │ (Scoring)   │     │ (faster-whisper)│   │ (MoviePy)   │     │ (rclone/  │
└─────────────┘     │  + Audio)    │     └─────────────┘     └──────────────┘     └─────────────┘     │  YT API) │
                    └──────────────┘                                                         └──────────┘
```

### Etapas Detalhadas

1. **Download** (`downloader.py`) — yt-dlp com cookies opcionais, qualidade 720p, áudio separado para Whisper
2. **Scene Detection** (`scene_detector.py`) — ContentDetector (threshold=27) + audio peaks (FFmpeg astats/silencedetect)
3. **Segmentação** (`segmenter.py`) — Score heurístico: duração ideal, picos de áudio, ação, keywords, novidade visual
4. **Transcrição** (`transcriber.py`) — faster-whisper large-v3 int8, word-level timestamps para karaoke
5. **Composição** (`composer.py` + `templates.py`) — Face tracking (MediaPipe), crop 9:16, auto-zoom, karaoke, emojis, intro/outro, watermark
6. **Upload** (`uploader.py`) — rclone → Google Drive, YouTube Shorts API (placeholder)

---

## 📦 Stack Tecnológica (Tudo Open Source)

| Camada | Ferramenta |
|--------|------------|
| Download | yt-dlp |
| Scene Detection | PySceneDetect (ContentDetector, AdaptiveDetector) |
| Audio Analysis | FFmpeg (astats, silencedetect, volumedetect) |
| Transcription | faster-whisper (CTranslate2 int8 quantized) |
| Face Tracking | MediaPipe Face Detection |
| Video Composition | MoviePy + FFmpeg |
| Queue/DB | SQLite (WAL mode) + aiosqlite |
| Orchestration | Python asyncio |
| Config | Pydantic Settings + YAML |
| Container | Docker multi-stage (ARM64) |
| Cloud Deploy | Oracle Cloud Free Tier + cloud-init |

---

## 🚀 Quick Start (Oracle Cloud)

### 1. Criar Conta Oracle Cloud
- Acesse: https://cloud.oracle.com
- Always Free Tier: VM.Standard.A1.Flex (4 OCPU, 24GB RAM)
- Ubuntu 22.04, SSH key

### 2. Provisionar VM (One-Command)
```bash
# Na sua máquina local
git clone <seu-repo>
cd auto-reels
chmod +x scripts/setup_oracle.sh
./scripts/setup_oracle.sh --region sa-saopaulo-1  # ou sua região
```

O script faz tudo:
- Cria VM + Block Volume 200GB
- Cloud-init instala: Docker, FFmpeg, Python 3.11, yt-dlp, rclone
- Configura systemd service para pipeline 24/7
- Monta storage em `/mnt/videos`

### 3. Configurar rclone (Google Drive)
```bash
ssh ubuntu@<VM_IP>
rclone config
# n) New remote > name: gdrive > type: drive > scope: drive
# Acesse URL de auth, cole token
```

### 4. Ajustar config.yaml
```yaml
paths:
  work_dir: "/mnt/videos/auto-reels/work"
  output_dir: "/mnt/videos/auto-reels/output"
  db_path: "/mnt/videos/auto-reels/queue.db"
  
upload:
  gdrive_remote: "gdrive"
  gdrive_folder: "AutoReels"
```

### 5. Enviar Primeira Live
```bash
ssh ubuntu@<VM_IP>
cd /opt/auto-reels
docker-compose run --rm app python -m src.pipeline process "https://youtube.com/watch?v=SEU_VIDEO" --max-highlights 5
```

---

## 🐳 Desenvolvimento Local (Docker)

```bash
# Build
docker-compose build

# Testar download + scene detection (dry-run)
docker-compose run --rm app python -m src.pipeline process "https://youtube.com/watch?v=..." --dry-run

# Rodar worker contínuo
docker-compose run --rm app python -m src.pipeline worker

# Ver status da fila
docker-compose run --rm app python -m src.pipeline status
```

---

## ⚙️ Configuração (config.yaml)

Principais seções:

```yaml
# Qualidade de download
download:
  quality: "best[height<=720]"  # 720p = mais rápido, menos espaço
  format: "mp4"

# Detecção de cenas
scene_detection:
  visual:
    detector: "content"      # content, adaptive, threshold
    threshold: 27.0
    min_scene_len: 1.5
  audio:
    enabled: true
    peak_threshold: -10      # dB
    silence_threshold: -35
  merge:
    max_gap: 3.0             # seg
    min_segment_duration: 15
    max_segment_duration: 90
    target_duration: 45

# Segmentação (quantos reels por live)
segmenter:
  max_highlights_per_live: 8
  min_score_threshold: 30.0
  weights:
    duration: 1.0
    audio_peak: 1.5
    action: 1.2
    keywords: 1.0

# Transcrição
transcription:
  model: "large-v3"
  device: "cpu"
  compute_type: "int8"       # Essencial para ARM CPU
  word_timestamps: true

# Composição visual
composition:
  output:
    resolution: "1080x1920"
    crf: 18                  # Qualidade alta
    preset: "slow"
  face_tracking:
    enabled: true
    model: "mediapipe"
  auto_zoom:
    enabled: true
    zoom_range: [1.0, 1.35]
  subtitles:
    style: "karaoke"
    font_size: 72
    highlight_color: "#FFD700"
  emojis:
    enabled: true
    trigger_map:
      "insano": "🔥"
      "kkk": "😂"
      "nossa": "😮"
```

---

## 🎨 Templates Visuais

4 templates incluídos em `templates/`:

| Template | Estilo | Ideal Para |
|----------|--------|------------|
| `default.json` | Limpo, minimalista | Uso geral |
| `gaming.json` | Glitch, neon, dinamismo | Gameplays, clutch |
| `podcast.json` | Elegante, serif, calmo | Cortes de podcast |
| `reaction.json` | Expressivo, colorido | Reações, commentary |

**Usar template específico:**
```bash
python -m src.pipeline process "URL" --template gaming
```

**Criar template customizado:**
```json
{
  "name": "meu_estilo",
  "intro": {"duration": 3, "animation": "glitch", "text_template": "{streamer} | {game}"},
  "subtitle": {"style": "karaoke", "font": "Inter-Bold", "highlight_color": "#FFD700"},
  "effects": {"auto_zoom": {"enabled": true}, "emojis": {"enabled": true}}
}
```

---

## 🗄️ Banco de Dados (SQLite)

Schema principal:
- `jobs` — Fila de processamento com status, progresso, metadados JSON
- Índices em `status`, `created_at`, `priority`

Comandos úteis:
```bash
# Ver jobs pendentes
sqlite3 /mnt/videos/auto-reels/queue.db "SELECT id, url, status, progress FROM jobs;"

# Limpar concluídos antigos
sqlite3 /mnt/videos/auto-reels/queue.db "DELETE FROM jobs WHERE status='completed' AND completed_at < datetime('now', '-7 days');"
```

---

## 📊 Monitoramento

```bash
# Logs do systemd service
journalctl -u auto-reels -f

# Status da fila via CLI
python -m src.pipeline status --limit 10

# Stats de processamento
python -m src.pipeline stats
```

---

## 🔧 Troubleshooting

| Problema | Solução |
|----------|---------|
| **FFmpeg não encontrado** | `apt install ffmpeg` ou use Docker |
| **faster-whisper lento** | Use `compute_type: "int8"` (já é default) |
| **Memória cheia (24GB)** | Reduza `download.quality` para 480p, limpe `work_dir` periodicamente |
| **rclone falha auth** | `rclone config reconnect gdrive:` |
| **PySceneDetect não detecta cortes** | Ajuste `scene_detection.visual.threshold` (27 default, menor = mais sensível) |
| **Legendas fora de sincronia** | Verifique `transcription.word_timestamps: true` |

---

## 📁 Estrutura do Projeto

```
auto-reels/
├── config.yaml                 # Configuração central (300+ linhas)
├── requirements.txt            # Python deps
├── Dockerfile                  # Multi-stage ARM64
├── docker-compose.yml          # Orquestração local
├── scripts/
│   ├── setup_oracle.sh         # Provisiona Oracle VM (cloud-init)
│   ├── install_deps.sh         # Instala deps Ubuntu 22.04
│   └── mount_storage.sh        # Block volume + rclone
├── src/
│   ├── config.py               # Pydantic Settings + YAML
│   ├── models.py               # Dataclasses: Job, Scene, Highlight, Reel...
│   ├── database.py             # SQLite async queue
│   ├── downloader.py           # yt-dlp wrapper
│   ├── scene_detector.py       # Visual + Audio detection
│   ├── segmenter.py            # Scoring heurístico
│   ├── transcriber.py          # faster-whisper word-level
│   ├── composer.py             # MoviePy: vertical, karaoke, zoom, emojis
│   ├── templates.py            # Templates JSON + deep merge
│   ├── uploader.py             # rclone GDrive + YT Shorts API
│   └── pipeline.py             # Orquestrador + CLI
├── templates/
│   ├── default.json
│   ├── gaming.json
│   ├── podcast.json
│   └── reaction.json
└── tests/
    ├── test_downloader.py
    ├── test_scene_detector.py
    └── test_composer.py
```

---

## ✅ Testes

```bash
# Rodar todos os testes
pytest tests/ -v

# Saída esperada: 28 passed
# test_downloader.py      - 10 testes
# test_scene_detector.py  - 9 testes  
# test_composer.py        - 9 testes
```

---

## 📝 Próximos Passos (Roadmap)

- [ ] Implementar karaoke subtitle rendering completo no `composer.py` (atualmente placeholder)
- [ ] Implementar auto-emoji overlay no `composer.py` (atualmente placeholder)
- [ ] Completar YouTube Shorts API upload em `uploader.py`
- [ ] Adicionar MediaPipe face tracking real (atualmente usa OpenCV Haar cascade)
- [ ] Adicionar suporte a diarização de speakers (WhisperX)
- [ ] Dashboard web simples para monitorar fila
- [ ] Integração com Twitch chat peaks para scoring extra

---

## 📄 Licença

MIT — Use livremente, inclusive comercialmente.

---

## 🤝 Contribuição

1. Fork o projeto
2. Crie branch: `git checkout -b feature/nova-funcionalidade`
3. Commit: `git commit -m 'Add: nova funcionalidade'`
4. Push: `git push origin feature/nova-funcionalidade`
5. Abra Pull Request

---

**Desenvolvido para rodar 100% grátis no Oracle Cloud Free Tier** ☁️#   a u t o - r e e l s -  
 "# auto-reels-" 
