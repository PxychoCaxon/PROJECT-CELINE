"""Materialize the chosen override into a new directory without overwriting configuration."""

import argparse
import json
from pathlib import Path


def main():
    root = Path(__file__).resolve().parent.parent / "config"
    presets = json.loads((root / "presets.json").read_text(encoding="utf8"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=sorted(presets))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    profile = presets[args.profile]
    files = {}
    for name in ("cognition", "world"):
        base = json.loads((root / f"{name}.json").read_text(encoding="utf8"))
        overrides = profile[name]
        if overrides.keys() - base.keys():
            raise ValueError("profile contains unknown configuration keys")
        files[name] = json.dumps({**base, **overrides}, ensure_ascii=False, indent=2) + "\n"
    args.output.mkdir()
    for name, contents in files.items():
        (args.output / f"{name}.json").write_text(contents, encoding="utf8")


if __name__ == "__main__":
    main()
