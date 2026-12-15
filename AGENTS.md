# PAC: working notes for coding agents

Handoff written 4 Dec 2026. It describes how Joe (Joseph Pagani, PAC0001, founder of Pagani Air Cargo) has been working with
an AI coding assistant on PAC, so the next one can pick up where it left off. Read all of it before changing anything.

## 1. What PAC is

**Pagani Air Cargo (PAC)** is a virtual cargo airline for flight simulator pilots (MSFS and X-Plane), live at
**https://pac-va.com**. Joe runs it, and he is a stickler for realism: weights, cargo, companies and places have to make
sense the way they would at a real cargo airline.

There are two repositories (GitHub owner `joemcf09`):

| Repo | What it is | Live at |
|---|---|---|
| `joemcf09/pac-acars` | The PAC website (Python/Flask) **and** the PAC ACARS desktop client (`acars_client/`) | pac-va.com |
| `joemcf09/interline-bridge` | The Interline Bridge: a Cloudflare Worker with a D1 database where virtual airlines hand freight to each other at gateway airports | bridge.pac-va.com |

## 2. How Joe works (read this twice)

- **Answer questions first; don't change code unless he asks.** When he asks "why is this happening?" or "is this by
  design?", explain first and offer the fix. He once had to say: "All I was asking was a question, no need to switch code yet."
  When he says "do it", "yes" or "continue", build it.
