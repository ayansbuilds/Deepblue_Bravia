# Deepblue_Bravia: notes for Claude

A fork of github.com/mihawk-99/Deepblue_Bravia, adapted for macOS and for one specific TV. Read README.md for how the
pieces work; this file is the context that isn't in the code.

## The TV

- **Sony BRAVIA 4K AE2**, Android 14 Google TV (build UKN4.250422.001), MediaTek MT5838, 32-bit ARM
  (`armeabi-v7a,armeabi`). Not the A80CJ / Android 12 the upstream scripts were written for.
- Addresses: **Ethernet 192.168.1.9**, **Wi-Fi 192.168.1.10**. Mac is 192.168.1.22.
- Wi-Fi networks saved: `NETGEAR03` and `Homesheereen5`, both owned by `android.uid.system` (Settings).

## Connecting with adb

- Every script takes `TV=<ip>:<port>`.
- After `adb tcpip 5555` the TV listens on **port 5555** (works over Ethernet too) **until it restarts**.
- After a restart: on the TV turn on Developer options > **Wireless debugging** (needs Wi-Fi), then
  `adb mdns services` shows the current `192.168.1.10:<port>`. The Mac is already paired, so no pairing code is needed;
  the mDNS serial (`adb-126994004017017B0000B5556DE-2Hq8FT._adb-tls-connect._tcp`) also works as `TV=`.
- Then `adb tcpip 5555` again if 5555 is wanted.
- The user's **Windows PC** is also paired (2026-11-21). adb there is winget's Google.PlatformTools, at
  `%LOCALAPPDATA%\Microsoft\WinGet\Packages\Google.PlatformTools_Microsoft.Winget.Source_8wekyb3d8bbwe\platform-tools`.
  Wireless debugging only works over Wi-Fi, so the user unplugs Ethernet for it. `switch.sh` handles two Windows
  quirks itself: it sets `MSYS_NO_PATHCONV=1` (Git Bash turns `/sdcard/...` into a Windows path), and it pushes a theme
  folder file by file into a folder made with `adb shell mkdir -p` (Windows adb can't create folders under
  `Android/data`: `secure_mkdirs ... Operation not permitted`). Other scripts haven't had these fixes.
  vgmstream-cli (for `make_assets.py` sounds) is in `%LOCALAPPDATA%\vgmstream`; pass it as `VGMSTREAM=`.
- Pairing codes are typed by the user (`adb pair`), not by Claude.
- When reading device output in scripts: `adb shell ... </dev/null` (adb shell eats stdin, which silently swallowed
  heredoc scripts) and `tr -d '\r'`.
- `cmd package query-activities --brief` indents its lines: strip leading spaces before exact matching.

## What has been done to the TV

