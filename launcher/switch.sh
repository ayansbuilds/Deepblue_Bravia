#!/usr/bin/env bash
# Swap the TV's Home screen between launchers, and DeepBlue's themes. TV address via TV=<tv-ip>:<port>.
#
#   ./switch.sh                       list: what's Home now, launchers on the TV, launchers it can fetch
#   ./switch.sh deepblue [persona|static|deck|signalis]  DeepBlue (built and installed if needed), optionally picking its theme
#   ./switch.sh plume                 a launcher from launchers.conf: downloads its latest GitHub release (asks first),
#                                     installs it and makes it Home. Add -y to skip the question.
#   ./switch.sh com.some.launcher     any launcher already installed on the TV, by app id
#   ./switch.sh google                back to Google TV's own home screen
#   ./switch.sh remove <name|app id>  uninstall a launcher (switch away from it first)
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$PWD/../platform-tools:$PATH" ANDROID_SERIAL="${TV:?set TV=<tv-ip>:<port>}"
# Git Bash on Windows rewrites arguments like /sdcard/... into Windows paths; keep them as typed
export MSYS_NO_PATHCONV=1
. ./lib.sh
AAPT2=../android-sdk/build-tools/35.0.0/aapt2
CACHE=cache  # downloaded APKs (ignored by git)

yes=no
args=()
for a in "$@"; do if [ "$a" = -y ]; then yes=yes; else args+=("$a"); fi; done
set -- "${args[@]+"${args[@]}"}"

# launchers.conf as "name|repo|appid|about" lines, comments and spaces stripped
catalog() { grep -vE '^\s*(#|$)' launchers.conf | awk -F'|' '{for(i=1;i<=NF;i++){gsub(/^ +| +$/,"",$i)}; print $1"|"$2"|"$3"|"$4}'; }
entry() { catalog | awk -F'|' -v n="$1" '$1==n'; }

list() {
  local home installed
  home=$(home_role); installed=$(home_apps)
  echo "Home now: ${home:-?}"
  echo
  echo "Launchers on the TV (./switch.sh <name or app id>):"
  # Google TV's home is always listed: it drops out of the TV's list while it is disabled for another launcher
  printf '  %s google    (%s)\n' "$( [ "$home" = "$LAUNCHER" ] && echo '*' || echo ' ')" "$LAUNCHER"
  for p in $installed; do
    [ "$p" = "$LAUNCHER" ] && continue
    local name=$p n
    if [ "$p" = "$DEEPBLUE" ]; then
      name="deepblue  ($p)"
    else
      n=$(catalog | awk -F'|' -v p="$p" '$3==p{print $1}')
      if [ -n "$n" ]; then name="$n  ($p)"; fi
    fi
    printf '  %s %s\n' "$( [ "$p" = "$home" ] && echo '*' || echo ' ')" "$name"
  done
  echo
  echo "Can fetch from GitHub (launchers.conf):"
  catalog | while IFS='|' read -r n repo id about; do
    [ -n "$id" ] && grep -qx "$id" <<<"$installed" && continue
    printf '    %-11s %s  (github.com/%s)\n' "$n" "$about" "$repo"
  done
  echo
  echo "DeepBlue themes: ./switch.sh deepblue persona | static | deck | signalis"
}

# Download and install a launchers.conf entry; prints its app id.
fetch() {
  local name=$1 repo id about tag asset url size sha abis file pkg
  IFS='|' read -r name repo id about <<<"$(entry "$name")"
  abis=$(tv getprop ro.product.cpu.abilist)
  IFS=$'\t' read -r tag asset url size sha <<<"$(python3 -I gh_release.py "$repo" "$abis")" || exit 1
  [ -n "$url" ] || exit 1
  echo "$name: $asset ($((size / 1024)) KB), release $tag of github.com/$repo" >&2
  if [ "$yes" != yes ]; then
    read -r -p "Download it and install it on the TV? [y/N] " ok </dev/tty
    [[ $ok == [yY]* ]] || { echo "Cancelled." >&2; exit 1; }
  fi
  mkdir -p "$CACHE"
  file="$CACHE/$name-$tag.apk"
  if [ ! -s "$file" ]; then
    curl -fL --progress-bar -o "$file.part" "$url" >&2
    mv "$file.part" "$file"
  fi
  if [ "$sha" != - ]; then
    [ "$(shasum -a 256 "$file" | cut -d' ' -f1)" = "$sha" ] || { rm -f "$file"; echo "Checksum mismatch: download discarded." >&2; exit 1; }
  fi
  pkg=$("$AAPT2" dump badging "$file" 2>/dev/null | sed -n "s/^package: name='\([^']*\)'.*/\1/p")
  [ -n "$pkg" ] || { echo "$file is not a valid APK." >&2; exit 1; }
  if [ -n "$id" ] && [ "$pkg" != "$id" ]; then
    echo "The APK is $pkg, not $id as launchers.conf expects. Not installing it." >&2; exit 1
  fi
  adb install -r "$file" >&2
  echo "$pkg"
}

