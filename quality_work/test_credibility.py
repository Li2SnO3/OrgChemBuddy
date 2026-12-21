# -*- coding: utf-8 -*-
"""OrgChemBuddy 最小可信度层（credibility spec v0.1）本地测试。

运行（不联网、不调用付费 LLM；需要 fastapi / pydantic / rdkit / httpx）：

    python quality_work/test_credibility.py

也可以用任何装有上述依赖的 Python 运行本文件。

本文件验证（对应 quality_work/credibility_spec.md §11 的验收项）：
- 本地命中：credibility / mechanism_library 来源 / match_source / 旧字段兼容（AC-01~05, 26）
- 无匹配、部分匹配：缺失占位、flags、中性文案（AC-06, 07）
- 聚合规则与定性 confidence（AC-08）
- by_ids 未复核（AC-09）
- quick-design（mock llm_client）：未验证标记、安全提示、非法 SMILES（AC-10, 12, 13, 17）
- LLM 解析路线与本地回退（AC-11）
- conditions：safety_notice、rule 级 credibility、input_conditions_unverified（AC-14~16, 18）
- 缓存与旧缓存重算（AC-27）
- 前端静态验收（AC-19~25，及 node --check 语法检查）
- follow-up / complete 增量（SHOULD）

测试防污染：match_cache.CACHE_DIR 指向临时目录；llm_client.chat_json / chat 全部 mock；
测试结束核对仓库 cache/mechanism_match 目录没有被写入。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
RETRO = REPO / "retro-agent"
INDEX_FILE = RETRO / "mechanism_library" / "index.json"
HTML_FILE = RETRO / "static" / "mechanism_match.html"

if str(RETRO) not in sys.path:
    sys.path.insert(0, str(RETRO))

try:  # 压掉 RDKit 对故意非法 SMILES 的告警输出，保持测试输出干净
    from rdkit import RDLogger

    RDLogger.DisableLog("rdApp.*")
except Exception:  # pragma: no cover
    pass

import llm_client  # noqa: E402
import match_cache  # noqa: E402
import mechanism_lib  # noqa: E402
import mechanism_match_service as svc  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import agent_api  # noqa: E402

EVIDENCE_VALUES = ("textbook", "mechanism_library", "rule", "llm_inference", "missing")
CONFIDENCE_VALUES = ("高", "中", "低", "未评级")
CONFIDENCE_BY_LEVEL = {
    "textbook": "高",
    "mechanism_library": "中",
    "rule": "低",
    "llm_inference": "低",
    "missing": "未评级",
}
_LEVEL_RANK = {"textbook": 4, "mechanism_library": 3, "rule": 2, "llm_inference": 1, "missing": 0}
_CRED_KEYS = (
    "evidence_level", "confidence", "confidence_reason", "sources",
    "unverified_claims", "flags", "limitations",
)
_FABRICATION_RE = re.compile(r"https?://|doi|第\s*\d+\s*页|ISBN|《", re.IGNORECASE)


def _aggregate(sources):
    """§3.2 聚合：忽略 missing 后取最弱；全部 missing → missing。"""
    levels = [s["evidence_level"] for s in sources if s.get("evidence_level") != "missing"]
    if not levels:
        return "missing"
    return min(levels, key=lambda lv: _LEVEL_RANK[lv])


def _local_step():
    return {
        "substrate_name": "苯",
        "product_name": "硝基苯",
        "substrate_smiles": "c1ccccc1",
        "product_smiles": "O=[N+]([O-])c1ccccc1",
        "reaction_type": "芳香硝化",
    }


def _no_match_step():
    return {
        "substrate_name": "环氧乙烷",
        "product_name": "乙二醇",
        "substrate_smiles": "C1CO1",
        "product_smiles": "OCCO",
        "reaction_type": "环氧化物开环",
    }


def _safety_notice_ok(testcase: unittest.TestCase, notice):
    testcase.assertIsInstance(notice, str)
    testcase.assertTrue(notice.strip())
    testcase.assertTrue(("规则建议" in notice) or ("模型生成" in notice), notice)
    testcase.assertRegex(notice, r"不是[^。]*SOP|非[^。]*SOP")
    testcase.assertIn("SOP", notice)
    testcase.assertIn("教师", notice)
    testcase.assertIn("审核", notice)
    testcase.assertTrue(
        ("未做试剂危害筛查" in notice) or ("未进行试剂安全筛查" in notice),
        notice,
    )


class CredibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.mkdtemp(prefix="ocb_cred_test_")
        cls._orig_cache_dir = match_cache.CACHE_DIR
        cls._orig_chat_json = llm_client.chat_json
        cls._orig_chat = llm_client.chat
        match_cache.CACHE_DIR = Path(cls._tmp) / "cache"
        match_cache.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        match_cache._MEM.clear()
        cls._repo_cache_files_before = (
            sorted(p.name for p in cls._orig_cache_dir.glob("*.json"))
            if cls._orig_cache_dir.exists() else []
        )
        data = json.loads(INDEX_FILE.read_text(encoding="utf-8"))
        cls.index = {it["id"]: it for it in data["items"]}
        cls.index_total = len(data["items"])
        cls.client = TestClient(agent_api.app)
        cls.html = HTML_FILE.read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        llm_client.chat_json = cls._orig_chat_json
        llm_client.chat = cls._orig_chat
        match_cache._MEM.clear()
        match_cache.CACHE_DIR = cls._orig_cache_dir
        after = (
            sorted(p.name for p in cls._orig_cache_dir.glob("*.json"))
            if cls._orig_cache_dir.exists() else []
        )
        try:
            shutil.rmtree(cls._tmp, ignore_errors=True)
        except Exception:
            pass
        # 测试不得写仓库 cache
        assert after == cls._repo_cache_files_before, (
            "test wrote to repo cache: %r -> %r" % (cls._repo_cache_files_before, after)
        )

    def setUp(self):
        match_cache._MEM.clear()
        match_cache.clear()
        llm_client.chat_json = self._orig_chat_json
        llm_client.chat = self._orig_chat
        self.addCleanup(setattr, llm_client, "chat_json", self._orig_chat_json)
        self.addCleanup(setattr, llm_client, "chat", self._orig_chat)

    # ── 通用断言 ────────────────────────────────────────────────────
    def assertSourceValid(self, s):
        self.assertIsInstance(s, dict)
        for k in ("source_type", "title", "locator", "evidence_level"):
            self.assertIn(k, s)
        self.assertIn(s["source_type"], EVIDENCE_VALUES)
        self.assertEqual(s["evidence_level"], s["source_type"])
        self.assertTrue(str(s.get("title") or "").strip())
        self.assertIsInstance(s.get("locator"), str)
        st = s["source_type"]
        if st == "missing":
            self.assertEqual(s["title"], "暂无来源")
            self.assertEqual(s["locator"], "")
            return
        self.assertIsNone(
            _FABRICATION_RE.search(s["title"] + " " + s["locator"]),
            "non-textbook source has fabricated-looking citation: %r" % (s,),
        )
        if st == "mechanism_library":
            m = re.match(r"^mechanism_library/index\.json#items\[id=([^\[\]]+)\]$", s["locator"])
            self.assertIsNotNone(m, "bad mechanism_library locator: %r" % (s["locator"],))
            mid = m.group(1)
            self.assertIn(mid, self.index, "locator id not in index.json: %r" % (mid,))
            self.assertEqual(s["title"], self.index[mid]["title"])
        elif st == "rule":
            m = re.match(r"^(retro-agent/[A-Za-z0-9_./-]+\.py)#([A-Za-z_][A-Za-z0-9_]*)$", s["locator"])
            self.assertIsNotNone(m, "bad rule locator: %r" % (s["locator"],))
            path = REPO / m.group(1)
            self.assertTrue(path.exists(), "rule locator file missing: %s" % path)
            src = path.read_text(encoding="utf-8", errors="ignore")
            self.assertIn(m.group(2), src, "rule symbol missing: %s" % m.group(2))
        elif st == "llm_inference":
            self.assertTrue(s["locator"].startswith("llm:"), s["locator"])
            self.assertNotRegex(s["locator"], r"https?://")
        elif st == "textbook":
            self.fail("v0.1 fixtures must not contain textbook sources: %r" % (s,))

    def assertCredShape(self, cred):
        self.assertIsInstance(cred, dict, "credibility block missing")
        for k in _CRED_KEYS:
            self.assertIn(k, cred, "credibility missing key %s" % k)
        self.assertEqual(cred.get("spec_version"), "0.1")
        self.assertIn(cred["evidence_level"], EVIDENCE_VALUES)
        self.assertIn(cred["confidence"], CONFIDENCE_VALUES)
        self.assertIsInstance(cred["confidence"], str)
        self.assertNotIn("%", cred["confidence"])
        self.assertTrue(str(cred["confidence_reason"]).strip())
        self.assertNotIn("%", cred["confidence_reason"])
        self.assertEqual(cred["confidence"], CONFIDENCE_BY_LEVEL[cred["evidence_level"]])
        self.assertEqual(cred["confidence"], CONFIDENCE_BY_LEVEL[cred["evidence_level"]])
        self.assertTrue(cred["evidence_label"] in ("教材", "自建图库", "规则", "模型推测", "暂无来源"))
        self.assertIsInstance(cred["sources"], list)
        self.assertTrue(cred["sources"], "sources must be non-empty")
        self.assertIsInstance(cred["unverified_claims"], list)
        self.assertIsInstance(cred["flags"], list)
        self.assertIsInstance(cred["limitations"], list)
        self.assertTrue(cred["limitations"], "limitations must be non-empty")
        for s in cred["sources"]:
            self.assertSourceValid(s)
        # §3.2 聚合规则
        self.assertEqual(cred["evidence_level"], _aggregate(cred["sources"]))
        # flags 去重、小写 snake_case
        self.assertEqual(len(cred["flags"]), len(set(cred["flags"])))
        for f in cred["flags"]:
            self.assertRegex(f, r"^[a-z][a-z0-9_]*$")

    # ── AC-09 ────────────────────────────────────────────────────────
    def test_01_by_ids_llm_selected_is_unverified(self):
        items = mechanism_lib.by_ids(["nitration"])
        self.assertEqual(len(items), 1)
        it = items[0]
        self.assertEqual(it["id"], "nitration")
        self.assertEqual(it["match_source"], "llm_selected")
        self.assertEqual(it["confidence"], "未复核")
        self.assertIsNone(it["score"])
        self.assertNotEqual(it["confidence"], "高")
        # 不存在的 id 仍返回空
        self.assertEqual(mechanism_lib.by_ids(["no_such_mechanism_id"]), [])
        # index_source 只来自真实条目（title 逐字、locator 可回查 index）
        src = mechanism_lib.index_source("nitration")
        self.assertEqual(src["source_type"], "mechanism_library")
        self.assertEqual(src["title"], self.index["nitration"]["title"])
        self.assertEqual(src["locator"], "mechanism_library/index.json#items[id=nitration]")
        self.assertEqual(mechanism_lib.index_source("no_such_mechanism_id"), None)

    # ── AC-01~05, 26 ────────────────────────────────────────────────
    def test_02_local_match_route_has_real_source(self):
        # 直接 _match_parsed（§10.4 fixture）
        direct = svc._match_parsed([_local_step()])
        self.assertTrue(direct["ok"])
        self.assertCredShape(direct["credibility"])
        self.assertEqual(direct["credibility"]["evidence_level"], "mechanism_library")
        self.assertEqual(direct["credibility"]["confidence"], "中")
        self.assertIn("library_no_primary_source", direct["credibility"]["flags"])
        m0 = direct["steps"][0]["mechanisms"][0]
        self.assertEqual(m0["id"], "nitration")
        self.assertEqual(m0["score"], 12)
        self.assertEqual(m0["confidence"], "中")
        self.assertEqual(m0["match_source"], "local_rule")
        self.assertEqual(direct["steps"][0]["mechanisms"][0]["match_source"], "local_rule")
        lib_sources = [s for s in direct["credibility"]["sources"] if s["source_type"] == "mechanism_library"]
        self.assertEqual([s["title"] for s in lib_sources], [self.index["nitration"]["title"]])
        self.assertEqual(direct["credibility"]["unverified_claims"], [])

        # REST：/api/mechanism/match-route（SMILES 路线，不调用 LLM）
        resp = self.client.post("/api/mechanism/match-route", json={"text": "c1ccccc1>>O=[N+]([O-])c1ccccc1"})
        self.assertEqual(resp.status_code, 200)
        d = resp.json()
        self.assertTrue(d["ok"])
        self.assertCredShape(d["credibility"])
        self.assertEqual(d["credibility"]["evidence_level"], "mechanism_library")
        self.assertEqual(d["steps"][0]["reaction_type"], "芳香硝化")
        self.assertIn("library_no_primary_source", d["credibility"]["flags"])
        # 旧字段兼容
        for k in ("ok", "steps", "cached", "elapsed_ms", "credibility"):
            self.assertIn(k, d)
        for k in ("index", "from", "to", "from_smiles", "to_smiles",
                  "reaction_type", "keywords", "mechanisms"):
            self.assertIn(k, d["steps"][0])
        for k in ("id", "title", "url", "group", "score", "confidence", "match_source"):
            self.assertIn(k, d["steps"][0]["mechanisms"][0])
        # 本地命中来源 id 与 mechanisms[].id 一致
        src_ids = [s["locator"] for s in d["credibility"]["sources"] if s["source_type"] == "mechanism_library"]
        self.assertIn("mechanism_library/index.json#items[id=nitration]", src_ids)
        self.assertNotIn("textbook", {s["source_type"] for s in d["credibility"]["sources"]})

    # ── AC-06, 07 ───────────────────────────────────────────────────
    def test_03_no_match_is_missing_and_neutral(self):
        r = svc._match_parsed([_no_match_step()])
        self.assertTrue(r["ok"])
        self.assertEqual(r["steps"][0]["mechanisms"], [])
        cred = r["credibility"]
        self.assertCredShape(cred)
        self.assertEqual(cred["evidence_level"], "missing")
        self.assertEqual(cred["confidence"], "未评级")
        self.assertEqual(len(cred["sources"]), 1)
        self.assertEqual(cred["sources"][0]["source_type"], "missing")
        self.assertEqual(cred["sources"][0]["title"], "暂无来源")
        self.assertEqual(cred["sources"][0]["locator"], "")
        self.assertIn("no_match", cred["flags"])
        self.assertIn("no_source", cred["flags"])
        blob = json.dumps(r, ensure_ascii=False)
        self.assertNotIn("机理库里没有对应", blob)
        self.assertTrue("暂无匹配结果" in blob or "未匹配到机理图" in blob)

        # REST 无匹配（SMILES 路线）：同样 missing，不硬配
        resp = self.client.post("/api/mechanism/match-route", json={"text": "C1CO1>>OCCO"})
        d = resp.json()
        self.assertTrue(d["ok"])
        self.assertEqual(d["steps"][0]["mechanisms"], [])
        self.assertEqual(d["credibility"]["evidence_level"], "missing")
        self.assertIn("no_match", d["credibility"]["flags"])
        self.assertNotIn("机理库里没有对应", json.dumps(d, ensure_ascii=False))

    def test_04_partial_match(self):
        r = svc._match_parsed([_local_step(), _no_match_step()])
        self.assertTrue(r["ok"])
        self.assertEqual(len(r["steps"]), 2)
        self.assertEqual(r["steps"][0]["mechanisms"][0]["id"], "nitration")
        self.assertEqual(r["steps"][1]["mechanisms"], [])
        cred = r["credibility"]
        self.assertCredShape(cred)
        self.assertIn("partial_match", cred["flags"])
        self.assertNotIn("no_match", cred["flags"])
        self.assertIn("no_source", cred["flags"])
        types = [s["source_type"] for s in cred["sources"]]
        self.assertIn("mechanism_library", types)
        self.assertIn("missing", types)
        self.assertEqual(cred["evidence_level"], "mechanism_library")
        self.assertEqual(cred["confidence"], "中")
        joined = " ".join(cred["limitations"]) + " " + " ".join(cred["unverified_claims"])
        self.assertTrue(("1/2 步" in joined) or ("部分步骤暂无匹配" in joined), joined)
        self.assertIn("第 2 步", " ".join(cred["unverified_claims"]))

    # ── AC-11, 13 ───────────────────────────────────────────────────
    def test_05_llm_parsed_route_marks_llm_inference(self):
        parsed = [{
            "substrate_name": "苯", "product_name": "硝基苯",
            "substrate_smiles": "c1ccccc1", "product_smiles": "O=[N+]([O-])c1ccccc1",
            "reaction_type": "硝化", "mechanism_keywords": ["亲电芳香取代", "硝鎓离子"],
            "mechanism_ids": ["nitration"],
        }]
        fake = lambda *a, **k: {"steps": parsed}
        with mock.patch.object(llm_client, "chat_json", side_effect=fake) as patched:
            d = self.client.post("/api/mechanism/match-route", json={"text": "苯 → 硝基苯"}).json()
        self.assertGreaterEqual(patched.call_count, 1)
        self.assertTrue(d["ok"])
        cred = d["credibility"]
        self.assertCredShape(cred)
        self.assertEqual(cred["evidence_level"], "llm_inference")
        self.assertEqual(cred["confidence"], "低")
        for f in ("llm_parsed_route", "llm_selected_mechanism", "library_no_primary_source"):
            self.assertIn(f, cred["flags"])
        llm_sources = [s for s in cred["sources"] if s["source_type"] == "llm_inference"]
        self.assertTrue(llm_sources)
        self.assertIn("llm:_llm_parse", [s["locator"] for s in llm_sources])
        self.assertIn("llm:_ai_mechanism_analysis.mechanism_ids", [s["locator"] for s in llm_sources])
        m = d["steps"][0]["mechanisms"][0]
        self.assertEqual(m["id"], "nitration")
        self.assertEqual(m["match_source"], "llm_selected")
        self.assertEqual(m["confidence"], "未复核")
        self.assertIsNone(m["score"])
        claims = " ".join(cred["unverified_claims"])
        self.assertIn("未经核对", claims)
        self.assertTrue("SMILES" in claims and "名称" in claims)
        self.assertIn("原子守恒", " ".join(cred["limitations"]))
        self.assertEqual(cred["evidence_label"], "模型推测")

    def test_06_llm_empty_ids_falls_back_to_local(self):
        # LLM 解析了路线但 mechanism_ids 留空 → 本地回退（audit F02, SHOULD）
        parsed = [{
            "substrate_name": "硝基苯", "product_name": "苯胺",
            "substrate_smiles": "O=[N+]([O-])c1ccccc1", "product_smiles": "Nc1ccccc1",
            "reaction_type": "硝基还原", "mechanism_keywords": [], "mechanism_ids": [],
        }]
        with mock.patch.object(llm_client, "chat_json", return_value={"steps": parsed}):
            d = self.client.post("/api/mechanism/match-route", json={"text": "硝基苯 → 苯胺"}).json()
        self.assertTrue(d["ok"])
        mechs = d["steps"][0]["mechanisms"]
        self.assertTrue(mechs, "local fallback should find nitro_reduction")
        self.assertEqual(mechs[0]["id"], "nitro_reduction")
        self.assertEqual(mechs[0]["match_source"], "local_fallback")
        self.assertNotEqual(mechs[0]["confidence"], "未复核")
        self.assertIsInstance(mechs[0]["score"], int)
        self.assertIn("local_fallback", d["credibility"]["flags"])
        self.assertEqual(d["credibility"]["evidence_level"], "llm_inference")
        self.assertCredShape(d["credibility"])

    # ── AC-10, 12, 13, 17 ───────────────────────────────────────────
    @staticmethod
    def _quick_mock(calls=None, bad_smiles=False):
        def fake(system, user, **kwargs):
            if "请逐步判断每一步的真实反应机理" in user:
                if calls is not None:
                    calls["analysis"] = calls.get("analysis", 0) + 1
                return {"steps": [{
                    "index": 1, "reaction_type": "硝化",
                    "mechanism_keywords": ["亲电芳香取代", "硝鎓离子"],
                    "mechanism_ids": ["nitration"],
                }]}
            if calls is not None:
                calls["design"] = calls.get("design", 0) + 1
            return {"steps": [{
                "from": "苯", "to": "硝基苯",
                "from_smiles": "c1ccccc1",
                "to_smiles": "NOT_A_SMILES(((" if bad_smiles else "O=[N+]([O-])c1ccccc1",
                "conditions": "浓HNO3/浓H2SO4，50–60℃",
                "reaction_type": "硝化",
            }]}
        return fake

    def test_07_quick_design_unverified_and_safety(self):
        calls = {}
        with mock.patch.object(llm_client, "chat_json", side_effect=self._quick_mock(calls)):
            resp = self.client.post("/api/mechanism/quick-design", json={"text": "苯 → 硝基苯"})
            self.assertEqual(resp.status_code, 200)
            d = resp.json()
            self.assertTrue(d["ok"], d.get("error"))
            self.assertCredShape(d["credibility"])
            cred = d["credibility"]
            self.assertEqual(cred["evidence_level"], "llm_inference")
            self.assertEqual(cred["confidence"], "低")
            for f in ("llm_designed_route", "unverified_route", "llm_selected_mechanism",
                      "smiles_unverified", "llm_generated_conditions", "not_sop",
                      "no_safety_screening", "library_no_primary_source"):
                self.assertIn(f, cred["flags"])
            self.assertTrue(cred["unverified_claims"])
            self.assertIn("SMILES", " ".join(cred["unverified_claims"]))
            claims_blob = " ".join(cred["unverified_claims"])
            self.assertTrue(
                ("未经核对" in claims_blob) or ("未核对" in claims_blob) or ("未复核" in claims_blob),
                claims_blob,
            )
            locators = [s["locator"] for s in cred["sources"]]
            self.assertIn("llm:quick_design.route_design", locators)
            self.assertIn("llm:quick_design.conditions", locators)
            self.assertIn("llm:_ai_mechanism_analysis.mechanism_ids", locators)
            self.assertIn("mechanism_library/index.json#items[id=nitration]", locators)
            _safety_notice_ok(self, d.get("safety_notice"))
            # 旧字段兼容
            for k in ("ok", "steps", "route_text", "source", "cached", "safety_notice", "credibility"):
                self.assertIn(k, d)
            step = d["steps"][0]
            for k in ("index", "from", "to", "from_smiles", "to_smiles", "drawable",
                      "reaction_type", "conditions", "keywords", "mechanisms"):
                self.assertIn(k, step)
            self.assertIs(step["drawable"], True)
            self.assertEqual(step["conditions"], "浓HNO3/浓H2SO4，50–60℃")
            m = step["mechanisms"][0]
            self.assertEqual(m["match_source"], "llm_selected")
            self.assertEqual(m["confidence"], "未复核")
            self.assertIsNone(m["score"])
            self.assertEqual(m["id"], "nitration")

            # 第二次同输入命中缓存：cached=True 且字段完整，不再调用 LLM
            calls_before = dict(calls)
            d2 = self.client.post("/api/mechanism/quick-design", json={"text": "苯 → 硝基苯"}).json()
            self.assertTrue(d2.get("cached"))
            self.assertCredShape(d2["credibility"])
            _safety_notice_ok(self, d2.get("safety_notice"))
            self.assertEqual(calls, calls_before, "cache hit must not call llm")

    def test_08_quick_design_invalid_smiles(self):
        with mock.patch.object(llm_client, "chat_json", side_effect=self._quick_mock(bad_smiles=True)):
            d = self.client.post("/api/mechanism/quick-design", json={"text": "坏 smiles 测试"}).json()
        self.assertTrue(d["ok"])
        step = d["steps"][0]
        self.assertIs(step["drawable"], False)
        self.assertIn("smiles_parse_failed", d["credibility"]["flags"])
        self.assertIn("RDKit", " ".join(d["credibility"]["unverified_claims"]))
        self.assertCredShape(d["credibility"])
        self.assertIn("smiles_unverified", d["credibility"]["flags"])

        # _match_parsed：非法 SMILES 不得作为普通 ok 步骤原样输出
        bad = svc._match_parsed([{
            "substrate_name": "苯", "product_name": "硝基苯",
            "substrate_smiles": "c1ccccc1", "product_smiles": "NOT_A_SMILES(((",
            "reaction_type": "芳香硝化",
        }])
        self.assertFalse(bad["ok"])
        self.assertIn("smiles_parse_failed", bad.get("flags", []))
        self.assertNotIn("steps", bad)
        # 混合：非法步骤被剔除，其余步骤正常，并带 smiles_parse_failed
        mixed = svc._match_parsed([
            {"substrate_name": "苯", "product_name": "硝基苯",
             "substrate_smiles": "c1ccccc1", "product_smiles": "NOT_A_SMILES(((",
             "reaction_type": "芳香硝化"},
            _local_step(),
        ])
        self.assertTrue(mixed["ok"])
        self.assertEqual(len(mixed["steps"]), 1)
        self.assertEqual(mixed["steps"][0]["mechanisms"][0]["id"], "nitration")
        self.assertIn("smiles_parse_failed", mixed["credibility"]["flags"])
        self.assertIn("RDKit", " ".join(mixed["credibility"]["unverified_claims"]))

    # ── AC-14~16, 18 ────────────────────────────────────────────────
    def _conditions(self, steps):
        resp = self.client.post("/api/mechanism/conditions", json={"steps": steps})
        self.assertEqual(resp.status_code, 200)
        return resp.json()

    def test_09_conditions_safety_notice_and_rule_credibility(self):
        d = self._conditions(svc._match_parsed([_local_step()])["steps"])
        self.assertTrue(d["ok"], d.get("error"))
        _safety_notice_ok(self, d.get("safety_notice"))
        cred = d["credibility"]
        self.assertCredShape(cred)
        self.assertEqual(cred["evidence_level"], "rule")
        self.assertEqual(cred["evidence_label"], "规则")
        self.assertEqual(cred["confidence"], "低")
        for f in ("rule_only", "not_sop", "no_safety_screening"):
            self.assertIn(f, cred["flags"])
        self.assertNotIn("input_conditions_unverified", cred["flags"])
        self.assertTrue(cred["unverified_claims"])
        self.assertRegex(" ".join(cred["unverified_claims"]), "规则模板|经验模板")
        self.assertTrue("未经实验验证" in " ".join(cred["unverified_claims"]))
        lim = " ".join(cred["limitations"])
        self.assertGreaterEqual(len(cred["limitations"]), 2)
        self.assertGreaterEqual(
            sum(1 for k in ("不预测产率", "未做试剂危害筛查", "不是实验操作方案") if k in lim), 2, lim
        )
        self.assertTrue(any(s["source_type"] == "rule" for s in cred["sources"]))
        # 旧字段兼容
        for k in ("ok", "design", "safety_notice", "credibility"):
            self.assertIn(k, d)
        self.assertIn("note", d["design"])
        self.assertTrue(d["design"]["routes"])
        self.assertIn("steps", d["design"]["routes"][0])
        # 安全提示不是可执行 SOP：SOP 前有否定
        self.assertRegex(d["safety_notice"], r"不是[^。]*SOP|非[^。]*SOP")
        # 新增文案不得把规则条件叫「推荐试剂 / 标准条件 / 文献值 / 可直接操作」
        cred_blob = json.dumps(cred, ensure_ascii=False) + d["safety_notice"]
        for banned in ("推荐试剂", "推荐溶剂", "标准条件", "已做安全筛查"):
            self.assertNotIn(banned, cred_blob)
        self.assertIn("不是可直接照做", cred_blob)

    def test_10_conditions_input_conditions_unverified(self):
        step = dict(svc._match_parsed([_local_step()])["steps"][0])
        step["conditions"] = "浓HNO3/浓H2SO4，50–60℃"
        d = self._conditions([step])
        self.assertTrue(d["ok"], d.get("error"))
        cred = d["credibility"]
        self.assertCredShape(cred)
        self.assertEqual(cred["evidence_level"], "rule")
        self.assertEqual(cred["confidence"], "低")
        self.assertIn("input_conditions_unverified", cred["flags"])
        self.assertTrue(
            ("未经核对" in " ".join(cred["unverified_claims"]))
            or ("未核对" in " ".join(cred["unverified_claims"]))
        )
        self.assertIn("conditions", " ".join(cred["unverified_claims"]))
        # 顺手修复：字符串 conditions 不再被逐字符拆开
        row = d["design"]["routes"][0]["steps"][0]
        self.assertEqual(row["conditions"], "浓HNO3/浓H2SO4，50–60°C")
        self.assertNotIn("；H；", row["conditions"])
        self.assertEqual(row["temperature"], "50 ~ 60 °C")
        # 旧字段仍在
        self.assertIn("note", d["design"])

    # ── AC-27 ───────────────────────────────────────────────────────
    def test_11_cache_and_legacy_cache_recompute(self):
        route = "c1ccccc1>>O=[N+]([O-])c1ccccc1"
        d1 = self.client.post("/api/mechanism/match-route", json={"text": route}).json()
        self.assertFalse(d1.get("cached"))
        self.assertCredShape(d1["credibility"])
        d2 = self.client.post("/api/mechanism/match-route", json={"text": route}).json()
        self.assertTrue(d2.get("cached"))
        self.assertCredShape(d2["credibility"])
        self.assertEqual(d2["credibility"]["evidence_level"], "mechanism_library")

        # 手工写入一条没有 credibility 的旧缓存 → 必须忽略并重算
        match_cache.clear()
        match_cache._MEM.clear()
        old = {"ok": True, "steps": [{"index": 1, "from": "old", "to": "old",
                                       "from_smiles": "C1CO1", "to_smiles": "OCCO",
                                       "reaction_type": "", "keywords": [], "mechanisms": []}],
               "cached": False}
        match_cache.put(route, old)
        match_cache._MEM.clear()
        d3 = self.client.post("/api/mechanism/match-route", json={"text": route}).json()
        self.assertTrue(d3["ok"])
        self.assertIn("credibility", d3, "legacy cache without credibility must not be returned")
        self.assertCredShape(d3["credibility"])
        self.assertNotEqual(d3["steps"][0]["from"], "old")
        self.assertFalse(d3.get("cached"))
        # 重算后的结果已写回缓存
        d4 = self.client.post("/api/mechanism/match-route", json={"text": route}).json()
        self.assertTrue(d4.get("cached"))
        self.assertCredShape(d4["credibility"])

    def test_12_legacy_quick_design_cache_recompute(self):
        text = "旧缓存快速设计测试"
        match_cache.put("quick-design||" + text, {"ok": True, "steps": [], "route_text": "",
                                                   "source": "AI 快速设计", "cached": False})
        match_cache._MEM.clear()
        calls = {}
        with mock.patch.object(llm_client, "chat_json", side_effect=self._quick_mock(calls)):
            d = self.client.post("/api/mechanism/quick-design", json={"text": text}).json()
        self.assertTrue(d["ok"], d.get("error"))
        self.assertFalse(d.get("cached"))
        self.assertCredShape(d["credibility"])
        _safety_notice_ok(self, d.get("safety_notice"))
        self.assertTrue(calls.get("design", 0) >= 1, "legacy cache should be ignored and recomputed")

    # ── SHOULD: follow-up / complete ────────────────────────────────
    def test_13_follow_up_credibility(self):
        with mock.patch.object(llm_client, "chat", return_value="这是 AI 生成的解释。") as patched:
            d = self.client.post("/api/mechanism/follow-up", json={
                "question": "第 1 步为什么是亲电取代？",
                "route_text": "苯 → 硝基苯",
                "steps": svc._match_parsed([_local_step()])["steps"],
                "history": [],
            }).json()
        self.assertTrue(d["ok"], d.get("error"))
        self.assertGreaterEqual(patched.call_count, 1)
        self.assertEqual(d["answer"], "这是 AI 生成的解释。")
        cred = d["credibility"]
        self.assertCredShape(cred)
        self.assertEqual(cred["evidence_level"], "llm_inference")
        self.assertIn("llm_generated_answer", cred["flags"])
        self.assertIn("llm:answer_follow_up", [s["locator"] for s in cred["sources"]])

    def test_14_complete_route_llm_source_helper(self):
        local = svc._match_parsed([_local_step()])
        self.assertEqual(local["credibility"]["evidence_level"], "mechanism_library")
        out = svc.add_llm_route_source(local)
        cred = out["credibility"]
        self.assertCredShape(cred)
        self.assertEqual(cred["evidence_level"], "llm_inference")
        self.assertEqual(cred["confidence"], "低")
        self.assertIn("unverified_route", cred["flags"])
        self.assertIn("llm:complete_route", [s["locator"] for s in cred["sources"]])
        # 不改原对象
        self.assertEqual(local["credibility"]["evidence_level"], "mechanism_library")

    # ── AC-19~25 前端静态验收 ──────────────────────────────────────
    def test_15_frontend_static_acceptance(self):
        html = self.html
        # AC-19 常驻声明在静态 DOM 中（script 之前），含三词
        m = re.search(r'<div id="credibility-disclaimer"[^>]*>(.*?)</div>', html, re.S)
        self.assertIsNotNone(m, "static disclaimer element missing")
        banner = m.group(1)
        for word in ("未经实验验证", "教师审核", "不构成实验操作方案"):
            self.assertIn(word, banner)
        self.assertLess(html.index('id="credibility-disclaimer"'), html.index("<script>"))

        # AC-20 结果渲染使用响应字段
        for tok in ("credibility", "evidence_level", "unverified_claims", "limitations",
                    "cred-panel", "cred-badge", "cred-conf", "cred-sources", "cred-unverified",
                    "cred-limitations", "cred-flags", "evidence_label"):
            self.assertIn(tok, html, "frontend missing %s" % tok)
        self.assertIn("function render(steps, container, routeText, credibility", html)
        for call in ("render(d.steps,bubble,d.route_text||text,d.credibility,d.safety_notice)",
                     "render(d.steps,bubble,text,d.credibility)",
                     "render(d.steps,bubble,d.route_text||text,d.credibility)"):
            self.assertIn(call, html)

        # AC-21 机理卡 match_source 语境
        self.assertIn("match_source", html)
        self.assertIn("mech-source-chip", html)
        self.assertIn("未复核", html)
        self.assertIn("本地匹配", html)
        self.assertIn("AI 自选", html)
        self.assertIn("非概率", html)
        self.assertNotIn("置信度", html)

        # AC-22 conditions 安全提示在表之前，标题体现规则建议
        self.assertIn("d.safety_notice", html)
        self.assertIn('class="safety-notice" role="note"', html)
        self.assertIn("实验条件参数表（规则建议 · 待教师确认）", html)
        self.assertIn("SAFETY_NOTICE_FALLBACK", html)
        idx_notice = html.find('<div class="safety-notice" role="note">${esc(notice)}</div>')
        idx_table = html.find('<div class="design-table-wrap">', idx_notice)
        self.assertGreater(idx_notice, 0)
        self.assertGreater(idx_table, idx_notice)

        # AC-24 未匹配/部分匹配文案
        self.assertNotIn("机理库里没有对应", html)
        self.assertIn("暂无匹配结果", html)
        self.assertIn("部分步骤暂无匹配", html)

        # AC-23 旧记录降级、既有交互 ID、localStorage 保存 credibility
        for id_ in ('id="route"', 'id="go"', 'id="complete"', 'id="chat-log"'):
            self.assertIn(id_, html)
        self.assertIn("旧记录或旧版响应", html)
        self.assertIn("credibility:credibility||null", html)

        # AC-25 追问气泡标记
        self.assertIn("ai-unverified", html)
        self.assertIn("AI 生成 · 待核对", html)

        # JS 语法：node --check（Node 不可用时跳过）
        scripts = re.findall(r"<script(?:\s[^>]*)?>(.*?)</script>", html, re.S)
        self.assertTrue(any(script.strip() for script in scripts))
        self.assertIn('src="/static/reaction_scheme.js"', html)
        node = shutil.which("node")
        if node:
            tmp_js = Path(self._tmp) / "inline.js"
            tmp_js.write_text("\n;\n".join(scripts), encoding="utf-8")
            for path in (tmp_js, HTML_FILE.parent / "reaction_scheme.js"):
                r = subprocess.run([node, "--check", str(path)], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr[-2000:])

    # ── 所有 fixture 的来源/聚合/禁造断言 ─────────────────────────
    def test_16_all_fixtures_sources_real_and_aggregation(self):
        responses = []
        local = svc._match_parsed([_local_step()])
        responses.append(("local", local))
        responses.append(("no_match", svc._match_parsed([_no_match_step()])))
        responses.append(("partial", svc._match_parsed([_local_step(), _no_match_step()])))
        llm_parsed = svc._match_parsed([{
            "substrate_name": "苯", "product_name": "硝基苯",
            "substrate_smiles": "c1ccccc1", "product_smiles": "O=[N+]([O-])c1ccccc1",
            "reaction_type": "硝化", "mechanism_keywords": [],
            "mechanism_ids": ["nitration"],
        }], llm_parsed=True)
        responses.append(("llm_parsed", llm_parsed))
        with mock.patch.object(llm_client, "chat_json", side_effect=self._quick_mock()):
            responses.append(("quick", svc.quick_design("全部 fixture 快速设计")))
        responses.append(("conditions", self._conditions(local["steps"])))
        with mock.patch.object(llm_client, "chat", return_value="答案"):
            responses.append(("followup", svc.answer_follow_up("为什么？", "苯 → 硝基苯", local["steps"])))

        textbook_total = 0
        for name, d in responses:
            cred = d["credibility"]
            self.assertCredShape(cred)
            textbook_total += sum(1 for s in cred["sources"] if s["source_type"] == "textbook")
            # 没有禁句
            blob = json.dumps(cred, ensure_ascii=False)
            # 「不等于教材结论」是规范示例允许的否定式局限说明，不在此处按禁句处理
            for banned in ("机理库里没有对应", "高置信度", "准确率", "教材指出"):
                self.assertNotIn(banned, blob, (name, banned))
            # flags 词表合法
            allowed = {
                "no_match", "partial_match", "weak_match", "llm_parsed_route", "llm_designed_route",
                "llm_selected_mechanism", "llm_generated_conditions", "llm_generated_answer",
                "unverified_route", "smiles_unverified", "smiles_parse_failed",
                "input_conditions_unverified", "rule_only", "not_sop", "no_safety_screening",
                "library_no_primary_source", "no_source", "local_fallback",
            }
            self.assertTrue(set(cred["flags"]) <= allowed, (name, set(cred["flags"]) - allowed))
        self.assertEqual(textbook_total, 0, "v0.1 fixtures must not fabricate textbook sources")

        # 旧字段兼容：三份核心响应旧键都在
        self.assertEqual(local["steps"][0]["mechanisms"][0]["score"], 12)
        self.assertEqual(local["steps"][0]["mechanisms"][0]["confidence"], "中")
        self.assertIn("design", responses[5][1])
        self.assertIn("note", responses[5][1]["design"])
        quick = responses[4][1]
        for k in ("ok", "steps", "route_text", "source", "cached"):
            self.assertIn(k, quick)
        self.assertEqual(quick["source"], "AI 快速设计")


if __name__ == "__main__":
    unittest.main(verbosity=2)
