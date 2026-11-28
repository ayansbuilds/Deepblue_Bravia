#!/usr/bin/env python3
"""Pick the APK from a GitHub repo's latest release that suits the TV.

    gh_release.py owner/repo "armeabi-v7a,armeabi"

Prints one tab-separated line: tag, asset name, download URL, size in bytes, sha256 (or "-").
Prefers an APK named for one of the TV's ABIs, then a universal one, then any APK without another ABI in its name.
Skips "guard"/"lite" variants unless they are the only APK. Exits 1 if there is no release or no APK.
"""
import json
import sys
import urllib.request

ABIS = ("arm64-v8a", "armeabi-v7a", "x86_64", "x86")


def main():
    repo, tv_abis = sys.argv[1], [a for a in sys.argv[2].split(",") if a]
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/latest",
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "deepblue-switch"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            rel = json.load(r)
    except Exception as e:
        sys.exit(f"no release for {repo}: {e}")
    apks = [a for a in rel.get("assets", []) if a["name"].lower().endswith(".apk")]
    if not apks:
        sys.exit(f"{repo} {rel.get('tag_name')} has no APK")

    def score(a):
        n = a["name"].lower()
        s = 0
        if any(abi in n for abi in tv_abis):
            s += 100
        elif "universal" in n:
            s += 50
        elif any(abi in n for abi in ABIS):
            s -= 100  # built for a CPU the TV doesn't have
        if any(v in n for v in ("guard", "lite", "debug")):
            s -= 10
        return s

    best = max(apks, key=score)
    if score(best) < -50:
        sys.exit(f"{repo}: no APK for {','.join(tv_abis)}")
    digest = (best.get("digest") or "-").removeprefix("sha256:")
    print("\t".join([rel.get("tag_name", "?"), best["name"], best["browser_download_url"], str(best["size"]), digest]))


if __name__ == "__main__":
    main()
