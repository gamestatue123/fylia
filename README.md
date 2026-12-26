# Fylia
Android with Linux or Windows, working as one. By [Benzene Studios](https://benzenedev.vercel.app). Version 0.14.0.

## Install
**Ubuntu, Debian, Mint:** double-click `fylia_0.14.0_all.deb` (or `sudo apt install ./fylia_0.14.0_all.deb`). Apt fetches what Fylia needs by itself.
**Any Linux:** unzip, then `sh install.sh`. It installs helpers one at a time and skips any your system lacks, so a missing package never stops the install.
**Windows 10/11:** unzip, then double-click `Install-Fylia.cmd`. A setup wizard opens: Welcome, options (folder, shortcuts, start with Windows, phone access through the firewall, Python if missing), install progress, finish. Fylia then appears in Settings > Apps, where it can also be removed. Not yet run on a real Windows PC by its author.
**Phone:** copy `Fylia.apk` to the phone, open it, and allow installing from that source.
Then open Fylia, go to **Setup** and press **Set up everything**. One password prompt installs whatever is still missing.

## Get one app from the other (same Wi-Fi)
- **Phone app from the computer:** Home or Devices > **Show download code**, then scan it with the phone.
- **Computer app from the phone:** Home > **Get Fylia for your computer** > **Show download address**, and open it on the
  computer. Unzip, then run `Install-Fylia.cmd` (Windows) or `sh install.sh` (Linux).

Both downloads are plain HTTP on your local network, stop after 10 minutes, and use TCP port 47803.
Use them on a network you trust.

## Pair (same Wi-Fi)
Scan the QR code on the computer with the phone camera, or type the address and code into the app.
Then open **Setup** in the app and allow what you want to use.

If Notifications or SMS are greyed out (Android 13+ does this to apps from outside the Play Store):
Setup > Greyed out? > menu (three dots) > Allow restricted settings.

## What works
| Feature | Notes |
|---|---|
| Clipboard | Computer to phone is automatic. Phone to computer: Android 10+ only lets the app on screen read the clipboard, so tap **Send clipboard** in the Fylia notification |
| Files and links | Drag onto the dashboard; on the phone use Share > Send with Fylia |
| Notifications | Mirror, dismiss, quick reply (for apps that offer reply) |
| Calls | Caller alert, pause computer music, silence, decline (Android 9+). Call audio stays on the phone |
| SMS | Send from the computer; incoming texts appear as notifications |
| Screen | Phone on computer (view only). Computer on phone, tap to click |
| Remote | Trackpad, keyboard, presenter keys, media and volume |
| Gestures | Trackpad: two fingers scroll, pinch zooms, two-finger tap right-clicks, three-finger swipe left/right switches workspace or desktop, up is Alt+Tab, down shows the desktop |
| Slide to send | Computer to phone: drag files onto the dashboard (they fly off the right edge), or put them in the **Fylia Send** folder, which is pinned in your file manager sidebar. Phone to computer: flick the Files or Clipboard card up |
| Away from home | See below |
| Life | Focus timer with Pomodoro (silences the phone too), water, eye, stretch, posture and bedtime reminders, tasks, notes, habit streaks, one-tap scenes (Good night, Leaving, Work mode...), clipboard history (opt in, memory only), lock the computer when you walk away with your phone, phone battery full/low alerts. Works from the computer and from the phone's Life tab |
| Headphones | Automatic, Linux with Bluetooth: when your phone gets a call or plays music, the headphones move to it, then come back. Nothing to press, and it learns which headphones to use. Switch it off on the Devices page |
| Microphone and webcam | The phone becomes "Fylia Microphone" and "Fylia Camera" for any app. See setup below |
| Masterkey | One-tap actions from the phone: lock, mute, screenshot to phone, sleep, restart, shut down (these three ask first), plus your own. Shows how busy the computer is |
| Screen | View the computer on the phone in fullscreen and in landscape. Tap to click, hold for right click, drag to scroll. The phone's screen on the computer also has fullscreen and follows the phone when you turn it |

## Microphone and webcam setup
Press **Setup > Set up everything** in the app; the notes below are what it does, in case you prefer the terminal (`fylia --doctor` shows what is missing).
### Linux
Microphone needs `pulseaudio-utils` (it works with PipeWire too): `sudo apt install pulseaudio-utils`.
Webcam needs `ffmpeg` and the virtual camera driver:
`sudo apt install ffmpeg v4l2loopback-dkms` then `sudo modprobe v4l2loopback devices=1 video_nr=10 card_label="Fylia Camera" exclusive_caps=1`
(to load it at every boot, put `v4l2loopback` in `/etc/modules-load.d/` and the options in `/etc/modprobe.d/v4l2loopback.conf`).
On any system the dashboard shows a live preview, and **Copy preview address** gives a URL you can add to OBS as a Browser source.
Windows needs a virtual audio cable such as VB-Cable for the microphone. Not built in yet.

## Your own Masterkey actions
Create `~/.config/fylia/actions.json`:
`[{"id": "obs", "label": "Open OBS", "run": ["obs"]}, {"id": "bye", "label": "Close all", "run": ["pkill", "-f", "firefox"], "confirm": true}]`
`run` is a program and its arguments (no shell). The phone only ever sends the id, never a command.

## Light on your computer
Fylia runs at low priority, does no work while no phone is connected, and screen sharing sends a picture only when
the screen changes and holds itself to about a fifth of one core. Idle with a phone connected it uses roughly 0.1% of a core.

## Away from home (different Wi-Fi)
Install [Tailscale](https://tailscale.com) (free) on the computer and the phone and sign in to the same account.
The dashboard then shows an **Away from home?** button on the pairing card: pair with that code once and the phone
reaches the computer from any network. Anything else that gives the computer a reachable address works too: put it in
`~/.config/fylia/remote.txt` or set `FYLIA_REMOTE`. Do not forward port 47801 straight to the internet.
A built-in relay, so no extra app is needed, is not built yet.

## Limits
- **Wayland:** screen sharing goes through the desktop's own share prompt (choose Share once; it remembers). Trackpad and keyboard use a virtual input device, which Setup enables with one password prompt (you may need to log out and in once). Typing on the phone keyboard assumes a US layout on Wayland, otherwise it pastes. **Not verified on a real Wayland desktop.**
- **Headphones:** the computer lets go of them and the phone takes them back by itself. Whether the phone grabs them depends on the headphones (most reconnect to the last device they knew). Not available on Windows.
- **Windows:** headphone handover and a tray icon are not available. The computer app is new and has not been run on real Windows hardware yet. The phone can control music with media keys but cannot see what is playing, so it does not auto-pause on calls.
- **Android TV:** not built yet.
- **Gesture edge:** sliding a file off the *edge of the screen* needs an always-on-top native window; for now it is the dashboard edge and the send folder.
- **Second screen** (extending the desktop onto the phone) is not built yet.
- A direct link needs the two devices to reach each other: same Wi-Fi, or Tailscale as above.
- The APK targets an older Android level, so Android may warn about it. It is not ready for the Play Store.

## Security
Traffic is TLS encrypted. The phone pins the computer's certificate, pairing codes work once, and the
dashboard only listens on this computer (the optional app download serves only the installer). A paired phone can control the computer, so pair only your own.

## Build and test
- APK: `android/build.sh` (packages listed at the top of the script)
- Quick tests (no phone needed): `python3 tests/features.py` and `python3 tests/v05.py`
- `.deb`: `sh packaging/build-deb.sh`
- Test: `cd tests && xvfb-run -a -s "-screen 0 1280x800x24 -noreset" python3 e2e.py`
- `android/fylia.keystore` signs updates. Keep it private and do not commit it.
