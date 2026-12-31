# Billet

![Billet — Hermes Agent + vLLM Linux setup](docs/assets/billet-hero.jpg)


**Billet — local inference stock for the Tang fleet.** One-script Linux setup for [Hermes Agent](https://github.com/NousResearch/hermes-agent) on **your GPU**: a tiered model table, a router (llama-swap) on one URL, and per-model engines (llama.cpp, vLLM).

Formerly **enodios** / **coldberth**. CLI and data dir are `billet` / `~/.local/share/billet` (re-run install after pull).

Local inference. Fast tool calling. No cloud API keys.

| Sibling | Role |
|---------|------|
| [tang](https://github.com/DataKnifeAI/tang) | Verify spine |
| [inferge](https://github.com/DataKnifeAI/inferge) | RSI plane (points `OPENAI_BASE_URL` here later) |
| **Billet** | Local Hermes inference stock |
| [bolster](https://github.com/DataKnifeAI/bolster) | Fasten agents into the cluster |
| [hamon](https://github.com/DataKnifeAI/hamon) | Observe-only status |

**Documentation:** https://dataknifeai.github.io/billet/

---

## Overview

Billet keeps **one model table** (`models.json`) and renders everything from it:

- **model rows** — id, engine (`llamacpp` | `vllm`), tier, license, context, VRAM estimate, flags
- **tiers** — `quality` / `balanced` / `speed` (tier name → model id)
- **license gate** — non-permissive rows (e.g. Llama 3.1 Community) are skipped by default and refused unless `--allow-license`

`billet start` launches **llama-swap** on `127.0.0.1:18440` in front of those rows: one `/v1/models`, model-id routing, one resident model per GPU, idle unload (TTL), and an API key (`~/.local/share/billet/api.key`).

Default table (all Apache-2.0):

| id | tier | engine | VRAM | notes |
|----|------|--------|------|-------|
| `qwen3.8-27b` | quality | llama.cpp | ~19 GB | dense 27B, MTP spec-decode, 64k |
| `qwen4-35b-a3b-iq3` | balanced | llama.cpp | ~20 GB | Qwen4 UD-IQ3_XXS — fits 24 GB cards (balanced tier) |
| `qwen4-35b-a3b` | balanced | llama.cpp | ~32 GB | Qwen4 UD-IQ4_XS — MoE 3B active, 1M ctx, MTP |
| `qwen4-35b-a3b-fp8` | balanced | vLLM | ~64 GB | FP8, tensor parallel (2+ GPUs) |
| `hermes3-8b` | speed | vLLM | ~20 GB | **gated** — Llama 3.1 Community License |

Hermes-managed local runtimes own ports **18434–18437**; billet uses **18440+**.

**Install order:** Billet → start router → Hermes Agent → `billet configure`.

**More:** [Advanced setup & reference](docs/advanced.md) — wizard walkthrough, distributed Hermes, tuning, troubleshooting.

---

## Quick start

```bash
# 1. Billet (vLLM venv + pinned llama-swap + CLI)
curl -fsSL https://raw.githubusercontent.com/DataKnifeAI/billet/main/install.sh | bash
billet models                       # rows: tier, engine, license, VRAM
billet recommend --apply            # best row for this GPU → recommended.env
source ~/.local/share/billet/recommended.env
billet start -b                     # router on :18440 (serves rows that fit the GPU)
billet bench                        # tool-call smoke test through the router

# 2. Hermes — point it at the router (uses `hermes config set`)
billet configure
hermes chat
```

`billet start` uses llama.cpp rows from `~/.hermes/models` or `~/.local/share/billet/models`
(set `BILLET_MODELS_DIR` for another folder). `billet start --direct --model <id>` runs a
single engine on `:18440` without llama-swap.

**Update:** `billet update`

---

## Releases & versioning

Every push to `main` runs `.github/workflows/release.yml`:

1. `scripts/next_version.py` derives the next **SemVer** version from Conventional
   Commits since the last `vX.Y.Z` tag — `feat!:` / `BREAKING CHANGE:` → major,
   `feat:` → minor, `fix:` / `perf:` → patch; docs/chore/ci/test/refactor/style/build
   alone produce no release.
2. `scripts/build_release.sh <tag>` builds `billet-<version>.tar.gz` (CLI, `lib/`,
   `models.json`, `install.sh`, docs, `VERSION`) plus `SHA256SUMS`.
3. CI gates (shellcheck + unit tests) must pass, then the tag is created and a
   GitHub Release is published with auto-generated notes and both assets.

**Install a pinned release (no git checkout needed):**

```bash
curl -fsSLO https://github.com/DataKnifeAI/billet/releases/download/vX.Y.Z/billet-X.Y.Z.tar.gz
curl -fsSLO https://github.com/DataKnifeAI/billet/releases/download/vX.Y.Z/SHA256SUMS
sha256sum -c SHA256SUMS
tar xzf billet-X.Y.Z.tar.gz
cd billet-X.Y.Z && ./bin/billet install
billet version
```

Local build: `bash scripts/build_release.sh v1.2.3` → `dist/`.
`billet version` prints the release tag (or git describe on a checkout).

---

## Commands

| Command | Description |
|---------|-------------|
| `billet models` | List model rows (tier, engine, license, VRAM, ctx); `--json` |
| `billet recommend` | Pick the best row that fits free VRAM (`--apply` writes env) |
| `billet start -b` | Start llama-swap router on `127.0.0.1:18440` |
| `billet start --lan` | Expose the router on LAN (API key required) |
| `billet start --tier T` / `--model ID` | Serve one tier / model ids only |
| `billet start --ttl S` / `--keep-loaded` | Override idle-unload TTL seconds (0 = never unload) |
| `billet start --direct` | Skip router: one engine on `:18440` |
| `billet stop` / `pause` | Stop router + engines — free GPU VRAM |
| `billet unload [model]` | Unload the resident model (router stays up; frees VRAM) |
| `billet gpu` | Show GPU VRAM by process + best fitting model row |
| `billet configure` | Point Hermes at the router via `hermes config set` |
| `billet configure --url URL` | Point Hermes at a remote router |
| `billet status` | Router `/v1/models` status |
| `billet router config` | Print generated `llama-swap.yaml` |
| `billet bench [model]` | Tool-call latency test through the router |
| `billet doctor` | GPU, engines, model table, router, Hermes wiring, conflicts |
| `billet urls` | Local + LAN API URLs + API key path |
| `billet firewall` | Check / allow port 18440 (`--allow`) |
| `billet deps` | Check OS GPU deps (apt/dnf/yum/zypper/pacman); `--install` |
| `billet install` | OS deps + venv + vLLM + llama-swap + CLI link |
| `billet update` | git pull + upgrade vLLM |
| `billet version` | Print release tag (or `git describe` on a checkout) |
| `billet help` | Full CLI help |

`billet models` shows the license of every row. Non-permissive rows need
`--allow-license` to start intentionally.

---

## Architecture

**Same machine (default):**

```mermaid
flowchart LR
  U[You] --> H[Hermes Agent]
  H -->|127.0.0.1:18440/v1 + key| R[llama-swap router]
  R -->|model id| L[llama.cpp engine]
  R -->|model id| V[vLLM engine]
  L --> G[NVIDIA GPU]
  V --> G
  H --> T[Tools]
```

**Distributed** — see [advanced guide](docs/advanced.md#distributed-hermes):
controller Hermes points at `billet start --lan` on the GPU host
(`billet configure --url http://<gpu-host>:18440/v1`, with the API key).

**Multi-GPU / cluster:** rows declare the engine; vLLM tensor-parallel covers
2+ GPUs in one box (`qwen4-35b-a3b-fp8`), and the same router config scales to
one router per host. Tier routing is Hermes' job: main model = `quality`,
auxiliary/subagents = `balanced` or `speed`.

---

## License

MIT — see [LICENSE](LICENSE).

Model licenses are carried per row in `models.json`. Billet ships only
Apache-2.0 rows by default and gates non-permissive ones behind
`--allow-license`.
