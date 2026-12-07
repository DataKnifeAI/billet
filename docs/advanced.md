# Billet — Advanced setup & reference

Full guide for Hermes wiring, distributed setups, tuning, and troubleshooting.

**Docs site:** https://dataknifeai.github.io/billet/  
**Quick start:** [README](../README.md)

---

## Requirements

### Hardware

| Component | Minimum | Recommended |
|-----------|---------|-------------|
| **GPU** | NVIDIA, 12GB+ VRAM | RTX 3090/4080/4090 (24GB) |
| **Free VRAM** | ~14GB (AWQ 8B + 64k KV) | ~18GB+ with desktop/apps open |
| **RAM** | 16GB | 32GB+ |
| **Disk** | 15GB free | 30GB+ (model cache + vLLM venv) |

### Software

| Requirement | Notes |
|-------------|-------|
| **Linux** | x86_64. Arch, Ubuntu, Fedora, etc. |
| **NVIDIA driver** | `nvidia-smi` must work — `billet deps` checks and can install |
| **curl, git** | For bootstrap — installed by `billet deps` if missing |
| **Hermes Agent** | Install **after** Billet — vLLM must be up before `hermes setup` |
| **Python 3.14** | Installed via `uv` automatically (`BILLET_PYTHON` to override) |
| **CUDA toolkit** | Optional. Speeds up sampling; not required |

### What Billet installs

