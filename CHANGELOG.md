# Fylia 0.10.0

- **New look on phone and computer.** Home is built around the Orbit: your computer and phone as two nodes joined by a live wire. The wire vibrates with sound, carries camera, microphone and file traffic as light, and can be plucked or dragged with the mouse or a finger. Drag a file over the window and the phone node opens to receive it.
- A slow aurora behind everything that brightens with sound, light that follows the pointer or a touch across cards, large thin headlines, and every screen now enters with a staggered rise.
- Costs little: the wire runs at a lower frame rate when idle and stops when hidden, and "Motion: none" in Settings turns every effect off.

# Fylia 0.9.2

- **Camera rebuilt with different tools.** Phone: Camera2 with an ImageReader (the old camera route could stop sending after the first picture on some phones; it stays as a fallback). Computer: pictures now go straight into the virtual camera with Pillow, with no ffmpeg in the middle (ffmpeg stays as a fallback).
- **The camera card shows what is really happening:** "Receiving N pictures a second (WxH)", so you can tell at once whether the phone is sending and the computer is writing. `fylia --camtest` pushes a moving test picture into the camera and reports each step.
- **Version numbers:** Settings > System > About on the computer, Settings > Access > About on the phone. Each shows its own version and the other side's, and says whether they match. The computer app's name bar and the phone's header show it too.

# Fylia 0.9.1

- **Camera:** the virtual camera refused the picture ("Could not write header, invalid argument"). Fylia now always sends a fixed 1280x720 frame with even sizes, fits portrait and rotated pictures with black bars, probes the stream properly, and falls back to a second pixel format if the driver rejects the first.
- **Right-click > Send to Fylia** in Nemo (Mint), Nautilus and Dolphin, plus `fylia --send FILE...`. Folders are zipped first.
- **Phone remembers its settings.** The app's storage was switched off, so every setting reset on close.
- **Computer first** now pauses phone music even without notification access (media key fallback), keeps pausing while the computer plays, and the computer can no longer overwrite the phone's priority choice.

# Fylia 0.9.0

- **New design on phone and computer.** Inter font, a floating navigation bar, a hero showing your laptop and phone linked, a bento-style Home, gradient cards, sliding selectors and a live sound visualizer. Every personalisation option from 0.8 is kept.
- **Webcam fix.** The phone's camera frames no longer go through the same thread as everything else, so a slow or stuck video encoder can't freeze the link. The preview is now a stream of fresh still frames, so it moves in the app window. If the camera still fails, the exact ffmpeg error is shown under the camera switch.
- **Audio priority fix.** Computer sound is dropped after 1.5 s of silence so the phone becomes free again, "computer first" no longer silences the PC when a phone app grabs focus, and "phone first" also detects phone music. The Home card shows live whether the computer is playing.
- Needs notification access on the phone to detect and pause phone media.
- Not verified on real hardware: everything on a real phone, the webcam driver, Windows, Wayland capture.

# Fylia 0.6.0

- **Windows setup wizard** (Install-Fylia.cmd): welcome, options, progress and finish pages; installs Python if missing, makes shortcuts, opens the firewall once for your phone, and registers Fylia in Settings > Apps with an uninstaller. Falls back to the plain installer if the window cannot open. Written but not yet run on a real Windows PC.

- **Screen view rebuilt for touch.** Opens full screen and sideways. Nothing covers the picture: the controls hide after a few seconds and come back with the round button. Big buttons: Keys (on-screen keyboard plus Esc, Tab, arrows), Touch or Pad mode, Drag, Right click, Fit, Rotate. Pinch to zoom and pan. Tap clicks, hold right-clicks, drag scrolls (or drags things when Drag is on).
- **Computer sound on the phone.** Keep the headphones connected to the phone and hear the computer through them. Fylia streams the computer's sound to the phone, with no Bluetooth switching and no waiting. Priority: phone first (calls and phone music win, then the computer returns), computer first, or mix. Linux computers for now.
- **Lock button fixed.** Uses the desktop's own screensaver (Cinnamon, MATE, GNOME, XFCE, KDE), checks that the screen really locked, and says so if it did not.
- **Webcam diagnosis.** If other apps cannot see "Fylia Camera", Setup now says exactly why (driver missing, kernel headers missing, Secure Boot, not loaded) and installs the kernel headers the driver needs.
- **Lower CPU.** A still screen is no longer compressed or sent, and is checked less and less often. Calm design with no endless animations.
- **New look** on the phone and the computer: flat, quiet, bigger touch targets.
- Phone fix: "Check again" on headphones no longer errors.
- Not verified on real hardware: the phone side of computer sound (Android AudioTrack), drag, on-screen keyboard, Bluetooth switching, webcam driver, Windows.

# Fylia 0.5.2

