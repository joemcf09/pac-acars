# SOC-ROT-01 owner staging handoff

## Roadmap and release

SOC-ROT-01 adds operational definitions, service opportunities, bookings, custody, and execution history to the existing Schedule Operations Center. OTTO-ROT-01 can consume the same instance and sector service interfaces for its sequential dispatch work. On merged upstream `808cdca`, SOC-01 already provided advisory rotations, SOC-03 provided Basic and Advanced releases, and DC-04 and FIN-03 provided calibrated freight and finance. Existing advisory plans remain planning records after migration. Staff can open, validate, and explicitly publish them as operational rotations.

DC-04G is separately proposed in upstream PR #245. This branch reads the strategic route metadata used by that proposal alongside existing organic export paths. The existing demand coefficients, tariff lookup, warehouse pressure, and shared commercial OD budget apply to the rotated network. DC-04H had no independently accessible specification on merged main or in the upstream PR list. Align its acceptance and intended replay matrix with the owner before treating this replay as DC-04H sign-off. The GitHub connector denied access to the private PAC Roadmap. The proposed SOC-ROT-01 update is **Draft for owner staging review**, followed by **OTTO-ROT-01** for dispatch automation. [PAC Roadmap](https://github.com/users/thunder175/projects/2) · [DC-04G #245](https://github.com/joemcf09/pac-acars/pull/245)

The sequential service contract is in [schedule_rotations.py](../../schedule_rotations.py). Resolve a published date with `read_opportunity`, check the next sector and its underlying release, then use the existing tail claim and `reserve` in the booking transaction. `settle` records the sector after cargo and movement evidence are written. Automated settlement can attach a stable operation ID. The listing reports allocated instances and flown sector pounds separately from the future opportunity and estimated payload.

## Verify on staging

1. Take a SQLite backup and record the staging app revision, SOC operating mode, feature state, and counts for `soc_service`, `soc_revision`, `soc_rotation`, and `cargo_shipments`. Use the isolated staging database and turn off external integrations for the test.
2. In **Staff → Operations → Schedule Operations Center → Rotations**, open an advisory plan or create a draft. Select existing VHHH–PANC, PANC–KCVG, and PANC–KLAX service records. Make two rotations sharing the same VHHH–PANC sector, with a technical arrival in Anchorage and a commercial final arrival. Confirm the UTC dates, ground minimum, equipment, and estimated payload. A timed rotation can assign a time to a Basic sector within its selected UTC service day.
3. Publish both rotations on staging when authorized. Confirm the source schedule counts stay the same. Check both destination markets in Demand Explorer. A Basic rotation offers one on-demand opportunity per operating date. The published capacity records do not hold airframes. Bookings create the instance and commit the tail. Physical transport comes from sector reports and shipment movements.
4. In **Schedule Network → Rotations**, plan the next sector. Booking a single sector leaves later sectors open to other eligible pilots. Reserving the complete rotation holds later sectors for the same pilot and airframe. Each sector still needs its own briefing, load sheet and booking. Check same-tail continuation after the ground minimum, with human priority, ratings, fleet location, maintenance, ACMI assignment, pilot location and existing reservations enforced.
5. Load separate AWBs for Cincinnati and Los Angeles onto the respective airframes. File the Anchorage reports and confirm those AWBs are still aboard, are unavailable to warehouse pickers, and have no technical-stop freight revenue. File the commercial arrivals and compare the original AWBs, final destinations, cargo movements, and recognized balances. Verify commercial intermediate loading or transfer with a genuine commercial stop. Compare rejected or diverted flights with the existing inspection and exception handling.
6. In Staff, deactivate a rotation and verify that it closes to new bookings and forward demand while an existing instance can continue. Recheck the rotation and source records after restarting staging. Archive a duplicate draft to verify the Staff lifecycle. Use **Release rotation** in the pilot view when a held rotation cannot continue. Through freight then goes to inspection at the physical station. Waiting continuations expire under the standard dated grace period or the existing 72-hour cargo idle interval for Basic service.

