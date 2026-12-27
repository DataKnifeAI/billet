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
- **llama-swap** (pinned release) → `~/.local/share/billet/bin/llama-swap`
- **`billet` CLI** → `~/.local/bin/billet`

llama.cpp (`llama-server`) is an engine billet *uses*, not installs: it takes
`BILLET_LLAMA_SERVER`, a `llama-server` on `PATH`, or the Hermes local runtime
build under `~/.hermes/tools/llamacpp-*/llama-server`.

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
billet status    # should list qwen3.8-27b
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
| Base URL | `http://127.0.0.1:18440/v1` |
| API key | contents of `~/.local/share/billet/api.key` |
| Model name | `qwen3.8-27b` (or any id from `billet models`) |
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
  provider: custom
  default: qwen3.8-27b
  base_url: http://127.0.0.1:18440/v1
  api_mode: chat_completions
```

`billet configure` writes these with `hermes config set` (never by editing
`config.yaml`); the API key goes to Hermes' `.env` via `model.api_key`.
In chat, switch model ids on the same router:

```
/model qwen4-35b-a3b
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
| Endpoint probe fails | `billet status`; `tail -f ~/.local/share/billet/router.log` |
| Wrong model name | Use `qwen3.8-27b` |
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
billet urls    # copy lan: URL; API key is ~/.local/share/billet/api.key
```

**Controller:**

```bash
hermes setup model
# Custom endpoint → http://<gpu-host>:18440/v1
# model: qwen3.8-27b  context: 65536

# or:
billet configure --url http://<gpu-host>:18440/v1 --key <router-api-key>
hermes chat
```

The router **requires the API key** (`~/.local/share/billet/api.key`) on every
request, local or LAN. Copy the key to the controller machine (or pass `--key`).

`billet start --lan` detects UFW/firewalld and prompts to open TCP 18440. Or: `billet firewall --allow`.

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
| Client A, B, … | Per repo, VM, or teammate box | `billet configure --url http://<gpu-host>:18440/v1` |
| GPU host(s) | Inference server(s) | `billet start -b --lan` on each |

The orchestrator breaks goals into parallel sub-tasks; each client Hermes gets a narrow tool scope (one repo, one container, one directory tree). Clients can share one vLLM host or fan out across several Billet instances on different GPUs.

**Setup sketch**

```bash
# GPU host
billet start -b --lan && billet urls

# Orchestrator machine
billet configure --url http://<gpu-host>:18440/v1
hermes chat   # plans and delegates

# Each client machine (sub-agent)
billet configure --url http://<gpu-host>:18440/v1   # or a second GPU host
hermes chat   # scoped tools for its sub-task
```

Use separate Hermes configs/providers per client if you want different `base_url` or model names. The router requires the API key (`~/.local/share/billet/api.key`), even on the LAN.

---

## Defaults & environment

| Setting | Value |
|---------|-------|
| Model table | `models.json` (override: `BILLET_MODELS`) |
| Default tier model | `qwen3.8-27b` (Apache-2.0, llama.cpp, 64k) |
| Router | llama-swap (`~/.local/share/billet/bin/llama-swap`) |
| Bind address | `127.0.0.1` (`start --lan` → `0.0.0.0`) |
| Port | `18440` (Hermes runtimes own 18434–18437) |
| API key | `~/.local/share/billet/api.key` (auto-generated, 0600) |
| Router config | `~/.local/share/billet/llama-swap.yaml` |
| Venv (vLLM) | `~/.local/share/billet/.venv` |
| Log | `~/.local/share/billet/router.log` |

```bash
export BILLET_PYTHON=3.14
export BILLET_PORT=18440          # router front door
export BILLET_MODELS=$HOME/.local/share/billet/models.json   # optional table override
export BILLET_MODELS_DIR=$HOME/models   # extra GGUF search dir
export BILLET_LLAMA_SERVER=/path/to/llama-server
export BILLET_GPU_UTIL=0.85
export BILLET_VENV=$HOME/.local/share/billet/.venv
export BILLET_LOG=$HOME/.local/share/billet/router.log
export BILLET_UPDATE_CHECK=skip    # disable update notice on start
export BILLET_FIREWALL=allow         # auto-open firewall on --lan
```

### Updates

```bash
billet update
```

Pulls git, upgrades vLLM, refreshes CLI. `billet start` checks for updates every 6h (configurable via `BILLET_UPDATE_CHECK_INTERVAL`).

### Releases & versioning

