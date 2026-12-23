"""OSRA integration tests. No OSRA executable, network, or Windows OCR required."""
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "retro-agent"))
sys.path.insert(0, str(ROOT / "scripts"))
import agent_api
import image_structure as service
import setup_osra

SAMPLE = (Path(__file__).parent / "osra_samples" / "benzene.png").read_bytes()
URL = "/api/mechanism/image-to-structure"


class StructureTest(unittest.TestCase):
    def test_undefined_group_is_edit_only(self):
        from rdkit import Chem
        draft = service.structure_preview("*CC(=O)O")
        self.assertFalse(draft["ok"])
        self.assertNotIn("smiles", draft)
        self.assertIn("R 基", draft["error"])
        mol = Chem.MolFromMolBlock(draft["draft_molblock"])
        self.assertTrue(any(a.GetAtomicNum() == 0 for a in mol.GetAtoms()))

    def test_assist_is_local_opt_in_and_never_inserts_r(self):
        vision = agent_api.molecule_vision
        files = {"file": ("crop.png", SAMPLE, "image/png")}
        origin = "http://127.0.0.1:8383"
        with TestClient(agent_api.app, base_url=origin, client=("127.0.0.1", 55555)) as client, \
             patch.object(service, "image_to_smiles", return_value={"ok": False}), \
             patch.object(vision, "available", return_value=True), \
             patch("molecule_branches.read_chain", return_value=None), \
             patch.object(vision, "_infer", return_value='{"formula":"RCH3","smiles":"*C"}') as model:
            self.assertTrue(client.post(URL, files=files).json()["can_assist"])
            url = URL + "?assist=true"
            self.assertEqual(client.post(url, headers={"Origin": "http://example.org"},
                                         files=files).status_code, 403)
            model.assert_not_called()
            out = client.post(url, headers={"Origin": origin}, files=files).json()
            self.assertFalse(out["ok"])
            self.assertIn("draft_molblock", out)
            self.assertNotIn("smiles", out)
            model.assert_called_once()
            self.assertEqual(model.call_args.args[0].mode, "RGB")

    def test_reject_incomplete_or_multiple_model_readings(self):
        for raw in ('none', '{"formula":"RCOOR","smiles":"*C(=O)OC"}',
                    '{"formula":"RCH3","smiles":"CC"}', '{"formula":"?","smiles":"C"}',
                    '{"formula":"C→C","smiles":"CC"}', '{"formula":"CC","smiles":"C.C"}'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                agent_api.molecule_vision._single(raw)

    def test_editor_round_trip(self):
        from rdkit import Chem
        for smiles in ["c1ccccc1", "F/C=C/F", "O=[N+]([O-])c1ccccc1", "C[C@H](O)C(=O)O"]:
            with self.subTest(smiles=smiles):
                result = service.structure_preview(smiles)
                mol = Chem.MolFromMolBlock(result["molblock"])
                self.assertEqual(Chem.MolToSmiles(mol), result["smiles"])

    def test_arrow_route_design_modes(self):
        import fast_parse
        import types
        from unittest.mock import Mock
        match = agent_api.mechanism_match_service
        self.assertEqual(match.split_steps("CCO→CC=O→CC(=O)O"),
                         [("CCO", "CC=O"), ("CC=O", "CC(=O)O")])
        planner = Mock(return_value={})
        with patch.dict(sys.modules, {"pipeline": types.SimpleNamespace(run_query=planner)}):
            for invalid in ("CCO→", "→CCO", "CCO→CC=O→CC(=O)O"):
                self.assertFalse(agent_api.complete_route(agent_api.CompleteRouteRequest(text=invalid))["ok"])
            planner.assert_not_called()
            agent_api.complete_route(agent_api.CompleteRouteRequest(text="CCO→CC(=O)O"))
            planner.assert_called_once()
            parsed = fast_parse.try_parse(planner.call_args.args[0])
            self.assertEqual(parsed["preferred_reactants"], ["CCO"])
            self.assertEqual(parsed["target_smiles"], "CC(=O)O")
            self.assertEqual(parsed["step_count"], 5)

    def test_raw_scores_not_probabilities(self):
        for token, score in [(b" 2.19675", 2.19675), (b"\t-0.5", -0.5), (b"", None)]:
            self.assertEqual(service._read_output(b"C1=CC=CC=C1" + token + b"\r\n"),
                             ("C1=CC=CC=C1", score))
        for output in [b"", b"\n", b"C nan", b"CCO 1.3 foo", b"CC inf", b"CCO name", b"C\nC"]:
            with self.assertRaises(service.StructureError):
                service._read_output(output)

    def test_parse_preserves_geometry_and_stereo(self):
        for text in ["C[C@H](O)C(=O)O", "F/C=C/F", "F/C=C\\F"]:
            result = service.structure_preview(text)
            self.assertEqual(result["smiles"], text)
            self.assertIn("立体", "".join(result["warnings"]))
            self.assertIn("<svg", result["svg"])
        nitro = service.structure_preview("O=[N+]([O-])c1ccccc1")
        self.assertTrue(nitro["ok"])
        self.assertIn("带电", "".join(nitro["warnings"]))

    def test_no_partial_or_unsupported_parse(self):
        for smiles in ("", "C"*513, "c1ccccc", "C name", "CO\nCC", "C*",
                       "[NH4+]", "C[O-]", "[CH3]", "CC>>CCC", "CO.C", "CC |$A;B$|",
                       "[CH3:1]C", "C=C<svg>", "C1CCCC1.C1CCCC1"):
            with self.subTest(smiles=smiles):
                result = service.structure_preview(smiles)
                self.assertFalse(result["ok"])
                self.assertNotIn("smiles", result)

    def test_alpha_on_white_and_low_quality_hint(self):
        image = Image.new("RGBA", (128, 96), (0, 0, 0, 0))
        image.paste((0, 0, 0, 255), (50, 10, 55, 80))
        img = io.BytesIO()
        image.save(img, "PNG")
        cleaned, quality = service._prepare(img.getvalue())
        self.assertEqual(quality, "low")
        self.assertEqual(cleaned.getpixel((0, 0)), 255)
        self.assertLess(cleaned.getpixel((105, 90)), 8)
        with patch.object(service, "find_osra", return_value=Path("osra")), \
             patch.object(service, "_recognize", return_value=("CO", .5)):
            result = service.image_to_smiles(img.getvalue())
            self.assertIn("清晰", result["warnings"][0])

    def test_invalid_empty_oversize_and_blank(self):
        blank = io.BytesIO()
        Image.new("L", (120, 100), 255).save(blank, "PNG")
        with patch.object(service, "_recognize") as call:
            for data in (b"", b"fake", b"%PDF-1.0", SAMPLE[:80], blank.getvalue(),
                         b"A" * (service.MAX_BYTES + 1)):
                self.assertFalse(service.image_to_smiles(data)["ok"])
            with patch.object(service, "MAX_PIXELS", 100):
                self.assertFalse(service.image_to_smiles(SAMPLE)["ok"])
            call.assert_not_called()

    def test_regions_and_reaction_arrow_before_osra(self):
        samples = Path(__file__).parent / "osra_samples"
        with patch.object(service, "_recognize") as call:
            for name in ("two.png", "reaction.png"):
                data = (samples / name).read_bytes()
                self.assertIn("框选", service.image_to_smiles(data)["error"])
            call.assert_not_called()
        with Image.open(samples / "two.png") as image:
            self.assertTrue(service._has_separated_regions(image.convert("L").transpose(Image.Transpose.ROTATE_90)))
        for name in ("benzene.png", "aspirin.png"):
            self.assertEqual(service._prepare((samples / name).read_bytes())[1], "ok")

    def test_missing_and_busy(self):
        with patch.dict(os.environ, {"ORGCHEMBUDDY_OSRA": str(ROOT / "missing-binary")}):
            self.assertIn("setup_osra.cmd", service.image_to_smiles(SAMPLE)["error"])
        with service._SLOTS, service._SLOTS:
            self.assertIn("忙", service.image_to_smiles(SAMPLE)["error"])

    def test_temp_and_config_cleanup_including_timeout(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            for name in ("magic.mgk", "spelling.txt", "superatom.txt"):
                (folder / name).write_text("test")
            seen = []
            def run(args, **kwargs):
                work = kwargs["cwd"]
                seen.append(work)
                self.assertNotIn("shell", kwargs)
                self.assertEqual(args[1:], ["-l", "spelling.txt", "-a", "superatom.txt",
                                            "-f", "smi", "-p", "input.png"])
                self.assertEqual(kwargs["env"]["MAGICK_CONFIGURE_PATH"], ".")
                self.assertEqual((work / "magic.mgk").read_text(), "test")
                self.assertTrue((work / "spelling.txt").exists())
                with Image.open(work / args[-1]) as image:
                    self.assertEqual((image.mode, image.format), ("L", "PNG"))
                if len(seen) == 1:
                    raise subprocess.TimeoutExpired(args, kwargs["timeout"])
                return subprocess.CompletedProcess(args, 0, stdout=b"C1=CC=CC=C1 0.257331\n")
            with patch.object(service, "find_osra", return_value=folder / "osra.exe"), \
                 patch.object(service.subprocess, "run", side_effect=run):
                self.assertIn("超时", service.image_to_smiles(SAMPLE)["error"])
                self.assertEqual(service.image_to_smiles(SAMPLE)["smiles"], "c1ccccc1")
            self.assertEqual(len(set(seen)), 2)
            self.assertTrue(all(not p.exists() for p in seen))

    def test_cli_failures_return_no_guess(self):
        with patch.object(service, "find_osra", return_value=Path("osra")):
            for code, data in [(1, b"CCO"), (0, b"CCO 1\nCC 2"), (0, b""), (0, b"*C 1")]:
                with patch.object(service.subprocess, "run",
                                  return_value=subprocess.CompletedProcess([], code, stdout=data)):
                    result = service.image_to_smiles(SAMPLE)
                    self.assertFalse(result["ok"])
                    self.assertNotIn("smiles", result)

    def test_upload_and_manual_review_are_separate_from_ocr(self):
        with TestClient(agent_api.app) as client, \
             patch.object(service, "find_osra", return_value=Path("osra")), \
             patch.object(service, "_recognize", return_value=("C1=CC=CC=C1", 1.7)) as call, \
             patch.object(agent_api.mechanism_match_service, "extract_image_text", return_value="苯") as ocr:
            files = {"file": ("photo.jpg", SAMPLE, "image/jpeg")}
            data = client.post(URL, files=files).json()
            self.assertEqual(data["smiles"], "c1ccccc1")
            self.assertEqual(data["confidence"], 1.7)
            self.assertEqual(data["model"], "osra")
            self.assertEqual(data["image_quality"], "ok")
            self.assertIn("svg", data)
            ocr.assert_not_called()
            for smiles, ok in [("C1CCCCC1", True), ("CC.O", False)]:
                out = client.post("/api/mechanism/structure-preview", json={"smiles": smiles}).json()
                self.assertEqual(out["ok"], ok)
            out = client.post("/api/mechanism/extract", files=files).json()
            self.assertEqual(out["text"], "苯")
            ocr.assert_called_once()
            call.assert_called_once()

    def test_installer_rejects_unverified_payload_and_existing_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            with self.assertRaises(ValueError):
                setup_osra.unpack(b"bad", folder)
            self.assertEqual(list(folder.iterdir()), [])
            target = folder / "runtime" / "osra"
            target.mkdir(parents=True)
            (target / "existing").write_text("keep")
            with self.assertRaises(ValueError):
                setup_osra.prepare(folder)
            self.assertEqual((target / "existing").read_text(), "keep")
