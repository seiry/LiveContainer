#!/usr/bin/env python3
"""Drive LiveContainer + SideStore in a vPhone virtual iPhone. See fork/TESTING.md."""

import argparse
import base64
import json
import os
import plistlib
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CLI = os.environ.get("VPHONE_CLI", "/Applications/vphone-launchpad.app/Contents/MacOS/vphone-launchpad-cli")
VM = os.environ.get("VPHONE_VM", "")
TEAM = os.environ.get("TEAM_ID", "")
RELAY_SOCKET = Path(os.environ.get("RELAY_DIR", Path.home() / ".cache/lc-fork-lab")) / "usbmuxd.sock"
LC = "com.kdt.livecontainer"
GROUPS_KEY = "com.apple.security.application-groups"
SHARED_GROUPS = "/private/var/mobile/Containers/Shared/AppGroup"


def rpc(method, **params):
    command = [CLI, "guest", "rpc", VM, method, json.dumps(params)]
    out = subprocess.run(command, capture_output=True, text=True)
    try:
        reply = json.loads(out.stdout)
    except json.JSONDecodeError:
        raise RuntimeError(f"{method}: {out.stderr.strip() or out.stdout.strip()}") from None
    if not reply.get("ok"):
        raise RuntimeError(f"{method}: {reply}")
    return reply.get("result", {})


def redact(text):
    return str(text).replace(TEAM, "TEAM")


def installed_id(bundle):
    return f"{bundle}.{TEAM}"


def app_info(bundle=LC):
    return rpc("apps.info", bundle_id=installed_id(bundle))


def names(path):
    return [entry["name"] for entry in rpc("files.list", path=path).get("entries", [])]


def elements():
    return rpc("ui.describe").get("elements", {}).get("elements", [])


def find(text, role=None, exact=False):
    for item in elements():
        label = item.get("label") or ""
        if (label == text if exact else text in label) and role in (None, item["role"]):
            return item
    return None


