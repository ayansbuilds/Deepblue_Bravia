# Shared by install.sh and switch.sh. Source it after setting ANDROID_SERIAL.
#
# Google TV's home app and its setup app both claim Home at a priority only system apps may use. With only the home
# app disabled, Home opens the setup app's recovery screen (blank on some TVs), and Android does not let adb switch off
# just that screen, so any other launcher needs both packages disabled.
# Android deletes the Wi-Fi networks an app saved when that app is disabled, and the setup app usually owns the network
# joined during first setup. stock_off refuses while the TV is connected through such a network; on Ethernet (or a
# network joined in Settings) it goes ahead and lists what to rejoin in Settings, after which the network stays.

LAUNCHER=com.google.android.apps.tv.launcherx
SETUP=com.google.android.tungsten.setupwraith
DEEPBLUE=com.deepblue.shell

tv() { adb shell "$@" </dev/null | tr -d '\r'; }

tv_ready() {
  adb connect "$ANDROID_SERIAL" >/dev/null 2>&1 || true
  adb get-state >/dev/null 2>&1 || { echo "Can't reach the TV at $ANDROID_SERIAL (check: adb devices)."; exit 1; }
}

# SSIDs of saved Wi-Fi networks owned by package $1, one per line, with their quotes.
owned_by() {
  tv dumpsys wifi | awk -v o="cname=$1" '
    /^ *\*? ?ID: [0-9]+ SSID:/ { s=$0; sub(/ PROVIDER-NAME.*/,"",s); sub(/^ *\*? ?ID: [0-9]+ SSID: /,"",s) }
    index($0,o) { if (s!="") print s; s="" }' | sort -u
}

is_disabled() { tv pm list packages -d | grep -qx "package:$1"; }
is_installed() { tv pm list packages | grep -qx "package:$1"; }
home_role() { tv cmd role get-role-holders android.app.role.HOME; }

# Packages with a Home screen (minus Android's fallback and the setup app's recovery screen).
home_apps() {
  tv cmd package query-activities --brief -a android.intent.action.MAIN -c android.intent.category.HOME |
    grep / | sed 's/^[[:space:]]*//' | cut -d/ -f1 | grep -vxE "com\.android\.tv\.settings|${SETUP//./\\.}" | sort -u
}

# Disable Google TV's home and setup apps without cutting the connection adb is using.
stock_off() {
  if is_disabled "$LAUNCHER" && is_disabled "$SETUP"; then return 0; fi
  local current active on_ethernet doomed
  current=$(tv dumpsys wifi | sed -n 's/.*mWifiInfo SSID: \("[^"]*"\).*/\1/p' | head -1)
  active=$(tv dumpsys connectivity | sed -n 's/.*Active default network: //p' | head -1)
  on_ethernet=no
  tv dumpsys connectivity | grep -qE "network\{$active\}.*ni\{Ethernet CONNECTED" && on_ethernet=yes
  doomed=$( { owned_by "$SETUP"; owned_by "$LAUNCHER"; } | sort -u)
  if [ -n "$doomed" ] && [ "$on_ethernet" = no ] && grep -qxF "$current" <<<"$doomed"; then
    echo "Stopping: the TV is on Wi-Fi network $current, which belongs to Google TV's setup/home app."
    echo "Disabling that app would delete the network and cut this connection. Plug in Ethernet (or switch the TV"
    echo "to a Wi-Fi network you joined in Settings), connect adb that way, and run this again."
    exit 1
  fi
  tv pm disable-user --user 0 "$SETUP" >/dev/null
  tv pm disable-user --user 0 "$LAUNCHER" >/dev/null
  if [ -n "$doomed" ]; then
    echo "These Wi-Fi networks belonged to Google TV's apps and were deleted; rejoin them in Settings > Network & Internet:"
    sed 's/^/  /' <<<"$doomed"
  fi
}

stock_on() {
  tv pm enable "$SETUP" >/dev/null
  tv pm enable "$LAUNCHER" >/dev/null
  tv cmd role add-role-holder android.app.role.HOME "$LAUNCHER"
}

# Make $1 the Home app, press Home, and check it is what opened.
set_home() {
  local pkg=$1 top
  home_apps | grep -qx "$pkg" || { echo "$pkg has no Home screen on the TV, so it can't be the launcher."; exit 1; }
  tv cmd role add-role-holder android.app.role.HOME "$pkg"
  [ "$pkg" = "$LAUNCHER" ] || stock_off
  tv input keyevent KEYCODE_HOME
  sleep 3
  top=$(tv dumpsys activity activities | sed -n 's/.*topResumedActivity=ActivityRecord{[^ ]* [^ ]* \([^/ ]*\)\/.*/\1/p' | head -1)
  if [ "$top" = "$pkg" ]; then echo "Home is now $pkg."; else echo "Home is set to $pkg, but the screen shows ${top:-nothing}. Press Home on the remote."; fi
}
