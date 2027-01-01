"""Compare the published inventory format with the Python reader."""

import unittest
from dataclasses import fields
from pathlib import Path

from englib.inventory import parse_inventory, read_json, to_inventory
from englib.model import PARTITIONS, LibraryError, Source

try:
    from jsonschema import Draft202012Validator
except ImportError:
    Draft202012Validator = None


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = read_json(ROOT / "englib" / "inventory.schema.json")
EXAMPLE = read_json(ROOT / "examples" / "inventory.json")
SOURCE = {"id": "manual-1", "revision": "A", "family": "manual"}


class InventorySchemaTests(unittest.TestCase):
    def test_schema_tracks_python_records(self):
        source = SCHEMA["$defs"]["source"]
        properties = source["properties"]
        self.assertEqual(set(properties), {field.name for field in fields(Source)})
        self.assertEqual(set(source["required"]), set(SOURCE))
        self.assertEqual(set(properties["uses"]["items"]["enum"]), {"search", *PARTITIONS})
        exported = to_inventory(parse_inventory(EXAMPLE))
        self.assertEqual(set(exported), set(SCHEMA["required"]))
        self.assertEqual(exported["version"], SCHEMA["properties"]["version"]["const"])
        self.assertEqual(parse_inventory(exported), parse_inventory(EXAMPLE))


@unittest.skipUnless(Draft202012Validator, "Install jsonschema for Draft 2020-12 validation")
class SchemaValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Draft202012Validator.check_schema(SCHEMA)
        cls.validator = Draft202012Validator(SCHEMA)

    def test_valid_inventories(self):
        other = dict(
            SOURCE,
            id="manual-2",
            revision="B",
            related=["manual-1"],
            title="Café manual",
            path="docs/manual..txt",
            uses=["development"],
        )
        for rows in ([], [SOURCE], [SOURCE, other], EXAMPLE["sources"]):
            inventory = {"version": 1, "sources": rows}
            self.validator.validate(inventory)
            self.validator.validate(to_inventory(parse_inventory(inventory)))

    def test_invalid_structure(self):
        invalid = [
            {"version": 2, "sources": []},
            {"version": True, "sources": []},
            {"version": 1, "sources": {}},
            {"version": 1, "sources": [], "extra": 0},
            {"version": 1, "sources": [{}]},
        ]
        for field, values in {
            "extra": [0],
            "revision": [1, ""],
            "title": [None, " padded", "tab\there"],
            "uses": ["search", ["unknown"], ["search", "search"]],
            "related": [[1], ["a", "a"]],
            "path": ["/absolute", "docs//a", "a/.", "../a", "a/../b", "a/", "C:a", "a\\b"],
            "sha256": ["A" * 64, "a" * 63, "a" * 64 + "\n"],
        }.items():
            for value in values:
                invalid.append({"version": 1, "sources": [{**SOURCE, field: value}]})
        for inventory in invalid:
            with self.subTest(inventory=inventory):
                self.assertFalse(self.validator.is_valid(inventory))
                with self.assertRaises(LibraryError):
                    parse_inventory(inventory)

    def test_runtime_identity_and_link_checks(self):
        for rows in (
            [SOURCE, dict(SOURCE, revision="B")],
            [dict(SOURCE, path="a"), dict(SOURCE, id="manual-2", path="a")],
            [dict(SOURCE, related=["manual-1"])],
            [dict(SOURCE, related=["missing"])],
        ):
            inventory = {"version": 1, "sources": rows}
            self.validator.validate(inventory)
            with self.assertRaises(LibraryError):
                parse_inventory(inventory)