- **Old version kept running.** If an older Fylia (0.4) was still running, opening the new one just showed the old one, so none of the fixes appeared. The new app now detects an older running copy, shuts it down and starts itself. The installers also stop old copies before copying files.
- **Headphones rebuilt.** Fylia now knows where your headphones are (this computer, your phone, or neither) on both the phone and the computer, lists what is missing (tools, paired with the computer, paired with the phone) and says in one sentence what to do next. One button moves them; if the phone refuses, they return to the computer.
- Phone reports its Bluetooth audio devices live, so the state updates when you connect or disconnect.
- Window fix: the app window opens as its own app with its own taskbar entry.
- Not verified on real hardware: phone-side Bluetooth connect on Android (uses hidden APIs, best effort), Wayland video frames, virtual webcam, Windows.

# Fylia 0.5.1

Found by running the screen-share helper against a real Ubuntu 24.04 GNOME Wayland session (headless, real portal and PipeWire):
- **Screen share helper crashed** asking the portal for a cursor mode it did not offer, and died without a message. It now reads what the portal offers, falls back sensibly and reports any error in words.
- **GStreamer PipeWire plugin was never installed** by the installers, which Wayland screen share needs. It is now installed by `install.sh` and recommended by the `.deb`.
- **Problems were invisible from the phone.** Mic, webcam and screen-share failures now show on the phone and start the fix on the computer automatically (one password window, once per 5 minutes per feature).
- `fylia --setup` finishes everything in one go (called at the end of `install.sh`); the `.deb` configures typing and the virtual camera itself.
- Setup page: **Copy report** button.
- Verified on that session: the virtual microphone appears as an input device in PipeWire.
- Still not verified: video frames over the Wayland portal (no GPU or session manager in the test rig), the permission dialog click, the virtual webcam (needs a kernel module), anything on a phone or Windows.

# Fylia 0.5.0

## 0.16.0
- Updates from the internet. Phone: Settings -> Updates (Off, Wi-Fi only, Any network), downloads in the background on the allowed network, checks the file, then Android asks you to confirm the install. Computer: Settings -> System -> Updates (Off, Tell me, Download), installs with the system password prompt.
- Every update list is signed; both apps only accept files signed with Fylia's key. tools/release.py makes a signed release folder.

## 0.15.0
- Update: the phone shows an Update card when the computer has a newer version and fetches it from the computer; the computer shows a banner when the phone is newer.
- Find my phone: ringing also reports the phone's last known place (new Location permission); the computer shows it with a map link.
- Photo: take a picture and it goes straight to the computer. Hotspot: opens the phone's hotspot settings.
- Finish-setup card on Home while permissions are off; clear message and dimmed tiles when the computer is not reachable.
- Cards fade in as they scroll into view; opaque navigation pill.
- Checked Home, Control and Settings on the phone in every theme.

## 0.14.1
- Fixed unreadable text in the Black, Midnight and Graphite themes. Calmer, more minimal look: quieter hero glow, tinted (not solid) active tiles, no ring or custom cursor. Fylia logo back on the phone.

## 0.14.0
- Redesigned to match the Benzene Studios website: Bricolage Grotesque headlines, Inter Tight text, JetBrains Mono labels, hexagon motif (logo, status dots, nodes, icons, navigation marker), pill buttons with hairlines, a dark glowing scene for the connection hero with a drawn ring, per-feature colours (sound blue, camera pink, microphone orange, files violet), line-in title animation. PC adds the 01 / 05 counter and the hexagon cursor.
- Fonts are bundled; nothing is downloaded.

## 0.13.0
- New default look: clean light with a deep-blue accent (both apps). Light/dark switch button in the top bar; more themes (Black, Midnight, Graphite) and accent colours in Settings. Your old saved look is reset once.

## 0.12.3
- Phone navigation restyled as a floating text pill with dividers, plus a round button for computer sound.

## 0.12.2
- Phone navigation is a small centred pill; nothing on either side.

## 0.12.2
- Phone bottom navigation now spreads its three tabs across the full bar.

## 0.12.1
- Computer actions on the phone fill every row (two per row, an odd last one is full width).

## 0.12.0
- Rethought where everything is. Phone: three tabs (Home, Control, Settings). Home holds what you use live: computer sound (options folded away), microphone, webcam, computer screen, this screen, send shortcuts and the computer's music player. Control holds trackpad, keyboard, computer actions and open-a-link. Settings opens on Connection (versions, permissions).
- PC: Screen tab merged into Phone.

## 0.11.1
- Computer first no longer pauses phone music by default. New choice on the phone: lower the volume, keep playing, or pause.
- Faster: removed the full-screen grain layer, the drifting background and the blurred bar; the animated wire runs at fewer frames per second.

