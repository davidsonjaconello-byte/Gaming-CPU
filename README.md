# AM4 Gaming CPU Price Tracker (OLX.pl)

Watches OLX Poland for the three fastest gaming CPUs you can drop into an AM4 motherboard, and tells you when a new listing appears or a price drops.

| Rank | CPU | Why |
|---|---|---|
| 1 | **Ryzen 7 5800X3D** | Fastest AM4 gaming chip (8 cores, 96 MB 3D V-Cache) |
| 2 | **Ryzen 7 5700X3D** | Same 3D V-Cache design, slightly lower clocks, a few % slower |
| 3 | **Ryzen 5 5600X3D** | 6-core 3D V-Cache, still ahead of the 5900X/5950X in most games |

> The 5600X3D was sold mainly through one US retailer, so it rarely shows up on OLX. If you want a more common third pick, swap it for the Ryzen 9 5950X or 5900X in `config.json` (example below). Before buying, make sure your motherboard has a BIOS that supports the chip (usually AGESA 1.2.0.x or newer for the X3D parts).

## What it does

- Searches OLX.pl for each CPU (newest listings first, up to 200 per CPU).
- Throws out junk: "kupię" (wanted) ads, bundles with a motherboard or whole PCs, broken/"na części" items, empty boxes, listings with no price.
- Remembers every listing it has seen, so on each check it can report:
  - **new listings**
  - **price drops** (with the old price)
  - **deals** - anything at or below your target price for that CPU
- Saves:
  - `report.html` - a page listing every current offer per CPU, cheapest first (open it in your browser)
  - `data/price_history.csv` - every price seen on every check, for spotting trends in Excel
  - `data/listings.json` - its memory between runs
- Optional push notifications to your phone through [ntfy](https://ntfy.sh) (free, no account).

The first check just records what is already on OLX; alerts start from the second check, so you don't get 50 notifications at once.

## Setup (Mac)

1. **Download:** on the repo's GitHub page click the green **Code** button -> **Download ZIP**.
2. **Move it to your home folder.** The ZIP unzips into a folder with a long name in Downloads. Rename it to `cpu-tracker` and drag it into your home folder (the one with the house icon in Finder). This matters: macOS doesn't let background tasks read files in Desktop, Documents, Downloads or iCloud Drive.
3. **Open Terminal** (Cmd+Space, type *Terminal*, press Enter) and run:
   ```
   cd ~/cpu-tracker
   python3 --version
   ```
   If a window pops up offering to install the *command line developer tools*, click **Install**, wait for it to finish (a few minutes), then run `python3 --version` again. Any version 3.7 or newer works.
4. **Run the setup:**
   ```
   bash setup_mac.sh
   ```
   This checks OLX once, opens `report.html` in your browser, then schedules a check every hour (it keeps going after restarts and catches up when your Mac wakes from sleep).

Useful commands afterwards (in Terminal, from `~/cpu-tracker`):

| What | Command |
|---|---|
| Check right now | `python3 cpu_tracker.py` |
| Open the latest report | `open report.html` |
| See what the hourly checks did | `tail -50 data/tracker.log` |
| Stop the hourly checks | `bash setup_mac.sh --remove` |

After you change `check_interval_minutes` in `config.json`, run `bash setup_mac.sh` again so the schedule picks it up.

> If you installed Python from python.org and get a `CERTIFICATE_VERIFY_FAILED` error, open Finder -> Applications -> Python 3.x and double-click **Install Certificates.command**, then try again.

## Setup (Windows)

1. Install Python 3.7 or newer from https://www.python.org/downloads/ (tick **"Add python.exe to PATH"** in the installer).
2. Download this repo (green **Code** button -> **Download ZIP**) and unzip it, e.g. to `C:\cpu-tracker`.
3. Double-click **`run_tracker.bat`**. It checks OLX once, prints the results and opens `report.html`.

No extra packages are needed.

## Run it automatically (Windows / Linux)

**Option A - leave a window open:**
```
python cpu_tracker.py --loop
```
Checks every `check_interval_minutes` (default 60) until you close the window.

**Option B - Windows Task Scheduler (runs in the background, every hour):**
Open Command Prompt and run (change the path if you unzipped somewhere else):
```
schtasks /Create /TN "OLX CPU Tracker" /SC HOURLY /TR "python C:\cpu-tracker\cpu_tracker.py"
```
Remove it later with `schtasks /Delete /TN "OLX CPU Tracker" /F`.

**Linux (cron, every hour):**
```
0 * * * * cd /path/to/Gaming-CPU && /usr/bin/python3 cpu_tracker.py >> data/cron.log 2>&1
```

> **Why on your own computer?** OLX blocks requests that come from foreign datacenters (cloud servers, GitHub Actions and similar), so the tracker needs to run from a normal Polish internet connection, like your home PC.

## Phone notifications (optional)

1. Install the **ntfy** app (Android / iOS).
2. Make up a long, hard-to-guess topic name, e.g. `cpu-tracker-k7q2m9x4` (anyone who knows the name can read it), and subscribe to it in the app.
3. Put it in `config.json`: `"ntfy_topic": "cpu-tracker-k7q2m9x4"`
4. Test it: `python cpu_tracker.py --test-notify`

Tapping a notification opens the OLX listing.

## Settings (`config.json`)

| Setting | Default | What it does |
|---|---|---|
| `target_price_pln` (per CPU) | 1100 / 800 / 650 | Listings at or below this are marked as a **deal**. These are rough guesses - after a week or two, check `report.html` and set them to what a good price really is. |
| `condition` | `"any"` | `"new"` for only brand-new, `"used"` for only used, `"any"` for both |
| `min_price_pln` | 200 | Ignore listings cheaper than this (usually scams or typos) |
| `exclude_words` | see file | Listings whose title contains any of these are skipped |
| `check_interval_minutes` | 60 | How often `--loop` checks (minimum 15) |
| `max_pages_per_cpu` | 4 | Up to 50 listings per page |
| `notify.on_new_listing` / `on_price_drop` | `true` | Which events send a notification |
| `notify.only_at_or_below_target` | `false` | Set to `true` to only be notified about deals |

**Adding or swapping a CPU** - add an entry to `cpus`. `query` is what is typed into OLX search, `match` is a pattern the listing title must contain:
```json
{
  "name": "AMD Ryzen 9 5950X",
  "rank": 3,
  "query": "5950x",
  "match": "5950\\s*x(?!\\s*3d)",
  "target_price_pln": 1000
}
```

## Running the tests

```
python -m unittest discover -s tests -v
```