def tap(text, role="button", exact=False, timeout=15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if item := find(text, role, exact):
            rpc("input.tap", x=item["x"], y=item["y"])
            time.sleep(1.5)
            return
        time.sleep(1)
    sys.exit(f"No {role} with {text!r} on screen")


def launch():
    try:
        rpc("apps.terminate", bundle_id=installed_id(LC))
    except RuntimeError:
        pass
    time.sleep(2)
    rpc("apps.launch", bundle_id=installed_id(LC))
    time.sleep(4)


def open_store():
    launch()
    # The SideStore button in LiveContainer's toolbar has no label: it is the one next to "add".
    add = next(item for item in elements() if item.get("label") == "add")
    rpc("input.tap", x=add["x"] + 52, y=add["y"])
    tap("My Apps", exact=True)


def imobile(tool, *args):
    env = os.environ | {"USBMUXD_SOCKET_ADDRESS": f"UNIX:{RELAY_SOCKET}"}
    return subprocess.run([tool, *args], env=env, capture_output=True, text=True, timeout=30)


def provision(*args):
    udid = imobile("idevice_id", "-l").stdout.split()
    if len(udid) != 1:
        sys.exit("Expected one device through the relay; is mux_relay.py running?")
    out = imobile("ideviceprovision", "-u", udid[0], *args)
    if out.returncode:
        sys.exit(out.stdout + out.stderr)


def profiles(bundle=LC):
    found = []
    with tempfile.TemporaryDirectory() as folder:
        provision("copy", folder)
        for path in Path(folder).iterdir():
            raw = path.read_bytes()
            body = raw[raw.index(b"<?xml") : raw.index(b"</plist>") + 8]
            profile = plistlib.loads(body)
            if profile["Entitlements"]["application-identifier"] == f"{TEAM}.{installed_id(bundle)}":
                found.append(profile)
    return sorted(found, key=lambda profile: profile["CreationDate"], reverse=True)


def groups(args):
    signed = set(app_info(args.bundle)["entitlements"][GROUPS_KEY])
    print("signature:", *sorted(redact(group) for group in signed), sep="\n  ")
    covered = []
    for profile in profiles(args.bundle):
        offered = set(profile["Entitlements"].get(GROUPS_KEY, []))
        covered.append(signed <= offered)
        print(f"{profile['UUID']} created {profile['CreationDate']} {'COVERED' if covered[-1] else 'MISMATCH'}")
        for group in sorted(offered ^ signed):
            print("  only in", "profile:" if group in offered else "signature:", redact(group))
    if not covered or not covered[0]:
        sys.exit("The newest profile does not cover the signature")


def keep_newest(args):
    for profile in profiles()[1:]:
        provision("remove", profile["UUID"])
    print("profiles left:", len(profiles()))


def try_launch(args):
    try:
        launch()
    except RuntimeError as error:
        sys.exit(f"Launch refused: {redact(error)}")
    front = rpc("apps.foreground").get("bundle_id")
    print("foreground:", redact(front))
    if front != installed_id(LC):
        sys.exit("LiveContainer is not in the foreground")


def self_cache():
    for container in names(SHARED_GROUPS):
        payloads = f"{SHARED_GROUPS}/{container}/Apps/Payloads"
        try:
            hashes = names(payloads)
        except RuntimeError:
            continue
        for digest in hashes:
            app = f"{payloads}/{digest}/App.app"
            try:
                info = rpc("files.plist", path=f"{app}/Info.plist")
            except RuntimeError:
                continue
            if f'"{LC}"' in json.dumps(info) and len(digest) == 64:
                return f"{payloads}/{digest}"
    return None


def cache(args):
    path = self_cache()
    if not path:
        print("no cached copy of LiveContainer")
        return
    if args.clear:
        rpc("files.remove", path=path, recursive=True)
        print("cleared; SideStore copies the running signed app on the next refresh")
        return
    with tempfile.TemporaryDirectory() as folder:
        binary = f"{folder}/LiveContainer"
        subprocess.run([CLI, "guest", "pull", VM, f"{path}/App.app/LiveContainer", binary], check=True, capture_output=True)
        entitlements = subprocess.run(["ldid", "-e", binary], capture_output=True).stdout
    cached = plistlib.loads(entitlements).get(GROUPS_KEY, []) if entitlements else []
    print("cached groups:", *map(redact, cached), sep="\n  ")
    suffixed = any(group.endswith(TEAM) for group in cached)
    print("bug trigger state:", "yes" if suffixed else "no")


def install(args):
    remote = f"{app_info()['data_path']}/Documents/{args.ipa.name}"
    subprocess.run([CLI, "guest", "push", VM, str(args.ipa), remote], check=True, capture_output=True)
    before = app_info()["bundle_path"]
    try:
        open_store()
        tap("Add", exact=True)
        tap(args.picker)
        tap(args.ipa.stem, role=None)
        tap("Install", exact=True)
        tap("Use Main Profile", timeout=60)
        wait_for_new_bundle(before)
    finally:
        rpc("files.remove", path=f"{app_info()['data_path']}/Documents/{args.ipa.name}")


def wait_for_new_bundle(before):
    for _ in range(60):
        time.sleep(2)
        try:
            info = app_info()
        except RuntimeError:
            continue
        if info["bundle_path"] != before:
            print("installed", info.get("version"))
            return
    sys.exit("The bundle path did not change within two minutes")


def refresh(args):
    open_store()
    tap("Refresh LiveContainer", exact=True)
    time.sleep(8)
    ui(args)


def ui(args):
    for item in elements():
        print(round(item["x"]), round(item["y"]), item["role"], redact(repr(item.get("label"))), item.get("value") or "")


def shot(args):
    args.output.write_bytes(base64.b64decode(rpc("screen.screenshot")["data"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)

    def command(name, run, text):
        sub = commands.add_parser(name, help=text)
        sub.set_defaults(run=run)
        return sub

    command("groups", groups, "compare signed groups with every installed profile").add_argument("--bundle", default=LC)
    command("cache", cache, "show SideStore's cached copy of itself").add_argument("--clear", action="store_true")
    command("refresh", refresh, "refresh LiveContainer from inside SideStore")
    command("keep-newest", keep_newest, "remove all LiveContainer profiles except the newest")
    command("launch", try_launch, "relaunch LiveContainer and check that iOS allows it")
    installer = command("install", install, "install an IPA from inside SideStore")
    installer.add_argument("ipa", type=Path)
    installer.add_argument("--picker", default="Choose from Files", help="label of the import source to choose")
    command("ui", ui, "list what is on screen")
    command("shot", shot, "save a screenshot").add_argument("output", type=Path)

    args = parser.parse_args()
    if not VM or not TEAM:
        sys.exit("Set VPHONE_VM and TEAM_ID")
    try:
        args.run(args)
    except RuntimeError as error:
        sys.exit(redact(error))


main()