## 0.11.0
- New layout on both apps. PC: top tab bar, always-visible side panel with the phone, sound and studio controls, activity list on Overview. Phone: slim status header, controls first (microphone, webcam, sound), then Send, with computer actions below.

## 0.8.0
- Redesigned from scratch, phone and computer: one calm design system, far fewer elements, no Life section.
- Settings are now deep: six themes (Auto, Dark, Black, Midnight, Graphite, Light), ten accent colours plus any custom colour, background style, corner roundness, card style, text size, four fonts, spacing, motion, sidebar style, greeting name, and show, hide and reorder on Home. Copy and paste your settings between devices.
- Computer sound: the phone now decides priority itself (phone first drops the computer's sound while a call or phone media plays; computer first pauses phone media; mix plays both). Before, the choice only reached the phone when its screen was open.
- Webcam and phone-screen previews on the computer are drawn frame by frame, so they no longer freeze on the first picture, and they follow rotation.
- Removed Bluetooth headphone switching.

## 0.7.0
- Phone screen on the computer follows rotation: the phone's capture resizes when you turn it, and the preview re-fits.
- Sound from the computer: lower delay (no Nagle delay, 20 ms frames, low-latency playback). "Computer first" now pauses phone media while the computer is playing and resumes it after, instead of mixing.
- Microphone: captured at 48 kHz without the call-style processing, and the computer plays it through a jitter buffer. This removes the feedback-like noise.
- Audio picker on the computer redrawn (it rendered badly).
- Camera setup builds the driver for your kernel (headers, dkms) and explains in plain words when Secure Boot blocks it.
- Lower CPU: slower background polling, ffmpeg limited to one thread, screen stream backs off when nothing changes.
- New: Linux setup wizard (Install-Fylia.sh or Fylia-Setup.py). Install modes: --deps-only, --user-only.
- New: Make it yours (Setup page, phone and computer): theme (Dark, Black, Midnight, Graphite), accent colour, corner style, compact layout, hide or show Home shortcuts.
- Removed the Life section from the interface.

## Fixed
- **Opens in the browser instead of its own window.** The window helper was started in a Python mode that could not find Fylia's own modules, so it silently fell back to the browser. It now opens as its own app with its own taskbar icon (window class matches the launcher, icon installed system-wide). Falls back to Edge/Chrome app mode (no tabs, private profile) and only then to the browser. A second launch raises the existing window.
- **Install failed with "unable to locate python3-mss".** The installer stopped at the first missing package. Packages are now installed one at a time and skipped when unavailable. `mss` and `qrcode` ship inside Fylia, and a missing `cryptography` falls back to `openssl`, so nothing is required from apt. The `.deb` lets apt resolve dependencies.
- **Desktop screen sharing said "this session doesn't allow screen sharing".** Fylia now tries several ways to capture (mss, Pillow, grim, spectacle, scrot, maim, import, macOS screencapture) and detects black frames. On Wayland it uses the desktop's own ScreenCast prompt. When nothing works it says exactly why and offers a Fix button. Tapping on the shared screen now maps to the monitor that is shared.
- **Headphone switching.** The computer now blocks the headphones while the phone has them (so they cannot reconnect to the computer), verifies each step, retries up to three times, and releases them if Fylia quits or crashes. `bluetoothctl` reports failure with exit code 0; that is now detected. The phone connects them itself through Android's Bluetooth profiles.
- Pointer movement no longer starts a process per move.
- Setup messages no longer tell you to open a terminal.

## Changed
- Cross-platform feel: the `linux/` folder is now `desktop/`, wording follows your OS, Windows settings live in `%APPDATA%\Fylia`.
- Lighter: animations are off by default (Setup > Animated background), the scheduler sleeps between events, screen capture stops when nobody is watching, and Fylia runs at low priority.
- **Setup page** with a plain-language health report and one-click Set up (one password prompt).

## New
- **Life** (computer and phone): focus timer and Pomodoro that silences the phone, water, eye, stretch, posture and bedtime reminders within your waking hours and only when you are at the computer, tasks, notes, habits with streaks, scenes, clipboard history (opt in, memory only), away lock, battery full/low alerts.
- Windows installer (`Install-Fylia.cmd`), `.deb` package, Quit button, `fylia --doctor`.

## Not tested here (no phone, Windows PC, Wayland desktop or Bluetooth headphones were available)
- Wayland ScreenCast capture and virtual input, Bluetooth handover with real headphones, the phone's Bluetooth connect (uses hidden Android APIs that newer Android versions may block; it then opens Bluetooth settings), Do Not Disturb on a real phone, everything on Windows.
- Tested: the dashboard and own window under a virtual X server, install script, `.deb` install, hub logic, Life features, handover logic against a fake Bluetooth tool, APK builds.
