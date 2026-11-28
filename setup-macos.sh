#!/usr/bin/env bash
# One-time macOS setup with Homebrew: adb, a JDK, and the Android SDK pieces build.sh needs in ./android-sdk.
# Usage: ./setup-macos.sh            (add "--no-sdk" if you only want adb for debloat.sh)
set -euo pipefail
cd "$(dirname "$0")"
command -v brew >/dev/null || { echo "Install Homebrew first: https://brew.sh"; exit 1; }

brew install android-platform-tools          # adb
[ "${1:-}" = --no-sdk ] && { echo "adb ready: $(command -v adb)"; exit 0; }

brew install openjdk@17                          # JDK for javac/keytool/d8
brew install --cask android-commandlinetools     # sdkmanager
export JAVA_HOME="$(brew --prefix openjdk@17)/libexec/openjdk.jdk/Contents/Home"
export PATH="$JAVA_HOME/bin:$PATH"

# `yes` dies of SIGPIPE when sdkmanager stops reading, which pipefail would count as a failure
yes | sdkmanager --sdk_root="$PWD/android-sdk" --licenses >/dev/null || true
sdkmanager --sdk_root="$PWD/android-sdk" "platforms;android-34" "build-tools;35.0.0" | tr '\r' '\n' | grep -v '^\[' || true
[ -f android-sdk/platforms/android-34/android.jar ] && [ -x android-sdk/build-tools/35.0.0/aapt2 ] \
  || { echo "SDK install failed: see the sdkmanager output above."; exit 1; }
echo "Done. Build the home screen with: cd launcher && ./build.sh"