cmd=${1:-list}
case $cmd in
  list|ls) tv_ready; list ;;
  google|stock)
    tv_ready; stock_on; set_home "$LAUNCHER" ;;
  deepblue)
    tv_ready
    theme=${2:-}
    # persona is drawn by the app; every other theme is a page, prototype/<theme>.html
    if [ -n "$theme" ] && [ "$theme" != persona ] && [ ! -f "prototype/$theme.html" ]; then
      echo "DeepBlue themes: persona $(cd prototype && ls *.html | grep -v '^index' | sed 's/\.html$//' | tr '\n' ' ')"; exit 1
    fi
    if ! is_installed "$DEEPBLUE"; then [ -f build/DeepBlue.apk ] || ./build.sh; TV=$ANDROID_SERIAL ./install.sh; fi
    if [ "$theme" = deck ] && [ ! -f prototype/deck/bg.png ]; then
      echo "The deck theme needs the game files make_assets.py builds (see README)."; exit 1
    fi
    if [ -n "$theme" ] && [ "$theme" != persona ]; then  # (re)send the page, so edits reach the TV
      tv mkdir -p "/sdcard/Android/data/$DEEPBLUE/files/web"
      adb push -q "prototype/$theme.html" "/sdcard/Android/data/$DEEPBLUE/files/web/" >/dev/null
      # a theme's own folder (game files built by its make_assets.py), if it has one
      # (file by file into a folder made first: Windows adb can't create folders under Android/data on Android 14)
      if [ -d "prototype/$theme" ]; then
        tv mkdir -p "/sdcard/Android/data/$DEEPBLUE/files/web/$theme"
        for f in "prototype/$theme"/*; do
          [ -f "$f" ] || continue; case $f in *.py) continue ;; esac
          adb push -q "$f" "/sdcard/Android/data/$DEEPBLUE/files/web/$theme/" >/dev/null || exit 1
        done
      fi
    fi
    set_home "$DEEPBLUE"
    if [ -n "$theme" ]; then
      tv am start -n "$DEEPBLUE/.Home" --es theme "$theme" >/dev/null 2>&1
      echo "DeepBlue theme: $theme"
    fi ;;
  remove|uninstall)
    tv_ready
    t=${2:?usage: ./switch.sh remove <name|app id>}
    case $t in deepblue) t=$DEEPBLUE ;; *.*) ;; *) t=$(entry "$t" | cut -d'|' -f3) ;; esac
    [ -n "$t" ] || { echo "Unknown launcher, or launchers.conf has no app id for it: use its app id."; exit 1; }
    [ "$t" != "$LAUNCHER" ] || { echo "Google TV's home can't be removed; ./switch.sh google turns it back on."; exit 1; }
    [ "$(home_role)" != "$t" ] || { echo "$t is Home right now: switch to another launcher first."; exit 1; }
    adb uninstall "$t" ;;
  *)
    tv_ready
    if [[ $cmd == *.* ]]; then
      set_home "$cmd"
    elif [ -n "$(entry "$cmd")" ]; then
      id=$(entry "$cmd" | cut -d'|' -f3)
      if [ -z "$id" ] || ! is_installed "$id"; then id=$(fetch "$cmd"); fi
      set_home "$id"
    else
      echo "Unknown launcher '$cmd'."; echo; list; exit 1
    fi ;;
esac