- [uv](https://github.com/astral-sh/uv) — Python environment manager
- **vLLM** + PyTorch CUDA in `~/.local/share/billet/.venv`
- **`billet` CLI** → `~/.local/bin/billet`

### Network

- **HuggingFace** for first model download (no token for public AWQ weights)
- **No** ongoing cloud inference dependency

### OS dependencies (`billet deps`)

Checks and optionally installs:

- **Required:** `curl`, `git`, NVIDIA driver (`nvidia-smi` working)
- **Optional:** CUDA toolkit (`nvcc`) for FlashInfer speedup
- **Package managers:** `pacman`, `apt`, `dnf`, `yum`, `zypper` (auto-detected)

```bash
billet deps           # check + prompt to install
billet deps --check   # exit 1 if required deps missing
billet deps --install # install without prompting (sudo)
```

`billet install` runs the same check first. Skip prompts: `BILLET_DEPS=skip`. Auto-install: `BILLET_DEPS=allow`.

NVIDIA driver install may require a **reboot** before `nvidia-smi` works.

---

## Connect Hermes via CLI wizard

Install **Billet and start vLLM first**, then install Hermes.

### Prerequisites

```bash
billet start -b
billet status    # should list hermes3:8b
billet bench     # tool-call smoke test
```

```bash
curl -fsSL https://raw.githubusercontent.com/NousResearch/hermes-agent/main/scripts/install.sh | bash
```

### Setup path (first install)

```bash
hermes setup
```

1. **How would you like to set up Hermes?** → **Full setup** (skip Quick Setup / Nous Portal)
2. At **Inference Provider** → **Custom endpoint (enter URL manually)**
3. Enter values below; press Enter through later sections or configure later

Shortcut (provider only):

```bash
hermes setup model
# or: hermes model
```

### `hermes model` vs `/model`

| Command | Where | Purpose |
|---------|-------|---------|
| **`hermes setup`** → Full setup → Inference Provider | Install / reconfigure | Full wizard |
| **`hermes setup model`** / **`hermes model`** | Shell (outside chat) | Provider picker only |
| **`/model`** | Inside `hermes chat` | Switch existing providers only |

### Wizard values (same machine)

| Prompt | Value |
|--------|-------|
| Provider | **Custom endpoint (enter URL manually)** |
| Base URL | `http://127.0.0.1:8000/v1` |
| API key | Leave empty |
| Model name | `hermes3:8b` |
| Context length | `65536` |
| Provider name | `billet` (optional) |

Hermes may probe `/v1/models`. If vLLM is still loading, wait and re-run `hermes setup model`.

### Verify

```bash
hermes config show
hermes chat
```

Expected config snippet:

```yaml
model:
  default: hermes3:8b
  provider: custom:billet
  context_length: 65536
custom_providers:
  - name: billet
    base_url: http://127.0.0.1:8000/v1
    models:
      hermes3:8b:
        context_length: 65536
```

In chat, switch provider:

```
/model custom:billet:hermes3:8b
```

### Wizard vs `billet configure`

| Method | Best for |
|--------|----------|
| **`hermes setup`** (Full setup) | First install |
| **`hermes setup model`** / **`hermes model`** | Reconfigure provider |
| **`billet configure`** | Quick local overwrite |
| **`billet configure --url`** | Remote GPU host on controller |

`billet configure` backs up `~/.hermes/config.yaml` before editing.

### Wizard troubleshooting

| Problem | Fix |
|---------|-----|
| Endpoint probe fails | `billet status`; `tail -f ~/.local/share/billet/vllm.log` |
| Wrong model name | Use `hermes3:8b` |
| Context too small | Set **65536** |
| No tool calls | `billet bench` must pass |
| `/model` missing Billet | Run `hermes setup model` first |
| Picked Quick Setup | Re-run → Full setup → Custom |
| Remote unreachable | `billet start --lan` + `billet firewall --allow` |

---

## Distributed Hermes

vLLM on a GPU host; Hermes with tools on another machine (same LAN).

**GPU host:**

```bash
billet start -b --lan
billet urls    # copy lan: URL
```

**Controller:**

```bash
hermes setup model
# Custom endpoint → http://<gpu-host>:8000/v1
# model: hermes3:8b  context: 65536

# or:
billet configure --url http://<gpu-host>:8000/v1
hermes chat
```

vLLM has **no API authentication**. Use `--lan` only on a trusted network.

`billet start --lan` detects UFW/firewalld and prompts to open TCP 8000. Or: `billet firewall --allow`.

---

## Orchestrator + sub-agents

One **orchestrator** Hermes plans work and delegates **sub-agent** Hermes clients — each client runs scoped tools on its own machine while sharing Billet vLLM endpoints.

```mermaid
flowchart TB
  U[You] --> O[Hermes Orchestrator]
  O -->|delegate sub-task| C1[Client Hermes A]
  O -->|delegate sub-task| C2[Client Hermes B]
  O -->|delegate sub-task| C3[Client Hermes C]
  O -->|planning| VO[vLLM orchestrator]
  C1 -->|infer| V1[vLLM worker]
  C2 -->|infer| V2[vLLM worker]
  C3 -->|infer| V1
  C1 --> T1[Tools: repo A]
  C2 --> T2[Tools: repo B]
  C3 --> T3[Tools: sandbox C]
  VO --> G[GPU hosts]
  V1 --> G
  V2 --> G
```

**Typical layout**

| Role | Machine | Billet |
|------|---------|---------|
| Orchestrator | Your laptop / controller | `billet configure` → local or remote planner vLLM |
| Client A, B, … | Per repo, VM, or teammate box | `billet configure --url http://<gpu-host>:8000/v1` |
| GPU host(s) | Inference server(s) | `billet start -b --lan` on each |

The orchestrator breaks goals into parallel sub-tasks; each client Hermes gets a narrow tool scope (one repo, one container, one directory tree). Clients can share one vLLM host or fan out across several Billet instances on different GPUs.

**Setup sketch**

```bash
# GPU host
billet start -b --lan && billet urls

# Orchestrator machine
billet configure --url http://<gpu-host>:8000/v1
hermes chat   # plans and delegates

# Each client machine (sub-agent)
billet configure --url http://<gpu-host>:8000/v1   # or a second GPU host
hermes chat   # scoped tools for its sub-task
```

Use separate Hermes configs/providers per client if you want different `base_url` or model names. vLLM has no auth — keep `--lan` on trusted networks only.

---

## Defaults & environment

| Setting | Value |
|---------|-------|
| Model weights | `solidrust/Hermes-3-Llama-3.1-8B-AWQ` |
| API model name | `hermes3:8b` |
| Bind address | `127.0.0.1` (`start --lan` → `0.0.0.0`) |
| Port | `8000` |
| Context length | `65536` |
| KV cache | `fp8` |
| GPU memory cap | `75%` |
| Venv | `~/.local/share/billet/.venv` |
| Log | `~/.local/share/billet/vllm.log` |

```bash
export BILLET_PYTHON=3.14
export BILLET_PORT=8000
export BILLET_MODEL=solidrust/Hermes-3-Llama-3.1-8B-AWQ
export BILLET_GPU_UTIL=0.85
export BILLET_MAX_MODEL_LEN=65536
export BILLET_KV_CACHE_DTYPE=fp8   # auto if quality issues
export BILLET_VENV=$HOME/.local/share/billet/.venv
export BILLET_LOG=$HOME/.local/share/billet/vllm.log
export BILLET_UPDATE_CHECK=skip    # disable update notice on start
export BILLET_FIREWALL=allow         # auto-open firewall on --lan
```

### Updates

```bash
billet update
```

Pulls git, upgrades vLLM, refreshes CLI. `billet start` checks for updates every 6h (configurable via `BILLET_UPDATE_CHECK_INTERVAL`).

---

## Recommended models

| Model | VRAM | Tools | Uncensored | Notes |
|-------|------|-------|------------|-------|
| **Hermes 3 8B AWQ** (default) | ~20GB @ 64k | ✅ | ✅ | Best balance |
| `NousResearch/Hermes-3-Llama-3.1-8B` (BF16) | ~16GB+ weights | ✅ | ✅ | Higher quality |
| `vatistasdim/Cipher-Abliterated` | ~4GB | ✅ | ✅ | Fastest; smaller |
| Ollama `hermes3:8b` | ~5GB weights | ✅ | ✅ | Fallback; slower |

Aligned (censored) with strong tools: `nemotron-3-nano`, `qwen3.6` — run via Ollama or separate vLLM.

---

## Troubleshooting

### Gaming or heavy GPU apps

```bash
billet stop    # or: billet pause — frees ~20GB VRAM
# game / render / train
billet start -b
```

Hermes config is unchanged; only vLLM stops.

### `Free memory ... less than desired GPU memory utilization`

64k uses **~20GB VRAM** on a 4090. Stop other GPU apps first:

```bash
billet stop
export BILLET_GPU_UTIL=0.65
billet start -b
```

### `Could not find nvcc`

Harmless — PyTorch sampler fallback is used. Optional speedup:

```bash
sudo pacman -S cuda   # Arch example
export CUDA_HOME=/opt/cuda
export PATH="$CUDA_HOME/bin:$PATH"
```

### vLLM not running

```bash
billet start -b
tail -f ~/.local/share/billet/vllm.log
ss -ltnp | grep 8000
```

### Remote Hermes cannot reach vLLM

```bash
# GPU host
billet start -b --lan
billet firewall --allow
billet urls

# controller
billet configure --url http://<gpu-host>:8000/v1
```

### Hermes connects but no tool calls

Billet sets `--enable-auto-tool-choice --tool-call-parser hermes` automatically. Run `billet bench`.

### Docker vLLM `CUDA_ERROR_UNKNOWN`

Use native Billet (host vLLM), not Docker.

---

## Architecture

**Single machine:**

```mermaid
flowchart LR
  U[You] --> H[Hermes Agent CLI]
  H -->|127.0.0.1:8000/v1| V[vLLM]
  V --> G[NVIDIA GPU]
  H --> T[Tools: terminal, files, web]
```

**Distributed (`start --lan`):**

```mermaid
flowchart LR
  U[You] --> C[Controller Hermes]
  C -->|LAN :8000/v1| V[vLLM on GPU host]
  V --> G[NVIDIA GPU]
  C --> T[Tools on controller]
```

**Orchestrator + sub-agents:**

```mermaid
flowchart TB
  U[You] --> O[Hermes Orchestrator]
  O --> C1[Client Hermes A]
  O --> C2[Client Hermes B]
  O --> C3[Client Hermes C]
  O --> VO[vLLM planner]
  C1 --> V[vLLM workers]
  C2 --> V
  C3 --> V
  C1 --> T1[Scoped tools]
  C2 --> T2[Scoped tools]
  C3 --> T3[Scoped tools]
  VO --> G[GPU hosts]
  V --> G
```

---

## Development

```bash
git clone https://github.com/DataKnifeAI/billet.git
cd billet
./bin/billet install
ln -sf "$(pwd)/bin/billet" ~/.local/bin/billet
```

---

## Why "Billet"?

**Billet** — raw stock that becomes edge when your GPU inference stack comes online. Hermes Agent on your hardware, ready for Inferge.
