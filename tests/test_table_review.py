"""Check what a shared reading error and an old approval can conceal."""

import json
import unittest
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from englib.inventory import pin, to_inventory
from englib.library import citation
from englib.model import LibraryError, Source
from englib.output import write_json
from englib.table_review import table_review
from tests.test_workflow import invoke


def digest(obj):
    return sha256(
        json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("ascii")
    ).hexdigest()


def reading(name, low="10", high="20", heading="Low (mm)*"):
    matrix = (("Item", heading, "High (mm)"), ("A", low, high), ("* Trial only",))
    return {
        "id": name + "-1",
        "reader": name,
        "cells": [
            {"row": i, "column": j, "text": text}
            for i, row in enumerate(matrix, 1)
            for j, text in enumerate(row, 1)
            if text
        ],
    }


class TableReviewTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.original = self.root / "m.csv"
        self.original.write_bytes(b"Item,Low (mm)*,High (mm)\r\nA,10,20\r\n* Trial only\r\n")
        source = Source("m-a", "A", "m", frozenset({"search"}), path="m.csv")
        self.sources = pin(self.root, [source])
        self.case = {
            "subject": "A-low",
            "purpose": "trial",
            "citation": citation(self.sources[0], "cell:B2"),
            "value": "10",
            "context": {"cell:A2": "A", "cell:B1": "Low (mm)*", "cell:A3": "* Trial only"},
            "first": reading("one"),
            "second": reading("two"),
            "unresolved": [],
        }
        self.approval = {
            "subject": "A-low",
            "purpose": "trial",
            "id": "j1",
            "sequence": 1,
            "decision": "approved",
            "basis_sha256": digest(self.case),
            "reviewer": "three",
            "reason": "Checked the location and note",
        }
        self.withdrawal = self.approval | {
            "sequence": 2,
            "id": "j2",
            "decision": "withdrawn",
            "reason": "Recalled",
        }

    def check(self, case, history, current=None):
        return table_review(self.root, self.sources, case, history, current_history_sha256=current)

    def claimed_approval(self, case):
        # Even a matching decision cannot erase a discrepancy visible in the input.
        events = [self.approval | {"basis_sha256": digest(case)}]
        return self.check(case, events, digest(events))

    def test_shared_swap_against_original_even_with_matching_judgment(self):
        case = self.case | {
            "first": reading("one", "20", "10"),
            "second": reading("two", "20", "10"),
            "value": "20",
        }
        result = self.claimed_approval(case)
        self.assertFalse(result["matches_current_approval"])
        self.assertEqual(result["holds"], ["reading_mismatch", "value_mismatch"])
        self.assertEqual(result["differences"]["between_readers"], [])
        for key in ("first_vs_original", "second_vs_original"):
            self.assertEqual(result["differences"][key], ["cell:B2", "cell:C2"])

    def test_value_cannot_borrow_a_different_heading_or_drop_the_row(self):
        swapped = self.case | {"value": "20", "citation": citation(self.sources[0], "cell:C2")}
        self.assertIn("missing_row_or_column_context", self.claimed_approval(swapped)["holds"])
        for field in ("cell:A2", "cell:B1"):
            case = deepcopy(self.case)
            del case["context"][field]
            self.assertIn("missing_row_or_column_context", self.claimed_approval(case)["holds"])
        for field in ("cell:B1", "cell:A3"):
            case = deepcopy(self.case)
            case["context"][field] += " changed"
            self.assertIn("context_mismatch", self.claimed_approval(case)["holds"])

    def test_preserve_unusual_order_sign_precision_and_blanks(self):
        path = self.root / "other.tsv"
        path.write_bytes(b"Item\tLow (mm)*\tHigh (mm)\nA\t+20.00\t10\n* Trial only\n")
        self.sources = pin(
            self.root, [Source("t", "A", "t", frozenset({"search"}), path=path.name)]
        )
        case = self.case | {
            "citation": citation(self.sources[0], "cell:B2"),
            "value": "+20.00",
            "first": reading("one", "+20.00", "10"),
            "second": reading("two", "+20.00", "10"),
        }
        self.assertTrue(self.claimed_approval(case)["matches_current_approval"])
        for value in ("20.00", "+20", "-20.00"):
            self.assertIn("value_mismatch", self.claimed_approval(case | {"value": value})["holds"])
        path.write_bytes(path.read_bytes().replace(b"+20.00", b""))
        self.sources = pin(self.root, [replace(self.sources[0], sha256=None)])
        case["citation"] = citation(self.sources[0], "cell:B2")
        self.assertIn("value_mismatch", self.claimed_approval(case)["holds"])

    def test_missing_or_unresolved_inputs_cannot_become_a_positive_result(self):
        for change, reason in [
            ({"unresolved": ["unreadable suffix", "unclear note"]}, "unresolved"),
            ({"first": reading("one", "11")}, "reading_mismatch"),
            ({"second": reading("ONE")}, "same_reader"),
            ({"second": reading("THREE")}, "reviewer_is_reader"),
        ]:
            result = self.claimed_approval(self.case | change)
            self.assertFalse(result["matches_current_approval"])
            self.assertIn(reason, result["holds"])
        self.assertEqual(
            self.claimed_approval(self.case | {"unresolved": ["?"]})["unresolved_count"], 1
        )
        with self.assertRaises(LibraryError):
            self.check(self.case | {"first": self.case["second"]}, [])
        with self.assertRaises(LibraryError):
            self.check(self.case | {"value": 10}, [])
        no_decision = self.check(self.case, [], digest([]))
        self.assertEqual(no_decision["holds"], ["no_decision"])

    def test_reader_and_approver_labels_use_compatibility_normalization(self):
        case = self.case | {"first": reading("R2"), "second": reading("R²")}
        self.assertEqual(self.claimed_approval(case)["holds"], ["same_reader"])
        case["second"] = reading("other")
        approval = self.approval | {"basis_sha256": digest(case), "reviewer": "r²"}
        report = self.check(case, [approval], digest([approval]))
        self.assertEqual(report["holds"], ["reviewer_is_reader"])

    def test_a_matching_approval_can_contradict_the_printed_note(self):
        # "* Trial only" excludes this use, even if an independent reviewer missed it.
        case = self.case | {"purpose": "field installation"}
        for include_note in (True, False):
            with self.subTest(include_note=include_note):
                if not include_note:
                    case = case | {"context": {"cell:A2": "A", "cell:B1": "Low (mm)*"}}
                event = self.approval | {"basis_sha256": digest(case), "purpose": case["purpose"]}
                result = self.check(case, [event], digest([event]))
                self.assertTrue(result["matches_current_approval"])
                self.assertIs(result["applicability_assessed_by_tool"], False)
                self.assertEqual(result["holds"], [])

    def test_replay_withdrawal_and_stale_copy(self):
        history = [self.approval, self.withdrawal]
        current = digest(history)
        for events in (history, history[::-1], [self.withdrawal, self.approval, self.approval]):
            result = self.check(self.case, events, current)
            self.assertEqual(result["history_sha256"], current)
            self.assertEqual(result["holds"], ["withdrawn_decision"])
            self.assertEqual(
                [d["decision"] for d in result["decisions"]], ["approved", "withdrawn"]
            )
            self.assertTrue(all(d["matches_basis"] for d in result["decisions"]))
        for head in (None, current):
            old = self.check(self.case, [self.approval], head)
            self.assertTrue(old["decisions"][0]["matches_basis"])
            self.assertEqual(old["holds"], ["history_not_confirmed"])
            self.assertFalse(old["matches_current_approval"])
        reopened = [self.approval, self.withdrawal | {"decision": "unresolved"}]
        self.assertIn(
            "unresolved_decision", self.check(self.case, reopened, digest(reopened))["holds"]
        )
        renewed = history + [self.approval | {"id": "j3", "sequence": 3}]
        self.assertTrue(self.check(self.case, renewed, digest(renewed))["matches_current_approval"])

    def test_unrelated_use_or_item_does_not_supersede_approval(self):
        head = digest([self.approval])
        for change in ({"purpose": "different purpose"}, {"subject": "B-low"}):
            result = self.check(self.case, [self.approval, self.withdrawal | change], head)
            self.assertTrue(result["matches_current_approval"])
            self.assertEqual(len(result["decisions"]), 1)
            self.assertFalse(
                self.check(self.case | change, [self.approval], head)["matches_current_approval"]
            )

    def test_changed_heading_or_reading_identity_requires_new_review(self):
        history = [self.approval]
        case = deepcopy(self.case)
        case["first"]["id"] = "unrelated"
        self.assertEqual(self.check(case, history, digest(history))["holds"], ["changed_evidence"])
        (self.root / "b.csv").write_bytes(
            self.original.read_bytes().replace(b"Low (mm)", b"Low (cm)")
        )
        self.sources += pin(
            self.root, [Source("m-b", "B", "m", frozenset({"search"}), path="b.csv")]
        )
        revised = self.case | {
            "citation": citation(self.sources[1], "cell:B2"),
            "context": self.case["context"] | {"cell:B1": "Low (cm)*"},
            "first": reading("one", heading="Low (cm)*"),
            "second": reading("two", heading="Low (cm)*"),
        }
        self.assertEqual(
            self.check(revised, history, digest(history))["holds"], ["changed_evidence"]
        )
        replacement = self.approval | {"id": "j3", "sequence": 3, "basis_sha256": digest(revised)}
        history.append(replacement)
        before = self.check(self.case, history, digest(history))
        self.assertTrue(before["decisions"][0]["matches_basis"])
        self.assertEqual(before["holds"], ["changed_evidence"])
        self.assertTrue(self.check(revised, history, digest(history))["matches_current_approval"])

    def test_reject_conflicts_and_ambiguous_records(self):
        for change in (
            {"id": "j1"},
            {"sequence": 1},
            {"sequence": True},
            {"sequence": -1},
            {"decision": "ok"},
            {"basis_sha256": "wrong"},
            {"extra": 1},
        ):
            with self.subTest(change=change), self.assertRaises(LibraryError):
                self.check(self.case, [self.approval, self.withdrawal | change])

    def test_permission_and_source_identity_before_use(self):
        with patch("englib.inventory._read_file", side_effect=AssertionError):
            with self.assertRaises(LibraryError):
                self.check(self.case | {"citation": self.case["citation"] | {"revision": "B"}}, [])
            with self.assertRaises(LibraryError):
                table_review(
                    self.root,
                    (replace(self.sources[0], uses=frozenset({"training"})),),
                    self.case,
                    [],
                )
        self.original.write_bytes(b"Changed")
        with self.assertRaises(LibraryError):
            self.check(self.case, [self.approval])
        self.original.unlink()
        with self.assertRaises(LibraryError):
            self.check(self.case, [self.approval])

    def test_cli_history_digest_and_side_inputs(self):
        history = [self.approval]
        inv, case, decisions = (self.root / name for name in ("inventory", "case", "decisions"))
        write_json(inv, to_inventory(self.sources))
        write_json(case, self.case)
        write_json(decisions, history)
        command = ["table-review", inv, case, decisions]
        pin_args = ["--current-history-sha256", digest(history)]
        self.assertFalse(invoke(*command)["matches_current_approval"])
        checked = invoke(*command, *pin_args)
        self.assertTrue(checked["matches_current_approval"])
        self.assertIs(checked["applicability_assessed_by_tool"], False)
        self.assertNotIn("Trial only", json.dumps(checked))
        invoke(*command, *pin_args, *pin_args, fails=True)
        alias = self.root / "alias"
        alias.hardlink_to(self.original)
        with patch("englib.table_review.read_json", side_effect=AssertionError):
            err = invoke("table-review", inv, alias, decisions, fails=True)
        self.assertNotIn(str(self.root), err)
