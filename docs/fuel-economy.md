# PAC fuel economy

## Administration

New sites and upgrades from before v1.0 start in **Manual**. Upgrades from v1.0 or v1.1 keep the saved mode. No subscription, API key or connection is required for deployment. The existing **Staff → Settings → Site and rules → Economics** field and **Fuel economy** edit the same manual price. Leave it set to a workable fallback.

| Mode | PAC price in USD per US gallon |
|---|---|
| Manual | Saved `fuel_price_gal`, initially 2.85. No EIA requests. |
| Manual Regional | Staff-configured manual benchmark × regional multiplier + regional premium, then optional airport percentages and airport adjustment. Fixed rules take priority. Unmapped airports use the manual benchmark plus worldwide premium. |
| Market Indexed | Latest valid benchmark + worldwide premium. All airports use this rate. |
| Regional Market Indexed | Airport fixed price first. Otherwise apply the optional airport percentages to the regional rate, then add the airport adjustment. Unassigned regions use the worldwide indexed rate. |

**Offline operation.** Select **Manual Regional** and enter the benchmark in USD per US gallon. Save before editing individual airport rules. Neither manual mode initiates EIA refreshes. The last indexed observation stays cached for later use. Manual Regional snapshots record the staff source and benchmark. With equal benchmark values, the two regional modes use identical prices and airport characteristics. Both variability switches remain optional.

**Downgrade.** Before starting older code, save ordinary Manual, confirm the fallback rate, let outstanding quotes expire and back up the settings and logbook together. Older releases do not recognize `manual_regional`. Keep the current backup and reselect the desired mode after returning to this build.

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

### Airport variability in v1.2

Both switches start **off**, including on sites that already use regional pricing. They work independently in **Manual Regional** and **Regional Market Indexed**. No per-airport data entry or migration is needed. Existing settings, including explicitly saved −15%/+35% bounds, are preserved. There is no automatic regeneration.

Regional multipliers and premiums model differences in wholesale prices. The airport percentages are separate simulation inputs. IATA regional averages do not establish the distribution of individual airport prices. Under PAC's uniform mapping, the theoretical persistent markup is the midpoint of the range. Narrowing the initial range from −15%/+35% to −10%/+20% lowers that midpoint from +10% to +5%. Temporary fluctuations have a midpoint of zero. The finite catalogue, explicit rules and fallback rates can move the actual mean.

1. Select **Persistent airport variance** to give each mapped airport a stable percentage between −10% and +20% by default. The same seed and bounds reproduce the same characteristics when the benchmark moves or PAC restarts.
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

With multipliers of 1, zero premiums, no airport rules, both switches enabled, default bounds and seed `PAC`, the week of 14 December 2026 covered **6,294 airports**. Three unassigned airports stayed at $3. One local pass over the catalogue took 219 ms excluding setup. Timing varies by machine and workload.

| Minimum | Maximum | Mean | Median | Population standard deviation |
|---:|---:|---:|---:|---:|
| $2.561856 (KGRB) | $3.736893 (UUBP) | $3.153154 | $3.156285 | $0.274057 |

The first column of prices stayed the same through 20 December. Independent workers with different Python hash seeds also matched on KJFK, KLAX, EGLL and RJAA. The next week changes only the temporary component. In the last column, the $4 benchmark uses the original week and both original percentages.

| Region | Airport | $3 on 14 Dec | $3 on 21 Dec | $4 on 14 Dec |
|---|---|---:|---:|---:|
| North America | KJFK | 2.860635 | 2.860055 | 3.814180 |
| North America | KLAX | 3.481490 | 3.661948 | 4.641987 |
| Latin America and Caribbean | MMMX | 2.811326 | 2.928356 | 3.748434 |
| Europe | EGLL | 3.241269 | 3.226104 | 4.321692 |
| Middle East | OMDB | 3.101499 | 2.966968 | 4.135332 |
| Africa | FAOR | 2.888904 | 2.761226 | 3.851871 |
| Asia | RJAA | 3.354295 | 3.397754 | 4.472394 |
| Oceania | PHNL | 3.618916 | 3.566575 | 4.825221 |

In separate checks a fixed KCVG rate stayed at $1.10 with a $3, $4, stale or absent benchmark. A synthetic human flight crossing into the next week saw $3.54579375 at booking and $3.68377248 at filing at KCVG. Its 6,700 lb of fuel cost $3,684. Subsequent policy changes preserved the PIREP.

