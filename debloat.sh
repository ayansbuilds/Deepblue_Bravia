#!/usr/bin/env bash
# Sony A80CJ (BRAVIA_VH2, Android 12 Google TV) debloat over ADB wifi.
# Usage: TV=<tv-ip>:5555 ./debloat.sh [debloat|restore]
# Everything here is per-user removal/disable: reversible with `restore` or a factory reset.
set -u
cd "$(dirname "$0")"
export PATH="$PWD/platform-tools:$PATH" ANDROID_SERIAL="${TV:?set TV=<tv-ip>:5555}"
adb connect "$ANDROID_SERIAL" >/dev/null

# Trimmed to: demos, store/hotel (B2B) mode, logging and telemetry, antenna / live TV, accessibility (TalkBack),
# unused streaming apps, and five Sony extras (BRAVIA CORE, Sony Select, Eco dashboard, help guide, help app).
# Kept on the TV on purpose: AirPlay/HomeKit, voice, phone remote and Google Home, Apple TV, other Sony extras
# (Sony music and media player, DLNA, camera, frame...), IR blaster, printing, screensaver, Play Games,
# Wi-Fi sign-in pages, VPN dialogs, and background Bluetooth scanning.
README_PKGS=(
  com.sony.dtv.multiscreendemo com.sony.dtv.demosupport com.sony.dtv.promos
  com.sony.dtv.b2b.hotelmode com.sony.dtv.b2b.prosettings com.sony.dtv.b2b.rs232csupport com.sony.dtv.b2b.vendorprotocol
  com.sony.dtv.sonybugreportsys com.sony.dtv.sonyloglevelsettingsys
  com.android.providers.calendar com.android.providers.contacts com.android.providers.userdictionary
  com.android.wallpaperbackup com.google.android.syncadapters.calendar
  com.google.android.partnersetup com.google.android.feedback com.google.android.marvin.talkback
  tv.samba.ssm com.sony.dtv.interactivetvutil
)
EXTRA_PKGS=(
  tv.samba.ssm.ui com.sony.dtv.interactivetvutil.output
  com.sony.dtv.accessibility.tutorial
  com.sony.dtv.b2b.adminpassword com.sony.dtv.b2b.importexport com.sony.dtv.b2b.softap com.sony.dtv.b2b.webappruntimedrm
  com.sony.dtv.b2b.noderuntimeextension.bpk com.sony.dtv.b2b.noderuntimeextension.node_20_11_1
  com.sony.dtv.b2b.noderuntime.normal com.sony.dtv.b2b.noderuntime.privilege
  com.sony.dtv.tvinput.atsc3tuner com.sony.dtv.tvinput.atsc3tuner.drmlicenseinstaller
  android.autoinstalls.config.sony.bravia
  # unused streaming apps. Disney+ and Google Play Movies are preinstalled (restore brings them back);
  # the rest came from the Play Store (restore = reinstall them from the Play Store)
  com.disney.disneyplus com.google.android.videos
  ca.bellmedia.cravetv com.dazn com.crunchyroll.crunchyroid tv.pluto.android com.viki.android com.tubitv
  # unused Sony extras: BRAVIA CORE, Sony Select, Eco dashboard, help guide and help app
  com.sonypicturescore com.sony.dtv.sonyselect com.sony.dtv.ecodashboard com.sony.dtv.helpguidecontents
  com.sony.dtv.smarthelp
  # MediaTek telemetry agent. PERSISTENT: this build re-adds and starts it at every boot regardless
  # (needs root to stop for good); measured idle afterwards, 0 CPU. Kept so re-runs/restore stay consistent.
  com.mediatek.dmagent
)
# Less certain: disabled (not uninstalled) so they stay on disk.
DISABLE_PKGS=(
  # data-analytics / telemetry agents
  com.sony.dtv.da.service com.qterics.da.product com.sonyericsson.idd.agent
  # antenna / live TV: CI card tool, recording-drive manager, broadcast setup and broadcast clock
  com.sony.dtv.citool com.sony.dtv.hddmgr
  com.sony.dtv.broadcastservicesetup com.sony.dtv.broadcastclock.clocksyncservice
)
# Never touch: boot loops or core features (README warnings + things this TV needs).
KEEP=(com.google.android.webview com.google.android.katniss com.sony.dtv.tvx com.google.android.tts
  com.android.location.fused com.google.android.apps.tv.launcherx com.google.android.apps.tv.dreamx)
for k in "${KEEP[@]}"; do
  [[ " ${README_PKGS[*]} ${EXTRA_PKGS[*]} ${DISABLE_PKGS[*]} " != *" $k "* ]] || { echo "BUG: $k is in a removal list"; exit 1; }
done

case "${1:-debloat}" in
debloat)
  # Removing/disabling an app also deletes the Wi-Fi networks it saved: never touch a network's owner.
  for o in $(adb shell dumpsys wifi | grep -oE 'cname=[A-Za-z0-9._]+' | cut -d= -f2 | sort -u); do
    [[ " ${README_PKGS[*]} ${EXTRA_PKGS[*]} ${DISABLE_PKGS[*]} " != *" $o "* ]] || {
      echo "Stopping: $o owns a saved Wi-Fi network. Forget and re-join it in Settings first."; exit 1; }
  done
  for p in "${README_PKGS[@]}" "${EXTRA_PKGS[@]}"; do echo "uninstall $p: $(adb shell pm uninstall --user 0 "$p" 2>&1)"; done
  for p in "${DISABLE_PKGS[@]}"; do echo "disable $p: $(adb shell pm disable-user --user 0 "$p" 2>&1)"; done
  adb shell settings put global window_animation_scale 0.5
  adb shell settings put global transition_animation_scale 0.5
  adb shell settings put global animator_duration_scale 0.5
  adb shell pm trim-caches 999999G
  ;;
restore)
  for p in "${README_PKGS[@]}" "${EXTRA_PKGS[@]}"; do echo "restore $p: $(adb shell cmd package install-existing --user 0 "$p" 2>&1)"; done
  for p in "${DISABLE_PKGS[@]}"; do echo "enable $p: $(adb shell pm enable --user 0 "$p" 2>&1)"; done
  for s in window_animation_scale transition_animation_scale animator_duration_scale; do adb shell settings put global $s 1.0; done
  ;;
*) echo "usage: $0 [debloat|restore]"; exit 1 ;;
esac
