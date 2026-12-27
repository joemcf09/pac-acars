# FIN-03 corrective review

This addendum updates the existing [draft PR #241](https://github.com/joemcf09/pac-acars/pull/241). The 13 published reference profiles and the existing fleet-performance model remain the calibration inputs. The work is tested in isolated databases. Production fleet designations, contracts and treasury were unavailable for verification.

| Finding | Correction | Verification |
| --- | --- | --- |
| FIN03-R1 · Ownership coverage | Staff can classify one or multiple assets in Airframes. The owner can record a documented dry lease. The activation preview shows eligible, legacy, unresolved and retired aircraft. | A seeded unclassified fleet was rejected for activation. Focused checks exercise a reviewed bulk selection, restart persistence, stale previews, explicit acceptance of partial coverage, permission checks and a single due rent posting without any registration-time charge. |
| FIN03-R2 · Otto review | Dispatch estimates, priorities, release review, summary and history distinguish direct contribution, aircraft allocation and fully allocated contribution. Unknown commercial entitlement suppresses definitive contribution figures. | The VHHH–PANC example's $152,932 recognized estimate and $136,867 direct expenses give **+$16,065 direct contribution**. Its $32,130 owned allocation yields $168,997 fully allocated expenses and **−$16,065 allocated contribution**. The expense-view regression fixes these inputs. |
| FIN03-R3 · Technical stops | The itinerary has independently calculated sector block time, direct cost and allocation, and sums each column for the itinerary. The DC-03B settlement and movement rules govern retained, unloaded, transferred and deferred freight. | The normal YBBN–RPMD–VHHH MD11F release review reproduced $143,550 direct expenses plus $7,275 allocation, for $150,825 fully allocated expenses. The browser capture shows the same totals in the itinerary and release summary. |
| FIN03-R4 · Historical basis | All retained amounts stay on their original basis. The finance reports identify FIN-03 and legacy flight coverage and show known entitlement gaps. Comparable FIN-03 results cover complete, approved operations. Published Investor Relations issues are retained. | The ledger bridge and mixed-period checks track the same company postings and wallet payouts while excluding new aircraft allocations from treasury. Mixed or differing recorded bases do not show cost and margin deltas as comparable. |

## Commercial and accounting treatment

The release keeps route revenue earned under existing terms, including verified zero, already-recognized intervals, deferred revenue and empty positioning. Each sector projects the freight applicable to its own movement. The itinerary adds sector results and marks the total incomplete when any sector has incomplete financial evidence. The prior release terms remain frozen when Staff change ownership or restore a cost revision. A draft itinerary with a replacement SimBrief plan has stale draft economics until the new release is reviewed.

Dispatch Priorities opens with fully allocated contribution as the financial ranking. Staff can also rank by direct contribution, allocated contribution per block hour, payload utilization, freight urgency or warehouse relief. Legacy estimates retain their recorded basis. Unresolved financial results are kept out of financial ranking positions with verified values. Loss-making or empty releases can still be reviewed and dispatched through the ordinary authorized workflow.

Staff Finance and Cargo Financial Performance report the count of legacy and activated operations, and exports include the expense basis and comparable coverage. Otto history separately shows known recorded amounts, legacy expense figures and FIN-03 totals. Pilot Finance discloses the retained flight basis and the existing rule that pays a share of positive eligible results. New public earnings projections disclose scope through the existing approved public coverage fields. The company ledger remains the source for acquisitions, disposals and calendar rent and the wallet remains the source for pilot pay. See [Expense accounting](accounting.md).

## Targeted route economics

The first table uses the documented screenshot basis of approximately 8.21 block hours. Revenue stays at $193,918 and simulated payload stays at 111,150 of 236,400 lb. The FIN-03 alternatives retain other charges and add the $100/BH modeled crew difference. This is a fixed-input sensitivity based on the screenshot, separate from the earlier [8.45-hour timetable sensitivity](simulation.md#pac2005-scel--kmia-b744f).

| PAC2005 SCEL–KMIA B744F | Expense | Contribution |
| --- | ---: | ---: |
| Screenshot original | $216,704 | −$22,786 |
| FIN-03 owned | $161,598 | +$32,320 |
| FIN-03 dry lease | $169,808 | +$24,110 |

The following fixed-load cases use the DC-04 tariff and the same reviewed manifest under both expense treatments. They test equipment and direction under representative loads. Actual loads and completion counts come from the operating studies.

| Representative case | FIN-03 owned | FIN-03 dry lease |
| --- | ---: | ---: |
| VHHH–PANC B77F | $159,452 | $145,682 |
| ZSPD–PANC B77F | $104,127 | $92,314 |
| RKSI–PANC B77F | $146,722 | $136,192 |
| PANC–PABE B732F | −$1,654 | −$1,816 |
| KCVG–KLAX B738F | $5,412 | $3,638 |
| KMIA–SBKP MD11F | $31,458 | $27,738 |
| LIMC–EDDP B738F | $11,518 | $10,872 |
| EDDP–LIMC B738F | $9,489 | $8,843 |

The Alaska feeder result is consistent with scarce outbound freight, while covered European narrowbody lanes retain positive economics and Asia export results depend on securing the illustrated widebody payload. The PAC2005 numbers retain perishables route sensitivity. A weak direction with recurring spare lift is a DC-05 demand study candidate. See [matched route evidence](dc04-matched-routes.csv).

## Combined operating replay

The core-period cases start November 10, 2026, after seven warm-up days. The Balanced controls use seed 487 and the published Other Stations 150% field uses seed 946. The early four-origin proxy remains labeled separately. The fixture has 56 designated tails. The mixed configuration uses 45 owned aircraft and 11 dry leases with synthetic calendar payments. The standalone legacy baseline uses the same core timetable and its prior commercial switches. The cases with both DC-04 switches enabled use the integrated commercial and settlement code. Every row that operates under FIN-03 uses its designated policy with zero ownership fallbacks.

The owned-versus-dry comparison matched 415 completed sectors, including tail, departure, payload, AWB IDs and recognized cents. The final rerun also held the same transported freight against the existing-expense control. The three cases carried 27.07m lb at 49.62% weight and 39.41% covered volume. Both FIN-03 cases earned $42.76m of revenue and $16.71m of direct contribution. The owned case returned $12.82m after allocation and moved simulated treasury by +$16.16m. The dry case returned $10.93m after allocation and lost $6.40m in treasury after $22.63m in rent.

| Core 30-day Balanced case, seed 487 | Flights | Payload | Result on applicable expense basis | Synthetic treasury movement |
| --- | ---: | ---: | ---: | ---: |
| Existing expenses and legacy commercial switches | 415 | 49.23% | $11.52m | +$11.03m |
| Existing expenses and both DC-04 switches | 415 | 49.62% | $12.63m | +$12.09m |
| Owned and both DC-04 switches | 415 | 49.62% | $12.82m | +$16.16m |
| Dry lease and both DC-04 switches | 415 | 49.62% | $10.93m | −$6.40m |
| Mixed fleet and both DC-04 switches | 415 | 49.62% | $12.32m | +$10.53m |
| Mixed fleet with sparse participation | 152 | 48.78% | $3.61m | −$0.88m |
| Mixed fleet with elevated fuel and reduced demand | 415 | 47.34% | $1.57m | +$0.09m |

The 30-day Other Stations 150% mixed case used 48.86% of weight capacity and 39.77% of covered volume. Its $42.42m revenue, $26.03m direct expense, and $4.39m management allocation yielded $12.00m fully allocated contribution. The synthetic treasury increased $10.22m after $5.65m rent. The $4.89 fuel and weaker-demand case with shorter commercial service windows earned $1.11m after allocation and lost $0.36m in treasury. Its combined changes mean its withdrawal count cannot isolate the effect of the shorter windows.

Keeping Balanced demand and the mixed fleet while shortening native service windows to 35% increased withdrawals from 384 to 418 and reduced deliveries from 2,672 to 2,589 across the same 415 operations. Empty flights increased and weight utilization declined from 49.62% to 48.54%. The sparse-participation case posted the same $5.65m rent as the mixed control. Its lower participation was operationally consequential despite a positive allocated flight result.

The final integrated 90-day Balanced mixed run reproduced all 1,236 sector manifests and per-sector recognized amounts. Every sector used FIN-03. Weight and covered volume utilization were 49.35% and 39.68%. The fleet had 75 empty sectors, 325 profitable rotations out of 382 complete rotations, and 215 profitable Otto commercial sectors out of 229. It recorded $128.21m of revenue, $50.01m in direct contribution and $36.79m after allocation. Direct expenses included $20.13m of modeled routine maintenance. Treasury increased from $103.00m to $134.44m after 33 synthetic contractual payments totaling $16.95m and reconciled without a residual. It delivered 7,874 AWBs and withdrew 1,098. These are synthetic results on the core timetable.

The offline DC-04 Organic Model E candidate served a different set of AWBs on the same core capacity. It carried 10.50m lb and filled 19.24% of weight capacity across 415 sectors, with 66 empty flights, 910 delivered AWBs and 2,514 withdrawals. The selected core schedule recorded −$15.95m fully allocated contribution and −$17.31m treasury movement. The experiment changes freight selection and service evidence. Its result gives a reason to test where generated freight can reach a viable service before promoting any broad demand adjustment.

A representative DC-04 fixture at `7dcb6ba421bd4e3bd1e815015de6e5bde975e99d` exercised the Anchorage technical stop under the integrated commercial rules. Five VHHH–PANC departures carried 413,231 lb in 46 retained AWB legs and recognized **$0** before continuation. Their five PANC–KCVG sectors carried the same weight and recognized **$1,802,950.59** at the eligible continuation. The paired sectors jointly earned $303,290 in fully allocated contribution. The replay tied the recorded cents to the commercial ledger and checked each shipment's entitlement limit. No revenue was attributed a second time for the stop.

Run the combined operating cases from the disposable integration checkout.

```sh
python tools/fin03_replay.py --case D --mode operating --market both --demand other-stations-150 --schedule core --seed 946 --days 30 --output outstation.json
python tools/fin03_replay.py --case D --mode operating --market both --demand balanced --schedule core --seed 487 --days 90 --output balanced-90.json
```

The organic run adds `--organic`. A short-window sensitivity uses `--expiry-scale` with the native freight duration multiplier. The replays write no partner or production records. Eligible weight left at departure is measured per flight, so the same freight can be counted again on a later departure. This is unsatisfied lift on observed departures. Unserviced market evidence comes from the separate DC-04 demand model and warehouse results.

[Replay summary and source hashes](refinement-replay.json) · [Aircraft, route, region and operator details](refinement-routes.csv)

## Integration and owner acceptance

The disposable integration rehearsal starts at upstream `71f4e3754c64ac3b5e35b89e852f06f690a64dfc`, adds DC-03B `b7ff7f7350267b4940b638dbb542add7d28fa63a`, then DC-04. The core replays use DC-04 `e50c09008366a7ef95fc7dfe04e638c6cfced84c`. The subsequent `7dcb6ba` update was integrated and exercised in the published technical-stop fixture. It changes the study's technical-stop routing evidence and documentation. DC-03B provides earned-interval accounting, unresolved commercial evidence and verified movement. The integration keeps DC-04 assortment and freezing behavior, timetable and packaged reference files. FIN-03 supplies expense math, controls and presentation.

FLEET-01 #240 relocates the Airframes UI and alters the existing save route. The dry merge isolated overlaps to `va.py` and `static/app/09-staff.js`. Carry this single classification endpoint and the activation coverage preview into the relocated Fleet workspace and retain the scheduling and lifecycle actions from #240. FIN-03 can operate against current upstream with its existing Fleet workspace.

The isolated release-layout harness passed 18 of 19 checks, including failed-release auto-rollback, explicit rollback and preservation of pilot data. The pre-addendum head reproduced the same two-second post-migration health timeout. A separate isolated restart became healthy after four seconds with the additive database column and retained pilot data verified. Representative owner staging remains outstanding.

The combined checkout passed all 224 backend test files. The final lifecycle, ownership and reporting fixtures were repeated after their corrective updates. Chromium also passed the dedicated FIN-03, DC-03B, cargo and Staff Finance fixtures in the combined checkout. The review exercised a signed human release after rollback and verified that rejection reversed its 5% profit share and reacceptance restored the same amount once. The backend, Chromium and both ACARS package jobs for the draft head are available in [PR #241 checks](https://github.com/joemcf09/pac-acars/pull/241/checks).

| Decision | Recommendation |
| --- | --- |
| Code-level merge | Conditional GO after the intended dependencies land, the combined resolution is applied to their merged revisions, and final checks pass. |
| Integrated compatibility | Conditional GO for the rehearsed draft heads. Repeat the test against the merged upstream heads before leaving draft. |
| Owner staging acceptance | NO-GO pending an authorized fleet, lease and ledger review in representative staging. |
| Production deployment | NO-GO pending owner staging acceptance and a separate deployment decision. |
| FIN-03 activation | NO-GO until the owner verifies coverage, contractual terms and treasury baselines and separately approves prospective activation. |

Use [Staff activation and rollback](operations.md) to exercise the release layout and prospective restoration in staging. Deployment, production activation and any upstream merges remain owner decisions.
