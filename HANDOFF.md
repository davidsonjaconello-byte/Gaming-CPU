# Handoff: set up the OLX CPU price tracker on this Mac

You are picking up a project started in a cloud Claude Code session. Please finish setting it up on this Mac.

## What the project is

A small Python tracker (standard library only, no dependencies) that searches OLX.pl for the three fastest AM4 gaming CPUs (Ryzen 7 5800X3D, Ryzen 7 5700X3D, Ryzen 5 5600X3D). It filters out junk listings (wanted ads, bundles, broken parts), remembers what it has seen, and reports new listings, price drops and "deals" below a target price. It writes `report.html` and `data/price_history.csv`, and can push alerts to a phone via ntfy.sh.

- Repo: https://github.com/davidsonjaconello-byte/Gaming-CPU
- Branch: `claude/laughing-cray-er2bab` (the only branch, so also the default)
- Key files: `cpu_tracker.py` (tracker), `config.json` (CPUs, target prices, filters), `setup_mac.sh` (first run + hourly LaunchAgent), `tests/test_tracker.py`, `README.md`

## Why it has to run here

OLX blocks requests from foreign datacenters, so the cloud session could never reach it. **The tracker has never talked to the real OLX API.** Its parser was written against the documented shape of `https://www.olx.pl/api/v1/offers/` and tested only with sample data. This Mac, on a Polish home connection, is the first real test.

## Steps

1. **Get the code into the user's folder:** `/Users/djaconello/CPU Tracker CLUADE` (in the home folder on purpose: macOS blocks LaunchAgents from reading Desktop, Documents, Downloads and iCloud Drive). The folder may contain only a `.DS_Store`, so a plain `git clone` into it can fail. Use:
   ```
   cd ~/"CPU Tracker CLUADE"
   git init && git remote add origin https://github.com/davidsonjaconello-byte/Gaming-CPU.git
   git fetch origin claude/laughing-cray-er2bab && git checkout -b claude/laughing-cray-er2bab FETCH_HEAD
   ```
   If the repo is private and git can't authenticate, try `gh repo clone` if `gh` is installed, otherwise ask the user to download the ZIP from GitHub (Code > Download ZIP) and copy its contents into the folder.

2. **Check Python:** `python3 --version` (3.7+ is enough). If macOS prompts to install the command line developer tools, ask the user to accept and wait.

3. **Run the tests:** `python3 -m unittest discover -s tests -v` (7 tests, all should pass).

4. **Verify against real OLX before scheduling anything.** This is the most important step.
   - Fetch one raw page and look at it: `curl -s "https://www.olx.pl/api/v1/offers/?offset=0&limit=5&query=5800x3d" | python3 -m json.tool | head -150`
   - Compare it with `parse_offer()` in `cpu_tracker.py`. It expects `data[]` items with `id`, `url`, `title`, `params[]` (with `key: "price"` holding `value.value`, `value.currency`, `value.negotiable`, and `key: "state"` holding `value.key` = `new`/`used`), `location.city.name`, `location.region.name`, `business`, `delivery.rock.active`, `created_time`, plus `links.next.href` for pagination.
   - If the shape differs, fix the parser and update the `offer()` fixture in `tests/test_tracker.py` to match the real shape, then rerun the tests.
   - If OLX returns 403 or HTML instead of JSON, report that to the user. Do not try to get around bot protection.
   - Run `python3 cpu_tracker.py` and check that each CPU gets sensible listings. Look for real CPU listings being wrongly dropped by `exclude_words` or the `match` regexes in `config.json`, and junk getting through. The 5600X3D was mostly sold in the US, so zero results for it is normal.

5. **Schedule it:** `bash setup_mac.sh`. It runs a check, opens `report.html` and installs `~/Library/LaunchAgents/local.cpu-tracker.plist` (hourly, via `launchctl bootstrap gui/$(id -u)`). The folder name has spaces, which the script handles. Confirm it loaded with `launchctl print gui/$(id -u)/local.cpu-tracker | head -20`. The `bootstrap` step has not been tested on a real Mac yet, so fix it if it fails.

6. **Ask the user** (don't guess):
   - Do they want brand-new CPUs only, or used too? (`"condition"` in `config.json`: `any` / `new` / `used`; currently `any`.)
   - Are the target prices OK? Currently 1100 / 800 / 650 zł, rough guesses. Suggest adjusting after seeing a week of real prices.
   - Do they want phone alerts? If yes: install the ntfy app, pick a long hard-to-guess topic, set `notify.ntfy_topic`, then run `python3 cpu_tracker.py --test-notify`.
   - Would they rather track the Ryzen 9 5950X instead of the rare 5600X3D? The README has a ready-made config entry.

7. **Save fixes:** commit any code changes on `claude/laughing-cray-er2bab` and push, if the user agrees. `data/` and `report.html` are gitignored on purpose (personal data). Never commit `config.json` with their ntfy topic filled in, because anyone who knows the topic can read the alerts.

## User preferences

- Never use em or en dashes in anything you write. Use a regular hyphen instead.
- The user isn't a developer: explain in plain words, give copy-paste commands, and do as much as you can yourself.
