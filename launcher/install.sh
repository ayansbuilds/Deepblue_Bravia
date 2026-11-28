#!/usr/bin/env bash
# Install DeepBlue on the TV and make it the Home screen.   ./install.sh          (after ./build.sh)
# Put Google TV's home back:                                 ./install.sh restore   (same as ./switch.sh google)
# TV address via TV=<tv-ip>:<port> (required). To swap between DeepBlue and other launchers later, use ./switch.sh.
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$PWD/../platform-tools:$PATH" ANDROID_SERIAL="${TV:?set TV=<tv-ip>:<port>}"
. ./lib.sh   # why Google TV's apps get disabled, and how Wi-Fi is kept safe
tv_ready

if [ "${1:-}" = restore ]; then
  stock_on
  echo "Google TV home restored; DeepBlue is still installed (adb uninstall $DEEPBLUE to remove it)."
  exit 0
fi

adb install -r build/DeepBlue.apk
tv am start -W -n "$DEEPBLUE/.Home" >/dev/null  # first start creates the media slot folder
if [ -f tv-media/art.intro.mp4 ] && [ -f tv-media/art.loop.mp4 ]; then
  adb push tv-media/art.intro.mp4 tv-media/art.loop.mp4 "/sdcard/Android/data/$DEEPBLUE/files/"
fi
# Web themes: Static always (Back > menu, or ./switch.sh deepblue static); the deck page only once its game files are built.
tv mkdir -p "/sdcard/Android/data/$DEEPBLUE/files/web"
adb push prototype/static.html "/sdcard/Android/data/$DEEPBLUE/files/web/"
# Deck theme: its page, plus the game files make_assets.py built (if you built them). Back twice on the remote switches to it.
if [ -f prototype/deck/bg.png ]; then
  tv mkdir -p "/sdcard/Android/data/$DEEPBLUE/files/web"
  adb push prototype/deck.html prototype/deck "/sdcard/Android/data/$DEEPBLUE/files/web/"
fi
# Signalis theme: its page, plus the game files signalis/make_assets.py built (the page also runs without them).
adb push prototype/signalis.html "/sdcard/Android/data/$DEEPBLUE/files/web/"
[ -f prototype/signalis/title.png ] && adb push prototype/signalis "/sdcard/Android/data/$DEEPBLUE/files/web/"
set_home "$DEEPBLUE"
