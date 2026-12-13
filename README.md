# G-Flow

**Visual IF-THEN desktop automation for GNOME & Libadwaita.**

Flow lets you build event-driven automation rules (*When → Then*) with conditional validity gates (*Valid When*) for your GNOME desktop using a native GTK4 / Libadwaita interface, a lightweight background `systemd` user daemon, GNOME Shell & Nautilus integrations, and a CLI tool (`flow`).

---

## Screenshots

| Main Dashboard | Rule Editor |
| :---: | :---: |
| ![Automations](screenshots/main.png) | ![Editor](screenshots/editor.png) |
| **Triggers & Actions** | **Validity Scope & Nautilus Menu** |
| ![Actions](screenshots/actions.png) | ![Scope](screenshots/scope.png) |

---

## Features

- **Card Grid & List Views with Smart Sidebar:** Browse your flows as color-coded gradient cards (with automatic contrast-aware text/icons) or switch to a detailed list view. Filter instantly using built-in smart views (**All Flows**, **Manual / CLI**, **Automations**, **Keyboard Shortcuts**, **Top Bar Menu**, **Files Quick Actions**, **Desktop Widget**) or organize rules into custom **Categories**.
- **Visual Rule Editor (GTK4 / Libadwaita):** Create, reorder, test, and toggle automation rules with `AND` / `OR` trigger logic, custom card colors (via native GNOME `Gtk.ColorDialogButton`), symbolic icons, time/day schedules, and conditional validity gates (*Valid When*).
- **Isolated Runs, Step Outputs & Variables (`{trigger}`, `{context}`, `{step:N}`, `{var:name}`):** Each flow execution runs in an isolated scope so concurrent triggers never collide. Pass data forward via `{context}`, always retain the initial trigger payload in `{trigger}`, reference any previous step's output directly via `{step:1}`, `{step:2}` (or the `{}` quick-insert picker in the UI), and use `{var:date}`, `{var:time}`, or custom variables.
- **Conditional Branching, Stop Gates & Loops:** Call another flow as a reusable function with **Control Another Flow (`Run Flow Now`)** — supporting rich condition operators (`equals`, `contains`, `starts_with`, `regex`, `is_empty`, `>`, `<`) and `Stop after` / `Stop on fail` switches for clean `IF / ELSE` chains — halt execution mid-flow with **Condition Gate (`Stop Flow If...`)**, or iterate over multi-line outputs and selected files with **Repeat Flow for Each Item (`for_each`)**.
- **GNOME Overview Search, Top Bar, Nautilus & `grid-desktop` Integration:** Search and trigger any saved rule directly from the **GNOME Shell Overview** (via native `org.gnome.Shell.SearchProvider2` D-Bus integration), pin frequently used workflows to the **GNOME Top Bar** menu, trigger file-processing flows from the **Nautilus (Files) right-click context menu** (passing selected file paths as `{context}`), pin color-coded cards to the **[grid-desktop](https://github.com/pelach/grid-desktop)** G-Flow widget with live `Gio.FileMonitor` syncing, switch **[grid-desktop](https://github.com/pelach/grid-desktop)** layout profiles over D-Bus, or restrict flow execution to a specific active `grid-desktop` profile using **Valid When** conditions.
- **Modular Plugin Architecture:** Every trigger, action, and condition is a self-contained drop-in Python module under `g_flow/plugins/` with declarative UI `SCHEMA` definitions (including conditional field visibility and dynamic labels).
- **Background Daemon (`systemd --user`):** Listens to D-Bus, GIO, UDisks2, Mutter IdleMonitor, GNOME Online Accounts, GSConnect, and GSettings events with minimal memory footprint (~15–50 MB).
- **Native Wayland Shell Bridge:** Includes a companion GNOME Shell extension (`g-flow-bridge@pelach.github.com`) exposing focus-preserving Wayland Primary/Clipboard selection reads, clipboard change events, active window focus events, external monitor hotplugging, window tiling/management, and the top bar quick-run menu over session D-Bus.
- **CLI Control:** Trigger rules manually from scripts, terminal aliases, or custom shortcuts (`flow <rule-name>`).

---

## Built-in Triggers, Actions & Conditions

| Category | Triggers (*When*) | Actions (*Then*) | Conditions (*Valid When*) |
| :--- | :--- | :--- | :--- |
| **Applications** | Application opened / closed, Window focused | Launch installed desktop app (`.desktop` search), Tile / focus / move / close window | Application / process is running |
| **Keyboard Shortcut** | Native GTK4 shortcut capture dialog (`Ctrl` / `Alt` / `Super` / `Shift` + key) | — | — |
| **Schedule & Time** | Specific time & days schedule, Repeat interval, Session / daemon startup | — | Time window & active days restriction |
| **Wait / Delay** | — | Pause execution for a configurable delay between actions | — |
| **Files & Folders** | Directory watcher (added, modified, removed via GIO) | Open file/folder/URL, Move, copy, rename, trash, or delete files/folders, Batch resize/convert images (`JPG`/`PNG`/`WebP`) & merge PDFs, **OCR Text Recognition** (extract text from images, scanned PDFs, or Wayland clipboard via Tesseract with auto-detected languages & dark-mode inversion) | File or folder exists on disk |
| **Web & HTTP** | New unread email in GNOME Online Accounts (Google XOAUTH2 & IMAP, filtered by sender/subject/account) | HTTP `GET`/`POST` webhook request, Download file directly to folder, **Get Weather Forecast** (Open-Meteo current & daily summary), **Google Calendar** (fetch today's events across calendars via GOA), **Google Tasks** (fetch open/due tasks or create new tasks via GOA) | — |
| **Text & Data** | — | Set text/template (with `\n` support), Save/load named variables (`{var:...}`), **Extract JSON Value** (dot/index path), Regex extract, **Extract URL Component** (`host`/`path`/`query` param), Find & replace, Split & pick item, **Filter Lines**, **Count** (lines/words/chars), Strip HTML tags, Trim/case, **URL Encode** & **Base64** encode/decode, Save (overwrite or only if missing) / append to file, Ask AI (OpenAI / Gemini / Ollama) | — |
| **Interaction & Prompts** | — | Native Libadwaita text input box or option selection menu | — |
| **Clipboard** | Text copied on Wayland (with optional Regex filter) | **Get Selected Text (Primary Selection)** & Get Clipboard Text (focus-preserving via Shell Bridge), Strip tracking params (`utm_*`, `fbclid`, etc.) from URLs, Clear clipboard | — |
| **Display & Appearance** | Color scheme changed, Wallpaper changed, External monitor connected / disconnected | Switch Light/Dark theme, Toggle Night Light, Set wallpaper, Switch **Grid-Desktop** layout profile, Take screenshot (passes saved path as `{context}`) | Desktop Dark/Light mode active, **Grid-Desktop** active profile matches |
| **Audio & Media** | Wired headphones plugged / unplugged | Set volume / mute (`wpctl`), Switch audio output sink, Media playback control, Play alert sound, **Speak Text (`piper-tts`)** (local offline text-to-speech with Markdown/URL/emoji cleanup) | — |
| **Network & Connectivity** | Airplane mode, Bluetooth device connect/disconnect, Wi-Fi connect/disconnect | Toggle Bluetooth power / connect device, Toggle Wi-Fi / connect network | — |
| **System & Notify** | **Grid-Desktop** layout profile changed (passes active profile name as `{context}`), **GSConnect (Phone)** device connected/disconnected, battery charging/low, or mobile network changed (passes `<Device>: <event>` as `{context}`) | Send desktop notification, **Show Result Dialog** (scrollable Libadwaita viewer with Copy & Save buttons and monospace mode), Run shell command, Toggle Do Not Disturb, Switch power profile, Lock screen / Suspend / Log out | — |
| **Hardware & D-Bus** | Storage drive mounted (`UDisks2`) | — | — |
| **Hardware & Sensors** | **Camera Presence (Face & Motion)** via OpenCV face detection, motion & input activity (passes `'present'` or `'away'` as `{context}`) | — | — |
| **Power** | AC charging / Battery discharging | — | — |
| **User Idle** | Session inactivity timeout (`Mutter.IdleMonitor`) | — | — |
| **Other Flows** | Chained after another flow finishes | Run (returns sub-flow `{context}`), enable, disable, or toggle another flow (with `equals` / `contains` / `regex` / `is_empty` / `>` / `<` conditions and stop gates), **Condition Gate (`Stop Flow If...`)**, Repeat flow for each line/item (`for_each`) | Another flow is enabled |


---

## Context Pipeline Example

Actions pass data forward via `{context}`, keep the initial input in `{trigger}`, and expose every previous step's output as `{step:1}`, `{step:2}`, etc.:

### Example 1: Article Summarizer to Markdown Note (Using `{trigger}` & Step Outputs)
1. **When:** `Global Shortcut` (e.g. `<Control><Alt>s`, invoked with copied URL)
2. **Then 1 (`Web & HTTP`):** `GET` `{trigger}` → downloads HTML response as `{context}`
3. **Then 2 (`Text & Data`):** `Strip HTML Tags` → extracts clean readable text as `{context}`
4. **Then 3 (`Text & Data`):** `Ask AI` (OpenAI / Gemini / local Ollama) → summarizes `{context}` into 3 bullet points
5. **Then 4 (`Text & Data`):** `Append to File` (`~/Notes/summaries.md`) using `## {var:date} — {trigger}\n{context}`

### Example 2: Nautilus Right-Click Batch Image Optimizer
1. **Toggle:** Enable **Show in Files Context Menu** on the rule
2. **Then 1 (`Files & Folders`):** `Image & PDF Tools` → *Convert Images to WebP* (max `1920px`, quality `85`) on all selected files in `{context}`
3. **Then 2 (`System & Notify`):** `Send Notification` → *"Converted files:\n`{context}`"*

### Example 3: Instant Screenshot & Scanned PDF OCR
1. **When / Integration:** `Global Shortcut` (e.g. `Alt+F3` after copying a screenshot) **and** **Show in Files Context Menu** (for right-clicking images or scanned PDFs in Nautilus)
2. **Then 1 (`Files & Folders`):** `OCR Text Recognition` → *Auto (`{context}` files, fallback to Clipboard)* extracts text into `{context}`
3. **Then 2 (`Text & Data`):** `Save {context} to File` → writes recognized text to `~/Documents/ocr.txt`

### Example 4: Automated Morning Daily Note (Weather + Calendar + Tasks)
1. **When:** `Schedule & Time` → Every morning at `06:30`
2. **Then 1 (`Web & HTTP`):** `Get Weather Forecast` → fetches today's local forecast (`{step:1}`)
3. **Then 2 (`Web & HTTP`):** `Google Calendar (Today)` → fetches today's scheduled events across selected calendars (`{step:2}`)
4. **Then 3 (`Web & HTTP`):** `Google Tasks` → fetches open tasks as a Markdown checklist (`{step:3}`)
5. **Then 4 (`Text & Data`):** `Set Text / Template` → builds the daily Markdown note using `{var:date}`, `{step:1}`, `{step:2}`, and `{step:3}`
6. **Then 5 (`Text & Data`):** `Save {context} to File (Only If Not Exists)` → writes `~/Notes/{var:date}.md` without overwriting existing notes
---

## Requirements

- **OS / Desktop:** Linux with GNOME 48+ (Wayland or X11)
- **Core System Packages (installed automatically when using the `.deb` package):**
  - `python3`, `python3-gi`, `gir1.2-gtk-4.0`, `gir1.2-adw-1`
- **Recommended / Optional Packages (for audio, Bluetooth/Wi-Fi, Wayland clipboard, Nautilus Quick Actions, Image/PDF tools, OCR, Webcam presence, QR codes, and offline TTS):**
  - `gir1.2-goa-1.0`, `wireplumber`, `bluez`, `network-manager`, `wl-clipboard`, `python3-nautilus`, `python3-pil`, `poppler-utils`, `tesseract-ocr` (plus language packs e.g. `tesseract-ocr-hun`), `python3-opencv`, `zbar-tools`, `qrencode`, `piper-tts` (with `.onnx` voice models)
---

## Installation

### Option A: Debian / Ubuntu `.deb` Package (Recommended)

1. Download `g-flow_<version>_all.deb` from the [Releases](https://github.com/pelach/g-flow/releases) page (or build it yourself from source using `./build-deb.sh`).
2. Install it via `apt` (automatically resolves required and recommended dependencies):

```bash
sudo apt install ./g-flow_*_all.deb
```

To remove the package later (preserves your saved rules in `~/.config/g-flow`):

```bash
sudo apt remove g-flow
```

---

### Option B: Install from Source

1. Clone the repository:

```bash
git clone https://github.com/pelach/g-flow.git
cd g-flow
```

2. Run the installer as your regular user (do **not** run the whole script with `sudo`; it will prompt for `sudo` automatically when installing system-wide files into `/usr/share/` and `/usr/bin/flow`):

```bash
./install.sh
```

*(For development, `./install.sh --dev` symlinks the repository directory to `/usr/share/g-flow` instead of copying files. Run `./install.sh uninstall` to remove.)*

---

### Post-Install: Activate Wayland Shell Bridge & Overview Search

Log out and log back in once so GNOME Shell registers `g-flow-bridge@pelach.github.com` and the system search provider, then ensure the extension is enabled:

```bash
gnome-extensions enable g-flow-bridge@pelach.github.com
```

### Optional: Local Offline TTS Setup (`piper-tts`)

To use the **Speak Text (`piper-tts`)** action on Debian/Ubuntu without modifying system Python packages, install `piper-tts` into an isolated virtual environment and download a voice model (e.g. `en_US-lessac-medium` or `hu_HU-anna-medium`):

```bash
sudo python3 -m venv /opt/piper-tts
sudo /opt/piper-tts/bin/pip install piper-tts
sudo ln -s /opt/piper-tts/bin/piper-tts /usr/local/bin/piper-tts

sudo mkdir -p /usr/local/share/piper-voices
cd /usr/local/share/piper-voices
sudo /opt/piper-tts/bin/python -m piper_tts.download_voices hu_HU-anna-medium
```

G-Flow automatically detects `/usr/local/bin/piper-tts` and `.onnx` voice models under `/usr/local/share/piper-voices/` (or `~/.local/share/piper-voices/`).



### Building the `.deb` Package from Source

```bash
./build-deb.sh 1.3.0
```

The resulting package is written to `build/g-flow_1.3.0_all.deb`.

---

## Usage

- **GUI:** Open **G-Flow** from your application grid or run `flow` in a terminal.
- **GNOME Overview Search:** Press `Super` and start typing any rule's name to run it directly from GNOME Shell search results (can be toggled under **Settings → Search** or **Settings → Apps → G-Flow**).
- **Quick-Access Integrations:** Enable **Show in Top Bar Menu**, **Show in Files Context Menu**, or **Show in Desktop Widget** inside any flow's editor.
- **Run a rule via CLI / Shortcut:**

```bash
flow <rule-name>
```

- **Check background daemon status:**

```bash
systemctl --user status g-flow-daemon.service
```

---

## Writing Custom Plugins

Create a `.py` file inside `g_flow/plugins/` defining:
- `MODE`: `"trigger"`, `"action"`, or `"condition"`
- `CATEGORY`, `CATEGORY_TITLE`, `CATEGORY_ICON`, `TYPE`, `LABEL`, `DESCRIPTION`, and `SCHEMA`
- **Optional UI Helpers:**
  - `format_subtitle(params)` — returns a concise summary string for the rule editor card
  - `OUTPUT_VALUES = ["..."]` or `get_output_values(params) -> list[str]` — declares known payload values so the `{}` variable picker automatically offers them in step/condition fields (e.g., `["prefer-dark", "default"]` or `["startup"]`)
- **Entry Point Function:**
  - **Triggers:** `start_watch(trigger, fire_callback)` returning a cleanup callable (`fire_callback(payload)` passes initial `{trigger}` / `{context}` data)
  - **Actions:** `run(params, context="")` returning `bool`, `str` (sets `{context}`), or a `dict` (`{"context": ...}`, `{"set_var": (name, val)}`, `{"abort": True}`)
  - **Conditions:** `check(params)` returning `bool`

Restart the daemon (`systemctl --user restart g-flow-daemon.service`) to load new plugins automatically.

---

## Credits

Developed by [@pelach](https://github.com/pelach) with AI assistance from **Google Gemini**.

---

## License

See [LICENSE](LICENSE) for details.