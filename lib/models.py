#!/usr/bin/env python3
"""Billet model table: tiers, license gate, engine commands, router config.

One source of truth for what billet can serve:
  - `models`: per-model rows (engine, tier, license, ctx, VRAM estimate, flags)
  - `tiers`: tier name -> model id (quality / balanced / speed)

The table defaults to ./models.json in the billet checkout. `$BILLET_MODELS`
(or `--table`) overrides it with a per-machine table.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TABLE = REPO_ROOT / "models.json"
PORT_PLACEHOLDER = "${PORT}"
TIER_ORDER = ("quality", "balanced", "speed")


class TableError(SystemExit):
    """User-facing configuration error (exit status 2)."""

    def __init__(self, message: str, code: int = 2):
        super().__init__(message)
        self.code = code


def _expand(path: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(path)))


def load_table(path: str | None = None) -> dict:
    table_path = _expand(path) if path else DEFAULT_TABLE
    if not table_path.is_file():
        raise TableError(f"model table not found: {table_path}")
    data = json.loads(table_path.read_text(encoding="utf-8"))
    if data.get("schema") != 1:
        raise TableError(f"unsupported model table schema: {data.get('schema')!r}")
    models = data.get("models")
    if not isinstance(models, list) or not models:
        raise TableError("model table has no models")
    ids = [m["id"] for m in models]
    if len(ids) != len(set(ids)):
        raise TableError("duplicate model ids in table")
    for name, mid in (data.get("tiers") or {}).items():
        if mid not in ids:
            raise TableError(f"tier {name!r} points at unknown model {mid!r}")
    for m in models:
        if m.get("engine") not in ("llamacpp", "vllm", "litert"):
            raise TableError(f"model {m['id']!r}: unknown engine {m.get('engine')!r}")
        if m.get("engine") == "vllm" and not m.get("repo"):
            raise TableError(f"model {m['id']!r}: vllm row needs a repo")
        if m.get("engine") == "llamacpp" and not m.get("files"):
            raise TableError(f"model {m['id']!r}: llamacpp row needs files[]")
        if "permissive" not in m and "license" in m:
            raise TableError(f"model {m['id']!r}: license set without permissive flag")
    return data


def row_by_id(table: dict, model_id: str) -> dict:
    for m in table["models"]:
        if m["id"] == model_id:
            return m
    raise TableError(f"unknown model: {model_id}")


def tier_models(table: dict, tier: str) -> list[str]:
    tiers = table.get("tiers") or {}
    if tier in tiers:
        return [tiers[tier]]
    matches = [m["id"] for m in table["models"] if m.get("tier") == tier]
    if not matches:
        raise TableError(
            f"unknown tier {tier!r} (tiers: {', '.join(sorted(tiers)) or 'none'})"
        )
    return matches


def select_models(
    table: dict,
    *,
    models: list[str] | None = None,
    tier: str | None = None,
    allow_license: bool = False,
    fits_gb: float | None = None,
) -> list[dict]:
    """Resolve the requested rows, enforcing the permissive-license gate.

    Default (no --model, no --tier): every permissive row (optionally fitting
    ``fits_gb`` of VRAM). Non-permissive rows are skipped with a note, never
    silently included. Explicitly asking for a non-permissive model refuses
    unless ``allow_license`` is set.
    """
    explicit = bool(models)
    if explicit:
        ids = []
        for item in models or []:
            for part in item.split(","):
                part = part.strip()
                if part:
                    ids.append(part)
        rows = []
        for mid in ids:
            row = row_by_id(table, mid)
            if not row.get("permissive", True) and not allow_license:
                note = row.get("license_note") or "non-permissive license"
                raise TableError(
                    f"model {mid!r} is gated ({row.get('license', 'unknown')}): {note}"
                )
            rows.append(row)
        return rows

    if tier:
        ids = tier_models(table, tier)
        rows = []
        for mid in ids:
            row = row_by_id(table, mid)
            if not row.get("permissive", True) and not allow_license:
                note = row.get("license_note") or "non-permissive license"
                raise TableError(
                    f"model {mid!r} is gated ({row.get('license', 'unknown')}): {note}"
                )
            rows.append(row)
    else:
        rows = [m for m in table["models"] if allow_license or m.get("permissive", True)]
        gated = [m["id"] for m in table["models"] if not m.get("permissive", True)]
        if gated and not allow_license:
            print(
                "skipping non-permissive model(s): " + ", ".join(gated)
                + " (use --allow-license to include them)",
                file=sys.stderr,
            )

    if fits_gb is not None:
        fitting = [r for r in rows if float(r.get("vram_gb") or 0) <= fits_gb + 0.5]
        if not fitting:
            sizes = ", ".join(f"{r['id']}={r.get('vram_gb', '?')}GB" for r in rows)
            raise TableError(
                f"no model row fits {fits_gb:.1f} GB VRAM ({sizes}); "
                "pass --model ID to force a row"
            )
        rows = fitting
    return rows


def _search_dirs(search_dirs: list[str] | None) -> list[Path]:
    dirs = [Path(os.path.expanduser(d)) for d in (search_dirs or [])]
    dirs.append(Path.home() / ".hermes" / "models")
    return dirs


def find_gguf(row: dict, search_dirs: list[str] | None) -> tuple[Path | None, list[str]]:
    first = row["files"][0]
    name = Path(first).name
    candidates: list[Path] = []
    if row.get("path"):
        candidates.append(_expand(row["path"]))
    for d in _search_dirs(search_dirs):
        candidates.append(d / first)
        candidates.append(d / name)
    for c in candidates:
        if c.is_file():
            return c, [str(c)]
    return None, [str(c) for c in candidates]


def find_asset(filename: str | None, row: dict, search_dirs: list[str] | None) -> Path | None:
    if not filename:
        return None
    name = Path(filename).name
    if row.get("path"):
        parent = _expand(row["path"]).parent
        for cand in (parent / filename, parent / name):
            if cand.is_file():
                return cand
    for d in _search_dirs(search_dirs):
        for sub in ("", "assets"):
            for cand in (d / sub / filename, d / sub / name):
                if cand.is_file():
                    return cand
    return None


def _q(token: str) -> str:
    if token == PORT_PLACEHOLDER:
        return PORT_PLACEHOLDER  # llama-swap substitutes a numeric port
    return shlex.quote(token)


def engine_command_argv(
    row: dict,
    *,
    port: str,
    llama_server: str | None,
    vllm: str | None,
    search_dirs: list[str] | None = None,
    gpu_util: str = "0.75",
    bind_host: str = "127.0.0.1",
    api_key: str | None = None,
) -> list[str]:
    """Argv for one model row (router mode uses ``port='${PORT}'``)."""
    engine = row.get("engine", "llamacpp")
    args = list(row.get("args") or [])
    tokens: list[str]

    if engine == "llamacpp":
        path, tried = find_gguf(row, search_dirs)
        if path is None:
            raise TableError(
                f"model {row['id']}: GGUF not found ({', '.join(row['files'])}); "
                f"looked in: {', '.join(tried)}"
            )
        if not llama_server:
            raise TableError(
                "llama-server binary not found: set BILLET_LLAMA_SERVER, put llama-server "
                "on PATH, or install the Hermes local runtime"
            )
        tokens = [
            llama_server,
            "--host", bind_host,
            "--port", port,
            "--model", str(path),
            "--jinja",
            "--no-webui",
            "--alias", row["id"],
            "--ctx-size", str(row.get("ctx", 65536)),
        ]
        mmproj = find_asset(row.get("mmproj_file"), row, search_dirs)
        if mmproj:
            tokens += ["--mmproj", str(mmproj)]
        tokens += args
    elif engine == "vllm":
        if not vllm:
            raise TableError(
                "vLLM not installed: run `billet install` or set BILLET_VLLM"
            )
        tokens = [
            vllm, "serve", row["repo"],
            "--host", bind_host,
            "--port", port,
            "--served-model-name", row["id"],
            "--max-model-len", str(row.get("ctx", 65536)),
            "--gpu-memory-utilization", gpu_util,
        ]
        if row.get("quantization"):
            tokens += ["--quantization", row["quantization"]]
        if row.get("tool_parser"):
            tokens += ["--enable-auto-tool-choice", "--tool-call-parser", row["tool_parser"]]
        if row.get("reasoning_parser"):
            tokens += ["--reasoning-parser", row["reasoning_parser"]]
        if row.get("no_flashinfer_autotune", True):
            tokens += ["--no-enable-flashinfer-autotune"]
        tokens += args
    else:
        raise TableError(
            f"model {row['id']}: engine {engine!r} is not wired into `billet start` yet"
        )

    if api_key:
        tokens += ["--api-key", api_key]
    return tokens


def engine_command(
    row: dict,
    *,
    port: str,
    llama_server: str | None,
    vllm: str | None,
    search_dirs: list[str] | None = None,
    gpu_util: str = "0.75",
    bind_host: str = "127.0.0.1",
    api_key: str | None = None,
) -> str:
    argv = engine_command_argv(
        row, port=port, llama_server=llama_server, vllm=vllm,
        search_dirs=search_dirs, gpu_util=gpu_util, bind_host=bind_host,
        api_key=api_key,
    )
    return " ".join(_q(t) for t in argv)


def render_llama_swap(
    table: dict,
    commands: list[tuple[dict, str]],
    *,
    api_key: str,
    ttl_override: int | None = None,
) -> str:
    router = table.get("router") or {}
    ttl_default = int(router.get("ttl_seconds", 900))
    health = int(router.get("health_timeout_seconds", 300))
    lines = [
        "# Generated by billet from models.json — do not edit; rerun `billet start`.",
        f"healthCheckTimeout: {health}",
        "logLevel: info",
        "apiKeys:",
        f'  - "{api_key}"',
        "models:",
    ]
    for row, cmd in commands:
        lines.append(f'  "{row["id"]}":')
        lines.append("    cmd: |")
        lines.append("      " + cmd)
        ttl = int(ttl_override) if ttl_override is not None else int(row.get("ttl", ttl_default))
        lines.append(f"    ttl: {ttl}")
    return "\n".join(lines) + "\n"


def recommend(table: dict, free_gb: float, *, allow_license: bool = False) -> dict | None:
    """Best permissive row that fits free VRAM (largest fit, tier as tie-break)."""
    candidates = [
        m for m in table["models"]
        if (allow_license or m.get("permissive", True))
        and float(m.get("vram_gb") or 0) <= free_gb + 0.5
    ]
    if not candidates:
        return None

    def rank(m: dict) -> tuple:
        tier = m.get("tier", "")
        tier_rank = TIER_ORDER.index(tier) if tier in TIER_ORDER else len(TIER_ORDER)
        return (float(m.get("vram_gb") or 0), -tier_rank)

    return max(candidates, key=rank)


def cmd_list(table: dict, *, as_json: bool) -> int:
    if as_json:
        print(json.dumps(table, indent=2))
        return 0
    print(f"{'id':<22} {'tier':<9} {'engine':<9} {'vram':>5} {'ctx':>7}  {'license':<24} state")
    for m in table["models"]:
        state = "permissive" if m.get("permissive", True) else "GATED"
        print(
            f"{m['id']:<22} {m.get('tier', '-'):<9} {m.get('engine', '-'):<9} "
            f"{str(m.get('vram_gb', '-')):>5} {m.get('ctx', 0):>7}  "
            f"{m.get('license', '?'):<24} {state}"
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="billet-models", description=__doc__)
    ap.add_argument("--table", default=os.environ.get("BILLET_MODELS", ""))
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("list", help="list model rows")
    p.add_argument("--json", action="store_true")
    p.add_argument("--tier", default=None)
    p.add_argument("--models", default=None, help="comma-separated ids")
    p.add_argument("--allow-license", action="store_true")
    p.add_argument("--fits-gb", type=float, default=None)

    p = sub.add_parser("select", help="print selected model ids")
    p.add_argument("--models", default=None)
    p.add_argument("--tier", default=None)
    p.add_argument("--allow-license", action="store_true")
    p.add_argument("--fits-gb", type=float, default=None)

    p = sub.add_parser("cmd", help="print the engine command for one model")
    p.add_argument("model")
    p.add_argument("--port", default=str(PORT_PLACEHOLDER))
    p.add_argument("--llama-server", default=None)
    p.add_argument("--vllm", default=None)
    p.add_argument("--search-dir", action="append", default=[])
    p.add_argument("--gpu-util", default="0.75")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--api-key", default=None)
    p.add_argument("--argv", action="store_true",
                   help="emit NUL-separated argv instead of a shell-quoted line")

    p = sub.add_parser("render-swap", help="write llama-swap config for the selection")
    p.add_argument("--out", required=True)
    p.add_argument("--api-key", required=True)
    p.add_argument("--models", default=None)
    p.add_argument("--tier", default=None)
    p.add_argument("--allow-license", action="store_true")
    p.add_argument("--fits-gb", type=float, default=None)
    p.add_argument("--llama-server", default=None)
    p.add_argument("--vllm", default=None)
    p.add_argument("--search-dir", action="append", default=[])
    p.add_argument("--gpu-util", default="0.75")
    p.add_argument("--ttl", type=int, default=None,
                   help="override idle unload seconds for all rows (0 = never unload)")

    p = sub.add_parser("recommend", help="pick the best fitting row for free VRAM")
    p.add_argument("--free-gb", type=float, required=True)
    p.add_argument("--allow-license", action="store_true")
    p.add_argument("--apply", default=None, help="write shell exports to this file")
    p.add_argument("--json", action="store_true", help="print the selected row as JSON")

    args = ap.parse_args(argv)
    table = load_table(args.table or None)

    if args.cmd == "list":
        chosen = table
        if args.models or args.tier or args.fits_gb is not None:
            rows = select_models(
                table, models=args.models.split(",") if args.models else None,
                tier=args.tier, allow_license=args.allow_license, fits_gb=args.fits_gb,
            )
            chosen = {**table, "models": rows}
        return cmd_list(chosen, as_json=args.json)

    if args.cmd == "select":
        rows = select_models(
            table, models=args.models.split(",") if args.models else None,
            tier=args.tier, allow_license=args.allow_license, fits_gb=args.fits_gb,
        )
        print(",".join(r["id"] for r in rows))
        return 0

    if args.cmd == "cmd":
        row = row_by_id(table, args.model)
        argv = engine_command_argv(
            row, port=args.port, llama_server=args.llama_server, vllm=args.vllm,
            search_dirs=args.search_dir, gpu_util=args.gpu_util,
            bind_host=args.host, api_key=args.api_key,
        )
        if args.argv:
            sys.stdout.write("\0".join(argv) + "\0")
        else:
            print(" ".join(_q(t) for t in argv))
        return 0

    if args.cmd == "render-swap":
        explicit = bool(args.models)
        rows = select_models(
            table, models=args.models.split(",") if args.models else None,
            tier=args.tier, allow_license=args.allow_license, fits_gb=args.fits_gb,
        )
        commands: list[tuple[dict, str]] = []
        for row in rows:
            try:
                cmd = engine_command(
                    row, port=PORT_PLACEHOLDER, llama_server=args.llama_server,
                    vllm=args.vllm, search_dirs=args.search_dir, gpu_util=args.gpu_util,
                )
            except TableError as exc:
                if explicit:
                    raise
                print(f"skipping {row['id']}: {exc}", file=sys.stderr)
                continue
            commands.append((row, cmd))
        if not commands:
            raise TableError(
                "no runnable model rows (missing GGUF files or engine binaries?)"
            )
        out = _expand(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            render_llama_swap(table, commands, api_key=args.api_key, ttl_override=args.ttl),
            encoding="utf-8",
        )
        print(out)
        return 0

    if args.cmd == "recommend":
        pick = recommend(table, args.free_gb, allow_license=args.allow_license)
        if pick is None:
            print(
                f"no model fits {args.free_gb:.1f} GB free VRAM — free memory or add a smaller row",
                file=sys.stderr,
            )
            return 2
        if args.json:
            print(json.dumps(pick, indent=2))
        else:
            print(f"{pick['id']} (tier={pick.get('tier', '-')}, vram~{pick.get('vram_gb', '?')} GB, "
                  f"license={pick.get('license', '?')})")
        if args.apply:
            out = _expand(args.apply)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(
                "# Generated by: billet recommend --apply\n"
                f"export BILLET_MODEL_ID=\"{pick['id']}\"\n"
                f"export BILLET_TIER=\"{pick.get('tier', '')}\"\n",
                encoding="utf-8",
            )
            print(f"wrote {out}")
        return 0

    return 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except TableError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(exc.code)
