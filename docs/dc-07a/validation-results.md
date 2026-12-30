# DC-07A validation handoff

**NO-GO for merge, activation and deployment.** The implementation remains in draft. The preliminary network screen did not demonstrate sustainable economics. The targeted lane and writer results warrant retaining the implementation for owner review and isolated validation. No thresholds, tariffs, fleet limits or financial inputs were changed in response to the screen.

## Results by gate

| Decision | Recommendation | Basis |
| --- | --- | --- |
| Technical merge | NO-GO | Require clean exact-head checks and the outstanding integrity, operational and performance evidence. |
| Owner staging | CONDITIONAL GO | An owner-approved isolated rehearsal with departures, additional exports and retention off can verify the package and workflows. Activation still requires acceptance. |
| Simplified daily generation | NO-GO | The cold-lane test passed. The exploratory catalogue screen did not demonstrate sustainable load or economics, and the corrected full comparison is pending. |
| Additional strategic allowance | NO-GO | Existing minimum-target settings remain the default. Validate the supplied VHHH settings, carryover and combined trunk capacity before switching modes. |
| Departure-backed generation | NO-GO | Human and Otto previews leave inventory untouched. Both commit paths and retries passed in the targeted test. Production activation requires separately accepted D-arm evidence. |
| Historical unused-AWB cleanup | NO-GO | The synthetic audit and restoration passed. A read-only owner-supplied historical snapshot, protected-reference review and current reporting reconciliation are outstanding. |
| Production deployment | NO-GO | Pending primary acceptance, complete tests and owner approval. |

## Pilot and rotation screening

- In isolated legacy publication with no completed-flight history, the normal worker produced allocatable stock on MPTO–KMIA, MPTO–SKBO, MPTO–SPJC, MPTO–MROC, KCVG–KSFO, KSFO–KCVG and PANC–KONT. Loadsheets exercised B737, B757 and B767 freighters. The fill operation kept the selected AWBs, showed gross payload above net freight and issued no AWBs. Pausing ordinary generation kept the explicit booking usable.
- Human and Otto loadsheet checks, shared ULD buildup and Otto technical-stop recovery passed. The B777F fixture retained the AWB and exact ULD positions after switching off native generation and the Unified master switch, restarting, and continuing from Anchorage. It recognized the delivery once.
- The first 747-8F run operated 14 of 14 duties with maintenance enforcement and two tracked tails. It completed 56 sectors and accepted zero freight. The ledger had no through market for the reviewed legacy rotation. The correction projects VHHH–KCVG and KCVG–VHHH as commercial markets and associates the reviewed physical legs, including the Anchorage stops. This keeps those legs from contributing a second daily opportunity as standalone service. Independent published lanes remain eligible. [Initial 747 machine evidence](evidence/747-duty-before-legacy-projection.json)
- The corrected 747-8F run repeated all 14 duties with the same two tails, costs, equipment and controls. All 56 sectors carried freight, and 162 AWBs reached their final destinations without intermediate warehouse transfers. Net freight was 2.33M lb summed across physical legs and gross load including tare was 2.52M lb. The 75-minute minimum turn held. The run recorded $4.96M of revenue and $9.80M of cost, a −$4.85M allocated flight result or −$3.21M excluding modeled per-leg ownership. Idle allocation and an independent matched duty control remain outstanding. [Corrected 747 machine evidence](evidence/747-duty-after-legacy-projection.json)
- Seven measured Basic-dominant days with two warm-up days and seed 231 produced 210 recorded flights, including 84 with zero cargo across activities. Overall net payload utilization was 14.1%. Known revenue was $5.87M and modeled flight costs were $13.88M, for a known contribution of −$8.00M on the harness cost basis, which includes $1.84M of ownership. The same figures excluding ownership give −$6.17M. This early result excludes a separate elapsed-period fleet allocation, and reported foregone quotes remain separate from revenue and cash. The fixture did not fly any of the seven targeted lanes above. It used a pre-correction working tree and has no matched A counterpart for the same duration. [Machine replay with provenance](evidence/C-basic-screen-pre-correction.json.gz)

