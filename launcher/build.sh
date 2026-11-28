#!/usr/bin/env bash
# Build build/DeepBlue.apk without Gradle: aapt2 -> javac -> d8 -> zipalign -> apksigner.
# Needs ../android-sdk (platform 34, build-tools 35.0.0: 34's d8 crashes on JDK 21 inner classes) and a JDK.
set -euo pipefail
cd "$(dirname "$0")"
BT=../android-sdk/build-tools/35.0.0
JAR=../android-sdk/platforms/android-34/android.jar
AAPT2=aapt2 D8=d8 ZIPALIGN=zipalign APKSIGNER=apksigner
# Windows (Git Bash): Google's Windows build-tools sit beside the macOS ones, in 35.0.0-windows
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*)
  BT=../android-sdk/build-tools/35.0.0-windows AAPT2=aapt2.exe D8=d8.bat ZIPALIGN=zipalign.exe APKSIGNER=apksigner.bat
  export MSYS_NO_PATHCONV=1 ;;
esac
# zip isn't part of Git for Windows; Python's zipfile does the one job it has here
add_to_zip() { if command -v zip >/dev/null; then (cd "$(dirname "$1")" && zip -q "$(basename "$1")" "$2");
  else python -c "import sys,zipfile; z=zipfile.ZipFile(sys.argv[1],'a',zipfile.ZIP_DEFLATED); z.write(sys.argv[2],'$2'); z.close()" "$1" "$(dirname "$1")/$2"; fi; }

# macOS: /usr/bin/java is only a stub unless a JDK is installed; fall back to Homebrew's keg-only openjdk.
if ! java -version >/dev/null 2>&1 && [ "$(uname)" = Darwin ]; then
  for jdk in "${JAVA_HOME:-}" "$(/usr/libexec/java_home 2>/dev/null || true)" \
             /opt/homebrew/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home \
             /usr/local/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home \
             /opt/homebrew/opt/openjdk/libexec/openjdk.jdk/Contents/Home; do
    [ -n "$jdk" ] && [ -x "$jdk/bin/javac" ] && { export JAVA_HOME="$jdk" PATH="$jdk/bin:$PATH"; break; }
  done
  java -version >/dev/null 2>&1 || { echo "No JDK found. Run ../setup-macos.sh (or: brew install openjdk@17)"; exit 1; }
fi

rm -rf build && mkdir -p build/gen build/classes
"$BT/$AAPT2" compile --dir res -o build/res.zip
"$BT/$AAPT2" link -o build/unsigned.apk -I "$JAR" --manifest AndroidManifest.xml -A assets \
  --java build/gen --min-sdk-version 31 --target-sdk-version 31 --version-code 1 --version-name 1.0 build/res.zip
javac --release 11 -Xlint:-options -classpath "$JAR" -d build/classes $(find src build/gen -name '*.java')
"$BT/$D8" --release --min-api 31 --lib "$JAR" --output build $(find build/classes -name '*.class')
add_to_zip build/unsigned.apk classes.dex
"$BT/$ZIPALIGN" -f 4 build/unsigned.apk build/aligned.apk
# debug key, gitignored; if it is ever lost, uninstall the app before installing a build signed with a new one
[ -f debug.keystore ] || keytool -genkeypair -keystore debug.keystore -storepass android -keypass android \
  -alias debug -keyalg RSA -keysize 2048 -validity 10000 -dname CN=DeepBlue
"$BT/$APKSIGNER" sign --ks debug.keystore --ks-pass pass:android --out build/DeepBlue.apk build/aligned.apk
echo "built $(pwd)/build/DeepBlue.apk"
