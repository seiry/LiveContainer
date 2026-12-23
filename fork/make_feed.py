"""Write the SideStore source for one release: make_feed.py <template> <ipa> <version> <upstream version> <commit> <output>"""

import hashlib
import json
import plistlib
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

REPO = "https://github.com/seiry/LiveContainer"
REQUIRED_GROUPS = {"group.com.SideStore.SideStore", "group.com.rileytestut.AltStore", "group.eu.seiry.tech"}


def packaged_info(ipa):
    with zipfile.ZipFile(ipa) as archive:
        return plistlib.loads(archive.read("Payload/LiveContainer.app/Info.plist"))


def main():
    template, ipa, version, upstream, commit, output = sys.argv[1:]
    info = packaged_info(ipa)
    if info["CFBundleShortVersionString"] != version:
        sys.exit(f"The IPA says {info['CFBundleShortVersionString']}, not {version}")
    if missing := REQUIRED_GROUPS - set(info["ALTAppGroups"]):
        sys.exit(f"The IPA does not declare {missing}")

    data = Path(ipa).read_bytes()
    release = {
        "version": version,
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "localizedDescription": f"Unofficial fork build {commit}, based on LiveContainer {upstream}. Changes: {REPO}/releases/tag/v{version}",
        "downloadURL": f"{REPO}/releases/download/v{version}/LiveContainer+SideStore.ipa",
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }

    source = json.loads(Path(template).read_text())
    source.update(
        website=REPO,
        subtitle="Unofficial LiveContainer + SideStore fork.",
        description="Unofficial LiveContainer + SideStore fork.",
        news=[],
    )
    source["apps"][0].update(
        version=version,
        versionDate=release["date"],
        versionDescription=release["localizedDescription"],
        downloadURL=release["downloadURL"],
        size=release["size"],
        versions=[release],
        # SideStore ignores a nightly that sorts below stable, and stores one row per version and build.
        releaseChannels=[
            {"track": "nightly", "releases": [release | {"buildVersion": info["CFBundleVersion"]}]},
            {"track": "stable", "releases": [release]},
        ],
    )
    Path(output).write_text(json.dumps(source, indent=2, ensure_ascii=False) + "\n")


main()
