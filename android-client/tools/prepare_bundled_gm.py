"""Package a pinned redistributable Qwen model without storing weights in Git."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil


CLIENT = Path(__file__).resolve().parents[1]
LICENSE_SHA256 = "bbedc3fda3305820b977265f01b8619d87570a6739de3a5582c3464840f1e57a"
MODELS = {
    "qwen35-2b": {
        "label": "Qwen3.5-2B · встроенный",
        "model": "Qwen/Qwen3.5-2B",
        "size": 1280835840,
        "sha256": "aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223",
        "source": "https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/f6d5376be1edb4d416d56da11e5397a961aca8ae/Qwen3.5-2B-Q4_K_M.gguf",
    },
    "qwen35-08b": {
        "label": "Qwen3.5-0.8B · встроенный",
        "model": "Qwen/Qwen3.5-0.8B",
        "size": 492605696,
        "sha256": "619917ae92f61eb6515a7070e944a0a7c2b198a2cf6536386f475485188a36ff",
        "source": "https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF/resolve/6ab461498e2023f6e3c1baea90a8f0fe38ab64d0/Qwen3.5-0.8B-IQ4_XS.gguf",
    },
}


def prepare(variant, source, license_file, destination):
    model = MODELS[variant]
    with source.open("rb") as handle:
        if source.stat().st_size != model["size"] or hashlib.file_digest(handle, "sha256").hexdigest() != model["sha256"]:
            raise ValueError("Bundled model size or SHA-256 mismatch")
    license_text = license_file.read_bytes()
    if hashlib.sha256(license_text).hexdigest() != LICENSE_SHA256:
        raise ValueError("Unexpected Qwen license text")
    destination.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination / "model.gguf")
    (destination / "model.json").write_text(json.dumps(model, ensure_ascii=False) + "\n", encoding="utf-8")
    (destination / "name.txt").write_text(model["label"] + "\n", encoding="utf-8")
    (destination / "LICENSE.txt").write_bytes(license_text)
    (destination / "NOTICE.txt").write_text(f"Model published by {model['model']}.\n"
        f"Quantized file published by Unsloth\n{model['source']}\n"
        "Distributed under the Apache License, Version 2.0.\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", default="qwen35-2b", choices=MODELS)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--license", required=True, type=Path)
    parser.add_argument("--destination", default=CLIENT / "build/native-assets/gm", type=Path)
    options = parser.parse_args()
    prepare(options.variant, options.source, options.license, options.destination)
