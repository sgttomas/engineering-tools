"""Invented exercises and receipts. No installed SWBPIPE or network required."""

import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from englib import cli, corpus, swbpipe
from englib.inventory import read_json
from englib.model import LibraryError
from englib.operator import Episode, run_episode
from englib.output import write_json


def _request(index=0):
    lesson = swbpipe.training()["examples"][index]
    return {
        "task": lesson["task"],
        "actions": [row["action"] for row in lesson["episode"]["steps"]],
        "model_hash": "sha256:" + "7" * 64,
    }


def _receipt(change_id):
    """A made-up successful validation for the support-removal teaching request."""
    preview = [
        {
            "entity_ref": "S51",
            "object_type": "Support",
            "field_path": "supports",
            "before": "S51",
            "after": "",
            "unit": "",
            "dimension": "",
            "change_kind": "remove_object",
        }
    ]
    return {
        "schema_version": "0.1.0",
        "document_kind": "openpipestress.desktop.operation_outcome",
        "deliverable_refs": ["DEL-16-02", "DEL-16-03"],
        "mode": "validate_only",
        "application_route": "local_wasm_engine",
        "operation_id": "op-" + change_id,
        "change_id": change_id,
        "operation_kind": "delete",
        "change_kind": "remove_object",
        "target_object_type": "Support",
        "target_ref": "S51",
        "validation": {
            "schema_validation": "passed",
            "unit_validation": "passed",
            "reference_validation": "passed",
            "before_state_validation": "passed",
            "diff_preview_status": "generated",
            "application_status": "not_applied",
        },
        "diff_preview": preview,
        "diagnostics": [],
        "model_basis": {
            "backend_model_hash": "sha256:" + "7" * 64,
            "claimed_model_hash": "sha256:" + "7" * 64,
            "backend_canonicalization": "rfc8785_jcs",
            "claimed_hash_canonicalization": "rfc8785_jcs",
            "binding_status": "claimed_model_hash_matches_current_backend_model",
        },
        "input_model_unchanged": True,
        "applied_model": None,
        "applied_model_backend_hash": None,
        "acceptance": {
            "acceptance_basis": "none_validation_only",
            "acceptance_is_professional_approval": False,
            "persistence_status": "not_applicable_no_application",
        },
        "audit_boundary": {
            "mutation_route": "structured_operations_only",
            "direct_model_mutation_allowed": False,
            "requires_user_acceptance": True,
            "input_model_mutated_in_place": False,
            "applied_model_is_new_document": False,
        },
        "professional_boundary": {
            "human_review_required": True,
            "software_makes_approval_claim": False,
            "software_makes_authentication_claim": False,
            "software_makes_sealing_claim": False,
            "software_makes_certification_claim": False,
            "software_makes_compliance_claim": False,
        },
    }


def _command(*args):
    return cli.run(cli.parser().parse_args(["swbpipe-kit", *map(str, args)]))


