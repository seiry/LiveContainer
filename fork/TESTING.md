# Testing app groups in a virtual iPhone

These end-to-end tests run the real app in [vPhone](https://github.com/Lakr233/vphone-cli), a virtual iPhone
on an Apple silicon Mac. The iOS simulator cannot replace it: provisioning profiles, code signing and SideStore's
own installation only exist on a device. The virtual iPhone enforces profiles, so an uncovered app group stops
the launch as it does on a real phone.

Last run: 2026-12-31, iOS 27.0 (24A435), LiveContainer 3.9.2, vPhone bundle 3.3.2. Real app groups per container
were last checked on 2026-12-24.

## Idea

A refresh is correct when the newest profile covers every group in the app's signature. SideStore's own message
says nothing about that, so the tests never rely on it. They do three things:

1. Bring SideStore into the state that triggers the bug: its cached copy of itself is the signed app.
2. Refresh, then read the profile from the device and compare it with the signature.
3. Remove all older profiles, which stands in for their expiry, and check that iOS still launches the app.

## Tools

| File | Purpose |
|---|---|
| `fork/vphone/lab.py` | Runs every step below: install, refresh, compare, remove old profiles, launch |
| `fork/vphone/mux_relay.py` | Connects `ideviceprovision` to the virtual iPhone, whose socket stores no pair records |
| `fork/vphone/minimuxer-wired.patch` | Lets SideStore refresh over the virtual iPhone's wired network. Test builds only |
| `fork/vphone/group-probe/` | Small app that reports which groups it can read and write |

## Setup

Install `vphone-launchpad`, `libimobiledevice`, `ldid` and `wget`. Create a virtual iPhone, install the IPA with
iloader and sign in to SideStore once. Use an Apple account you can spare: each test uses certificates, App IDs
and app groups of that account.

```sh
export VPHONE_VM=<machine name> TEAM_ID=<your team ID>
fork/vphone/mux_relay.py ~/.vphone/machines/$VPHONE_VM/vphone-usbmuxd.sock &
USBMUXD_SOCKET_ADDRESS=UNIX:$HOME/.cache/lc-fork-lab/usbmuxd.sock idevicepair pair
fork/vphone/lab.py groups
```

A published build has no wired network patch and reports "No wifi interface satisfied". To test one, turn on
*Settings > User Customizations > Cellular Refresh* in SideStore, which skips that check. It opens the Shortcuts app
and complains about a missing shortcut. Dismiss the message and go back to SideStore, the refresh continues.

For repeated tests, build a package with the wired network patch. In a checkout of seiry/SideStore:

```sh
git -C Dependencies/minimuxer apply <LiveContainer>/fork/vphone/minimuxer-wired.patch
make -B build BUILD_CONFIG=Release && make -B fakesign && make -B ipa
git -C Dependencies/minimuxer checkout -- Sources/MinimuxerImpl.swift
```

Then, in this repository:

```sh
VERSION=3.8.99 SIDESTORE_IPA=<SideStore>/SideStore.ipa fork/release.sh --dry-run
```

Connect LocalDevVPN again after each restart of the virtual iPhone. Without it an installation fails with
`deviceEndpointIp is nil`. A self-installation waits until you press Home.

`lab.py` finds buttons by their label. SideStore is in English; set the virtual iPhone to match if a step cannot
find one.

## Refresh in the trigger state

```sh
fork/vphone/lab.py install <test package>.ipa
fork/vphone/lab.py launch          # start SideStore twice, see below
fork/vphone/lab.py cache           # must say "bug trigger state: yes"
fork/vphone/lab.py refresh
fork/vphone/lab.py groups          # newest profile must be COVERED
fork/vphone/lab.py keep-newest
fork/vphone/lab.py launch          # must stay in the foreground
```

If `cache` says no, open SideStore twice, or run `lab.py cache --clear` and open it once. Do not skip this check:
without the trigger state the broken logic passes too.

`keep-newest` removes profiles from the device. If the launch is refused afterwards, reinstall with iloader.

## Control: prove that the test can fail

Restore upstream's handling in `FetchProvisioningProfilesOperation.swift`, but leave out the loop that removes
the `AltStore` groups. Build a test package from it and repeat the steps above.

Leave `group.eu.seiry.tech` out of the control package, in `ALTAppGroups` and in the entitlements of every binary.
Otherwise the test registers a useless `eu.seiry.tech.<TeamID>.<TeamID>` on your account.

| Build | After the refresh | With only the newest profile left |
|---|---|---|
| Old logic, `AltStore` group kept | SideStore reports success, `groups` reports MISMATCH | iOS refuses to launch: the app "is no longer available" |
| This fork | COVERED, all three groups | Opens normally |
| Old logic with this fork's guard | The refresh fails with a message, the old profile stays | Not applicable, the working profile is still there |

## Other checks

- **Refresh All** with LiveContainer, a second LiveContainer and the probe app installed. Run
  `lab.py groups --bundle <bundle ID without the team>` for each one.
- **Self-installation**, then a refresh right after it and another one after two more starts.
- **Real app groups per container.** Build the probe with `fork/vphone/group-probe/build.sh`. Install it once inside
  LiveContainer and once through SideStore. With the setting off, the guest only sees simulated folders. With
  `group.eu.seiry.tech` on, both copies read each other's files and `UserDefaults`. Undeclared groups stay denied.
- **Update.** Install a package with a lower version. My Apps must offer the published version, and the
  installation must pass SideStore's version and hash checks.

- **Refresh shortcut.** Close LiveContainer and run "Refresh All Apps" in Shortcuts. `LiveProcess` must disappear from
  `processes.list` about five seconds after the refresh, without opening LiveContainer. Repeat it with LocalDevVPN
  disconnected, where the refresh fails, and with the screen locked. With two copies of LiveContainer installed the
  action exists twice in changing order: check the bundle ID in the log of `BackgroundShortcutRunner`.
- **Sign-in.** Take a copy of the virtual iPhone, sign out without keeping the anisette data, and sign in as an
  unknown address at `example.com`. The console log in `Documents/ConsoleLogs` must show error `-1`. `-20970` means that
  the identity headers are missing. An unknown `icloud.com` address gets `-20970` either way.

## Not covered

- A complete sign-in with a real account. The check above ends when Apple rejects the account.
- A real seven day expiry on a real phone. Removing the profiles only stands in for it.
- Multitasking mode and app extensions of guest apps with real groups.
