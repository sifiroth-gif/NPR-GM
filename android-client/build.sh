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
PYTHONPATH=src/main/python python3 -m unittest discover -s tests -p test_npr_mobile.py -v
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
"$bt/zipalign" -f -P 16 4 "$apk" "$out/aligned.apk"
keytool -genkeypair -keystore "$out/lab.jks" -storepass android -keypass android -alias lab -keyalg RSA -keysize 2048 -validity 365 -dname "CN=NPR-GM Client,O=Prototype"
"$bt/apksigner" sign --ks "$out/lab.jks" --ks-key-alias lab --ks-pass pass:android --key-pass pass:android --out dist/NPR-GM-Client-0.6.apk "$out/aligned.apk"
"$bt/apksigner" verify --verbose --print-certs dist/NPR-GM-Client-0.6.apk
"$bt/aapt2" dump badging dist/NPR-GM-Client-0.6.apk
(cd dist && sha256sum NPR-GM-Client-0.6.apk > SHA256SUMS)
rm -f dist/*.idsig
