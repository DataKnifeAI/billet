# Billet

![Billet — Hermes Agent + vLLM Linux setup](docs/assets/billet-hero.jpg)


**Billet — local inference stock for the Tang fleet.** One-script Linux setup for [Hermes Agent](https://github.com/NousResearch/hermes-agent) on **your GPU** via [vLLM](https://github.com/vllm-project/vllm).

Formerly **enodios** / **coldberth**. CLI and data dir are `billet` / `~/.local/share/billet` (re-run install after pull).

Local inference. Fast tool calling. No cloud API keys.

| Sibling | Role |
|---------|------|
| [tang](https://github.com/DataKnifeAI/tang) | Verify spine |
| [inferge](https://github.com/DataKnifeAI/inferge) | RSI plane (points `OPENAI_BASE_URL` here later) |
| **Billet** | Local Hermes + vLLM stock |
| [bolster](https://github.com/DataKnifeAI/bolster) | Fasten agents into the cluster |
| [hamon](https://github.com/DataKnifeAI/hamon) | Observe-only status |

**Documentation:** https://dataknifeai.github.io/billet/

---

## Overview

Billet installs vLLM, tunes it for Hermes 3 (64k context, tool parser), and wires Hermes to `http://127.0.0.1:8000/v1`.

**Install order:** Billet → start vLLM → Hermes Agent → `hermes setup`.

Default model: `solidrust/Hermes-3-Llama-3.1-8B-AWQ` served as `hermes3:8b` (~20GB VRAM @ 64k on a 4090).

**More:** [Advanced setup & reference](docs/advanced.md) — wizard walkthrough, distributed Hermes, tuning, troubleshooting.

---

## Quick start

```bash
# 1. Billet + vLLM
curl -fsSL https://raw.githubusercontent.com/DataKnifeAI/billet/main/install.sh | bash
billet recommend --apply && source ~/.local/share/billet/recommended.env
billet start -b && billet bench

# 2. Hermes (after vLLM is up)
curl -fsSL https://raw.githubusercontent.com/NousResearch/hermes-agent/main/scripts/install.sh | bash
hermes setup    # Full setup → Inference Provider → Custom endpoint
# URL: http://127.0.0.1:8000/v1  model: hermes3:8b  context: 65536

# Or skip wizard:
billet configure && hermes chat

# Free GPU for games / heavy tasks:
billet stop      # resume: billet start -b
```

**Update:** `billet update`

---

## Commands

| Command | Description |
|---------|-------------|
| `billet deps` | Check OS GPU deps (apt/dnf/yum/zypper/pacman); `--install` |
| `billet install` | OS deps check + venv + vLLM + CLI link |
| `billet update` | git pull + upgrade vLLM |
| `billet recommend` | GPU → model/settings (`--apply` to save) |
| `billet start -b` | Background vLLM (loopback) |
| `billet start --lan` | Expose on LAN for remote Hermes |
| `billet stop` / `pause` | Free GPU VRAM |
| `billet configure` | Wire Hermes to local vLLM |
| `billet configure --url URL` | Wire Hermes to remote vLLM |
| `billet firewall` | Check / allow port 8000 (`--allow`) |
| `billet urls` | Local + LAN API URLs |
| `billet status` | `/v1/models` + URLs |
| `billet bench` | Tool-call smoke test |
| `billet doctor` | GPU, venv, endpoint health |
| `billet help` | Full CLI help |

---

## Architecture

**Same machine (default):**

```mermaid
flowchart LR
  U[You] --> H[Hermes Agent]
  H -->|127.0.0.1:8000/v1| V[vLLM]
  V --> G[NVIDIA GPU]
  H --> T[Tools]
```

**Distributed** — see [advanced guide](docs/advanced.md#distributed-hermes):

```mermaid
flowchart LR
  U[You] --> C[Controller Hermes]
  C -->|LAN :8000/v1| V[vLLM GPU host]
  V --> G[NVIDIA GPU]
```

**Orchestrator + sub-agents** — see [advanced guide](docs/advanced.md#orchestrator--sub-agents):

```mermaid
flowchart TB
  U[You] --> O[Hermes Orchestrator]
  O -->|delegate| C1[Client Hermes]
  O -->|delegate| C2[Client Hermes]
  O -->|delegate| C3[Client Hermes]
  O -->|plan :8000/v1| VO[vLLM]
  C1 -->|infer| V[vLLM via Billet]
  C2 -->|infer| V
  C3 -->|infer| V
  C1 --> T1[Sub-task tools]
  C2 --> T2[Sub-task tools]
  C3 --> T3[Sub-task tools]
  VO --> G[NVIDIA GPU hosts]
  V --> G
```

---

## License

MIT — see [LICENSE](LICENSE).
