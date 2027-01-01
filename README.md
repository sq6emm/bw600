# ATORCH BW600 / BW600-DK control for Linux and macOS

by SQ6EMM

![BW600 control app: a 5 A discharge stopped at the 9 V cut-off](docs/screenshot.png)

Desktop application and CLI for the ATORCH BW600 and BW600-DK (WiFi/Bluetooth) electronic load and battery tester (firmware V2.0.5), over its USB-HID cable (`0483:5750`). Both models report themselves over USB as `ATORCH BW600` and run byte-identical firmware. This app was developed and tested on a BW600-DK. It needs only Python 3.10+ with Tkinter and matplotlib. On Linux it talks to `/dev/hidraw*` directly; on macOS it uses the `hidapi` package.

## Setup

### Linux

```sh
git clone https://github.com/sq6emm/bw600.git && cd bw600
sudo apt install python3-tk                 # Tkinter (not on PyPI)
./install-udev-rule.sh                      # once: gives your user access to the device over USB
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt   # matplotlib, and tinytuya for WiFi
.venv/bin/python -m bw600                   # start the GUI
```

### macOS

With [Homebrew](https://brew.sh) (the Python that comes with macOS is too old):

```sh
git clone https://github.com/sq6emm/bw600.git && cd bw600
brew install python python-tk               # Python with Tkinter
"$(brew --prefix)/bin/python3" -m venv .venv
.venv/bin/pip install -r requirements.txt   # matplotlib, hidapi for USB, and tinytuya for WiFi
.venv/bin/python -m bw600                   # start the GUI
```

There's no driver or udev rule to install. macOS lets only one program use the device at a time, so close the GUI before using the CLI over USB (and the other way round).

### Dependencies

`requirements.txt` lists the runtime dependencies. `tinytuya` is only needed for the WiFi connection; USB works without it. `hidapi` is only installed on macOS, where USB needs it. For the tests, use `.venv/bin/pip install -r requirements-dev.txt`, then `.venv/bin/python -m pytest`. On Linux, if your system already has matplotlib (`sudo apt install python3-matplotlib`), plain `python3 -m bw600` also works over USB, with no virtual environment.

## GUI

- **Measurements:** voltage, current, power, resistance, capacity (mAh), energy (Wh), probe/MOS/CPU temperatures, fan speed (%), and the run state. There's also a big START/STOP button.
- **Chart:** live curves you can pick, with a 1 min to all-data window, pause, and export to CSV or PNG.
- **Recording:** continuous CSV log, with columns compatible with the vendor software.
- **Test setup:**
  - the operating mode (CC, CV, CR, CP, internal resistance, power-supply test, cable test, and the three charge/discharge programs), which can only be changed while the load is off
  - the set value, which means current, voltage, resistance or power depending on the device mode
  - cut-off voltage, charge full voltage and charge end current
  - the time limit
  - the number of cycles for the charge/discharge cycle test
- **Protection:** over-current, over-power, and over-temperature for both the probe (NTC) and the MOSFET.
- **System:**
  - working and standby brightness, and standby time
  - language
  - clearing the capacity counters and zeroing the readings
  - **factory reset, locked**: you type `RESET` and then confirm. It resets all settings *and* the calibration (to the factory calibration stored in flash), so a snapshot of your settings is saved first. On WiFi models it also clears the WiFi pairing
  - saving settings to a JSON snapshot, and restoring one (everything except calibration)
  - the firmware version, a check of ATORCH's download page for newer firmware, and a download button
- **Stop reasons:** when the load switches itself off, a banner and popup say why, for example "Cut-off voltage reached: 8.941 V ≤ 9 V". The BW600 doesn't report a reason, so the app infers it from the last readings and your limits. It recognises:
  - the cut-off voltage
  - the time limit
  - the number of cycles for the charge/discharge cycle test
  - over-current, over-power and over-temperature (probe and MOSFET)
  - a completed charge
  - a lost input
  - a stop made on the device itself
- **Application alarms (Protection tab):** your own over-voltage, under-voltage and over-current limits, checked on every reading (4× a second), even while idle. The under-voltage alarm ignores readings below 0.5 V, which means nothing is connected. When one trips you get a red banner and a popup, and the load can switch off automatically. The limits are saved to `~/.config/bw600/alarms.json`.
- **Calibration:** voltage, current and temperature factors, **locked by default**. To change one you type `CALIBRATE` to unlock. The lock comes back after 2 minutes and after every write. Factors must be between 0.5 and 1.5, you confirm each change with the old and new values shown, and writing an unchanged value is skipped. The first time the app sees a device, it saves that device's calibration to `~/.config/bw600/calibration-<serial>.json`, and a Restore button (also locked) can put those values back.
- **Raw / Info:** a HID frame log and a hex-send box, for debugging.

The vendor software can't change the mode. This app can, because the mode commands were found by decrypting and disassembling the BW600 firmware (see Protocol below).

## CLI

```sh
bw600 status                       # measurements + all settings
bw600 monitor --csv log.csv        # stream readings, report stops with their reason
bw600 monitor --max-voltage 14.6 --min-voltage 10.5 --max-current 5   # with alarms
                                   # (add --warn-only to keep the load running)
bw600 start | stop                 # load on/off
bw600 mode cc                      # cc cv cr cp brt pt ct cdc cdcdc cdxn (load off)
bw600 set value 2.5                # setpoint (A / V / Ω / W per mode)
bw600 set cutoff 3.0               # also: full-voltage full-current ocp opp ntc-otp mos-otp
bw600 set time 1:30                # time limit h:mm
bw600 set brightness 9             # 0..9; also: standby-brightness (0..9) standby-time language
bw600 set cycles 10                # cycles for the charge/discharge cycle test
bw600 action clear                 # also: zero, factory-reset
bw600 action factory-reset --unlock-factory-reset   # asks you to type RESET; saves a snapshot first
bw600 settings save [FILE]         # snapshot of all settings (default: ~/.config/bw600/)
bw600 settings restore FILE        # write a snapshot back (calibration excluded)
bw600 firmware [--download DIR]    # installed version vs. versions published by ATORCH
bw600 calibration show             # factors on the device + the saved backup
bw600 set cal-voltage 1.0017 --unlock-calibration   # asks you to type CALIBRATE
bw600 calibration restore --unlock-calibration      # write the backup back
bw600 raw --tx --seconds 3         # dump HID traffic
```

## Protocol

I reverse-engineered this from the vendor's Windows software.

**Host to device:**

- Frame: `55 05 <addr=01> <cmd> d0 d1 d2 d3 EE FF`, zero-padded to 64 bytes.
- Floats are big-endian IEEE-754.

**Device to host:** 64 bytes, `AA 05 <addr> <type> … EE FF`. After being plugged in, the device carries out commands but sends nothing back until the host has sent the standard HID `SET_IDLE` request. Linux does this by itself; on macOS the app does it (`bw600/macusb.py`).

- **Type `03`, settings:** 11 big-endian floats starting at offset 4, in this order: set value, temperature/voltage/current calibration, cut-off voltage, full voltage, full current, OCP, OPP, NTC OTP, MOS OTP. After them come these bytes: mode, language, working brightness, standby brightness, standby time, time-limit hours, time-limit minutes, cycle count.
- **Type `05`, live data:** little-endian u32 values ÷ 1000, starting at offset 8, in this order: V, A, W, Ω, Wh, mAh, then the CPU, probe and MOS temperatures and the fan duty (%). Byte `0x34` is the run flag, and byte `0x3C` holds the sign bits.

| cmd | function | payload |
|-----|----------|---------|
| 03 / 05 | read settings / live data | poll |
| 20 | language | d0 = 1..4 (1 + 2 × English + a second display flag) |
| 21 | set value | float |
| 22 / 23 / 24 | working brightness (0–9) / standby brightness (0–9) / standby time | d3 |
| 25 | run | d0 = 1 on, 0 off |
| 26 / 27 / 28 | temperature / voltage / current calibration | float |
| 29 / 2A / 2B | cut-off voltage / full voltage / full current | float |
| 2C / 2D / 2E / 2F | OCP / OPP / NTC OTP / MOS OTP | float |
| 31 | time limit | d0 = value, d3 = 1 hours / 2 minutes |
| 32 / 33 / 34 | clear capacity / factory reset / zero readings | – |
| 37 | cycle count for the cycle test | d3 |
| 47 … 50 | select mode 0 … 9 (cmd = 0x47 + mode) | – |

`55 05 09 02 …` starts the firmware bootloader, so this tool refuses to send cmd `02`. Firmware updating isn't implemented.

The firmware also handles a few commands this app doesn't use:

- **07** asks for the cycle-test results: one type-`07` reply per completed cycle, each holding time, capacity and energy. It didn't answer when tested with no cycle test run, so it probably only replies once a cycle test has results.
- **35** (d0 = 1–3) chooses which record group the device's own TIME / GROUP / CAP / ELE records screen shows.
- **45, 46, 51** switch between screens.
- **02** with address `09` (`55 05 09 02 …`) restarts into the firmware updater. The app refuses to send it.

It doesn't handle 30, 36 or 38–44.

In BRT, PT and CT mode, cmd 21 ignores its value and only refreshes the screen. The settings the device offers on its own PT screen, such as the current step/speed, aren't in the settings reply, and no USB command or Tuya data point writes them. They can only be set on the device.

### Fan

The fan can't be controlled over USB. The firmware sets it by itself: 30 % below about 50 °C, rising to 100 % near 80 °C, and 100 % whenever the power passes the limit for the current range. No command writes the fan duty or the fan level.

### How the mode commands were found

The vendor software never sends a mode command, so I read the firmware instead. The update file on ATORCH's site, for firmware V2.0.5, is a JieLi AC632N image and is encrypted:

- **File table:** each 32-byte entry is XOR'd with a CRC16-CCITT keystream seeded with `0xFFFF`.
- **Application area:** encrypted in 32-byte blocks with the chip key `0x8D07` XOR (offset ÷ 4), where the offset is counted from the start of the application area.

Once decrypted, the application runs on JieLi's q32s CPU and can be disassembled with the `objdump` in JieLi's Linux toolchain. The command dispatcher is a `tbh` jump table covering commands 0x03 to 0x51. Commands 0x47 to 0x50 write 0 to 9 to the mode byte and switch to that mode's screen. All ten mode commands were then checked on the device.

### Firmware updates

Copies of every file ATORCH publishes for the BW600 and the BW600-DK (PC software, the BW600-DK user manual, the PC-software manual, and the firmware 2.0.3, 2.0.5 and 2.0.5-custom) are in [`vendor/`](vendor/), stored unmodified with their source URLs and SHA-256 checksums. The update check reads both vendor pages.

The firmware version is part of the USB product string (`ATORCH BW600 V2.0.5`). `bw600 firmware` and the System tab compare it with the files on ATORCH's BW600 page and can download the newest one. This app doesn't flash firmware: use ATORCH's Windows tool for that. The update protocol is only partly worked out (the vendor tool sends `55 05 09 02` to restart into the updater, then transfers the file in `CC …` packets), and a failed flash could leave the device unusable.

### WiFi (BW600-DK)

The BW600-DK's Tuya WiFi module can be used **directly over your local network**. Once set up, nothing goes through the cloud.

![WiFi mode: 5 A discharge controlled over the local network; USB-only settings are greyed out](docs/screenshot-wifi.png)

**One-time setup:**

1. Pair the tester with the **Smart Life** / Tuya app on a **2.4 GHz** network. It advertises as `TUYA_` over Bluetooth until it's paired. If it won't pair, use **WIFI Reset** in its menu.
2. Get the device's **local key**. The only practical way is a free developer account at [iot.tuya.com](https://iot.tuya.com):
   - create a cloud project (*Smart Home*; the data centre must match your app account's region);
   - link your Smart Life account under **Devices → Link App Account** by scanning the QR code with the app;
   - copy the *Access ID* and *Access Secret*.
3. Install the WiFi extra and run the key wizard **in a normal terminal**, so the secret stays out of logs:

   ```sh
   .venv/bin/pip install -r requirements.txt     # if not done already (includes tinytuya)
   mkdir -p ~/.config/bw600/tuya && cd ~/.config/bw600/tuya
   ~/path/to/bw600/.venv/bin/python -m tinytuya wizard      # Access ID, Secret, region, device ID
   chmod 600 *.json                                          # these files hold the API secret and device key
   ```

**Use:**

```sh
.venv/bin/python -m bw600 --wifi            # GUI over WiFi (or switch "Connection" in the top bar)
.venv/bin/python -m bw600 --wifi status     # every CLI command accepts --wifi
```

Over WiFi the app offers everything the Tuya data points cover:
- readings: voltage, current, power, capacity, energy, and the probe, MOS and CPU temperatures;
- load on/off, mode, set value, cut-off and full-charge voltage, charge end current, time limit, both over-temperature limits, working brightness, and clearing the counters;
- charts, CSV logging, stop reasons and application alarms work as over USB.

The rest is USB-only and greyed out in the GUI: over-current/over-power limits, calibration, standby settings, language, cycle count, zeroing, factory reset, snapshots, and the CDxn cycle mode.

While connected, the app turns on the device's *live refresh* (DP 122: 1-second updates instead of 60-second ones) and restores the previous setting afterwards. Commands are sent at once. A newer command to the same setting replaces an older one that hasn't been sent yet, so a quick start→stop can't leave the load running. Every stop is checked and resent until the device reports that the load is off. On the test unit, start takes 0.5–1.5 s and stop about 0.5 s.

| DP | Meaning | | DP | Meaning |
|---|---|---|---|---|
| 101 | voltage (V ÷ 100) | | 112 | cut-off voltage (V ÷ 100) |
| 102 | current (A ÷ 1000) | | 113 | CPU temperature (°C ÷ 10) |
| 103 | power (W ÷ 100) | | 114 | MOS/heatsink temperature (°C ÷ 10) |
| 104 | load on/off | | 115 | child lock: in the Tuya model but **ignored by the firmware** |
| 105 | capacity (mAh) | | 116 | test-record slot (Bat01…CDCDC05) |
| 106 | energy (Wh ÷ 100) | | 117 | probe over-temperature (°C) |
| 107 | screen brightness 1–9 | | 118 | probe temperature (°C ÷ 10) |
| 108 | mode: CC CV CR CP BRT PT CRT D_C_D D_C_D_C_D | | 119 | clear capacity + energy |
| 109 | set value (÷ 100) | | 120 | charge end current (A ÷ 100) |
| 110 | time limit, **decimal hours** ÷ 100 (1 h 30 min = 150) | | 121 | MOS over-temperature (°C) |
| 111 | charge full voltage (V ÷ 100) | | 122 | live refresh (1 s instead of 60 s) |

**How the WiFi module connects:** the BW600's own chip talks to the Tuya module over a serial line (Tuya's MCU protocol, `55 AA 03 …`). The only network command it can send is `04`, "reset WiFi / enter pairing mode". It never handles the WiFi name, password or cloud token, because the Tuya app gives those straight to the WiFi module. So WiFi **can't be set up over USB**. A factory reset (`33`) also sends `04`, which clears the pairing.
The BW600-DK manual also says the tester "can be connected to the computer through Bluetooth … graphics, calibration, firmware upgrades, and test cycles". That suggests the same `55 05` protocol may be available over Bluetooth as well. It hasn't been investigated yet.