At the measured end the screen showed 471 deliveries, 4,699 withdrawals or expiries in the retained stock report and a peak warehouse occupancy of 85.0%. For the measured native intake cohort specifically, 395 of 5,329 AWBs were delivered and 1,292 expired at extraction. The denominators and timing differ. These figures warrant checking eligible freight by departure time and route in a matched replay before drawing a network conclusion. The earlier fixture does not prove the capacity needed to clear the VHHH–RCTP bottleneck, or fresh KLAX and commercial-stop effects.

## SQLite concurrent screening

The initial 100,000-active-AWB rollback-journal candidate run stopped on a loadsheet HTTP 500 caused by a database lock. The same upstream workload completed with two checkpoint and two booking lock errors. Both screen results apply to an isolated environment. Daily schedule assembly and schedule-independent inputs moved to the read side before the next run. [Upstream rollback-journal samples](evidence/performance-a-delete.json)

The short WAL screen combined 100,000 active and 50,000 terminal AWBs, two stocking windows and 12 samples per repeated case. It exercised concurrent human and Otto loadsheets, booking, stock, Otto processing and telemetry. The daily candidate also exercised the retention path. These measurements predate the corrected legacy rotation projection.

| Metric | Upstream A | Daily candidate C |
| --- | ---: | ---: |
| Sequential human loadsheet median / p95 | 1.10 / 2.57 s | 1.13 / 2.03 s |
| Sequential Otto loadsheet median / p95 | 0.19 / 0.29 s | 0.17 / 0.33 s |
| Stock writer holds, two windows | 12.42 s, 13.06 s | 4.20 s, 6.67 s |
| Stock worker elapsed, median / high sample | 13.63 / 14.29 s | 40.40 / 51.50 s |
| Active-stock worker CPU, median / high sample | 10.52 / 10.88 s | 36.30 / 44.27 s |
| HTTP lock errors | 3 | 0 |
| Peak RSS | 186 MiB | 185 MiB |
| WAL bytes at extraction | 2,756,312 | 3,493,792 |

The candidate met the short-screen human loadsheet and writer-hold thresholds, and the short-screen Otto p95 exceeded the 10% regression margin. Daily planning also took substantially more CPU and end-to-end worker time than upstream. A clean matched repeat, p99 samples, full concurrent Interline/PIREP mix, a WAL growth series and target-host measurements are outstanding. [Upstream WAL samples](evidence/performance-a-wal.json) · [Candidate WAL samples](evidence/performance-c-wal.json)

## Retention, recovery and deployment

- An aged, read-only audit on an isolated restored copy found 3,005 eligible origin withdrawals and estimated 12.46 MB of shipment JSON. The same snapshot at its last activity timestamp had no records past the seven-day retention period. The aged scenario advances the audit clock by eight days. [Aged synthetic audit](evidence/historical-audit-aged.json)
- In an isolated copy, 94 bounded transactions compacted 3,005 AWBs and preserved 22,860,348 lb and the forfeited quote total in reporting cohorts. A repeated pass found no work. PIREPs, Otto flights, bookings, airframes, recognized commercial effects and retained shipments matched their pre-run fingerprints. The file stayed at 11,000 pages and gained 4,203 reusable 4 KiB pages, about 16.4 MiB. This is a logical storage result for the fixture, with no production growth or purge authorization inferred. [Retention rehearsal](evidence/retention-rehearsal.json)
- The ADM-03 recovery capture and verification restored a 45 MB synthetic logbook with zero foreign-key violations. The actual app ZIP included all three new cargo modules. The app booted from that ZIP on a copied restored database and served `/up`. A target-host rollback rehearsal, a full shared data bundle with pending work and a container restart exercise remain outstanding. [Restore verification](evidence/restore-verification.json)
- The local Chromium pilot, Staff, Otto and ULD workflow checks passed. See [screenshots](README.md#validation-and-supersession). Hosted regression and packaging conclusions must be read against the latest exact head on the draft. [Draft PR checks](https://github.com/joemcf09/pac-acars/pull/271/checks)

## Evidence still needed for owner acceptance

The complete A–D matched 14-day warm-up and 90-day replay matrix across three seeds and both rosters is outstanding. The early result and the DC-06 comparison do not replace it. Also outstanding are the full owner historical audit, financial and custody reconciliation across all replay cohorts, representative long-haul eligibility and maintenance, additional-export stress by airport, the simultaneous load and settlement mix, and the target-host readiness and stabilization gates. Treat the documented whole-UTC retention cohorts as coarse history and verify edge-of-window Staff reports against a restored baseline before enabling cleanup.
