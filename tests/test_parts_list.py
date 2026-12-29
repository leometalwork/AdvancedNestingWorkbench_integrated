# SPDX-License-Identifier: MIT
"""Prova la logica della lista pezzi senza FreeCAD:  python3 tests/test_parts_list.py"""
import importlib.util
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SPEC = importlib.util.spec_from_file_location(
    "part_identity", os.path.join(HERE, "..", "AdvancedNesting", "Core", "PartIdentity.py"))
PI = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PI)


class PartsListTests(unittest.TestCase):
    def setUp(self):
        # a: 3 copie da tagliare, tutte piazzate | b: non piazzata | c: in attesa
        # d: mai passato dal nesting | e: tutto tagliato | f: parzialmente tagliato
        # g: quantita' portata a 0 senza tagli
        self.attivi = {"a": 3, "b": 1, "c": 2, "d": 1, "e": 0, "f": 2, "g": 0}
        self.tagliati = {"e": 4, "f": 1}
        self.unplaced = {"b"}
        self.attesa = {"c"}
        self.piazzati = {"a", "f"}

    def stato(self, k):
        return PI.part_state(k, self.attivi, self.tagliati, self.unplaced,
                             self.attesa, self.piazzati)

    def test_stati(self):
        atteso = {"a": "piazzato", "b": "da_tagliare", "c": "attesa", "d": "neutro",
                  "e": "tagliato", "f": "piazzato", "g": "escluso"}
        for k, v in atteso.items():
            self.assertEqual(self.stato(k), v, k)

    def test_da_tagliare_non_e_mai_vuota_se_ci_sono_pezzi_da_tagliare(self):
        # Caso del problema: tutti piazzati, nessun non-piazzato, nessuna attesa.
        attivi = {"a": 2, "b": 1}
        lista = [k for k in attivi if PI.in_filter("da_tagliare", k, attivi, {})]
        self.assertEqual(lista, ["a", "b"])

    def test_filtri(self):
        k = list(self.attivi)
        da = [x for x in k if PI.in_filter("da_tagliare", x, self.attivi, self.tagliati)]
        ta = [x for x in k if PI.in_filter("tagliati", x, self.attivi, self.tagliati)]
        tu = [x for x in k if PI.in_filter("tutti", x, self.attivi, self.tagliati)]
        self.assertEqual(da, ["a", "b", "c", "d", "f"])
        self.assertEqual(ta, ["e", "f"])
        self.assertEqual(tu, k)

    def test_dopo_conferma_taglio_il_pezzo_passa_ai_tagliati(self):
        attivi, tagliati = {"a": 3}, {}
        self.assertTrue(PI.in_filter("da_tagliare", "a", attivi, tagliati))
        attivi, tagliati = {"a": 0}, {"a": 3}        # confermato il taglio di tutte
        self.assertFalse(PI.in_filter("da_tagliare", "a", attivi, tagliati))
        self.assertTrue(PI.in_filter("tagliati", "a", attivi, tagliati))


if __name__ == "__main__":
    unittest.main(verbosity=2)
