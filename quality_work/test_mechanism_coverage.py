"""Exercise the same route and quick-design entry points as the desktop UI."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
RETRO = ROOT / "retro-agent"
sys.path.insert(0, str(RETRO))

from fastapi.testclient import TestClient

import agent_api
import llm_client
import match_cache
import mechanism_lib as library
import mechanism_match_service as service


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.items = json.loads(library.INDEX_FILE.read_text(encoding="utf-8"))["items"]
        self.ids = [item["id"] for item in self.items]

    def test_index_images_and_titles(self):
        self.assertEqual(len(set(self.ids)), len(self.ids))
        self.assertEqual(len({item["no"] for item in self.items}), len(self.ids))
        self.assertEqual(set(self.ids), {i["id"] for i in library.load_items()})
        for item in self.items:
            with self.subTest(card=item["no"]):
                self.assertTrue((library.LIB_DIR / "images" / item["image"]).is_file())
                candidates = library.match_step({"reaction_type": item["title"]})
                chosen = service._prepare_step_items(candidates, item["title"])
                self.assertEqual([x["id"] for x in chosen], [item["id"]])
                self.assertEqual(library.index_source(item["id"])["title"], item["title"])

    def test_catalog_explicit_limit_and_growth(self):
        lines = library.catalog().splitlines()
        self.assertEqual(library.catalog(120).splitlines(), lines[:120])
        self.assertEqual(library.catalog(0), "")
        extra = dict(self.items[-1], id="future_card")
        with patch.object(library, "load_items", return_value=self.items + [extra]):
            self.assertEqual(library.catalog().splitlines()[-1].split("｜")[0], "future_card")

    def test_both_api_prompts_and_source(self):
        parsed = dict(substrate_name="环氧乙烷", product_name="乙二醇",
                      substrate_smiles="C1CO1", product_smiles="OCCO",
                      reaction_type="环氧化物开环", mechanism_keywords=["酸催化"],
                      mechanism_ids=["epoxide_acid_opening"])
        draft = {"from": "环氧乙烷", "to": "乙二醇", "from_smiles": "C1CO1",
                 "to_smiles": "OCCO", "reaction_type": "环氧化物开环", "conditions": "NaOH"}
        analysis = dict(index=1, reaction_type="环氧化物开环", mechanism_keywords=[],
                        mechanism_ids=["epoxide_acid_opening"])
        replies = [{"steps": [x]} for x in (parsed, draft, analysis)]
        with patch.object(match_cache, "get", return_value=None), patch.object(match_cache, "put"), \
                patch.object(llm_client, "chat_json", side_effect=replies) as chat:
            client = TestClient(agent_api.app)
            route = client.post("/api/mechanism/match-route", json={"text": "酸催化环氧乙烷开环"}).json()
            quick = client.post("/api/mechanism/quick-design", json={"text": "设计碱催化开环路线"}).json()
        self.assertEqual(chat.call_count, 3)
        for call in (chat.call_args_list[0], chat.call_args_list[2]):
            header = "机理库目录（id｜标题｜类别｜关键词）："
            prompt = call.args[1].split(header, 1)[1]
            rows = [line.split("｜")[0] for line in prompt.splitlines() if line.count("｜") == 3]
            self.assertEqual(rows, self.ids)
        for result, expected, source in ((route, "epoxide_acid_opening", "llm_selected"),
                                         (quick, "epoxide_base_opening", "local_fallback")):
            self.assertTrue(result["ok"])
            cards = result["steps"][0]["mechanisms"]
            self.assertEqual([(m["id"], m["match_source"]) for m in cards], [(expected, source)])
            self.assertTrue(any(expected in src["locator"] for src in result["credibility"]["sources"]))

    def test_structural_fallback_without_model(self):
        with patch.object(llm_client, "chat_json", side_effect=AssertionError("unexpected model call")) as chat:
            result = service._analyze_route_uncached("CC[O-].[Na+].CCBr>>CCOCC")
            chat.assert_not_called()
        self.assertTrue(result["ok"])
        self.assertEqual([m["id"] for m in result["steps"][0]["mechanisms"]], ["williamson_ether_synthesis"])

    def test_template_and_ambiguous_names(self):
        self.assertIsNone(library.named_card("NaBH4 reduction"))
        for family, numbers in library.FAMILY_TO_MECH.items():
            with self.subTest(family=family):
                self.assertTrue(set(numbers).issubset({i["no"] for i in self.items}))
        with patch.object(library, "families_of", return_value=["curtius_rearrangement"]):
            result = library.match_step({"reaction_template": "test"})
        self.assertEqual(result[0]["id"], "curtius_rearrangement")

    def test_parse_retro_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            routes = [dict(route_rank=n, score=0, reactants=[{"smiles": "CO"}],
                           reaction_template=f"template-{n}") for n in (4, 2, 1, 3)]
            data = {"data": {"retrosynthesis_routes": routes}}
            (Path(tmp) / "retro_result.json").write_text(json.dumps(data), encoding="utf-8")
            result = subprocess.run([sys.executable, "-X", "utf8", str(RETRO / "parse_retro.py")],
                                    cwd=tmp, check=True, capture_output=True, encoding="utf-8")
            self.assertEqual([line.split("template-")[-1].split()[0] for line in result.stdout.splitlines()],
                             ["1", "2", "3"])


if __name__ == "__main__":
    unittest.main()
