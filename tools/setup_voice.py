"""Install isolated CUDA speech dependencies and download pinned model snapshots."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import venv


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--accept-noncommercial-weights", required=True, action="store_true")
    parser.parse_args()
    cache = ROOT / ".voice-cache"
    cache.mkdir(exist_ok=True)
    if shutil.disk_usage(cache).free < 15 * 1024**3:
        raise SystemExit("Voice setup requires 15 GiB of free disk space for CUDA and model caches")
    environment = ROOT / ".voice-venv"
    interpreter = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not interpreter.exists():
        venv.EnvBuilder(with_pip=True).create(environment)
    pip = [str(interpreter), "-m", "pip", "--cache-dir", str(cache / "pip"), "install"]
    subprocess.run(
        [*pip, "torch==2.8.0+cu128", "torchaudio==2.8.0+cu128",
         "--extra-index-url", "https://download.pytorch.org/whl/cu128"],
        cwd=ROOT, check=True,
    )
    constraints = ["-c", "requirements-voice-win-py313.lock"] if (
        os.name == "nt" and sys.version_info[:2] == (3, 13)
    ) else []
    subprocess.run([*pip, "-r", "requirements.txt", "-r", "requirements-voice.txt", "sounddevice==0.5.6", *constraints],
                   cwd=ROOT, check=True)
    subprocess.run([str(interpreter), "-m", "pip", "check"], cwd=ROOT, check=True)
    subprocess.run([str(interpreter), "-m", "celine.speech", "download",
                    "--direct", "--accept-noncommercial-weights"], cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
