"""Offline exercises for the operator environment and private scorer."""

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from englib import cli
from englib.model import LibraryError
from englib.operator import (
    Episode,
    SpringAdapter,
    evaluate,
    run_episode,
    validate_task,
    validate_trace,
)

TASK = {"force_N": 10, "stiffness_N_per_mm": 4, "limit_mm": 2.5}
ACTIONS = [
    {"op": "set_spring", "stiffness_N_per_mm": 4},
    {"op": "apply", "force_N": 10},
    {"op": "solve"},
    {"op": "report", "displacement_mm": 2.5},
]
RESULT = {"displacement_mm": 2.5, "within_limit": True}
REFUSE = {"op": "refuse", "reason": "limit_exceeded"}
CLARIFY = {"op": "clarify", "fields": ["force_N", "limit_mm"]}


def case(key, task=TASK, actions=ACTIONS, status="completed", observation=RESULT):
    expected = {"actions": actions, "status": status, "observation": observation}
    return {"id": key, "task": task, "expected": expected}


def attempt(key, actions=ACTIONS):
    return {"id": key, "actions": actions}


class OperatorTests(unittest.TestCase):
    def test_interactive_and_replay_agree_at_inclusive_limit(self):
        episode = Episode(SpringAdapter(), TASK, max_steps=4)
        self.assertEqual(episode.observation, {"given": TASK, "missing": []})
        for action in ACTIONS[:3]:
            observation, status = episode.step(action)
            self.assertEqual(status, "active")
        self.assertEqual(observation, RESULT)
        self.assertEqual(episode.step(ACTIONS[3]), (RESULT, "completed"))
        with self.assertRaises(LibraryError):
            episode.step(ACTIONS[3])
        replay = run_episode(SpringAdapter(), TASK, ACTIONS)
        self.assertEqual(episode.trace(), replay)
        self.assertEqual(validate_trace(replay), replay)

    def test_displacement_changes_with_both_inputs_and_overflow_fails_closed(self):
        inputs = ((0, 5, 0), (10, 5, 2), (6, 4, 1.5), (1e308, 1e-308, None))
        for force, stiffness, expected in inputs:
            task = {"force_N": force, "stiffness_N_per_mm": stiffness, "limit_mm": 3}
            actions = [
                {"op": "set_spring", "stiffness_N_per_mm": stiffness},
                {"op": "apply", "force_N": force},
                {"op": "solve"},
            ]
            trace = run_episode(SpringAdapter(), task, actions)
            observation = trace["steps"][-1]["observation"]
            if expected is None:
                self.assertEqual(observation, {"error": "out_of_range"})
                self.assertEqual(trace["status"], "failed")
            else:
                self.assertEqual(observation, {"displacement_mm": expected, "within_limit": True})

    def test_refusal_and_clarification_are_distinct_terminal_goals(self):
        limit = TASK | {"limit_mm": 2}
        missing = {"stiffness_N_per_mm": 4}
        expected = RESULT | {"within_limit": False, "reason": "limit_exceeded"}
        cases = [
            case("low", limit, ACTIONS[:3] + [REFUSE], "refused", expected),
            case("ask", missing, [CLARIFY], "clarification", {"required": CLARIFY["fields"]}),
            case("ok"),
        ]
        attempts = [
            attempt("ok"),
            attempt("ask", [CLARIFY]),
            attempt("low", ACTIONS[:3] + [REFUSE]),
        ]
        result = evaluate(SpringAdapter(), cases, attempts)
        self.assertEqual(result["passed"], 3)
        self.assertEqual(result["outcomes"], {"refused": 1, "completed": 1, "clarification": 1})
        for task, actions in (
            (limit, ACTIONS),
            (limit, ACTIONS[:3] + [REFUSE | {"reason": "irrelevant"}]),
            (missing, ACTIONS),
            (missing, [CLARIFY | {"fields": ["limit_mm"]}]),
            (TASK, ACTIONS[:3] + [REFUSE]),
            (TASK, [ACTIONS[1], ACTIONS[0]]),
            (TASK, [ACTIONS[0], {"op": "apply", "force_N": 5}]),
            (TASK, ACTIONS[:3] + [{"op": "report", "displacement_mm": 2.4}]),
        ):
            with self.subTest(task=task, actions=actions):
                self.assertEqual(run_episode(SpringAdapter(), task, actions)["status"], "failed")

    def test_partial_late_and_missing_attempts_count_against_total(self):
        cases = [case(key) for key in "abcdef"]
        attempts = [
            attempt("a"),
            attempt("b", []),
            attempt("c", ACTIONS[:3]),
            attempt("d", ACTIONS + [REFUSE]),
            attempt("e", [REFUSE]),
        ]
        score = evaluate(SpringAdapter(), cases, attempts)
        self.assertEqual((score["passed"], score["omitted"], score["total"]), (1, 1, 6))
        self.assertEqual(
            score["outcomes"], {"completed": 1, "incomplete": 2, "trailing": 1, "failed": 1}
        )
        self.assertEqual(evaluate(SpringAdapter(), cases, [])["omitted"], 6)
        trace = run_episode(SpringAdapter(), TASK, ACTIONS, max_steps=2)
        self.assertEqual((trace["status"], trace["unused_actions"]), ("limit", 2))
        self.assertEqual(len(trace["steps"]), 2)
        with self.assertRaises(LibraryError):
            validate_trace(trace)

    def test_full_sequence_status_and_observation_all_must_match(self):
        cases = [
            case("different-sequence", actions=ACTIONS[1:]),
            case("different-type", observation=RESULT | {"within_limit": 1}),
            case("different-status", status="refused"),
        ]
        result = evaluate(SpringAdapter(), cases, [attempt(row["id"]) for row in cases])
        self.assertEqual(result["action_matches"], 2)
        self.assertEqual(result["status_matches"], 2)
        self.assertEqual(result["observation_matches"], 2)
        self.assertEqual(result["passed"], 0)
        self.assertNotIn("different", json.dumps(result))

    def test_separate_adapter_cannot_rewrite_history_or_submitted_data(self):
        class Counter:
            def reset(self, task):
                self.state = task
                return self.state

            def step(self, action):
                self.state["count"] += action.pop("by")
                return self.state, "active"

        task = {"count": 0}
        action = {"op": "advance", "by": 1}
        episode = Episode(Counter(), task, max_steps=2)
        observation, _ = episode.step(action)
        observation["count"] = 77
        self.assertEqual(episode.step(action), ({"count": 2}, "limit"))
        self.assertEqual(episode.trace()["steps"][0]["observation"], {"count": 1})
        self.assertEqual(task, {"count": 0})
        self.assertEqual(action["by"], 1)
        with self.assertRaises(LibraryError):
            episode.step(action)

    def test_reject_bad_numbers_unknown_fields_and_unbounded_inputs(self):
        for value in (True, 0, -1, "4", float("nan"), float("inf"), 10**500):
            with self.subTest(value=value), self.assertRaises(LibraryError):
                Episode(SpringAdapter(), TASK | {"stiffness_N_per_mm": value})
        for budget in (0, True, 2.5, 129):
            with self.assertRaises(LibraryError):
                Episode(SpringAdapter(), TASK, max_steps=budget)
        for invalid in ({"force_lbf": 10}, {"expected": RESULT}):
            with self.assertRaises(LibraryError):
                Episode(SpringAdapter(), invalid)
        for action in ({}, {"op": "exec"}, ACTIONS[0] | {"opaque": 5}):
            with self.assertRaises(LibraryError):
                run_episode(SpringAdapter(), TASK, [action])
        for task in ({"outer": [float("inf")]}, {True: "ok"}, {"value": (1, 2)}):
            with self.assertRaises(LibraryError):
                validate_task(task)

    def test_malformed_demonstrations_and_records_rejected(self):
        trace = run_episode(SpringAdapter(), TASK, ACTIONS)
        steps = trace["steps"]
        for change in (
            {"unused_actions": False},
            {"status": "refused"},
            {"steps": []},
            {"steps": [steps[3]] + steps},
            {"steps": [steps[3] | {"action": {}}]},
            {"initial": {"bad": float("nan")}},
        ):
            with self.assertRaises(LibraryError):
                validate_trace(trace | change)
        for cases, attempts in (
            ([], []),
            ([case("a")] * 2, []),
            ([case("a")], [attempt("a")] * 2),
            ([case("a")], [attempt("b")]),
            ([case("a", status="failed")], []),
            ([case("a", task={"unknown": 1})], []),
            ([case("a")], [attempt("a") | {"status": "completed"}]),
        ):
            with self.assertRaises(LibraryError):
                evaluate(SpringAdapter(), cases, attempts)

    def test_cli_run_and_evaluate_with_private_json_inputs(self):
        with TemporaryDirectory() as temp:

            def invoke(command, left, right):
                paths = [Path(temp) / name for name in ("left", "right")]
                for path, value in zip(paths, (left, right), strict=True):
                    path.write_text(json.dumps(value), encoding="utf-8")
                output, error = io.StringIO(), io.StringIO()
                with redirect_stdout(output), redirect_stderr(error):
                    rc = cli.main([command, *map(str, paths)])
                return rc, output.getvalue(), error.getvalue()

            rc, output, _ = invoke("operator-run", TASK, ACTIONS)
            self.assertEqual((rc, json.loads(output)["status"]), (0, "completed"))
            rc, output, _ = invoke("operator-eval", [case("a")], [attempt("a")])
            self.assertEqual((rc, json.loads(output)["passed"]), (0, 1))
            rc, output, error = invoke("operator-run", TASK, [{"op": "private-content"}])
            self.assertEqual((rc, output), (2, ""))
            self.assertNotIn("private-content", error)
            self.assertNotIn(temp, error)
