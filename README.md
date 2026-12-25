# GT7_AutoDaytona

Automated **Gran Turismo 7 (PS5)** Daytona International Speedway Tri-Oval custom race grinder built on **60 Hz GT7 UDP Telemetry**, **Virtual DualShock 4 (ViGEmBus)**, and a **pure-UDP ClubmanSharp-style restart state machine**.

> **Disclaimer**: Intended solely for offline single-player Custom Race credit grinding and telemetry automation research. Not designed for and never intended for online multiplayer modes.

## Features

- **Pure-UDP Auto Restart (~22s)**: Driven strictly by GT7 UDP telemetry (`car_on_track`, `field_size`, `current_lap`, `is_loading`, `is_paused`) and monotonic fixed-delay sequences inspired by [ClubmanSharp](https://github.com/ddm999/ClubmanSharp). Works reliably without OCR blocking, including automatic handling of GT7's transient `lap=-1` scene-switch frames.
- **Live Telemetry Cockpit**: Real-time 60 Hz XZ track map, speed, gear/RPM, lap timer, steering & nitrous telemetry, wheel-safe bipolar trim bars, and filterable single-line English logs (`All / Restart / Payout / Lap`).
- **Full-Cycle Earnings Rate**: Tracks per-race credits (`payout.default_reward_cr`, default `639,000 CR` for Daytona 30-lap Clean Race Bonus) and calculates true wall-clock `CR/h` **including full restart time**.
- **Flexible Start & Stop**: Supports both pre-race menu launch and mid-race takeover, plus `F12` emergency stop, `Stop After Race`, max races, max minutes, clock target (`07:30`), and credits target (`1500000 CR`).

## Requirements

- Windows 10 / 11 (64-bit)
- PlayStation 5 running **Gran Turismo 7** on the same LAN (UDP ports `33739` / `33740`)
- [ViGEmBus](https://github.com/nefarius/ViGEmBus/releases) (Virtual DualShock 4 driver)
- A LAN Remote Play client forwarding virtual DS4 input (see below — **no capture card required**)
- Python 3.12 (only if running from source; prebuilt Windows `.zip` available in Releases)

### No Capture Card Required (Streaming Client Options)

`GT7_AutoDaytona` does **not** require a hardware capture card. You only need a PC Remote Play client on the same LAN that forwards a ViGEmBus Virtual DualShock 4 to your PS5:

- **Option 1 — Veyra (Recommended)**: Works out of the box with ViGEmBus Virtual DS4. Add `Veyra.exe` and `app\veyra_qml_ui.exe` to your HidHide whitelist.
- **Option 2 — Legacy PS Remote Play (e.g., v5.5.0)**: Newer official PS Remote Play updates may restrict virtual controllers. Users without Veyra can use a legacy PS Remote Play version compatible with ViGEmBus Virtual DS4 (please obtain it yourself; this repository does **not** host or distribute Sony binaries or patches). Add `RemotePlay.exe` to your HidHide whitelist for background isolation.

## Recommended Tip: Isolate Virtual DS4 in the Background with HidHide

Because ViGEmBus exposes a system-wide virtual DualShock 4 controller, background grinding can accidentally send `R2`, stick, or `Cross/Circle` inputs to Steam, browsers, Windows Settings, or other PC games.

You can achieve **100% process-level isolation** in 2 minutes using [HidHide](https://github.com/nefarius/HidHide/releases) (free, open-source, by the same author as ViGEmBus):

1. Open **HidHide Configuration Client** -> **Applications** tab.
2. Make sure **`Inverse application cloak` is UNCHECKED** (whitelist mode: only listed apps can see the hidden controller).
3. Click **`+`** and add your Remote Play client executables, e.g.:
   - `Veyra.exe`
   - `app\veyra_qml_ui.exe`
4. Switch to the **Devices** tab, check **`Sony Computer Entertainment Wireless Controller`** (the virtual DS4; leave your physical DualSense / DualSense Edge unchecked), and check **`Enable device hiding`** at the bottom-left.
5. Restart `GT7_AutoDaytona` once so the virtual DS4 reconnects under the HidHide filter. Only Veyra will see the virtual controller while your desktop and other games stay completely unaffected.

## Quick Start

> **In-Game Car Setups**: Before your first run, configure the 3 required GT7 tuning sheets (`Beat Low PP`, `Beat G491`, `Tomahawk X T250`) and Daytona Custom Race settings in [TUNING.md](TUNING.md).

### From Release Zip
1. Download and extract `GT7_AutoDaytona_v7.7.5_win64.zip`.
2. Launch `GT7_AutoDaytona.exe`.
3. Open **Drive -> Connection & Calibration**, enter your PS5 LAN IP (or click **Scan LAN**), and click **Save Config**.
4. Enter your Daytona 30-lap Custom Race (either on the Pre-Race screen or already driving on track) and press **Start AutoDaytona (F12)**.

### From Source
```powershell
pip install -r requirements.txt
Copy-Item config.example.json config.json
python gui_app.py
```

### Build Executable
```powershell
python -m PyInstaller --noconfirm --clean --distpath release --workpath build build_exe.spec
```

## License & Fonts

- Code is licensed under the [MIT License](LICENSE).
- Bundled UI font: **Chakra Petch** (SIL Open Font License 1.1, see `assets/fonts/OFL.txt`).
