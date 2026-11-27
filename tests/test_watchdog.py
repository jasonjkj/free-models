"""watchdog 单测：小模型过滤 + 自动换新 + 健康静默。"""
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from free_models import watchdog as w


class TestSmallCandidateFilter(unittest.TestCase):
    def test_small_only(self):
        prov = {"name": "somefree"}
        self.assertTrue(w._is_free_candidate(prov, "deepseek-v4-flash-free"))
        self.assertTrue(w._is_free_candidate(prov, "glm-5.3-flash-free"))
        self.assertFalse(w._is_free_candidate(prov, "nemotron-3-ultra-free"))

    def test_openrouter_free_exact_name(self):
        prov = {"name": "openrouter"}
        self.assertTrue(w._is_free_candidate(prov, "openrouter/free"))
        self.assertFalse(w._is_free_candidate(prov, "openrouter/some-big-model"))


class TestAutoReplace(unittest.TestCase):
    def test_autoreplace_writes_config(self):
        cfg = {"providers": [{
            "name": "nvidia",
            "base_url": "https://integrate.api.nvidia.com/v1",
            "api_key_env": "NVIDIA_API_KEY",
            "weight": 1.0,
            "models": ["kimi-k3"],
            "models_detail": [{"model": "kimi-k3", "weight": 1.0}],
        }]}
        tmp = tempfile.mktemp(suffix=".json")
        with open(tmp, "w") as f:
            json.dump(cfg, f)
        w.CONFIG_PATH = tmp
        with mock.patch.object(w, "test_model") as tm, \
             mock.patch.object(w, "list_models") as lm:
            lm.return_value = ["deepseek-ai/deepseek-v4-flash-0731", "glm-5.3-flash"]
            tm.side_effect = [(False, "HTTP 400"), (True, "ok 输出")]
            rc = w.main()
        self.assertEqual(rc, 0)
        newcfg = json.loads(Path(tmp).read_text())
        self.assertIn("deepseek-ai/deepseek-v4-flash-0731", newcfg["providers"][0]["models"])
        os.unlink(tmp)

    def test_healthy_silent(self):
        cfg = {"providers": [{"name": "nvidia", "base_url": "x",
                              "api_key_env": "NVIDIA_API_KEY",
                              "models": ["kimi-k3"],
                              "models_detail": [{"model": "kimi-k3", "weight": 1.0}]}]}
        tmp = tempfile.mktemp(suffix=".json")
        with open(tmp, "w") as f:
            json.dump(cfg, f)
        w.CONFIG_PATH = tmp
        buf = io.StringIO()
        with mock.patch.object(w, "test_model", return_value=(True, "ok")), \
             contextlib.redirect_stdout(buf):
            rc = w.main()
        self.assertEqual(rc, 0)
        self.assertEqual(buf.getvalue(), "", "健康路径 stdout 必须为空")
        os.unlink(tmp)


class TestExitSemantics(unittest.TestCase):
    """锁定 README 记录的退出码 / stdout / stderr 分档语义。"""

    def _write(self, cfg):
        tmp = tempfile.mktemp(suffix=".json")
        with open(tmp, "w") as f:
            json.dump(cfg, f)
        w.CONFIG_PATH = tmp
        self.addCleanup(lambda: os.path.exists(tmp) and os.unlink(tmp))
        return tmp

    def test_empty_providers_alerts_exit_1(self):
        self._write({"providers": []})
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = w.main()
        self.assertEqual(rc, 1)
        self.assertIn("配置表为空", err.getvalue())

    def test_disabled_provider_skipped_silent_exit_0(self):
        self._write({"providers": [{
            "name": "nvidia", "base_url": "x", "api_key_env": "NVIDIA_API_KEY",
            "disabled": True, "models": ["kimi-k3"], "models_detail": []}]})
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = w.main()
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue(), "")

    def test_unknown_platform_all_dead_silent_exit_0(self):
        """未注册探测规则的平台全失效 → 静默跳过（0，不报错不换新）。"""
        self._write({"providers": [{
            "name": "somefree", "base_url": "x", "api_key_env": "SF_KEY",
            "models": ["big-model"], "models_detail": []}]})
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(w, "test_model", return_value=(False, "HTTP 400")), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = w.main()
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue(), "")

    def test_registered_platform_no_replacement_alerts_exit_1(self):
        self._write({"providers": [{
            "name": "nvidia", "base_url": "x", "api_key_env": "NVIDIA_API_KEY",
            "models": ["kimi-k3"], "models_detail": []}]})
        err = io.StringIO()
        with mock.patch.object(w, "test_model", return_value=(False, "HTTP 400")), \
             mock.patch.object(w, "list_models", return_value=["nemotron-3-ultra"]), \
             contextlib.redirect_stderr(err):
            rc = w.main()
        self.assertEqual(rc, 1)
        self.assertIn("无替代免费模型", err.getvalue())
        self.assertIn("人工介入", err.getvalue())

    def test_fix_prints_replaced_message(self):
        self._write({"providers": [{
            "name": "nvidia", "base_url": "x", "api_key_env": "NVIDIA_API_KEY",
            "models": ["kimi-k3"], "models_detail": [{"model": "kimi-k3", "weight": 1.0}]}]})
        out = io.StringIO()
        with mock.patch.object(w, "test_model") as tm, \
             mock.patch.object(w, "list_models") as lm, \
             contextlib.redirect_stdout(out):
            lm.return_value = ["deepseek-ai/deepseek-v4-flash-0731"]
            tm.side_effect = [(False, "HTTP 400"), (True, "ok 输出")]
            rc = w.main()
        self.assertEqual(rc, 0)
        self.assertIn("已自动换新", out.getvalue())


if __name__ == "__main__":
    unittest.main()
