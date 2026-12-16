"""Optional pinned ASR and speech synthesis backends."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import time
from urllib.parse import quote
from urllib.request import urlopen


MODELS = {
    "synthesis": ("k2-fsa/OmniVoice", "3fc979d1cd72492cd679c5ac2611e0d7ac047ba1"),
    "recognition": ("SYSTRAN/faster-whisper-small", "536b0662742c02347bc0e980a01041f333bce120"),
}
CACHE = Path(os.getenv("CELINE_VOICE_CACHE", ".voice-cache/models")).resolve()
TEXT = "The second measurement changed my mind about the first one."


def snapshot(name, download=False, direct=False):
    from huggingface_hub import snapshot_download

    repo, revision = MODELS[name]
    target = CACHE / "verified" / name / revision
    marker = target / ".complete"
    if marker.is_file() and marker.read_text(encoding="utf8").strip() == revision:
        return str(target)
    if direct:
        return download_direct(repo, revision, target)
    return snapshot_download(repo, revision=revision, cache_dir=CACHE,
                             local_files_only=not download, max_workers=3)


def download_direct(repo, revision, target):
    """Resume public HTTPS downloads and verify pinned file hashes."""
    if not target.is_dir():
        target.mkdir(parents=True, exist_ok=True)
    with urlopen(f"https://huggingface.co/api/models/{repo}/revision/{revision}?blobs=true", timeout=20) as response:
        metadata = json.load(response)
    if metadata["sha"] != revision:
        raise RuntimeError("Checkpoint metadata revision mismatch")

    def fetch(item):
        filename = item["rfilename"]
        destination = (target / filename).resolve()
        if not destination.is_relative_to(target):
            raise RuntimeError("Checkpoint metadata contains an invalid path")
        destination.parent.mkdir(parents=True, exist_ok=True)
        partial = destination.with_name(destination.name + ".part")
        size = item["size"]
        lfs = item.get("lfs")

        def verify(path):
            if not path.is_file() or path.stat().st_size != size:
                return False
            digest = hashlib.sha256() if lfs else hashlib.sha1(f"blob {size}\0".encode())
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
            return digest.hexdigest() == (lfs["sha256"] if lfs else item["blobId"])

        if verify(destination):
            return
        if not verify(partial):
            if partial.is_file() and partial.stat().st_size >= size:
                partial.unlink()
            subprocess.run(
                ["curl", "--fail", "--location", "--silent", "--show-error", "--retry", "2",
                 "--connect-timeout", "15", "--max-time", "1800", "--continue-at", "-",
                 "--output", str(partial),
                 f"https://huggingface.co/{repo}/resolve/{revision}/{quote(filename)}"],
                check=True,
            )
        if not verify(partial):
            raise RuntimeError(f"Checkpoint file failed integrity verification: {filename}")
        partial.replace(destination)
        print(f"Verified {repo}/{filename}", flush=True)

    with ThreadPoolExecutor(max_workers=3) as executor:
        list(executor.map(fetch, metadata["siblings"]))
    (target / ".complete").write_text(revision, encoding="utf8")
    return str(target)


def word_error_rate(expected, observed):
    import re

    reference, actual = (re.findall(r"\w+", text.casefold()) for text in (expected, observed))
    if not reference:
        raise ValueError("Empty reference transcript")
    previous = list(range(len(actual) + 1))
    for position, word in enumerate(reference, 1):
        current = [position]
        for column, other in enumerate(actual, 1):
            current.append(min(current[-1] + 1, previous[column] + 1,
                               previous[column - 1] + (word != other)))
        previous = current
    return previous[-1] / len(reference)


class Speech:
    input_rate = 16000
    output_rate = 24000

    def __init__(self, *, compute="int8_float16", steps=16, device_index=0,
                 design="female, low pitch", reference=None, reference_text=None):
        started = time.perf_counter()
        import torch

        if not torch.cuda.is_available() or not 0 <= device_index < torch.cuda.device_count():
            raise RuntimeError("The requested CUDA device is unavailable")
        if (reference is None) != (reference_text is None):
            raise ValueError("A voice reference and its transcript must be provided together")
        if os.name == "nt":
            # PyTorch ships the CUDA DLLs used by CTranslate2 on Windows.
            self.dll_directory = os.add_dll_directory(str(Path(torch.__file__).parent / "lib"))
        # Transformers 5.26 defaults to fetching optional Hub kernels. The
        # packaged CUDA implementation keeps both speech models offline.
        os.environ["USE_HUB_KERNELS"] = "0"
        from faster_whisper import WhisperModel
        from omnivoice import OmniVoice

        self.torch, self.device = torch, torch.device(f"cuda:{device_index}")
        self.compute, self.steps = compute, steps
        self.tts = OmniVoice.from_pretrained(snapshot("synthesis"), device_map=str(self.device),
                                            dtype=torch.float16, use_kernels=False, local_files_only=True)
        if next(self.tts.parameters()).device != self.device:
            raise RuntimeError("OmniVoice is not executing on the selected CUDA device")
        self.asr = WhisperModel(snapshot("recognition"), device="cuda",
                                device_index=device_index, compute_type=compute)
        if self.asr.model.device != "cuda":
            raise RuntimeError("Whisper is not executing on CUDA")
        if reference is None:
            # Use one synthetic reference per operating session. Seed its generation
            # so the same settings give the same design across restarts.
            with torch.random.fork_rng(devices=[device_index]):
                torch.manual_seed(797)
                reference_text = TEXT
                waveform = self.tts.generate(text=reference_text, instruct=design, num_step=16)[0]
            reference = (waveform, self.output_rate)
        self.prompt = self.tts.create_voice_clone_prompt(ref_audio=reference, ref_text=reference_text)
        self.load_seconds = round(time.perf_counter() - started, 2)

    def synthesize(self, text):
        waveform = self.tts.generate(text=text, voice_clone_prompt=self.prompt, num_step=self.steps)[0]
        self.torch.cuda.synchronize(self.device)
        return waveform

    def transcribe(self, waveform):
        segments, _ = self.asr.transcribe(waveform, beam_size=1, condition_on_previous_text=False)
        return " ".join(segment.text.strip() for segment in segments).strip()

    def doctor(self, runs):
        import numpy as np
        from scipy.signal import resample_poly

        tts, asr, sequential, transcripts, rtf = [], [], [], [], []
        self.torch.cuda.reset_peak_memory_stats(self.device)
        for _ in range(runs):
            began = time.perf_counter()
            waveform = self.synthesize(TEXT)
            rendered = time.perf_counter()
            transcript = self.transcribe(np.asarray(resample_poly(waveform, 2, 3), dtype=np.float32))
            recognized = time.perf_counter()
            tts.append(round((rendered - began) * 1000))
            asr.append(round((recognized - rendered) * 1000))
            sequential.append(round((recognized - began) * 1000))
            transcripts.append(transcript)
            rtf.append(round((rendered - began) * self.output_rate / len(waveform), 4))
        if not all(transcripts):
            raise RuntimeError("Recognition did not return a transcript")
        free, total = self.torch.cuda.mem_get_info(self.device)
        try:
            gpu_status = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=index,driver_version,memory.used", "--format=csv,noheader"],
                text=True, timeout=5,
            ).strip().splitlines()
        except (OSError, subprocess.SubprocessError):
            gpu_status = []
        timings = {}
        for name, values in (("synthesis", tts), ("recognition", asr), ("sequential", sequential)):
            timings[name] = {
                "p50_ms": statistics.median(values),
                "p95_ms": sorted(values)[math.ceil(0.95 * len(values)) - 1],
                "samples": len(values),
            }
        return {
            "revisions": MODELS, "gpu": self.torch.cuda.get_device_name(self.device),
            "cuda": self.torch.version.cuda, "device": str(self.device), "cuda_dtypes": [self.compute, "float16"],
            "free_vram_bytes": free, "total_vram_bytes": total, "gpu_status": gpu_status,
            "packages": {name: importlib.metadata.version(name) for name in
                         ("torch", "torchaudio", "omnivoice", "faster-whisper", "ctranslate2")},
            "steps": self.steps, "synthesis_ms": tts, "recognition_ms": asr,
            "sequential_ms": sequential, "summary": timings, "synthesis_rtf": rtf,
            "pytorch_peak_allocated_bytes": self.torch.cuda.max_memory_allocated(self.device),
            "sample": TEXT, "transcripts": transcripts,
            "synthetic_loopback_word_error_rates": [word_error_rate(TEXT, text) for text in transcripts],
            "load_seconds": self.load_seconds,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("download", "doctor"))
    parser.add_argument("--accept-noncommercial-weights", action="store_true")
    parser.add_argument("--direct", action="store_true", help="Use resumable HTTPS and verify each file hash")
    parser.add_argument("--model", choices=tuple(MODELS), help="Download a single checkpoint")
    parser.add_argument("--runs", type=int, choices=range(1, 31), default=5)
    parser.add_argument("--steps", type=int, choices=range(4, 65), default=16)
    parser.add_argument("--compute", choices=("float16", "int8_float16"), default="int8_float16")
    parser.add_argument("--device", type=int, default=0)
    args = parser.parse_args()
    if args.command == "download":
        if not args.accept_noncommercial_weights:
            parser.error("OmniVoice download requires --accept-noncommercial-weights")
        for name in (args.model,) if args.model else MODELS:
            print(name, snapshot(name, download=True, direct=args.direct), flush=True)
    else:
        print(json.dumps(Speech(compute=args.compute, steps=args.steps,
                                device_index=args.device).doctor(args.runs), indent=2))


if __name__ == "__main__":
    main()