- **Accuracy above everything.** Never state aircraft weights, rules or facts from memory. Look them up (manufacturer
  documents, FAA type certificate data sheets, the sim add-on's own figures) and cite them. If you get something wrong,
  say so plainly and fix it.
- **Realism.** Cargo has to match the mission, companies have to be the right business in the right city, payloads have
  to be plausible for the story. A test should lock in every realism fix.
- **Messages he sends as himself** (Discord, the phpVMS forum, emails to partner VAs) should be casual, human, in
  paragraph form, short and accurate. No signature blocks in forum posts, one link at most, and no bullet-point
  marketing tone. Before you describe how a feature works, check it in the code.
- **Plain language.** He reads results in an app, not a terminal. Report results and what he needs to do next, not
  your process.
- **He does the deploys and builds himself** (section 5). You open PRs; he merges them.

### Hard rules

- **Never put secrets in files or on GitHub**: settings.json, secret_key, bot_secret, simbrief_api_key, logbook, the
  Resend key, the Bridge admin key or any API key. Never echo the server root password.
- Stage **explicit file paths only** (`git add path/to/file`). **Never stage `config.json` or `flight_state.pkl`.**
- Never delete or overwrite data without asking.
- Branch from `main` for every change. Never commit straight to `main`.

For new website display labels that repeat an identity field already covered by
[the display identity contract](docs/display-identity.md), use that boundary and test PAC fallback.
Keep literal PAC defaults in the shipped shell. Leave operational identifiers and staff-owned copy
with their existing owners. Review any new display slot separately.

## 3. Workflow for a change (pac-acars)

```bash
git checkout main && git pull
git checkout -b short-descriptive-branch
# ... edit ...
python tools/run_tests.py --no-ui        # full suite: ~124 test files, must say "All green"
git add <explicit paths>
git commit -m "Short summary" -m "Details"
git push -u origin short-descriptive-branch
gh api repos/joemcf09/pac-acars/pulls -f head=short-descriptive-branch -f base=main -f title="..." -F body=@pr.md
```

- **CI** (`.github/workflows/tests.yml`) runs two checks on every PR: **All tests** and **ACARS app (real browser)**.
  Wait for both to pass before telling Joe the PR is ready. If the browser check sits on the Chromium install step for
  more than about 10 minutes, the GitHub runner is stuck. Cancel it and rerun the failed job (`gh run cancel <id>`,
  then `gh run rerun <id> --failed`).
- Poll check runs with
  `gh api repos/joemcf09/pac-acars/commits/$(git rev-parse HEAD)/check-runs --jq '.check_runs[]|.name+" "+.status+" "+(.conclusion//"")'`.
- **Tests**: every feature or fix gets checks in `tests/` (plain Python scripts that print `ok` / `FAIL`). Most copy
  `data/runways.json` into a temporary `PAC_DATA_DIR` and rerun themselves with `--isolated` so they never touch real
  data. Copy that pattern from an existing test such as `tests/test_mission_themes.py`.
- Run a single test with `python tests/test_name.py`.
- PR bodies explain **why** (what Joe saw), **what changed**, and **how it's tested**.
- After merging, Joe uses the GitHub Desktop **pull** and runs **deploy.bat** on the server.

## 4. Map of the code (pac-acars)

**Website (Flask)**

- `app.py`: the main app: routes, sessions, bookings, the ACARS app API (`/api/acars/app/hello`, `/live`), Hoppie
  uplinks, the load plan page (`/loadplan/<pid>/<tok>`), the company printer feed (`record_uplink`, `printer_feed`).
- `static/app/*.js`: the single-page front end, bundled by `app_bundle.py`. `03-planning.js` holds the load sheet and
  the handling-code legend (`CF_SHC`). `15-interline.js` is the Interline page.
- `data/fleet.json`: **the fleet standard**: names, ICAO and SimBrief types, `max_payload_lbs`, `mtow_lbs`, sims,
  `weights_source`, SimBrief airframe IDs.
- `dispatch.py`: load sheets: `DECKS` (unit layout per type), `LIMITS` (MZFW, MLW), `DG` (dangerous goods for the
  NOTOC), `SHC_NAMES`, and `CATALOG` / `pool_for()` (which items fill a flight).
- `shipments.py`: air waybills: customs descriptions (`GOODS`), sectors (`KEYS`, `sector_for`), shipper and
  consignee choice, handling texts.
- `companies.py`: real shippers and consignees per sector. Single-site companies (arenas, museums, zoos, plants, central
  banks, mines) are tagged with ICAO codes so they only appear in their own city. Everywhere else, `{city}` placeholder
  names fill in.
- `cargo_themes.py`: **written manifests** for every job-board theme (`JOB`), urgent request (`URGENT`) and short
  regional widebody story (`SHORT`), plus theme-specific shippers and consignees (`COMPANIES`). A theme always beats
  keyword matching.
- `mission_places.py`: where each theme may go (and, for some, where it may start): Grand Prix circuits, metros,
  capitals, launch sites, crisis countries and so on.
- `va.py`: ranks, type ratings, the job board (`JOB_TEMPLATES`, `_cargo_job`), urgent requests (`URGENT_KINDS`).
- `missiongen.py`: seasonal scenarios with fixed routes. `short_heavy_jobs.py`: short regional widebody stories, each
  with an `lbs` range and place rules. `relief.py`: relief drafts.
- `volume.py`: volumetric loading. `load_planner.py`: unit positions. `bridge.py`: PAC's side of the Interline Bridge
  (inbound freight, published gateways, onward routing). `hoppie.py`: Hoppie ACARS (stations PACLD for the loadsheet,
  PACOPS for OOOI).

**PAC ACARS desktop client** (`acars_client/`)

- `client.py`: a local Flask app on **127.0.0.1:5070** that tracks the sim and pushes to the site. Its endpoints
  include `/api/state`, `/api/ping`, and the company printer: `/api/printer` (JSON), `/api/printer.txt` (for Lua) and
  `/api/printer/read`.
- `ui.html`: the app window. `edition.py`: the PAC and PRA editions (feature flags). `CHANGELOG.txt` feeds "What's new".
- `xplane/PAC_ACARS_Banner.lua` and `pac_chime.wav`: the FlyWithLua banner for X-Plane, which polls 127.0.0.1:5070.
- `build/installer.iss` (Inno Setup) offers the banner when it finds FlyWithLua. `build/build_acars.bat` builds it.
- To bump the version, run `python pac_acars_version.py X.Y.Z` (it updates every version string), then add a
  CHANGELOG entry.

## 5. Deploying and building (Joe does these)

- **Website**: merge the PR, pull in GitHub Desktop, run `deploy.bat`.
- **ACARS client**: run `acars_client\build\build_acars.bat` on his Windows machine, then publish the installer on the site.
- **Interline Bridge**: from the inner project folder, run `npx --yes wrangler deploy`. To query the database:
  `npx --yes wrangler d1 execute interline-bridge-db --remote --yes --command "SELECT ..."`.
  Bridge tests: `node tests/bridge.mjs`.

## 6. Interline Bridge (how it works)

- Member airlines each have a code (PAC, FAE, ARC, FA...), contacts (staff, never pilots), an API key and a webhook address.
- **Gateways**: each member lists airports where they pick up freight, plus the airports they fly on to from each one
  (the Network page). PAC publishes up to 20 gateways from its network. PAC refreshes partners' networks about once an hour.
- **Handover**: freight arrives at a gateway and is handed over, either on the Hand over tab, through the API
  (`/api/v1/shipments`), or automatically when a member's webhook reports a flight landing at another member's gateway.
  Other members' pilots claim it on that member's crew page (pilot ID + crew code), fly it as a charter in their own
  system, and it's delivered when their webhook reports the landing or someone presses Delivered.
- Claimed freight goes back on the board after the claiming airline's give-back hours. Unclaimed freight drops off after 30 days.
- **Each email can be the contact for only one airline.**
- Webhook parsing reads FSHub raw `_type` / `_data`. Payloads up to 8 MB are accepted with a 204, and refused calls are
  logged under "Last messages" on the Connection page.
- On the PAC side, inbound freight stays in PAC's warehouse up to 10 days (`INBOUND_MAX_DAYS`). Partner consignments are
  split into pieces of 2,000 lb or less.

## 7. Fleet and SimBrief

- Weights come from cited sources (`weights_source` in fleet.json):
  - **737-800BCF**: 174,200 / 146,300 / 138,300 lb (MTOW / MLW / MZFW), flown to 44,000 lb (the PMDG loader).
  - **MD-11F**: FAA TCDS A22WE, 625,500 lb version: MLW 481,500, MZFW 451,300, payload 197,500.
  - **A330-300P2F** (fleet code `A332F`, kept so old bookings and ratings still work): Airbus figures, MTOW 233 t,
    MLW 187 t, MZFW 175 t, 62 t payload, SimBrief type A333.
- **SimBrief airframes live in Joe's personal SimBrief account.** If he deletes one there, PAC's "Add PAC's airframe"
  buttons and every plan that uses it break, with "The provided airframe was invalid or no longer exists". The current
  IDs are in fleet.json (`simbrief_airframe` for MSFS, `simbrief_airframe_xp` for X-Plane).
- 777F, 747-8F, 727-200F, A300-600F, 737-800 and MD-11F are flown in both sims. The A330-300P2F and 747-400F have no
  PAC airframe yet: Joe will send IDs.

## 8. Current state (4 Dec 2026)

All PRs through **#139** are merged:
- #134: company printer feed
- #135: ACARS 1.4.2 with the printer panel and X-Plane banner
- #136: SimBrief airframes re-linked; four more types flown in both sims
- #137: themed manifests and destinations
- #138: companies in the right city; short widebody stories
- #139: A330-300P2F

**Waiting on Joe:**
- Deploy whatever isn't live yet.
- **Build and publish ACARS 1.4.2.** Delete the old `PAC_banner_test.lua` from FlyWithLua\Scripts. Test the banner:
  start tracking in X-Plane and the loadsheet banner should chime.
- Send a SimBrief airframe ID for the A330-300P2F.

**Partner VAs:**
- **Ron, FAE**: uses FSHub webhooks. First interline freight in both directions worked (CYYZ and KORD).
- **Eddie, ARC0001 (Arctic Air / Pacific Northwest)**: has created his gateways, and was sent an explanation of how
  handovers work. His webhook (from Nexus) was being tested: check "Last messages" on his Connection page.
- **Gene, ProAvia (phpVMS)**:
  - FreedomAir (`FA`): the invite link was created and sent by private message. His contact email is on
    file with Joe (contact details are kept out of the repo).
  - LibertyAir (`LBY`): needs a different email address.
  - His hubs are KMDW/KORD, KLAX, KJFK, KDEN, KFLL, KIAH, KPHX, KSEA and PANC.
  - He may set up a Discord webhook. That only posts alerts; it doesn't mark deliveries.
- Others who come up: PDG17 (load plan request, done), thunder175 (asked about an API / MobiFlight feed), Alex.

**Offered to Joe but not started:**
- Validate the Hoppie logon when it's saved (today "Connected" only means a code is saved).
- Look into an MD-11F booking where ACARS showed 197,500 lb but My bids showed 37,000 lb.
- A "sent" view on the site widget for Ron.
- A read-only FMC feed for thunder175.
- MSFS in-sim text messages were left out of 1.4.2: SimConnect text is unreliable in MSFS.

## 9. Lessons learned (don't repeat these)

- Keyword matching on substrings caused nonsense cargo ("tent" → relief supplies on a circus, "hospitality" → a field
  hospital). Use `dispatch.keyword_hit` (whole words) and themed manifests, and never read the mission *category* to
  choose cargo.
- A famous venue tagged by country turns up in the wrong city (Madison Square Garden as the consignee in Utqiaġvik).
  Tag single sites by ICAO code.
- Audit **every** mission source when fixing realism: the job board, urgent requests, missiongen scenarios, short
  widebody stories, scheduled routes (`data/routes.json`) and relief drafts.
- Weight sets must come from one source and one version. Mixing an MTOW from one MD-11F version with an MZFW from
  another was a real mistake.
- "Connected" for Hoppie only means a code is saved, not that it works.
- Test the real flow end to end: build a booking, run `build_dispatch_with_transfers`, `shipments.add` and
  `shipments.enrich`, and read what the pilot would see.