- **Debloat** (`debloat.sh`, lists already trimmed to the user's choices): 35 apps uninstalled for user 0, 5 disabled.
  Kept on purpose: AirPlay/HomeKit, voice, phone remote, Google Home, Apple TV, IR blaster, Sony extras except
  BRAVIA CORE / Sony Select / Eco dashboard / help guide / help app, printing, screensaver, Play Games, Wi-Fi sign-in,
  VPN dialogs, background Bluetooth scanning. `./debloat.sh restore` undoes it (Play Store apps need reinstalling).
- **Google TV home + setup apps are disabled** (`launcherx`, `setupwraith`). Both must be off for any other launcher:
  with only launcherx off, Home opens setupwraith's RecoveryActivity (a blank screen; it also restarted the TV once),
  and Android 14 refuses `pm disable` on that single component from the shell.
- Disabling setupwraith deleted the Wi-Fi networks it owned (NETGEAR03 at the time). It was disabled over Ethernet
  and the user rejoined NETGEAR03 in Settings, so it now belongs to Settings. `lib.sh`'s `stock_off` refuses if the
  connection adb is using would be deleted.
- **Installed launchers**: DeepBlue (`com.deepblue.shell`) and Aerial (`app.orchard.tv`, from GitHub; Play Protect
  prompted on the TV and the user approved it). Current Home: DeepBlue, Static theme.
- Screensaver: Sony Living Decor after 10 min idle, sleep after 15 min. Neither DeepBlue nor Aerial holds a wake lock
  or KEEP_SCREEN_ON, so these still run. (`cmd dreams start-dreaming` needs root, so it can't be forced.)

## The code

- `setup-macos.sh`: Homebrew installs adb, openjdk@17, android-commandlinetools, then the SDK into `android-sdk/`.
  `launcher/build.sh` finds Homebrew's keg-only JDK by itself.
- `launcher/lib.sh`: shared helpers (`tv`, `owned_by`, `stock_off`, `stock_on`, `set_home`, `home_apps`).
- `launcher/switch.sh`: swap Home between `google`, `deepblue [persona|static|deck]`, entries in
  `launcher/launchers.conf` (downloads the latest GitHub release APK for the TV's ABI via `gh_release.py`, asks first,
  checks GitHub's sha256 and the app id), or any installed launcher by app id. `remove <name>` uninstalls one.
- **DeepBlue page 1** = `PINNED` in `Home.java` (TV `com.sony.dtv.tvlin`, Nuvio `com.nuvio.app`, Spotify, Play Store)
  plus System; `MenuView` supports a shorter first page (`setApps(list, firstPageSize)`). TV Settings is only listed
  as the System entry.
- **Web themes**: any theme name other than `persona` loads `files/web/<name>.html` on the TV (from
  `launcher/prototype/<name>.html`); `switch.sh deepblue <name>` pushes the page and switches. Pages get the app list
  from `banners/apps.json`, keys via `tvKey(key, down, repeat)`, `home(toTop)` on return, and call
  `Android.launch(pkg)` / `Android.theme(name)`.
  - The WebView loads pages from `file://`: use XMLHttpRequest, not `fetch()`.
  - It reports `innerWidth` in device pixels (1920 while the layout is 960 wide): size from
    `document.documentElement.clientWidth/clientHeight`.
- `launcher/prototype/static.html`: the Static theme (relay-terminal look, CRT effects, synthesised sounds).
  Preview: `python3 -m http.server 8792 --bind 127.0.0.1 --directory launcher`, then
  http://localhost:8792/prototype/static.html (it falls back to sample apps there).
- `launcher/prototype/signalis.html`: the Signalis theme (title screen, eye view, inventory grid). Its art, fonts,
  sounds and music come from the user's own game files via `signalis/make_assets.py` (gitignored; rose-engine gave
  permission for private use only, so never commit or publish them). The eye view draws the game's title-screen eye
  layers (`signalis/eye-*.png`) on a 640x360 canvas, as the game does. Its framing, breathing (9 s cycle, face only)
  and three-frame blink were measured from a recording of the game's menu (`reference/`, gitignored). The user prefers
  the `Toteninsel` music the theme already uses over the menu's own track, and wants no glitch bars or film grain.
  Without the layers it falls back to the SVG eye. The grid view is styled after the game's radio/inventory terminal.
- Theme switching: the Static, Signalis and Deck menus list every page theme installed on the TV (each page checks
  for `<name>.html` beside it). `Home.java` now sends Back-twice in Persona to the last page theme used, but that
  change is **not built yet**: the repo's `android-sdk/build-tools` are macOS binaries, so building on the Windows PC
  needs Windows build-tools 35.0.0 (or build on the Mac). Until then Persona's Back-twice opens Static.
  Headless Chrome with `--allow-file-access-from-files` and an iframe harness that calls `tvKey` can screenshot it.
- Planned, not built: optional media slots for Static (background image/video, character art, music, sound effects)
  in `launcher/theme-media/static/` (to be gitignored), pushed to the TV by `switch.sh`.

## Keep

- `launcher/debug.keystore` signs DeepBlue. Without it, updates won't install over the current app (it would have to
  be uninstalled first). It is gitignored; back it up.
- Uncommitted changes sit on `main` of the upstream clone. Commit to a branch, and push to the user's own fork only
  when asked.
