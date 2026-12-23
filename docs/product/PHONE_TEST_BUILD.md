# A test build on your own Android phone (steps, 2026-12-22)

**Nothing here has been run.** Do it only when no fold is training: an Android build uses much memory, processor and disk. No account, key or
payment is needed. The result is a **debug** build for your own phone, not something to share or publish.

Why debug: there is no server yet, and a release build refuses a plain `http` address (mobile/lib/address.ts). A debug build may use
`http://localhost`, which reaches the laptop through the USB cable.

## 0. What the laptop needs
| Need | State on 2026-12-22 |
|---|---|
| Android Studio | its folder exists; version not checked |
| Android SDK | `%LOCALAPPDATA%\Android\Sdk` exists; `ANDROID_HOME` is set. Expo's page asks for SDK Platform 37 with its sources, Build-Tools and platform-tools: check in Android Studio's SDK Manager |
| JDK 17 (what Expo asks) | `JAVA_HOME` points at Android Studio's bundled Java; its version was not checked. If `java -version` is not 17, install Microsoft OpenJDK 17 and point `JAVA_HOME` at it |
| `adb` on Path | add `%LOCALAPPDATA%\Android\Sdk\platform-tools` if `adb --version` fails |
| Node, `mobile\node_modules` | present |

Source: [Expo: set up your environment](https://docs.expo.dev/get-started/set-up-your-environment/?platform=android&device=physical&mode=development-build&buildEnv=local) (read 2026-12-22).

## 1. Phone
1. Settings > About phone > tap **Build number** seven times (on some phones it is under "Software information").
2. Settings > System > Developer options > turn on **USB debugging**.
3. Connect the cable. On the phone accept "Allow USB debugging" for this computer.

Sources: [developer options](https://developer.android.com/studio/debug/dev-options), [run on a device](https://developer.android.com/studio/run/device)
(read 2026-12-22). Windows may need the phone maker's USB driver: the second page links to the driver guide.

## 2. Check the connection (PowerShell)
    adb devices
Your phone must be listed as `device`. If it is not: unlock the phone, accept the dialog, try another cable or port, install the driver.

## 3. Build and install
    cd C:\Users\chris\PycharmProjects\LYNX_V1\mobile
    npx expo run:android --device
Click your phone if a list appears. The first build takes long and downloads build tools. It creates `mobile\android` (ignored by git), installs
the app and starts the development server; leave that window open while you use the app.
Use the main checkout **after** the new app design (APP-4) is merged, or you test the old screens.
Set `$env:EXPO_NO_TELEMETRY = "1"` first (the project's own scripts do this; a direct `npx` call does not).

Source: [Expo: local app development](https://docs.expo.dev/guides/local-app-development/) (read 2026-12-22).

## 4. Give the app something to talk to
1. Make a test token: `python -m api.tokens new --tier max` (main checkout, its venv). It prints the token once and a hash line.
2. Put the hash line in a JSON file **outside the repository**, as `{ "<hash>": "max" }`, and set `API_TOKEN_HASHES_PATH` to that file in that
   PowerShell window.
3. `python -m api.server` (listens on 127.0.0.1:8000).
4. In a second window: `adb reverse tcp:8000 tcp:8000` (the phone's `localhost:8000` now reaches the laptop; this command was not found on the
   pages read, so it is from general Android practice: **check it works**).
5. In the app: address `http://localhost:8000`, then the token.

Without a signed snapshot the app says there is no valid snapshot. That still tests install, sign-in, tabs and error states. Do not use the
test signing key to fake signals.

Then work through `mobile/DEVICE_CHECK.md`. No screenshot that shows the token.

## 5. Undo
1. Phone: long-press LYNX > Uninstall (or `adb uninstall org.lynx.mobile`).
2. `adb reverse --remove-all`, close both PowerShell windows.
3. Phone: Developer options > **Revoke USB debugging authorisations**, then turn **USB debugging** off.
4. Delete your test token file. Optional: delete the folder `mobile\android` (generated; a new build makes it again).

## Not covered
A signed release build, sharing the app, and anything on Google Play: see CLOSED_TEST.md.
