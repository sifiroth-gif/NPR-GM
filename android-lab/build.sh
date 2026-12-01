#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
sdk="${ANDROID_SDK_ROOT:-${ANDROID_HOME:?Android SDK required}}"
jar="$sdk/platforms/android-35/android.jar"
bt="$sdk/build-tools/35.0.0"
test -f "$jar"
test -x "$bt/aapt2"
out="$(mktemp -d)"
trap 'rm -rf "$out"' EXIT
mkdir -p "$out/classes" "$out/test" "$out/dex" dist
javac -encoding UTF-8 -d "$out/test" src/org/nprgm/prototype/Demo.java tests/org/nprgm/prototype/DemoTest.java
java -cp "$out/test" org.nprgm.prototype.DemoTest
"$bt/aapt2" link -I "$jar" --manifest AndroidManifest.xml -o "$out/base.apk"
javac -encoding UTF-8 --release 8 -classpath "$jar" -d "$out/classes" src/org/nprgm/prototype/*.java
jar cf "$out/classes.jar" -C "$out/classes" .
"$bt/d8" --lib "$jar" --min-api 26 --output "$out/dex" "$out/classes.jar"
(cd "$out/dex" && zip -q "$out/base.apk" classes.dex)
"$bt/zipalign" -f -p 4 "$out/base.apk" "$out/aligned.apk"
keytool -genkeypair -keystore "$out/lab.jks" -storepass android -keypass android -alias lab -keyalg RSA -keysize 2048 -validity 365 -dname "CN=NPR-GM Lab,O=Prototype"
"$bt/apksigner" sign --ks "$out/lab.jks" --ks-key-alias lab --ks-pass pass:android --key-pass pass:android --out dist/NPR-GM-Lab-0.1.apk "$out/aligned.apk"
"$bt/apksigner" verify --verbose --print-certs dist/NPR-GM-Lab-0.1.apk
"$bt/aapt2" dump badging dist/NPR-GM-Lab-0.1.apk
(cd dist && sha256sum NPR-GM-Lab-0.1.apk > SHA256SUMS)
rm -f dist/*.idsig
