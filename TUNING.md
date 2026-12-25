# GT7 Daytona Tri-Oval Tuning Guide (3 Required Car Setups)

To achieve **426,000 CR base / 639,000 CR Clean Race Bonus** per 30-lap race (~**1.41M–1.42M CR/h** including ~22.5s auto-restarts), configure the following three in-game tuning sheets and Custom Race settings before launching `GT7_AutoDaytona`.

---

## 1. Custom Race Settings (Daytona International Speedway — Tri-Oval)

| Setting | Value |
| --- | --- |
| Track | Daytona International Speedway — Tri-Oval |
| Race Type | Laps (`30 Laps`) |
| Number of Cars | `20` |
| Starting Grid | `20th` |
| Start Type | Rolling Start (`50 m` interval) |
| Rival Selection | Select from Garage — **19x Dodge SRT Tomahawk X VGT** (`T250` sheet active) |
| Equal Conditions Mode | `On` |
| Flag Rules | `Off` |
| Nitrous / Overtake Usage Time | `10x` |
| Expected Payout | `426,000 CR` base / `639,000 CR` with Clean Race Bonus |

> **Workflow**: Always enter the Custom Race using **Setup 1 (`Low PP`)** so GT7 locks in the maximum payout, then switch to **Setup 2 (`G491`)** on the Pre-Race menu before clicking **Start AutoDaytona (F12)**. Subsequent automatic retries preserve the high payout and stay on `G491`.

---

## 2. Setup 1 — Honda Beat '91 (`Low PP` — Race Creation Sheet)

Used **only when loading into the Custom Race** to keep Performance Points below `300 PP` for maximum payout scaling.

### Parts to Install / Equip on `Low PP` Sheet

| Category | Part / Setting |
| --- | --- |
| Car & Engine Swap | Honda Beat '91 + **`K20C1-Civic-'20`** Engine Swap (GT Auto / Tuning Shop) |
| Tires | **Comfort: Hard (CH)** (Front & Rear) |
| Computer | **Fully Customizable Computer** (Output Adjustment lowered) |
| Power Limiter | **Power Restrictor** (lowered to drop PP under `300`) |
| Weight | **Ballast** (added and positioned as needed to drop PP under `300`) |
| Transmission | **Fully Customizable Racing Transmission** (geared short to help lower PP) |
| Forced Induction / NOS | **None / Standard** (disable Turbo and Nitrous on this sheet) |
| Target PP | `<= 300 PP` (verified reference: **`298.58 PP`**) |

> **Safety Check**: `GT7_AutoDaytona` checks pre-race PP when visible and warns/aborts (`low_pp`) if you accidentally try to start the race on the `< 300 PP` sheet instead of switching to `G491`.

---

## 3. Setup 2 — Honda Beat '91 (`G491` — Active Race Sheet)

Switch to this sheet on the **Pre-Race menu** after loading the Custom Race.

### Parts to Install (Tuning Shop & GT Auto)

| Category | Required Part |
| --- | --- |
| Engine Swap | **`K20C1-Civic-'20`** |
| Tires | **Racing / Sports** tires (e.g., Racing: Hard / Soft or Sports: Soft, stable for banking wall-ride) |
| Suspension | **Fully Customizable Suspension** |
| Differential | **Fully Customizable LSD** |
| Transmission | **Fully Customizable Racing Transmission** |
| Computer | **Fully Customizable Computer** (`100%`) |
| Forced Induction | **High-RPM Turbocharger** + **Anti-Lag System** |
| Intake & Exhaust | **Racing Air Filter**, **Racing Intercooler**, **Racing Exhaust Manifold**, **Racing Muffler** |
| Nitrous | **Nitrous System** (required for straightaway boost) |
| Weight & Body | **Weight Reduction (Stage 1–3)**, **Increase Body Rigidity**, **Racing Brake Kit & Pads** |
| Aero (GT Auto) | Front / Side / Rear / Wing aero parts recommended for high-speed stability |

### Key Sheet Settings

| Item | Reference Value |
| --- | --- |
| Reference PP / Power | **`380.51 PP`** / **`564 PS`** |
| Transmission — 5th Gear | **`0.491`** (sheet top speed **`340 km/h`**) |
| Nitrous Output | **`50%`** (paired with Custom Race `10x` nitrous duration) |
| Power Restrictor / Ballast | `100%` / `0 kg` (full power) |

### Matching `GT7_AutoDaytona` Beat Profile (`config.example.json`)

| Parameter | Value |
| --- | --- |
| Launch Steer / Launch Sec | `-25.0 %` / `4.0 s` |
| Launch Nitrous (R3) | `Enabled` |
| Straight Steer | `+19.3 %` |
| Corner Steer | `-20.0 %` |
| Corner Entry / Corner Exit | `+70 ms` / `-200 ms` |
| Nitrous Mode / Cutoff | `Straight` / `315 km/h` |
| Yaw Guard | `0.15 rad/s` |

Verified real-world pace on PS5: **`~52.5–53.1 s/lap`** (`~26–27 min` per 30-lap race + `~22.5 s` pure-UDP restart).

---

## 4. Setup 3 — Dodge SRT Tomahawk X VGT (`T250` — 19x AI Rival Limiter Sheet)

Applied to the **Dodge SRT Tomahawk X VGT** in your garage before selecting it as all 19 AI rivals. This caps the AI top speed so the Beat passes cleanly and avoids unpredictable high-speed traffic collisions.

| Item | Reference Value |
| --- | --- |
| Car | Dodge SRT Tomahawk X VGT |
| Parts to Install | **None required** (stock car already includes a **Fully Customizable Racing Transmission**) |
| Role | All 19 AI Rivals (Select from Garage) |
| Transmission — 7th Gear | **`1.405`** (sheet top speed **`250 km/h`**) |
| Purpose | Restricts AI cruising speed to `~250 km/h` on Daytona Tri-Oval |

---

## 5. Quick Pre-Race Checklist

1. Equip **`T250`** on your garage **Dodge SRT Tomahawk X VGT**.
2. Equip **`Low PP`** (`<= 300 PP`) on your **Honda Beat '91**.
3. Load the saved **Daytona Tri-Oval 30-Lap Custom Race** (confirm base payout shows `426,000 CR`).
4. On the Pre-Race menu, open Car Settings and switch the Beat to **`G491`**, return to the Pre-Race screen, and press **Start AutoDaytona (F12)**.