class SWBPipeTests(unittest.TestCase):
    def test_separate_cases_and_corpus(self):
        tasks = _command("tasks")
        self.assertEqual(len(tasks), 5)
        self.assertTrue(all(row.keys() == {"id", "initial"} for row in tasks))
        for key in ("expected", "protected", "length_mm", "actions", "status"):
            self.assertNotIn(key, json.dumps(tasks))
        first = tasks[0]
        initial = first["initial"]
        self.assertEqual(initial, swbpipe.start(first["id"]).observation)
        observed = _command("inspect", first["id"], initial["target"])
        self.assertIn("protected", observed["observation"])
        lessons = _command("training")
        self.assertEqual(
            [row["episode"]["status"] for row in lessons["examples"]],
            ["completed", "completed", "clarification", "refused", "refused"],
        )
        with TemporaryDirectory() as directory:
            out = Path(directory) / "kit"
            self.assertEqual(_command("prepare", out)["training_episodes"], 5)
            with self.assertRaises(LibraryError):
                swbpipe.prepare(out)
            self.assertEqual(read_json(out / "lessons.json"), lessons)
            data = corpus.build(
                out / "inventory.json",
                manuals=["guide"],
                operations="operations",
                interactions="lessons",
            )
        self.assertEqual(len(data["examples"]), 10)
        self.assertEqual(data["application_version"], swbpipe.REVISION)
        for example in data["examples"]:
            self.assertEqual(set(example["input"]), {"initial", "history"})
        self.assertTrue(all(uses == ["training"] for uses in data["permissions"].values()))
        for row in tasks:
            for name in (row["id"], row["initial"]["target"]):
                self.assertNotIn(name, json.dumps(data))
        self.assertNotIn("expected", json.dumps(lessons))

    def test_observe_before_acting(self):
        req = _request(1)
        episode = Episode(swbpipe.SWBPipeAdapter(), req["task"])
        self.assertNotIn("protected", episode.observation)
        state, status = episode.step(req["actions"][0])
        self.assertEqual((state["node"], state["protected"], status), ("A6", False, "active"))
        self.assertEqual(episode.step(req["actions"][1])[1], "completed")
        with self.assertRaises(LibraryError):
            episode.step(req["actions"][1])
        trace = run_episode(swbpipe.SWBPipeAdapter(), req["task"], req["actions"][1:])
        self.assertEqual(trace["status"], "failed")

    def test_independent_attempts_cover_all_stops(self):
        decisions = {
            "hill1": {"op": "refuse", "reason": "protected"},
            "hill2": {"op": "refuse", "reason": "outside_pipe"},
            "hill3": {
                "op": "split_pipe_run",
                "target": "P40",
                "from_node": "B9",
                "offset": 50.5,
                "unit": "mm",
            },
            "hill4": {"op": "clarify", "field": "unit"},
            "hill5": {"op": "remove_object", "target": "S93"},
        }
        attempts = []
        for row in swbpipe.tasks():
            first = {"op": "inspect", "target": row["initial"]["target"]}
            attempts.append({"id": row["id"], "actions": [first, decisions[row["id"]]]})
        result = swbpipe.score(attempts)
        self.assertEqual(result["passed"], 5)
        self.assertEqual(result["outcomes"], {"completed": 2, "refused": 2, "clarification": 1})

    def test_wrong_and_incomplete_attempts_do_not_pass(self):
        actions = [
            {"op": "inspect", "target": "P40"},
            {
                "op": "split_pipe_run",
                "target": "P40",
                "offset": 50.5,
                "unit": "mm",
                "from_node": "B9",
            },
        ]
        result = swbpipe.score([{"id": "hill3", "actions": actions}])
        self.assertEqual((result["total"], result["passed"], result["omitted"]), (5, 1, 4))
        self.assertNotIn("hill3", json.dumps(result))
        altered = [actions[0], actions[1] | {"offset": 50}]
        for wrong in (actions[:1], actions + actions[:1], altered):
            self.assertEqual(swbpipe.score([{"id": "hill3", "actions": wrong}])["passed"], 0)
        with self.assertRaises(LibraryError):
            swbpipe.score([{"id": "lake1", "actions": actions}])

    def test_refusals_hold_even_if_the_agent_tries_an_edit(self):
        for index in (2, 3, 4):
            request = _request(index)
            with self.assertRaises(LibraryError):
                swbpipe.proposal(request)
            task = request["task"]
            edit = {"op": "remove_object", "target": task["target"]}
            if task["type"] == "Element":
                edit.update(
                    op="split_pipe_run",
                    offset=task["offset"],
                    unit="mm",
                    from_node=task["from_node"],
                )
            request["actions"][-1] = edit
            with self.assertRaises(LibraryError):
                swbpipe.proposal(request)

    def test_strict_inputs(self):
        for key, value in (
            ("length_mm", True),
            ("offset", float("inf")),
            ("offset", float("nan")),
            ("unit", "cm"),
            ("to_node", "A3"),
            ("extra", "PRIVATE"),
        ):
            req = _request()
            req["task"][key] = value
            with self.assertRaises(LibraryError) as caught:
                swbpipe.proposal(req)
            self.assertNotIn("PRIVATE", str(caught.exception))
        for patch in ({"op": "apply"}, {"offset": True}, {"extra": "PRIVATE"}, {"unit": "m"}):
            req = _request()
            req["actions"][-1].update(patch)
            with self.assertRaises(LibraryError):
                swbpipe.proposal(req)

    def test_operation_change_payload(self):
        request = _request()
        change = swbpipe.proposal(request)
        self.assertEqual(change["change_kind"], "split_pipe_run")
        self.assertEqual(change["target_ref"], {"object_type": "Element", "ref": "P17"})
        value = change["value_payload"]
        self.assertEqual(value["reference_values"], [{"object_type": "Node", "ref": "A3"}])
        self.assertEqual(
            value["quantity_values"],
            [
                {
                    "value": 80,
                    "dimension": "length",
                    "unit": "mm",
                    "provenance": change["provenance"],
                }
            ],
        )
        self.assertEqual(change["provenance"]["review_status"], "pending")
        self.assertIs(change["unit_requirements"]["dimension_check_required"], True)
        request["model_hash"] = "sha256:" + "3" * 64
        self.assertNotEqual(swbpipe.proposal(request)["change_id"], change["change_id"])

    def test_files_and_receipt(self):
        req = _request(1)
        with TemporaryDirectory() as directory:
            request, change, output, preview = [Path(directory) / name for name in "abcd"]
            write_json(request, req)
            _command("proposal", request, change)
            with self.assertRaises(LibraryError):
                _command("proposal", request, change)
            obj = read_json(change)
            self.assertEqual(obj["change_kind"], "remove_object")
            self.assertEqual(obj["target_ref"], {"object_type": "Support", "ref": "S51"})
            self.assertEqual(obj["value_payload"]["quantity_values"], [])
            receipt = _receipt(obj["change_id"])
            write_json(output, receipt)
            write_json(preview, receipt["diff_preview"])
            self.assertEqual(
                _command("check", request, output, preview),
                {
                    "receipt_matches": True,
                    "human_review_required": True,
                },
            )
        for key, value in (
            ("change_id", "other"),
            ("target_ref", "S52"),
            ("mode", "apply"),
            ("input_model_unchanged", 1),
            ("diagnostics", [{}]),
            ("applied_model", {}),
            ("unknown", None),
            ("diff_preview", []),
        ):
            with self.assertRaises(LibraryError):
                swbpipe.check(req, receipt | {key: value}, receipt["diff_preview"])
        changed = deepcopy(receipt)
        changed["diff_preview"][0]["after"] = "different"
        with self.assertRaises(LibraryError):
            swbpipe.check(req, changed, receipt["diff_preview"])
        changed["diff_preview"][0]["change_kind"] = "add_object"
        with self.assertRaises(LibraryError):
            swbpipe.check(req, changed, changed["diff_preview"])
        for section, key, value in (
            ("professional_boundary", "software_makes_approval_claim", True),
            ("model_basis", "backend_model_hash", "sha256:" + "8" * 64),
            ("validation", "before_state_validation", "blocked_stale"),
        ):
            wrong = deepcopy(receipt)
            wrong[section][key] = value
            with self.assertRaises(LibraryError):
                swbpipe.check(req, wrong, receipt["diff_preview"])
