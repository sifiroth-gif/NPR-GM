"""Prepare the immutable public NPR source asset for the application build."""
import argparse
from pathlib import Path
import shutil
import sys
import tempfile
import urllib.request

CLIENT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CLIENT / "src/main/python"))
from mobile_engine import NPR_REVISION, verify_code
from npr_mobile import extract


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="Use an already fetched archive of the pinned revision")
    args = parser.parse_args()
    asset = CLIENT / "build/native-assets/npr-engine.zip"
    asset.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=asset.parent) as tmp:
        stage = Path(tmp) / "bundle.zip"
        if args.source:
            shutil.copyfile(args.source, stage)
        elif asset.is_file():
            shutil.copyfile(asset, stage)
        else:
            url = f"https://codeload.github.com/sifiroth-gif/NPR/zip/{NPR_REVISION}"
            with urllib.request.urlopen(url, timeout=60) as source, stage.open("xb") as output:
                total = 0
                for block in iter(lambda: source.read(65536), b""):
                    total += len(block)
                    if total > 12 * 1024**2:
                        raise ValueError("Pinned NPR source archive exceeded 12 MiB")
                    output.write(block)
        code = Path(tmp) / "verify"
        extract(stage, code)
        verify_code(code, NPR_REVISION)
        stage.replace(asset)
    print(f"Pinned NPR runtime {NPR_REVISION} verified")


if __name__ == "__main__":
    main()
