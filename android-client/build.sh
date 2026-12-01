#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
sdk="${ANDROID_SDK_ROOT:-${ANDROID_HOME:?SDK required}}"
ndk="$sdk/ndk/28.2.13676358"
bt="$sdk/build-tools/35.0.0"
jar="$sdk/platforms/android-35/android.jar"
out="$(mktemp -d)"
trap 'rm -rf "$out"' EXIT
mkdir -p "$out/classes" "$out/dex" "$out/payload/lib/arm64-v8a" "$out/payload/assets/licenses" "$out/test" dist
javac -encoding UTF-8 -d "$out/test" src/org/nprgm/client/ModelCatalog.java tests/org/nprgm/client/CatalogTest.java
java -cp "$out/test" org.nprgm.client.CatalogTest
git clone --depth 1 --branch b12678 https://github.com/ggml-org/llama.cpp.git "$out/llama"
git -C "$out/llama" rev-parse HEAD
cp "$out/llama/LICENSE" "$out/payload/assets/licenses/llama.cpp.txt"
cmake -S native -B "$out/native" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_TOOLCHAIN_FILE="$ndk/build/cmake/android.toolchain.cmake" -DANDROID_ABI=arm64-v8a -DANDROID_PLATFORM=android-26 -DANDROID_STL=c++_static -DLLAMA_SOURCE="$out/llama"
cmake --build "$out/native" --target npr_llama -j 4
cp "$out/native/libnpr_llama.so" "$out/payload/lib/arm64-v8a/"
"$bt/aapt2" link -I "$jar" --manifest AndroidManifest.xml -o "$out/base.apk"
javac -encoding UTF-8 --release 8 -classpath "$jar" -d "$out/classes" src/org/nprgm/client/*.java
jar cf "$out/classes.jar" -C "$out/classes" .
"$bt/d8" --lib "$jar" --min-api 26 --output "$out/dex" "$out/classes.jar"
cp "$out/dex/classes.dex" "$out/payload/"
(cd "$out/payload" && zip -q -r "$out/base.apk" classes.dex lib assets)
"$bt/zipalign" -f -P 16 4 "$out/base.apk" "$out/aligned.apk"
keytool -genkeypair -keystore "$out/lab.jks" -storepass android -keypass android -alias lab -keyalg RSA -keysize 2048 -validity 365 -dname "CN=NPR-GM Client,O=Prototype"
"$bt/apksigner" sign --ks "$out/lab.jks" --ks-key-alias lab --ks-pass pass:android --key-pass pass:android --out dist/NPR-GM-Client-0.4.apk "$out/aligned.apk"
"$bt/apksigner" verify --verbose --print-certs dist/NPR-GM-Client-0.4.apk
"$bt/aapt2" dump badging dist/NPR-GM-Client-0.4.apk
(cd dist && sha256sum NPR-GM-Client-0.4.apk > SHA256SUMS)
rm -f dist/*.idsig
