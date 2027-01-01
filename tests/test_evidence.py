"""Exercise the boundary between replayable passages and human decisions."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from englib.evidence import assess
from englib.library import load, search
from englib.model import LibraryError
from tests.test_workflow import DEMO, invoke


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.sources = load(DEMO / "inventory.json")
        self.hits = search(DEMO, self.sources, "label")
        self.claims = [{"claim": "Every revision specifies the same label.", "evidence": self.hits}]

    def test_no_inference_or_self_certification(self):
        with TemporaryDirectory() as folder:
            file = Path(folder) / "claims.json"
            file.write_text(json.dumps(self.claims))
            result = invoke("claims", DEMO / "inventory.json", file)
        self.assertEqual(result["counts"], {"unreviewed": 1})
        self.assertFalse(result["claims"][0]["exact_passage"])
        self.assertNotIn("Indigo", json.dumps(result))
        self.claims[0]["claim"] = self.hits[0]["text"]
        literal = assess(DEMO, self.sources, self.claims)["claims"][0]
        self.assertTrue(literal["exact_passage"])
        self.assertEqual(literal["review"], "unreviewed")

    def test_review_is_bound_to_claim_and_all_hits(self):
        basis = assess(DEMO, self.sources, self.claims)["claims"][0]["basis_sha256"]
        self.claims[0]["review"] = {
            "basis_sha256": basis,
            "decision": "contradicted",
            "reviewer": "example reader",
            "reason": "The two labels differ.",
        }
        self.assertEqual(assess(DEMO, self.sources, self.claims)["counts"], {"contradicted": 1})
        for edit in ({"claim": "New claim"}, {"evidence": self.hits[:1]}):
            with self.assertRaises(LibraryError):
                assess(DEMO, self.sources, [self.claims[0] | edit])

    def test_forged_evidence_never_generates_a_basis(self):
        self.hits[0]["text"] = "Unsupported"
        with self.assertRaises(LibraryError):
            assess(DEMO, self.sources, self.claims)
