"""Check that Android can seek within all Chaquopy assets in the built APK."""
import hashlib
import json
import struct
import sys
import zipfile


def verify(path):
    with zipfile.ZipFile(path) as apk, open(path, "rb") as data:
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
        if "assets/gm/model.gguf" in apk.namelist():
            model = json.loads(apk.read("assets/gm/model.json"))
            info = apk.getinfo("assets/gm/model.gguf")
            data.seek(info.header_offset + 26)
            name, extra = struct.unpack("<HH", data.read(4))
            offset = info.header_offset + 30 + name + extra
            if info.compress_type != zipfile.ZIP_STORED or info.file_size != model["size"] or offset % 32:
                raise ValueError("APK model must be uncompressed and aligned for direct mapping")
            with apk.open(info) as weights:
                if hashlib.file_digest(weights, "sha256").hexdigest() != model["sha256"]:
                    raise ValueError("APK model SHA-256 mismatch")


if __name__ == "__main__":
    verify(sys.argv[1])
