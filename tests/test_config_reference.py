import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from celine.world import World


def paths(node, prefix=""):
    """Normalize extensible maps and arrays to their documented schema paths."""
    if isinstance(node, dict):
        for key, value in node.items():
            dynamic = prefix in {"actors", "activities", "presence_variants", "windows[][1]"}
            name = f"{prefix}.{ '*' if dynamic else key }" if prefix else key
            yield name
            yield from paths(value, name)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            if prefix in {"windows", "feeds"}:
                name = prefix + "[]"
                if prefix == "windows":
                    yield name
            elif prefix in {"quiet_hours", "windows[]", "activities.*"}:
                name = f"{prefix}[{index}]"
                yield name
            else:
                continue  # The owning table row describes primitive list elements.
            yield from paths(value, name)


class ConfigurationReference(unittest.TestCase):
    def test_every_json_path_is_documented_and_shipped_defaults_match(self):
        root = Path("config")
        files = {name: json.loads((root / (name + ".json")).read_text())
                 for name in ("world", "cognition")}
        rows = {}
        for line in (root / "README.md").read_text().splitlines():
            if line.startswith("| `"):
                path, value, detail = line[2:].split(" | ", 2)
                path = path.strip("`")
                # The profile comparison table intentionally repeats setting IDs.
                rows.setdefault(path, value)
                self.assertTrue(detail.strip())
        expected = set().union(*(set(paths(doc)) for doc in files.values()))
        self.assertFalse(expected - rows.keys(), sorted(expected - rows.keys()))
        self.assertIn("feeds[].hours", rows)
        for root_values in files.values():
            for key, value in root_values.items():
                self.assertEqual(json.loads(rows[key].strip("`")), value, key)
                if key in {"sharing_weights", "importance_weights"}:
                    for part, weight in value.items():
                        self.assertEqual(json.loads(rows[f"{key}.{part}"].strip("`")), weight)
                if key == "quiet_hours":
                    for i, hour in enumerate(value):
                        self.assertEqual(json.loads(rows[f"quiet_hours[{i}]"].strip("`")), hour)

    def test_presets_load_and_have_no_unknown_settings(self):
        root = Path("config")
        presets = json.loads((root / "presets.json").read_text())
        originals = {name: json.loads((root / (name + ".json")).read_text())
                     for name in ("world", "cognition")}
        self.assertEqual(len(presets), 7)
        for name, overrides in presets.items():
            with self.subTest(profile=name), patch.dict(os.environ, {
                "CELINE_VISUAL_ENABLED": "", "CELINE_TIMEZONE": "",
            }):
                effective = {}
                for key, original in originals.items():
                    self.assertFalse(overrides[key].keys() - original.keys())
                    effective.update(original | overrides[key])
                validated = World(effective)
                for settings in overrides.values():
                    for key, value in settings.items():
                        self.assertEqual(validated.cfg[key], value)

    def test_invalid_relationships_and_nested_feed_values(self):
        base = dict(World().cfg)
        for update in (
            {"quiet_hours": [0, 24]}, {"checkin_chance": 1.5}, {"away_minutes": 2},
            {"feeds": [{"id": "x", "url": "https://example.org/rss", "topic": "topic", "hours": 0}]},
            {"windows": [["00:00", {"read": float("nan")}]]},
        ):
            with self.subTest(update=update), self.assertRaises(ValueError):
                World(base | update)
