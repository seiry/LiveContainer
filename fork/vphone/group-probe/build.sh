#!/bin/sh
set -e
cd "$(dirname "$0")"
/bin/rm -rf build && mkdir -p build/Payload/GroupProbe.app
app=build/Payload/GroupProbe.app
xcrun --sdk iphoneos clang -arch arm64 -miphoneos-version-min=16.0 -fobjc-arc -fmodules -Wall -framework UIKit -framework Security -o "$app/GroupProbe" main.m
plutil -convert binary1 -o "$app/Info.plist" Info.plist
ldid -Sentitlements.plist "$app"
(cd build && zip -qr GroupProbe.ipa Payload)
shasum -a 256 build/GroupProbe.ipa
