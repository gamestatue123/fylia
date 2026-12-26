# Releasing Fylia

1. Bump the version (desktop/fylia/__init__.py, android/AndroidManifest.xml versionCode/versionName, README, windows/Fylia-Setup.ps1, CHANGELOG).
2. Build: `cd android && sh build.sh`, then `sh packaging/build-deb.sh`.
3. `python3 tools/release.py "What changed"` makes release/dist with the files, latest.json and latest.json.sig.
4. Copy release/dist/* into the public repo gamestatue123/fylia-releases (replace older Fylia-*.apk and fylia_*.deb), commit and push.
5. Apps pick it up within about 12 hours, or at once with Check now.

Keep release/fylia-update.key safe and private. It is not in git. If it is lost, ship one new version by hand that contains a new public key (Updater.java PUB and desktop/fylia/updater.py PUBKEY).