#### Ferry search and settlement

For unlisted airports, each regional rate is positive before variability. Applying the enabled minima together gives a lower bound since rounding preserves order. The search also considers the unvaried worldwide fallback. Each explicit rule is evaluated exactly in the same pricing context, covering negative adjustments, fixed prices and invalid results that fall back to manual. A missing benchmark uses manual except for fixed prices. A calculated lower bound that rounds to zero can safely remain zero. This keeps the bound conservative without scanning the catalogue during search.

The test enumerates every eligible loop-free route independently of the Shop planner on two small networks using PAC's leg cost calculation. Each has ten candidate stops, one without fuel and one with a short runway. The simulated B738F range and leg caps are 1,300 nm and three legs domestically, 2,000 nm and four legs across the Atlantic. Each network has 25 cases covering pricing modes, regional and airport rules, missing and stale benchmarks, PAC and CPX bounds, all four stop classes, disabled policy and tight tolerances. The independent enumeration ranks normal paths before last-resort paths, finds the cost reference and applies the adjacent-arc corridor and substitution limits. It matched the planner in **50 of 50 cases**, covering **2,676** feasible itineraries and **12** preferred replacements. This comparison covers the fixtures only. A separate 144-policy stress run found no excessive lower bound in 906,480 departures, including unknown geography and invalid-price fallback.

The following rows use the suggested catalogue with uniform regional rates or both PAC variability switches enabled.

| Policy | Selected route | Fuel | Operating cost |
|---|---|---:|---:|
| Uniform | KCVG → KDEN → KSFO | $12,494 | $47,216 |
| PAC | KCVG → KLBF → KSFO | $13,408 | $48,208 |
| Uniform | KCVG → CYDF → EINN → EGLL | $23,376 | $86,558 |
| PAC | KCVG → CYYR → EINN → EGLL | $24,434 | $87,711 |

The signed $87,711 quote settled once at its original price after the benchmark rose to $4 and staff changed the seed and period length. The test also advanced the UTC date. Each stored leg matched its authenticated snapshot. A separate preferred substitution replaced KCOS with KABQ, moving the cost from $48,348 to $50,087. The latter amount and original reference survived a subsequent $7 benchmark, new seed and new period.

#### Signed quotes across upgrades

New ten-minute tokens authenticate both the technical-stop reference (including a null reference) and every selected departure's effective price. The revision covers the applied policy, ordered legs, financial terms, fleet state and airspace settings. Confirmation checks current authority, aircraft, route, maintenance, restrictions, caution areas and wallet. It reuses the signed price and reference without another search or market read. A change to the policy terms covered by the revision requires a new quote. Completed operations replay their stored receipts.

| Issuer | Direct flight | Intermediate stops |
|---|---|---|
| Original upstream `32971d5` | Verify original manual terms | Request a new quote if stop policy is enabled. Otherwise verify original manual terms. |
| Preferred stops #175 `3b3c35f` | Verify manual terms and policy | Verify manual terms, policy and signed reference |
| Fuel v1.0 `12cf701` | Honor locked rate | Request a new quote if stop policy is enabled. Otherwise verify locked prices. |
| Fuel v1.1 `7f115fb` | Honor locked rate | Same behavior as v1.0 |
| Combined v1.2 | Honor locked rate and verify policy | Verify policy, signed reference and locked prices |

Old manual tokens contain a revision hash but no price snapshot. A changed manual rate fails that check. Older multi-leg tokens without a signed stop policy cannot prove compliance with the active catalogue and tolerances. Request a new quote in Shop. **Do not turn off the policy to rescue an old quote**, as this also suspends prohibitions. Rejection produces no charge. A database replacement invalidates outstanding quotes under the existing database identity check.

Verification used direct and multi-leg quotes issued by each actual revision in separate processes, with a populated logbook and a prior completed operation. It checked the original expense, company cash, wallet, receipt replay, unchanged PIREP, backup restore, rollback to #175, an edit there and restart on v1.2. The older saved −15%/+35% range was retained.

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

Reconciled with upstream `3b3c35f`, including automatic ferry #153, multileg #165 and preferred stops #175. One local `fuel_pricing.Pricing` context reads a consistent observation for a quote or flight. `economics.cost_lines` retains PAC's nominal simulation density of 6.7 lb per US gallon. A $3.80 rate and 6,700 lb cost $3,800. Calculated rates retain eight decimal places before ordinary whole-dollar rounding of each cost line. The automatic ferry company multiplier still applies before rounding. Performance, flight planning, SimBrief, payload and maintenance models are unchanged.

