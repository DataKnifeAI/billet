#!/usr/bin/env python3
"""Unit tests for billet's model table, license gate, and router config rendering."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIB = ROOT / "lib" / "models.py"

spec = importlib.util.spec_from_file_location("billet_models", LIB)
models = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(models)


class TableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.table = models.load_table(str(ROOT / "models.json"))

    def test_ids_unique_and_tiers_resolve(self):
        ids = [m["id"] for m in self.table["models"]]
        self.assertEqual(len(ids), len(set(ids)))
        for tier, mid in self.table["tiers"].items():
            self.assertIn(mid, ids, f"tier {tier} -> {mid}")

    def test_default_rows_are_permissive_only(self):
        rows = models.select_models(self.table)
        ids = {r["id"] for r in rows}
        self.assertIn("qwen3.8-27b", ids)
        self.assertNotIn("hermes3-8b", ids)
        for r in rows:
            self.assertTrue(r["permissive"], r["id"])

    def test_gated_row_refused_explicitly(self):
        with self.assertRaises(models.TableError):
            models.select_models(self.table, models=["hermes3-8b"])

    def test_gated_row_refused_by_tier(self):
        with self.assertRaises(models.TableError):
            models.select_models(self.table, tier="speed")

    def test_allow_license_opens_gate(self):
        rows = models.select_models(self.table, models=["hermes3-8b"], allow_license=True)
        self.assertEqual([r["id"] for r in rows], ["hermes3-8b"])

    def test_fits_gb_filters_oversized_rows(self):
        rows = models.select_models(self.table, fits_gb=24.0)
        ids = [r["id"] for r in rows]
        self.assertIn("qwen3.8-27b", ids)
        self.assertIn("qwen4-35b-a3b-iq3", ids)  # 20 GB: Qwen4 build for 24 GB cards
        self.assertNotIn("qwen4-35b-a3b", ids)  # 32 GB
        self.assertNotIn("qwen4-35b-a3b-fp8", ids)  # 64 GB

    def test_balanced_tier_uses_the_24gb_qwen4_row(self):
        rows = models.select_models(self.table, tier="balanced")
        self.assertEqual([r["id"] for r in rows], ["qwen4-35b-a3b-iq3"])
        sizes = [r["vram_gb"] for r in rows]
        self.assertTrue(all(s <= 24 for s in sizes), sizes)

    def test_qwen4_llamacpp_rows_carry_mtp_sampling_and_lazy_mode(self):
        for mid in ("qwen4-35b-a3b-iq3", "qwen4-35b-a3b"):
            row = models.row_by_id(self.table, mid)
            args = row["args"]
            self.assertIn("--backend-sampling", args, mid)
            self.assertIn("--spec-draft-backend-sampling", args, mid)
            self.assertIn("--lazy-mode", args, mid)

    def test_fits_gb_explicit_model_bypasses_filter(self):
        rows = models.select_models(self.table, models=["qwen4-35b-a3b"], fits_gb=24.0)
        self.assertEqual([r["id"] for r in rows], ["qwen4-35b-a3b"])

    def test_unknown_model_and_tier_error(self):
        with self.assertRaises(models.TableError):
            models.select_models(self.table, models=["nope"])
        with self.assertRaises(models.TableError):
            models.select_models(self.table, tier="nope")


class EngineCommandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.table = models.load_table(str(ROOT / "models.json"))
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        for name in (
            "Qwen3.8-27B-UD-Q4_K_M.gguf",
            "mmproj-Qwen3.8-27B-BF16.gguf",
        ):
            (cls.dir / name).write_bytes(b"x")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_llamacpp_cmd_is_per_model_not_hardcoded(self):
        row = models.row_by_id(self.table, "qwen3.8-27b")
        cmd = models.engine_command(
            row, port=models.PORT_PLACEHOLDER, llama_server="/opt/wrap/llama-server",
            vllm=None, search_dirs=[str(self.dir)],
        )
        self.assertIn("--port ${PORT}", cmd)
        self.assertIn("--spec-type draft-mtp", cmd)
        self.assertIn("--alias qwen3.8-27b", cmd)
        self.assertIn("--ctx-size 65536", cmd)
        self.assertIn("--mmproj", cmd)
        self.assertNotIn("--quantization awq", cmd)
        self.assertNotIn("--tool-call-parser hermes", cmd)

    def test_argv_helper_and_api_key(self):
        row = models.row_by_id(self.table, "qwen3.8-27b")
        argv = models.engine_command_argv(
            row, port="18490", llama_server="/opt/wrap/llama-server",
            vllm=None, search_dirs=[str(self.dir)], bind_host="0.0.0.0",
            api_key="sekret",
        )
        self.assertEqual(argv[0], "/opt/wrap/llama-server")
        self.assertIn("--api-key", argv)
        self.assertEqual(argv[argv.index("--api-key") + 1], "sekret")
        self.assertEqual(argv[argv.index("--host") + 1], "0.0.0.0")
        self.assertEqual(argv[argv.index("--port") + 1], "18490")
        # No api_key -> no --api-key flag (router mode: llama-swap owns auth)
        argv2 = models.engine_command_argv(
            row, port="${PORT}", llama_server="/opt/wrap/llama-server",
            vllm=None, search_dirs=[str(self.dir)],
        )
        self.assertNotIn("--api-key", argv2)
        self.assertEqual(argv2[argv2.index("--port") + 1], "${PORT}")

    def test_cli_cmd_argv_is_nul_separated(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            (td / "Qwen3.8-27B-UD-Q4_K_M.gguf").write_bytes(b"x")
            r = subprocess.run(
                [sys.executable, str(LIB), "--table", str(ROOT / "models.json"),
                 "cmd", "qwen3.8-27b", "--argv", "--port", "18490",
                 "--host", "0.0.0.0", "--api-key", "sekret",
                 "--llama-server", "/bin/llama-server", "--search-dir", str(td)],
                capture_output=True, text=True, check=True,
            )
            argv = [a for a in r.stdout.split("\0") if a]
            self.assertEqual(argv[0], "/bin/llama-server")
            self.assertTrue(any(a.endswith("Qwen3.8-27B-UD-Q4_K_M.gguf") for a in argv))
            self.assertIn("sekret", argv)

    def test_missing_gguf_is_an_error(self):
        row = dict(models.row_by_id(self.table, "qwen3.8-27b"),
                   files=["does-not-exist-xyz.gguf"])
        with self.assertRaises(models.TableError):
            models.engine_command(
                row, port="{{PORT}}", llama_server="/x/llama-server", vllm=None,
                search_dirs=[str(self.dir / "missing")],
            )

    def test_vllm_cmd_uses_row_parsers(self):
        row = models.row_by_id(self.table, "qwen4-35b-a3b-fp8")
        cmd = models.engine_command(
            row, port=models.PORT_PLACEHOLDER, llama_server=None, vllm="/venv/bin/vllm",
            search_dirs=[],
        )
        self.assertIn("/venv/bin/vllm serve Qwen/Qwen4-35B-A3B-FP8", cmd)
        self.assertIn("--tool-call-parser qwen4", cmd)
        self.assertIn("--reasoning-parser qwen4", cmd)
        self.assertIn("--served-model-name qwen4-35b-a3b-fp8", cmd)
        self.assertIn("--max-model-len 65536", cmd)
        self.assertNotIn("--quantization awq", cmd)

    def test_vllm_awq_row_has_its_own_quantization(self):
        row = models.row_by_id(self.table, "hermes3-8b")
        cmd = models.engine_command(
            row, port=models.PORT_PLACEHOLDER, llama_server=None, vllm="/venv/bin/vllm",
            search_dirs=[],
        )
        self.assertIn("--quantization awq", cmd)
        self.assertIn("--tool-call-parser hermes", cmd)

    def test_render_llama_swap(self):
        row = models.row_by_id(self.table, "qwen3.8-27b")
        cmd = models.engine_command(
            row, port=models.PORT_PLACEHOLDER, llama_server="/opt/wrap/llama-server",
            vllm=None, search_dirs=[str(self.dir)],
        )
        yaml = models.render_llama_swap(self.table, [(row, cmd)], api_key="sekret")
        self.assertIn("apiKeys:", yaml)
        self.assertIn('  - "sekret"', yaml)
        self.assertIn('  "qwen3.8-27b":', yaml)
        self.assertIn("    ttl: 900", yaml)
        self.assertIn("${PORT}", yaml)
        self.assertIn("healthCheckTimeout: 300", yaml)


class RecommendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.table = models.load_table(str(ROOT / "models.json"))

    def test_24gb_picks_qwen4_iq3_largest_fit(self):
        # Largest fitting row wins (20 GB Qwen4 UD-IQ3_XXS over the 19 GB 27B).
        pick = models.recommend(self.table, 22.0)
        self.assertIsNotNone(pick)
        self.assertEqual(pick["id"], "qwen4-35b-a3b-iq3")

    def test_24gb_quality_tier_is_the_dense_27b(self):
        rows = models.select_models(self.table, tier="quality")
        self.assertEqual([r["id"] for r in rows], ["qwen3.8-27b"])

    def test_40gb_picks_balanced_qwen4(self):
        pick = models.recommend(self.table, 40.0)
        self.assertEqual(pick["id"], "qwen4-35b-a3b")

    def test_80gb_picks_fp8_vllm(self):
        pick = models.recommend(self.table, 80.0)
        self.assertEqual(pick["id"], "qwen4-35b-a3b-fp8")

    def test_tiny_gpu_picks_nothing(self):
        self.assertIsNone(models.recommend(self.table, 8.0))


class CliTests(unittest.TestCase):
    def run_cli(self, *args, check=True):
        return subprocess.run(
            [sys.executable, str(LIB), *args],
            capture_output=True, text=True, check=check,
        )

    def test_list_json(self):
        r = self.run_cli("--table", str(ROOT / "models.json"), "list", "--json")
        data = json.loads(r.stdout)
        self.assertEqual(data["schema"], 1)
        self.assertTrue(data["models"])

    def test_select_fits(self):
        r = self.run_cli("--table", str(ROOT / "models.json"), "select", "--fits-gb", "24")
        self.assertEqual(r.stdout.strip(), "qwen3.8-27b,qwen4-35b-a3b-iq3")

    def test_render_swap_cli_skips_missing_gguf_unless_explicit(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            (td / "Qwen3.8-27B-UD-Q4_K_M.gguf").write_bytes(b"x")
            out = td / "swap.yaml"
            r = self.run_cli(
                "--table", str(ROOT / "models.json"), "render-swap",
                "--out", str(out), "--api-key", "k", "--fits-gb", "24",
                "--llama-server", "/bin/llama-server", "--vllm", "/bin/vllm",
                "--search-dir", str(td),
            )
            text = out.read_text()
            self.assertIn('"qwen3.8-27b"', text)
            self.assertNotIn("hermes3-8b", text)

            # Explicit model with missing GGUF must fail loudly.
            r2 = self.run_cli(
                "--table", str(ROOT / "models.json"), "render-swap",
                "--out", str(out), "--api-key", "k", "--models", "qwen4-35b-a3b",
                "--llama-server", "/bin/llama-server", "--search-dir", str(td),
                check=False,
            )
            self.assertNotEqual(r2.returncode, 0)


class RenderTtlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.table = models.load_table(str(ROOT / "models.json"))

    def test_qwen4_iq3_row_ctx_is_128k(self):
        row = models.row_by_id(self.table, "qwen4-35b-a3b-iq3")
        self.assertEqual(row["ctx"], 131072)

    def test_render_llama_swap_ttl_override(self):
        row = models.row_by_id(self.table, "qwen3.8-27b")
        default_yaml = models.render_llama_swap(self.table, [(row, "cmd")], api_key="k")
        self.assertIn("    ttl: 900", default_yaml)
        keep_yaml = models.render_llama_swap(
            self.table, [(row, "cmd")], api_key="k", ttl_override=0
        )
        self.assertIn("    ttl: 0", keep_yaml)
        long_yaml = models.render_llama_swap(
            self.table, [(row, "cmd")], api_key="k", ttl_override=14400
        )
        self.assertIn("    ttl: 14400", long_yaml)


if __name__ == "__main__":
    unittest.main()
