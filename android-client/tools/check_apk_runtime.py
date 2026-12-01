"""Check that Android can seek within all Chaquopy assets in the built APK."""
import hashlib
import json
import sys
import zipfile


def verify(path):
    with zipfile.ZipFile(path) as apk:
        expected = json.loads(apk.read("assets/chaquopy/build.json"))["assets"]
        indexes = {"app.imy", "bootstrap.imy", "stdlib-common.imy", "stdlib-arm64-v8a.imy"}
        if not indexes.issubset(expected):
            raise ValueError("APK is missing Python archives")
        for name, digest in expected.items():
            asset = apk.getinfo("assets/chaquopy/" + name)
            if name.endswith(".imy") and asset.compress_type != zipfile.ZIP_STORED:
                raise ValueError(f"{name} must be stored uncompressed in the APK")
            if hashlib.sha1(apk.read(asset)).hexdigest() != digest:
                raise ValueError(f"Python asset checksum mismatch for {name}")
        for required in ("assets/npr-engine.zip", "lib/arm64-v8a/libpython3.11.so", "lib/arm64-v8a/libnpr_llama.so"):
            apk.getinfo(required)


if __name__ == "__main__":
    verify(sys.argv[1])