- **SemVer from Conventional Commits.** On every push to `main`,
  `.github/workflows/release.yml` runs `scripts/next_version.py`: since the last
  `vX.Y.Z` tag, `feat!:` or a `BREAKING CHANGE:` footer bumps **major**,
  `feat:` bumps **minor**, `fix:` / `perf:` bump **patch**; docs/chore/ci/test/
  refactor/style/build alone produce no release. No tags yet → first release
  starts from `0.0.0` (so a breaking change makes `v1.0.0`).
- **Build.** `scripts/build_release.sh <tag>` stages `bin/`, `lib/`,
  `models.json`, `install.sh`, `README.md`, `docs/`, `LICENSE` and a `VERSION`
  file into `billet-<version>/`, smoke-checks the staged copy, and writes
  `dist/billet-<version>.tar.gz` + `dist/SHA256SUMS`.
- **Publish.** After shellcheck + unit tests pass, the workflow creates the tag
  and a GitHub Release (`gh release create --generate-notes`) with the tarball
  and checksums attached.
- **Install a pinned release (no git checkout):**

```bash
curl -fsSLO https://github.com/DataKnifeAI/billet/releases/download/vX.Y.Z/billet-X.Y.Z.tar.gz
curl -fsSLO https://github.com/DataKnifeAI/billet/releases/download/vX.Y.Z/SHA256SUMS
sha256sum -c SHA256SUMS
tar xzf billet-X.Y.Z.tar.gz
cd billet-X.Y.Z && ./bin/billet install
billet version   # -> billet vX.Y.Z
```

Local build: `bash scripts/build_release.sh v1.2.3` (or on an exact tag with no
argument). `billet version` prints the `VERSION` file when present, otherwise
`git describe`.

---

## Recommended models

| id | tier | engine | VRAM | License | Notes |
|----|------|--------|------|---------|-------|
| **`qwen3.8-27b`** (default) | quality | llama.cpp | ~19 GB | Apache-2.0 | Dense 27B, MTP spec-decode, 64k |
| **`qwen4-35b-a3b-iq3`** (balanced) | balanced | llama.cpp | ~20 GB | Apache-2.0 | Qwen4 UD-IQ3_XXS + lazy n-gram table; fits 24 GB cards at 64k |
| `qwen4-35b-a3b` | balanced | llama.cpp | ~32 GB | Apache-2.0 | Qwen4 UD-IQ4_XS — MoE 3B active, 1M ctx, MTP |
| `qwen4-35b-a3b-fp8` | balanced | vLLM | ~64 GB | Apache-2.0 | FP8, tensor parallel (2+ GPUs) |
| `hermes3-8b` | speed | vLLM | ~20 GB | Llama-3.1-Community (**gated**) | Legacy default; needs `--allow-license` |

Add your own rows in `models.json` (or `$BILLET_MODELS`). Rows marked
`"permissive": false` are skipped by default and refused unless
`--allow-license` is passed.

---

## Troubleshooting

### Gaming or heavy GPU apps

```bash
billet stop    # or: billet pause — stops the router and its engine, freeing VRAM
# game / render / train
billet start -b
```

Hermes config is unchanged; only the router stops.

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

### Router not running

```bash
billet start -b
tail -f ~/.local/share/billet/router.log
ss -ltnp | grep 18440
billet doctor
```

### Remote Hermes cannot reach the router

```bash
# GPU host
billet start -b --lan
billet firewall --allow
billet urls

# controller (use the API key from ~/.local/share/billet/api.key on the GPU host)
billet configure --url http://<gpu-host>:18440/v1 --key <key>
```

### Hermes connects but no tool calls

Tool parsing is per row: vLLM rows set `--enable-auto-tool-choice --tool-call-parser <row>`
(`qwen4` for Qwen4-FP8, `hermes` for the gated Hermes-3 row); llama.cpp rows use `--jinja`.
Check with `billet models` and `billet bench [model-id]`.

### Docker vLLM `CUDA_ERROR_UNKNOWN`

Use native Billet (host vLLM), not Docker.

---

## Architecture

**Single machine:**

```mermaid
flowchart LR
  U[You] --> H[Hermes Agent CLI]
  H -->|127.0.0.1:18440/v1| V[vLLM]
  V --> G[NVIDIA GPU]
  H --> T[Tools: terminal, files, web]
```

**Distributed (`start --lan`):**

```mermaid
flowchart LR
  U[You] --> C[Controller Hermes]
  C -->|LAN :18440/v1| V[vLLM on GPU host]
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
