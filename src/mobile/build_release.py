"""Build the signed Otome Lite APK and put it where the PC offers it to phones.

    python src/mobile/build_release.py              build, check the signature, copy to tools/dist/mobile/
    python src/mobile/build_release.py --publish    ... and attach it to a GitHub release (gh CLI)

Bump src/mobile/version.txt first: phones only offer to update to a higher version. The signing
key is read from ~/.otome-lite/keystore.properties (or OTOME_KEYSTORE); keep that folder backed
up, because an update must be signed with the same key to install over the old app.

tools/dist/mobile/ gets OtomeLite-<version>.apk and latest.json. With `python app.py --mobile`, the PC
serves the newest one there to paired phones, which offer the update on their Connect screen.
"""
import argparse
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
ANDROID = os.path.join(HERE, "android")
DIST = os.path.join(ROOT, "tools", "dist", "mobile")
STUDIO_JAVA = r"C:\Program Files\Android\Android Studio\jbr"


def version():
    with open(os.path.join(HERE, "version.txt"), encoding="utf-8") as f:
        name = f.read().strip()
    a, b, c = (int(x) for x in name.split("."))
    return name, a * 10000 + b * 100 + c


def sdk_tool(name):
    sdk = os.environ.get("ANDROID_HOME") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk")
    hits = sorted(glob.glob(os.path.join(sdk, "build-tools", "*", name + (".bat" if os.name == "nt" else ""))))
    return hits[-1] if hits else None


def java_env():
    env = dict(os.environ)
    if not env.get("JAVA_HOME") and os.path.isdir(STUDIO_JAVA):
        env["JAVA_HOME"] = STUDIO_JAVA          # the Java that comes with Android Studio
    return env


def build():
    env = java_env()
    gradlew = os.path.join(ANDROID, "gradlew.bat" if os.name == "nt" else "gradlew")
    subprocess.run([gradlew, "assembleRelease", "--console=plain", "-q"], cwd=ANDROID, env=env, check=True)
    apk = os.path.join(ANDROID, "app", "build", "outputs", "apk", "release", "app-release.apk")
    if not os.path.isfile(apk):
        sys.exit("No signed APK was built. Is ~/.otome-lite/keystore.properties there (or OTOME_KEYSTORE set)?")
    return apk


def check_signature(apk):
    signer = sdk_tool("apksigner")
    if not signer:
        print("  (apksigner not found; signature not checked)")
        return None
    out = subprocess.run([signer, "verify", "--print-certs", apk], capture_output=True, text=True, env=java_env())
    text = out.stdout + out.stderr
    # judged by what it prints: the Windows .bat's exit status isn't reliable with newer Java
    if "DOES NOT VERIFY" in text or "Signer #1 certificate" not in text:
        sys.exit("The APK's signature doesn't verify:\n" + text)
    return next((l.split(":", 1)[1].strip() for l in text.splitlines() if "Signer #1 certificate SHA-256" in l), None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--publish", action="store_true", help="attach the APK to a GitHub release (needs gh)")
    args = ap.parse_args()
    name, code = version()
    print(f"Building Otome Lite {name} ({code})…")
    apk = check = None
    apk = build()
    check = check_signature(apk)
    os.makedirs(DIST, exist_ok=True)
    target = os.path.join(DIST, f"OtomeLite-{name}.apk")
    shutil.copyfile(apk, target)
    with open(target, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    info = {"version": name, "code": code, "file": os.path.basename(target), "size": os.path.getsize(target),
            "sha256": digest, "signer": check, "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    with open(os.path.join(DIST, "latest.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, indent=1)
    print(f"  {target} ({info['size'] / 1e6:.1f} MB)\n  signed by {check or '?'}")
    if args.publish:
        tag = f"mobile-v{name}"
        subprocess.run(["gh", "release", "create", tag, target, "--title", f"Otome Lite {name}",
                        "--notes", f"Android app (Mobile Lite) {name}. Install the APK on the phone, "
                                   f"or let a paired phone update from the PC."], check=True)
        print(f"  published as GitHub release {tag}")


if __name__ == "__main__":
    main()
