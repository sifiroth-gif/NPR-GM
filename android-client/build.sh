#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
sdk="${ANDROID_SDK_ROOT:-${ANDROID_HOME:?SDK required}}"
ndk="$sdk/ndk/28.2.13676358"
bt="$sdk/build-tools/35.0.0"
out="$(mktemp -d)"
trap 'rm -rf "$out"' EXIT
mkdir -p "$out/test" build/native-libs/arm64-v8a build/native-assets/licenses dist
javac -encoding UTF-8 -d "$out/test" src/org/nprgm/client/ModelCatalog.java tests/org/nprgm/client/CatalogTest.java
java -cp "$out/test" org.nprgm.client.CatalogTest
python3 tools/prepare_engine.py
PYTHONPATH=src/main/python NPR_BUNDLED_ENGINE_ZIP="$PWD/build/native-assets/npr-engine.zip" python3 -m unittest discover -s tests -v
git clone --depth 1 --branch b12678 https://github.com/ggml-org/llama.cpp.git "$out/llama"
git -C "$out/llama" rev-parse HEAD
cp "$out/llama/LICENSE" build/native-assets/licenses/llama.cpp.txt
cmake -S native -B "$out/native" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_TOOLCHAIN_FILE="$ndk/build/cmake/android.toolchain.cmake" -DANDROID_ABI=arm64-v8a -DANDROID_PLATFORM=android-26 -DANDROID_STL=c++_static -DLLAMA_SOURCE="$out/llama"
cmake --build "$out/native" --target npr_llama -j 4
cp "$out/native/libnpr_llama.so" build/native-libs/arm64-v8a/
rustup target add aarch64-linux-android
toolchain="$ndk/toolchains/llvm/prebuilt/linux-x86_64/bin"
export CARGO_TARGET_AARCH64_LINUX_ANDROID_LINKER="$toolchain/aarch64-linux-android26-clang"
export CC_aarch64_linux_android="$toolchain/aarch64-linux-android26-clang"
export AR_aarch64_linux_android="$toolchain/llvm-ar"
export CARGO_TARGET_DIR="$out/rust-target"
export CARGO_TARGET_AARCH64_LINUX_ANDROID_RUSTFLAGS="-C link-arg=-Wl,-z,max-page-size=16384"
cargo build --manifest-path tokenizer-native/Cargo.toml --release --target aarch64-linux-android
cp "$out/rust-target/aarch64-linux-android/release/libnpr_tokenizer.so" build/native-libs/arm64-v8a/
gradle --no-daemon assembleRelease
apk="$(find build/outputs/apk/release -name '*-unsigned.apk' -type f | head -1)"
test -n "$apk"
python3 tools/check_apk_runtime.py "$apk"
"$bt/zipalign" -f -P 16 4 "$apk" "$out/aligned.apk"
version="$(sed -n "s/^[[:space:]]*versionName '\([0-9.]*\)'.*/\1/p" build.gradle)"
test -n "$version"
artifact="dist/NPR-GM-$version.apk"
if [ -n "${NPR_SIGNING_KEYSTORE:-}" ]; then
    : "${NPR_SIGNING_STOREPASS:?Signing password required}"
    "$bt/apksigner" sign --ks "$NPR_SIGNING_KEYSTORE" --ks-key-alias "${NPR_SIGNING_ALIAS:-npr-gm}" \
        --ks-pass env:NPR_SIGNING_STOREPASS --out "$artifact" "$out/aligned.apk"
else
    artifact="dist/NPR-GM-$version-ci.apk"
    keytool -genkeypair -keystore "$out/ci.jks" -storepass android -keypass android \
        -alias ci -keyalg RSA -keysize 2048 -validity 365 -dname "CN=NPR GM CI"
    "$bt/apksigner" sign --ks "$out/ci.jks" --ks-key-alias ci --ks-pass pass:android \
        --out "$artifact" "$out/aligned.apk"
fi
"$bt/apksigner" verify --verbose --print-certs "$artifact"
"$bt/zipalign" -c -P 16 4 "$artifact"
"$bt/aapt2" dump badging "$artifact"
(cd dist && sha256sum "${artifact##*/}" > SHA256SUMS)
rm -f dist/*.idsig
