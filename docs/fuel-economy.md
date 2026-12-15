# PAC fuel economy

## Administration

New sites and upgrades from before v1.0 start in **Manual**. Upgrades from v1.0 keep the saved mode. No subscription, API key or connection is required for deployment. The existing **Staff → Settings → Site and rules → Economics** field and **Fuel economy** edit the same manual price. Leave it set to a workable fallback.

| Mode | PAC price in USD per US gallon |
|---|---|
| Manual | Saved `fuel_price_gal`, initially 2.85. No EIA requests. |
| Market Indexed | Latest valid benchmark + worldwide premium. All airports use this rate. |
| Regional Market Indexed | Airport fixed price first. Otherwise apply the optional airport percentages to the regional rate, then add the airport adjustment. Unassigned regions use the worldwide indexed rate. |

1. For indexed pricing, [register for a free EIA key](https://www.eia.gov/opendata/register.php). Set `EIA_API_KEY` in the environment of the PAC **website** process only. For systemd use a restricted, untracked service environment file referenced by a `pac.service` drop-in. An empty example is `EIA_API_KEY=`. Reload systemd after unit changes and restart PAC. Keep staging and production credentials separate. Never put the key in PAC settings, the desktop client, logs, screenshots or the release package.
2. Open **Staff → Settings → Fuel economy** as a full staff member. Confirm the credential status, select a mode, edit the manual price, worldwide premium and regional fields, then **Save settings**. Regional rows preview the saved regional calculation before airport rules. Check **Price lookup** for the actual saved rate at a departure.
3. Use **Refresh market data** after enabling an indexed mode. The automatic watcher also checks each minute for a due refresh. Check the observation date, freshness and sync result. A successful sync can return the same daily value or a correction. A missing credential causes no HTTP request.
4. To adjust one station, enter its PAC airport identifier, choose adjustment or fixed price and **Save airport rule**. **Edit** loads a rule into the form. **Remove** restores inheritance. Rules stay saved when switching modes. To stop market use immediately, save Manual.

Manual input follows PAC's existing form range of $0.50–10. Premiums allow $0–100, multipliers 0.01–10, fixed prices $0.001–100 and adjustments −$100 to +$100. A regional rule producing a nonpositive rate with the current observation is rejected. If a future market change makes a result invalid, that station uses the manual price and reports the problem. Entering negative adjustments without an observation requires checking the first sync.

### Source and outages

The [daily US Gulf Coast kerosene-type jet fuel spot price FOB](https://www.eia.gov/dnav/pet/hist/EER_EPJK_PF4_RGC_DPGD.htm) is a wholesale observation in dollars per gallon. The server uses [EIA Open Data v2](https://www.eia.gov/opendata/documentation.php), `petroleum/pri/spt/data/`, series `EER_EPJK_PF4_RGC_DPG`. The staff panel attributes the observed value and date to the U.S. Energy Information Administration. EIA [identifies Refinitiv/LSEG as a source](https://www.eia.gov/state/seds/sep_prices/notes/pr_petrol.pdf#page=33). The [API terms](https://www.eia.gov/opendata/terms-of-service.php) require accurate representation and prohibit implied endorsement. [Reuse guidance](https://www.eia.gov/about/copyrights_reuse.php) flags possible third-party rights. Keep the raw cache and backups private. Verify rights separately before any public redistribution. PAC derives simulation rates, which can equal the benchmark under neutral settings. They are neither real airport quotations nor EIA-endorsed prices.

PAC uses UTC calendar days since observation. **Fresh** means 0–7 days, **stale** means 8–30, and **critically stale** means 31 or more. These thresholds describe PAC operations. Weekends, holidays and delayed publications are normal. A failed attempt leaves the last valid price and retrieval time intact, even beyond 30 days. Without a valid observation, calculated prices fall back directly to the manual rate with no premiums, multipliers or adjustments. A regional fixed price is independent of the benchmark.

### Geography and example

`fuel_pricing.region` uses the airport's country and continent in `data/airports.json`. The Middle East group takes priority for AE, BH, IL, IQ, IR, JO, KW, LB, OM, PS, QA, SA, SY and YE. Within NA, US, CA, BM, GL and PM use North America. Other NA stations including Mexico, Central America and the Caribbean join SA in Latin America and Caribbean. EU, AF, AS and OC use the recorded continent, including transcontinental countries and territories. Thus Anchorage uses North America, Honolulu uses Oceania and Hong Kong uses Asia. Missing or unsupported geography (including Antarctica) falls back to worldwide pricing. No ICAO prefix or remote location service is involved.

All multipliers start at 1 and all premiums at 0. No airport rules ship enabled. This **synthetic example** uses a $3 benchmark and a $0.15 worldwide premium. These optional settings are illustrative only.

| Region | Multiplier | Premium | Regional rate |
|---|---:|---:|---:|
| North America | 1.00 | 0.25 | 3.25 |
| Latin America and Caribbean | 1.10 | 0.30 | 3.60 |
| Europe | 1.10 | 0.35 | 3.65 |
| Middle East | 0.95 | 0.20 | 3.05 |
| Africa | 1.25 | 0.40 | 4.15 |
| Asia | 1.05 | 0.30 | 3.45 |
| Oceania | 1.20 | 0.35 | 3.95 |

Adding $0.20 at PANC, $0.45 at PHNL and $0.15 at EGLL gives $3.45, $4.40 and $3.80 respectively. A fixed $3.10 at KCVG stays $3.10 when the benchmark moves.

### Airport variability in v1.1

Both switches start **off**, including on sites that already use regional pricing. They work independently in **Regional Market Indexed**. No per-airport data entry or migration is needed.

1. Select **Persistent airport variance** to give each mapped airport a stable percentage between −15% and +35% by default. The same seed and bounds reproduce the same characteristics when the benchmark moves or PAC restarts.
2. Select **Temporary fluctuations** to add a local change between −5% and +5% by default. Seven-day periods begin Monday at 00:00 UTC. Other lengths from 1 to 365 whole days count from 5 January 1970 at 00:00 UTC. A pricing calculation keeps its starting period until it finishes.
3. Enter percentages as numbers, for example `5` for 5%. Each bound must lie between −100 and +100. The minimum must be at or below the maximum and the enabled minima must sum to more than −100%. **Use CPX bounds** stages −25% and +62.5% for the persistent component only. This illustrates the approximate outer limits of the legacy CPX model. PAC uses its own distribution. The button leaves both switches and the saved policy unchanged.
4. Choose **Preview price distribution** to test the form against all PAC airports and the cached benchmark. This includes saved airport rules, manual fallbacks and any last-known rates. The preview shows population statistics and the lowest and highest airports by region. **Price lookup** always uses the saved settings. Save policy changes before editing a separate airport rule.
5. The simulation seed defaults to `PAC`. Use 1–64 ASCII letters, digits, dots, underscores or hyphens. Treat it as a public simulation label. **Regenerate characteristics** proposes a different seed for both components. Preview the result, then **Save settings** and confirm the seed change. Cancel leaves the saved policy intact. Enter the prior seed and original bounds to reproduce prior characteristics in the same period.
6. To return to uniform regional pricing, clear both switches and save. Existing adjustments and fixed rules still apply.

[Desktop preview and saved lookup](fuel-screenshots/variability.png) · [Mobile preview of the unsaved CPX example](fuel-screenshots/variability-mobile.png). These Chromium screenshots include illustrative regional premiums and station rules. The mobile example uses 14 days.

#### How a price is calculated

`regional = benchmark × multiplier + premium`

`departure = regional × (1 + (persistent % + temporary %) / 100) + airport adjustment`

For example, ($3 × 1.10 + $0.35) × (1 − 0.10 + 0.05) + $0.15 = **$3.6175** per US gallon. A disabled percentage contributes zero. Fixed regional rules bypass this calculation even during an outage. Manual, worldwide and unknown-region rates have no generated component. All airport prices are simulated.

PAC hashes the ASCII string `pac-airport-v1|seed|ICAO|persistent` with SHA-256. The temporary key is `pac-airport-v1|seed|ICAO|temporary|days|YYYY-MM-DD` with the UTC period start date. Interpret the first eight digest bytes as an unsigned big-endian integer and divide by 2⁶⁴. Scale that fraction linearly between the bounds, round to six decimal places in percentage points and clamp to the bounds. This requires no shared random state or airport updates. When applied, the flight snapshot records the algorithm, both percentages, period start and length, effective unit price and regional inputs. A persistent-only calculation has no fluctuation period.

#### Synthetic $3 demonstration

With multipliers of 1, zero premiums, no airport rules, both switches enabled, default bounds and seed `PAC`, the week of 14 December 2026 covered **6,294 airports**. Three unassigned airports stayed at $3. One local pass over the catalogue took 189 ms excluding setup. Timing varies by machine and workload.

| Minimum | Maximum | Mean | Median | Population standard deviation |
|---:|---:|---:|---:|---:|
| $2.416355 (SKPA) | $4.186377 (UUBP) | $3.305047 | $3.308141 | $0.442309 |

The first column of prices stayed the same through 20 December. Independent workers with different Python hash seeds also matched on KJFK, KLAX, EGLL and RJAA. The next week changes only the temporary component. In the last column, the $4 benchmark uses the original week and both original percentages.

| Region | Airport | $3 on 14 Dec | $3 on 21 Dec | $4 on 14 Dec |
|---|---|---:|---:|---:|
| North America | KJFK | 2.791134 | 2.790554 | 3.721512 |
| North America | KLAX | 3.878062 | 4.058520 | 5.170749 |
| Latin America and Caribbean | MMMX | 2.753546 | 2.870576 | 3.671395 |
| Europe | EGLL | 3.382186 | 3.367022 | 4.509582 |
| Middle East | OMDB | 3.178710 | 3.044179 | 4.238280 |
| Africa | FAOR | 2.808072 | 2.680395 | 3.744097 |
| Asia | RJAA | 3.736810 | 3.780269 | 4.982413 |
| Oceania | PHNL | 4.020803 | 3.968463 | 5.361071 |

In separate checks a fixed KCVG rate stayed at $1.10 with a $3, $4, stale or absent benchmark. A synthetic human flight crossing into the next week saw $3.99154110 at booking and $4.12951983 at filing at KCVG. Its 6,700 lb of fuel cost $4,130. Subsequent policy changes preserved the PIREP.

#### Ferry search and settlement

For unlisted airports, each regional rate is positive before variability. Applying the enabled minima together gives a lower bound since rounding preserves order. The search also considers the unvaried worldwide fallback. Each explicit rule is evaluated exactly in the same pricing context, covering negative adjustments, fixed prices and invalid results that fall back to manual. A missing benchmark uses manual except for fixed prices. A calculated lower bound that rounds to zero can safely remain zero. This keeps the bound conservative without scanning the catalogue during search.

The test enumerates every eligible loop-free route independently of the Shop planner on two small networks using PAC's leg cost calculation. Each has ten candidate stops, one without fuel and one with a short runway. The simulated B738F range and leg caps are 1,300 nm and three legs domestically, 2,000 nm and four legs across the Atlantic. Six policies per network cover uniform prices, three seeds, custom rules and CPX bounds. The optimizer matched the cheapest itinerary and total cost in **12 of 12** cases, covering **756** feasible itineraries across those policies. This comparison covers these fixtures only.

| Policy | Selected route | Fuel | Operating cost |
|---|---|---:|---:|
| Uniform | KCVG → KDEN → KSFO | $12,494 | $47,216 |
| PAC | KCVG → KLBF → KSFO | $14,207 | $49,007 |
| Uniform | KCVG → CYDF → EINN → EGLL | $23,376 | $86,558 |
| PAC | KCVG → CYYR → EINN → EGLL | $25,478 | $88,755 |

The signed $88,755 quote settled once at its original price after changing the seed, period length and simulated date. Each stored leg matched the signed snapshot. A separate populated upgrade from `12cf701` preserved historical costs and cash, honored an $88,257 v1.0 quote, and reproduced the saved KJFK rate after process restart. Rolling back to v1.0 allowed the original editor to save a change. Reinstalling v1.1 kept that change and restored the airport characteristics.

### Synthetic verification with variability disabled

The [Manual](fuel-screenshots/manual.png), [regional](fuel-screenshots/regional.png) and [mobile](fuel-screenshots/regional-mobile.png) screenshots show an isolated Chromium run with mock data. The credential indicator uses a test double.

The operation test starts at $2.85 manual, falls back to $2.85 after a first failed refresh and uses $3.15 worldwide after success. Filing 6,700 lb of fuel at $3.15 costs $3,150. Changing settings between commit and retry preserves that charge. Here are the actual synthetic B738F KCVG–EGLL quotes. Different relative costs led the existing planner to select different stops.

| Benchmark | Departure → arrival | USD/gal | Fuel expense |
|---|---|---:|---:|
| $3 | KCVG → CYYR | 3.10 | $9,030 |
| $3 | CYYR → EIDW | 3.25 | $13,128 |
| $3 | EIDW → EGLL | 3.65 | $3,073 |
| $4 | KCVG → CYQX | 3.10 | $9,666 |
| $4 | CYQX → EGFD | 4.25 | $17,111 |
| $4 | EGFD → EGLL | 4.75 | $3,213 |

The $3 quote totaled $25,231 fuel and $88,430 operating cost. The $4 quote totaled $29,990 fuel and $93,378 operating cost. Both wallet fees were $787. A subsequent failed refresh retained $4 and EGLL priced at $4.90. After returning to Manual, the original signed itinerary still settled at $88,430 exactly once.

## Engineering assessment and accounting

Audited upstream `32971d5` including automatic ferry #153 and multileg #165. One local `fuel_pricing.Pricing` context reads a consistent observation for a quote or flight. `economics.cost_lines` retains PAC's nominal simulation density of 6.7 lb per US gallon. A $3.80 rate and 6,700 lb cost $3,800. Calculated rates retain eight decimal places before ordinary whole-dollar rounding of each cost line. The automatic ferry company multiplier still applies before rounding. Performance, flight planning, SimBrief, payload and maintenance models are unchanged.

* Scheduled, ad hoc, pilot ferries and charters use departure pricing. Planning uses SimBrief trip pounds or modeled burn. Booking still fixes applicable freight tariffs and reservation floors. The dispatch signature does not lock fuel. Actual expenses use recorded fuel used at filing, including in-progress flights. The first PIREP insert stores the unit price, basis, date, parameters, fallback and expense in `detail.economics` alongside the existing totals. The unique booking key prevents duplicate financial rows. The ledger and profitability views read stored costs. No historical backfill.
* Partner crew contracts incur no PAC fuel, training retains its existing exemption and reports without telemetry gain no charge. Existing wet lease rules remain in force. Pending [ACMI schema #174](https://github.com/joemcf09/pac-acars/pull/174) is separate. Future contract operations should check payer responsibility before invoking the resolver.
* Automated repositioning signs each departure's snapshot for the existing ten-minute quote lifetime. Confirmation uses the authenticated snapshots and still verifies route, fleet state, policy, cautions and revision. Pre-upgrade tokens use their original manual verification. Expired or invalid quotes must be requested again. Completed operations replay their stored request-key receipt. Each leg stores pricing in `detail.assumptions` and charged lines in `detail.costs`. The wallet fee remains distance-based. Search uses the conservative lower bound described above. Pending [preferred stops #175](https://github.com/joemcf09/pac-acars/pull/175) also touches Shop and the confirmation UI. Retest search constraints and signatures together on integration.
* `fuel_market` adds one SQLite row through `prepare_database`. v1.1 adds no database schema change. The new `fuel_variability` setting sits beside the original four-key `fuel_economy` policy so the v1.0 editor can still validate it. A downgrade may expose the simulation label through older public settings. Never use a secret as a seed. Configuration is saved atomically alongside existing airline settings only on staff save. The timed session token, staff checks and JSON-only writes protect the new endpoints. Signed quotes and browser data contain derived prices and provenance, with no raw provider response. The credential stays in the server environment.
* `app.py` runs the watcher alongside PAC's other background threads. Alternative WSGI launchers must start `fuel_market.watcher(db, settings)` separately. A conditional SQLite update reserves one attempt across workers, with 24 hours between automatic starts and at least 60 seconds before manual retry. Late results cannot overwrite a newer attempt. HTTP runs outside transactions and request handlers, with an 8-second socket timeout, no redirects, a 64 KiB response limit and one attempt per trigger. PAC chooses the latest valid daily value from 14 rows, rejects older replacements and bounds input to positive finite prices up to $1,000. No immediate retry loop.

## Deployment, verification and rollback

1. Before deploying, use **Staff → Site and rules → Back up now** or `deploy/backup.sh`. Secure the SQLite snapshot, settings and other shared data together. Verify `PRAGMA integrity_check` returns `ok` on a separate copy. Keep the previous release available.
2. After review and merge, pull with GitHub Desktop and use the normal `deploy.bat` workflow. The additive migration requires no API key, manual SQL or internet. Verify the expected mode (Manual on first installation), cash, recent PIREPs and any open booking before opting in. No ACARS rebuild is required.
3. On isolated staging, enable indexing with a separate key, verify an authenticated response against EIA and check a new quote and PIREP. Confirm a second automatic check after 24 hours. Check service environment and outbound HTTPS if refresh fails.
4. To disable, select Manual. To revert the release, follow [PAC rollback](../deploy/DEPLOY.md) with `deploy/rollback.sh --list` and the previous stamp. Prior code ignores additional fields and the cache. Allow outstanding new quotes to expire or obtain new ones after downgrade. Restoring data is unnecessary for code rollback. For disaster recovery, stop writers, retain the current directory, restore the matching backup into a separate empty directory, verify integrity, financial totals and bookings before switching. A data restore can discard later activity.

Run `python tests/test_fuel_economy.py` for the base demonstration, `python tests/test_fuel_variability.py` for the catalogue, settlement and routing checks, and `python tests/test_fuel_browser.py` for Chromium. Set `PAC_FUEL_EVIDENCE` to an output directory for screenshots. Run `python tools/run_tests.py --no-ui` before the serial browser suite. Both ACARS suites need port 5070. Use a disposable checkout for the desktop tests, which write local app state.
