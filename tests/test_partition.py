"""Synthetic checks for permission-aware source partitioning."""

import unittest
from collections import Counter
from itertools import combinations, permutations, product

from englib.model import PARTITIONS, LibraryError, Source
from englib.partition import plan


def record(key, *uses, family=None, related=(), digest=None):
    """Give each invented source a distinct family unless explicitly linked."""
    return Source(
        id=key,
        revision=key,
        family=key if family is None else family,
        uses=frozenset(uses),
        related=related,
        sha256=digest,
    )


class PartitionTests(unittest.TestCase):
    def test_manual_example(self):
        manual = [
            record("manual-1", "training", family="manual"),
            record("manual-2", "training", family="manual"),
        ]
        sheet = record("test-sheet-1", "evaluation")
        sources = [*manual, sheet, record("note-1"), record("catalogue", "search")]
        self.assertEqual(
            plan(iter(sources)),
            {
                "manual-1": "training",
                "manual-2": "training",
                "test-sheet-1": "evaluation",
            },
        )
        derived = record("test-sheet-1", "evaluation", related=("manual-2",))
        with self.assertRaises(LibraryError):
            plan([*manual, derived])

    def test_empty_and_excluded_only(self):
        self.assertEqual(plan([]), {})
        self.assertEqual(plan([record("a", related=("b",)), record("b", "search")]), {})

    def test_excluded_bridges_preserve_all_kinds_of_links(self):
        records = [
            record("a", *PARTITIONS, family="manual"),
            record("b", family="manual", related=("c",)),
            record("c", "search", digest="ab" * 32),
            record("d", "development", digest="AB" * 32),
        ]
        for order in permutations(records):
            self.assertEqual(plan(order), {"a": "development", "d": "development"})
        records[0] = record("a", "training", family="manual")
        with self.assertRaises(LibraryError):
            plan(records)

    def test_digest_family_and_id_are_separate_namespaces(self):
        key = "ab" * 32
        records = [
            record(key, "training", family="first"),
            record("b", "development", family=key),
            record("c", "evaluation", digest=key),
        ]
        self.assertEqual(plan(records), {key: "training", "b": "development", "c": "evaluation"})

    def test_duplicate_ids_and_dangling_links_fail_even_when_excluded(self):
        for bad in [
            [record("private-id"), record("private-id")],
            [record("private-id", related=("private-missing",))],
            [record("a", "training", related=("private-missing",))],
            [
                record("private-id", "training", family="f"),
                record("b", "evaluation", family="f"),
            ],
        ]:
            with self.assertRaises(LibraryError) as error:
                plan(bad)
            self.assertNotIn("private", str(error.exception))

    def test_long_chain_and_cycles(self):
        size = 2500
        chain = [record(str(i), *PARTITIONS, related=(str(i - 1),)) for i in range(1, size)]
        chain.append(record("0", "evaluation", related=(str(size - 1),)))
        self.assertEqual(plan(chain), {str(i): "evaluation" for i in range(size)})

    def test_every_permission_combination_in_one_group(self):
        """Exercise all three-way intersections, even pairwise-only agreement."""
        subsets = [s for n in range(4) for s in combinations(PARTITIONS, n)]
        for permissions in product(subsets, repeat=3):
            with self.subTest(permissions=permissions):
                records = [
                    record(str(i), "search", *uses, family="f")
                    for i, uses in enumerate(permissions)
                ]
                eligible = {str(i) for i, uses in enumerate(permissions) if uses}
                common = {
                    part
                    for part in PARTITIONS
                    if all(not uses or part in uses for uses in permissions)
                }
                if not common:
                    with self.assertRaises(LibraryError):
                        plan(records)
                    continue
                result = plan(records)
                self.assertEqual(set(result), eligible)
                self.assertLessEqual(len(set(result.values())), 1)
                self.assertTrue(set(result.values()) <= common)

    def test_seed_order_and_unrelated_additions(self):
        records = [
            record("β", *PARTITIONS, related=("a",)),
            record("a", *PARTITIONS),
            record("c", *PARTITIONS),
            record("x", "search", related=("c",)),
        ]
        expected = plan(records, seed="trial 1")
        self.assertEqual(expected["β"], expected["a"])
        for order in permutations(records):
            result = plan(iter(order), seed="trial 1")
            self.assertEqual(list(result.items()), list(expected.items()))
        extra = record("0", "training")
        extended = plan([extra, *records], seed="trial 1")
        self.assertEqual(extended, {**expected, "0": "training"})

    def test_approximate_weights_for_independent_groups(self):
        records = [record(str(i), *PARTITIONS) for i in range(2000)]
        result = plan(records)
        self.assertEqual(result, plan(records, seed="0"))
        self.assertNotEqual(result, plan(records, seed="1"))
        counts = Counter(result.values())
        for part, target in zip(PARTITIONS, (0.8, 0.1, 0.1), strict=True):
            self.assertAlmostEqual(counts[part] / len(records), target, delta=0.04)
