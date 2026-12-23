"""Dictionary integrity, textbook structures and offline visual recognition tests."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from rdkit import Chem

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "retro-agent"))
from chemical_abbreviations import ENTRIES, lookup, terminal
from condensed_formula import parse_formula
import image_structure
import molecule_branches as branches


class GlossaryTest(unittest.TestCase):
    def test_glossary_pages(self):
        expected = {
            299: "Ac acac AIBN Alloc Am p-An aq Ar Ar B 9-BBN BHT Boc Bn",
            300: "Bs i-Bu n-Bu s-Bu t-Bu Bz cat. Cbz CDI Cp Cy d DABCO DBN DBU DCC DCE",
            301: "DCM DDQ DEAD DIBAL DIPEA DMAD DMAc DMAP DME DMF DMFDMA DMPU DMSO DPA",
            302: "E+ Et h HFIP HMDS HMPA imid KHMDS LA LAH LDA LHMDS LiTMP m-CPBA m-DCB Me MEM",
            303: "Ms MS MW NaHMDS NBS NMO NMP NMR PEG Ph Phth PMB PNB Pr i-Pr py rt rac",
            304: "SEM TBAF TBDMS TBDPS Tf TFA TFAA THF TIPS TMS Tol Tr Ts VSEPR",
        }
        for page, tokens in expected.items():
            self.assertEqual([e.token for e in ENTRIES if e.page == page], tokens.split())

    def test_all_entries(self):
        for e in ENTRIES:
            with self.subTest(token=e.token):
                self.assertTrue(e.en and e.zh and e.kind)
                for spelling in (e.token, *e.aliases):
                    self.assertIn(e, lookup(spelling))
                    if spelling not in ("Ar", "DCE"):
                        self.assertEqual(len(lookup(spelling)), 1)
                count = {"group": 1, "placeholder": 1, "bridge": 2}.get(e.kind, 0)
                if count:
                    self.assertTrue(e.smiles and e.example and e.side in ("left", "right", "both"))
                if not e.smiles:
                    continue
                mol = Chem.MolFromSmiles(e.smiles)
                self.assertIsNotNone(mol)
                ports = [a for a in mol.GetAtoms() if a.GetAtomMapNum()]
                self.assertEqual(sorted(a.GetAtomMapNum() for a in ports), list(range(1, count + 1)))
                for port in ports:
                    self.assertEqual((port.GetAtomicNum(), port.GetDegree()), (0, 1))
                    self.assertEqual(port.GetBonds()[0].GetBondType(), Chem.BondType.SINGLE)
                if count == 1:
                    self.assertTrue(parse_formula(e.example))

    def test_senses(self):
        self.assertEqual({e.zh for e in lookup("Ar")}, {"芳基", "氩气"})
        self.assertEqual({e.smiles for e in lookup("DCE")}, {"CC(Cl)Cl", "ClCCCl"})
        self.assertEqual(lookup("DMF")[0].smiles, "CN(C)C=O")
        self.assertEqual(lookup("DMA")[0].smiles, "CC(=O)N(C)C")
        self.assertEqual(lookup("DMAD")[0].smiles, "COC(=O)C#CC(=O)OC")
        self.assertEqual(lookup("Ms")[0].kind, "group")
        self.assertEqual(lookup("MS")[0].kind, "material")
        self.assertEqual(lookup("cbz"), lookup("Cbz"))
        self.assertEqual(lookup("i‑pr"), lookup("i-Pr"))
        self.assertEqual(lookup("R′"), lookup("R'"))
        for symbol in ("Ar", "MS", "Phth", "DCE", "NBS", "h", "rt", "DBU", "?", "DMF", "R′"):
            with self.subTest(symbol=symbol), self.assertRaises(ValueError):
                terminal(symbol, "right")

    def test_examples(self):
        for expected, examples in [
            ("CCO", ["EtOH", "CH₃CH₂OH", "HOEt", "C2H5OH"]),
            ("O=Cc1ccccc1", ["PhCHO", "OHCPh"]),
            ("O=CCc1ccccc1", ["BnCHO"]),
            ("O=C(Cl)c1ccccc1", ["BzCl"]),
            ("CCOC(C)=O", ["CH3COOEt", "EtOOCCH3", "EtOAc", "AcOEt"]),
            ("CC(C)(C)O", ["(CH₃)₃COH", "t-BuOH"]),
            ("CC(C)O", ["CH3CH(OH)CH3", "i-PrOH"]),
            ("CC(C)CO", ["i-BuOH"]),
            ("CC(O)CC", ["s-BuOH"]),
            ("CCCCO", ["n-BuOH"]),
            ("C[Si](C)(C)Cl", ["TMSCl"]),
            ("O=[N+]([O-])c1ccccc1", ["PhNO₂", "O₂NPh"]),
            ("*C(C(=O)OCC)C(=O)OCC", ["RCH(COOC₂H₅)₂", "RCH（COOEt）2"]),
            ("*OC(=O)C(*)C(=O)O*", ["RO–C(=O)–CH(R)–C(=O)–OR"]),
            ("O=C(O)C(*)C(*)C(=O)O", ["HOOCCH(R)CH(R)COOH"]),
            ("[1*]C(=O)O[2*]", ["R₁COOR₂"]),
        ]:
            for text in examples:
                with self.subTest(text=text):
                    smiles = parse_formula(text)
                    self.assertEqual(smiles, Chem.MolToSmiles(Chem.MolFromSmiles(expected)))
                    result = image_structure.structure_preview(smiles)
                    self.assertEqual(result["ok"], "*" not in smiles)
                    if "*" in smiles:
                        self.assertIn("draft_molblock", result)

    def test_refuse_unclear_or_invalid_input(self):
        for text in ("", "C4H10O", "RCH(COOEt", "ArOH", "EtMS", "OHMe", "MeHO",
                     "RCH(C(XX?,t (s) ，", "Ph?OH", "(CH3)5C", "CH3CH2", "CH3()OH",
                     "RCH(COOEt)9999", "MeOH→PhOH", "DCMOH", "PhthCl", "Me" * 150):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_formula(text)

    def test_visual_branch_direction_and_attachment(self):
        with patch.object(branches, "junctions", return_value=[0] * 3), \
             patch.object(branches, "_branch_labels", return_value=(object(), [2, 1, 2])):
            def read(*labels):
                return branches.read_chain(None, lambda *_: json.dumps(labels))

            self.assertEqual(read("RO", "O", "R", "O", "OR"), "*OC(=O)C(*)C(=O)O*")
            self.assertEqual(read("EtO", "O", "R", "O", "OEt"), parse_formula("RCH(COOEt)2"))
            self.assertEqual(read("t-Bu", "O", "Ph", "O", "OH"),
                             Chem.MolToSmiles(Chem.MolFromSmiles("CC(C)(C)C(=O)C(c1ccccc1)C(=O)O")))
            self.assertIsNone(read("OR", "O", "R", "O", "RO"))
            self.assertIsNone(read("HO", "O", "MS", "O", "OH"))
