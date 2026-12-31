# Fork notes

This is an unofficial fork of [LiveContainer/LiveContainer](https://github.com/LiveContainer/LiveContainer).
It ships LiveContainer + SideStore with three app groups that survive every refresh. This file lists what
differs from upstream and why, so that merging upstream stays easy.

| Repository | Upstream | Default branch | Role |
|---|---|---|---|
| [seiry/LiveContainer](https://github.com/seiry/LiveContainer) | LiveContainer/LiveContainer | `main` | The app, the release and the update source |
| [seiry/SideStore](https://github.com/seiry/SideStore) | LiveContainer/SideStore | `LiveContainerSupport` | The store bundled in the app, with the app group fix |
| [seiry/iloader](https://github.com/seiry/iloader) | nab138/iloader | `main` | Installer that downloads this fork |
| [seiry/isideload](https://github.com/seiry/isideload) | nab138/isideload | `main` | Signing library of iloader, assigns every declared group |

Each repository has a `FORK.md`. seiry/SideSign is no longer used: upstream sends the sign-in headers itself.

## Differences from upstream

| Change | Files | Why |
|---|---|---|
| Declare three groups: SideStore, AltStore and `group.eu.seiry.tech` | `entitlements.xml`, the `*.entitlements` of the extensions, `xcconfigs/Global.xcconfig`, `LCUtils.m`, `.github/build_github.sh` | SideStore registers and signs what `ALTAppGroups` and the entitlements declare |
| Real app groups per container | `LCSharedUtils`, `NSFileManager+GuestHooks.m`, `NSUserDefaults.m`, `LCContainer.swift`, `LCContainerView.swift`, `Localizable.xcstrings` | A guest app normally gets a simulated group folder. This setting gives a chosen container the real one |
| Update source points to this fork | `SideStoreSupport/SideStoreHooks.m` | Otherwise SideStore offers the upstream build, which drops the groups |
| Bundled SideStore comes from seiry/SideStore | `.github/build_github.sh` | The app group fix lives there |
| SideStore is stopped before a refresh shortcut returns, also after an error | `SideStoreSupport/SideStore.swift` | Upstream's 89cc569 uses a timer, which does not run while iOS suspends LiveContainer |
| TPRO goes back to read-only around `dlopen_nolock` | `LiveContainer/Tweaks/Dyld.m` | Opening the built-in SideStore crashed on iOS 27 |
| Release tooling, feed generator, test tools | `fork/` | Not present upstream, never conflicts |

`LiveContainer/Info.plist` is unchanged on purpose: upstream edits its version in every release.
`fork/release.sh` writes our version into the built app instead.

## What we learned about app groups

1. **A SideStore refresh does not sign anything.** It fetches a new provisioning profile and installs it. The
   groups in the app's signature date from the last installation. iOS launches the app only while at least one
   installed profile covers all of them.
2. **The early expiry was a naming bug, not a limit on the number of groups.** SideStore reads the groups for a
   refresh from its cached copy of itself. When that copy is the signed app, the groups already end in
   `.<TeamID>`. Upstream's logic appended the team ID again, so the profile held `AltStore.<TeamID>.<TeamID>`
   and no longer covered the signature.
3. **The failure is silent and late.** SideStore reports success and seven days. The app keeps opening through
   older profiles and stops when the last of them expires.
4. **The signed copy is the normal state.** SideStore caches the running app at startup. A clean copy from an
   installation inside SideStore survives the first start only. After an installation with iloader or AltServer
   the copy is signed from the start. A refresh right after a self-installation therefore proves nothing.
5. **Upstream removes every group that contains `AltStore`** (see `FetchProvisioningProfilesOperation.swift`),
   which hides the symptom and costs the app that group.
6. **Our fix** strips a trailing team ID before the groups are registered, keeps all of them, and refuses to
   install a profile that does not cover the signature. See `FORK.md` in seiry/SideStore.

A guest app has to use the full group name of a real group, `group.eu.seiry.tech.<TeamID>`, when it runs
outside LiveContainer. Inside LiveContainer the declared name works.

## Updates

SideStore reads `https://github.com/seiry/LiveContainer/releases/latest/download/apps_ss_lc.json`. Beta updates
are on by default in the bundled SideStore, on the `nightly` track.

- The fork has its own version line. It starts at `3.9.0`, and `fork/release.sh` raises the last number every time.
  The release notes and the feed name the upstream version. To start a new minor version, publish it once with a
  tag such as `v3.10.0`, and the script continues from there.
- Do not go back to a suffix such as `3.8.16-nightly.6`. A pre-release sorts below its release, so SideStore offered
  plain `3.8.16` as an update to it.
- The feed offers the same IPA on the `nightly` and the `stable` track, so updates arrive with beta updates on or
  off. SideStore ignores a nightly that sorts below the stable release.
- The nightly entry also carries `buildVersion`, because SideStore stores one row per version and build.

## Release

1. If SideStore changed, run `fork/release.sh` in seiry/SideStore first. The app bundles its latest release.
2. Commit and push `main`, then run `fork/release.sh`. It picks the next version, builds, writes the feed and
   publishes. `--dry-run` stops before publishing.

Requirements: Xcode 27, `gh` signed in with write access, `ldid`, `wget`.

**Keep GitHub Actions off in this fork.** Upstream's workflow publishes a `1.0` release on every push to `main`.
That release would become the latest one, and the update source above would break.

## Follow upstream

As of 2026-12-31 `main` is upstream 3.8.16 (8db9124) plus the cherry-picked 89cc569. The commits from cba0c3a on
replace the app list with a grid and add add-ons. They are left out on purpose, because we prefer the old interface.
Until that changes, cherry-pick single fixes with `git cherry-pick -x` instead of merging. A merge also moves global
tweaks to `Tweaks/global`, and upstream does not migrate existing ones.

```sh
git fetch origin
git merge origin/main
```

1. Expect conflicts in `.github/build_github.sh`, `SideStoreHooks.m`, `SideStore.swift`, `LCContainer.swift`,
   `entitlements.xml` and `Dyld.m`. Drop our
   `Dyld.m` change if upstream fixed iOS 27 itself.
2. Merge upstream into seiry/SideStore too and read its `FORK.md`. If upstream changed how it handles app groups
   there, read that change before keeping ours.
3. Run the checks in [fork/TESTING.md](fork/TESTING.md), at least "Refresh in the trigger state".
4. Release.