* Scheduled, ad hoc, pilot ferries and charters use departure pricing. Planning uses SimBrief trip pounds or modeled burn. Booking still fixes applicable freight tariffs and reservation floors. The dispatch signature does not lock fuel. Actual expenses use recorded fuel used at filing, including in-progress flights. The first PIREP insert stores the unit price, basis, date, parameters, fallback and expense in `detail.economics` alongside the existing totals. The unique booking key prevents duplicate financial rows. The ledger and profitability views read stored costs. No historical backfill.
* Partner crew contracts incur no PAC fuel, training retains its existing exemption and reports without telemetry gain no charge. Existing wet lease rules remain in force. Pending [ACMI schema #174](https://github.com/joemcf09/pac-acars/pull/174) is separate. Future contract operations should check payer responsibility before invoking the resolver.
* Automated repositioning signs each departure's snapshot for the existing ten-minute quote lifetime. Confirmation uses the authenticated snapshots and still verifies route, fleet state, policy, cautions and revision. Older signatures follow the compatibility table above. Each leg stores pricing in `detail.assumptions` and charged lines in `detail.costs`. The wallet fee remains distance-based. See [automated ferry operations](automated-ferry-operations.md#fuel-prices-and-technical-stops) for the routing policy and pilot screenshots.
* `fuel_market` adds one SQLite row through `prepare_database`. The v1.1 and v1.2 changes require no additional schema migration. The new `fuel_variability` setting sits beside the original four-key `fuel_economy` policy so the v1.0 editor can still validate it. Older versions may expose unfamiliar configuration keys through public settings on downgrade, including the simulation label. Never use a secret as a seed. The two staff editors share the SQLite writer lock for their settings updates. Each preserves the other section and publishes its changes atomically. The timed session token, staff checks and JSON-only writes protect the new endpoints. Signed quotes and browser data contain derived prices and provenance, with no raw provider response. The credential stays in the server environment.
* `app.py` runs the watcher alongside PAC's other background threads. Alternative WSGI launchers must start `fuel_market.watcher(db, settings)` separately. A conditional SQLite update reserves one attempt across workers, with 24 hours between automatic starts and at least 60 seconds before manual retry. Late results cannot overwrite a newer attempt. HTTP runs outside transactions and request handlers, with an 8-second socket timeout, no redirects, a 64 KiB response limit and one attempt per trigger. PAC chooses the latest valid daily value from 14 rows, rejects older replacements and bounds input to positive finite prices up to $1,000. No immediate retry loop.

## Deployment, verification and rollback

1. Before deploying, use **Staff → Site and rules → Back up now** or `deploy/backup.sh`. Secure the SQLite snapshot, settings and other shared data together. Verify `PRAGMA integrity_check` returns `ok` on a separate copy. Keep the previous release available.
2. After review and merge, pull with GitHub Desktop and use the normal `deploy.bat` workflow. The additive migration requires no API key, manual SQL or internet. Verify the expected mode (Manual on first installation), cash, recent PIREPs and any open booking before opting in. No ACARS rebuild is required.
3. On isolated staging, enable indexing with a separate key, verify an authenticated response against EIA and check a new quote and PIREP. Confirm a second automatic check after 24 hours. Check service environment and outbound HTTPS if refresh fails.
4. To disable, select Manual. To revert the release, follow [PAC rollback](../deploy/DEPLOY.md) with `deploy/rollback.sh --list` and the previous stamp. Prior code ignores additional fields and the cache. Allow outstanding new quotes to expire or obtain new ones after downgrade. Restoring data is unnecessary for code rollback. For disaster recovery, stop writers, retain the current directory, restore the matching backup into a separate empty directory, verify integrity, financial totals and bookings before switching. A data restore can discard later activity.

Run `python tests/test_fuel_economy.py` for the base demonstration, `python tests/test_fuel_variability.py` for the catalogue, settlement and routing checks, and `python tests/test_fuel_browser.py` for Chromium. Set `PAC_FUEL_EVIDENCE` to an output directory for screenshots. Run `python tools/run_tests.py --no-ui` before the serial browser suite. Both ACARS suites need port 5070. Use a disposable checkout for the desktop tests, which write local app state.
