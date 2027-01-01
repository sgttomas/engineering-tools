"""Offline scoring with invented references."""

import json
import unittest

from englib.model import LibraryError
from englib.scoring import score

PAGE = {"source": "manual-1", "revision": "B", "location": "p. 2", "sha256": "a" * 64}
CELL = {"source": "sheet-2", "revision": "1", "location": "D8", "sha256": "b" * 64}


def item(key="q1", answer="Blue", citations=None):
    return {"id": key, "answer": answer, "citations": [PAGE] if citations is None else citations}


class ScoringTests(unittest.TestCase):
    def test_independent_counts_and_exact_pair_required(self):
        expected = [item(key) for key in "abcde"]
        responses = [item("c", citations=[]), item("a"), item("d", None, []), item("b", "blue")]
        result = score(expected, responses)
        self.assertEqual(
            result,
            {
                "total": 5,
                "passed": 1,
                "omitted": 1,
                "abstained": 1,
                "answer_matches": 2,
                "citation_matches": 2,
            },
        )
        self.assertEqual(json.loads(json.dumps(result)), result)
        self.assertEqual(score(expected, responses[::-1]), result)
        self.assertEqual(score(expected, [])["omitted"], 5)

    def test_precise_text_and_evidence(self):
        self.assertEqual(score([item()], [item(answer="Blue ")])["answer_matches"], 0)
        for change in (
            {"source": "manual-2"},
            {"revision": "b"},
            {"location": "p. 3"},
            {"sha256": "a" * 63 + "0"},
        ):
            with self.subTest(change=change):
                result = score([item()], [item(citations=[PAGE | change])])
                self.assertEqual(result["answer_matches"], 1)
                self.assertEqual(result["citation_matches"], 0)
                self.assertEqual(result["passed"], 0)

    def test_citations_match_as_whole_sets(self):
        expected = [item(citations=[PAGE, CELL])]
        self.assertEqual(score(expected, [item(citations=[CELL, PAGE])])["passed"], 1)
        for citations in ([], [PAGE], [PAGE, CELL, PAGE | {"location": "p. 3"}]):
            result = score(expected, [item(citations=citations)])
            self.assertEqual(result["citation_matches"], 0)
            self.assertEqual(result["passed"], 0)

    def test_ids_bind_answers_to_questions(self):
        expected = [item("one"), item("two", "Red", [CELL])]
        result = score(expected, [item("two"), item("one", "Red", [CELL])])
        self.assertEqual(result["passed"], 0)
        self.assertEqual(result["citation_matches"], 0)
        self.assertEqual(result["answer_matches"], 0)
        with self.assertRaises(LibraryError):
            score(expected, [item("One")])

    def test_invalid_references_and_abstentions(self):
        for expected in ([], [item(answer=None, citations=[])], [item(citations=[])]):
            with self.assertRaises(LibraryError):
                score(expected, [])
        with self.assertRaises(LibraryError):
            score([item()], [item(answer=None)])

    def test_malformed_records_rejected_on_either_side(self):
        bad_inputs = [
            None,
            {},
            (item(),),
            [None],
            [{}],
            [item(), item()],
            [item(" ")],
            [item([])],
            [item(answer=42)],
            [item(answer="")],
            [item() | {"extra": 0}],
            [item() | {"citations": None}],
            [item(citations={})],
            [item(citations=[PAGE, dict(PAGE)])],
        ]
        for citation in (
            None,
            {},
            PAGE | {"extra": 0},
            PAGE | {"source": []},
            PAGE | {"revision": 2},
            PAGE | {"location": " "},
        ):
            bad_inputs.append([item(citations=[citation])])
        for digest in (None, "f" * 63, "F" * 64, "z" * 64, "f" * 64 + "\n"):
            bad_inputs.append([item(citations=[PAGE | {"sha256": digest}])])
        for bad in bad_inputs:
            with self.subTest(bad=bad):
                with self.assertRaises(LibraryError):
                    score(bad, [])
                with self.assertRaises(LibraryError):
                    score([item()], bad)

    def test_no_input_text_in_results_or_errors(self):
        private = item("secret-id", "secret-answer")
        self.assertNotIn("secret", json.dumps(score([private], [private])))
        for responses in ([private], [private, private], [private | {"secret": "value"}]):
            with self.assertRaises(LibraryError) as error:
                score([item()], responses)
            self.assertNotIn("secret", str(error.exception))