## Migration and rollback

Startup adds execution tables and indexes inside the existing database migration transaction. It leaves the existing advisory plans and schedule records in place. Publication changes prospective connectivity. An execution snapshot keeps its original sectors, timings, aircraft and cargo chain. Retiming or withdrawing an underlying release stops an incompatible continuation and calls for Staff review.

To roll back operational use, deactivate the published rotations in Staff. Drain in-progress bookings or release interrupted instances while the current application can still reconcile their cargo. If returning the complete network to legacy mode, use the existing owner-controlled SOC operating-mode switch. A held rotation can finish under its saved terms. Verify the retained booking, AWB and settlement history before rolling the application back to the earlier build. Keep the additive execution tables with the database backup. Use a pre-change SQLite backup only for an isolated restoration test or an owner-approved database recovery.

On an isolated SQLite backup seeded by upstream `808cdca`, the candidate added the four execution tables. A repeated migration preserved the advisory rotation and the schedule, booking, PIREP and cargo tables byte-for-byte at the row level. The upstream build then opened the migrated copy and read the same records. Database integrity and foreign-key checks passed. The regression also runs the legacy-mode switch with a live Basic through manifest, finishes the continuation, and reconciles settlement at KCVG. Staff screenshots were captured against an isolated staging database. [Rotation list](staff-rotations.png) · [Mixed timing and technical stop](staff-rotation-preview.png)

## Replay

Run the prior broad strategic-export scenario with the same seed, 14-day warm-up, existing commercial calibration, and two advertised weekly departures. The replay publishes operational rotations over its existing SOC timetable and adds a separate Los Angeles lift sharing the exact Hong Kong–Anchorage departure. Its output retains the rotation allocations, per-sector payloads, AWB evidence, and reconciled recognized revenue. The operator mix uses existing Otto and human settlement paths. The two modified technical duties use the human sector and cargo contracts covered by the ACARS regression.

```bash
python tools/cargo_sustainability.py --soc-rotations --strategic-export moderate \
  --export-frequency 2 --control D --seed 231 --warmup-days 14 --measured-days 30 \
  --output /path/to/new/soc-rot-30.json
```

Repeat with `--measured-days 90` and a fresh result path. Compare `soc_rotations.shared_departures`, completed aircraft operations, strategic export outcomes and the ledger reconciliation. Each shared departure has one underlying schedule sector and two distinct aircraft allocations. The strategic worker keeps one tender portfolio entry for each final OD and carries forward the existing usable capacity and whole-AWB checks.

There is no recurring dispatch step in the staging workflow. The owner controls publication, deployment, and activation.

### Recorded 30-day result

The seed-231 broad run completed 1,132 measured sectors, carrying 63,315,534 sector lb at 44.63% of released payload allowance. The recognized freight effects reconciled to $84,454,057.68 across the measured network. The stock worker took 247 ms at the median and 418 ms at the 95th percentile across 1,440 measured cycles on the isolated replay host. These timings include the normal stock tick and exclude the daily SOC snapshot.

The 14-day warm-up and measurement window published 36 rotation definitions. Six timed departures had both commercial opportunities on the same source sector. For example, the October 28 VHHH–PANC sector backed one allocated aircraft reporting onward to KCVG and a second reporting onward to KLAX. Across both periods, the replay completed 814 allocated rotations and recorded 118 technical AWB movements that retained deck custody. The underlying SOC sectors were reused. Aircraft allocations and sector pounds remain separate from the commercial OD and AWB totals.

## Preparing SOC drafts from legacy programmes

Open **Rotations → Prepare from legacy programme** to map a reviewed published legacy rotation to published Basic or Advanced sectors. The preview identifies each airport pair, matching services, dates, stop type and minimum ground time. Choose explicitly if several services match. Prepare missing sectors through the normal schedule editor and reference them after publication. Conversion saves one draft with its source programme revision and inherited aircraft eligibility. Normal validation and explicit SOC publication still apply. [Mapping and cutover verification](../soc-rot-01a/verification.md)
