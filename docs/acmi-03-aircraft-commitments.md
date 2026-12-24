# ACMI aircraft commitments

ACMI owns the commercial commitment to an aircraft. PAC continues to own the airframe's operating status, location, reservation, maintenance, movement, fuel and utilization. An Available aircraft can be dedicated to a contract and restricted for ordinary use. PR3 retains the ACMI operational publication guard and creates zero customer flights.

## Storage and authority

The additive migration runs during the existing SQLite preparation transaction. It initializes the existing Fleet Market ownership and lease columns during preparation for installations that had not yet opened the market. `acmi_aircraft_identities` retains the PAC `airframes.asset_id` for each airframe ever committed. The existing inventory generates that ID independently of registration. `acmi_aircraft_commitments` records the contract and terms version, asset identity, registration snapshot, assigning and releasing staff IDs, UTC seconds, reasons and the prior assignment ID for a substitution. The nullable live asset foreign key links current rows to the roster. A released record retains its identity after sale or retirement. Registering another airframe with the same tail number generates a distinct asset ID.

The partial unique index enforces one open exclusive commitment per asset. The contract/history index supports inspection and capacity checks. Triggers protect active identities against removal, reuse, retyping and ordinary claims, and keep history permanent. The application revalidates the revision, lifecycle, capacity, both affected aircraft and the current session's exact capability after obtaining `BEGIN IMMEDIATE`. The release/update, replacement insert, revision increment and ACMI audit event share the same commit. A subsequent registration change preserves the assigned registration snapshot while current inspection joins to the live registration.

`acmi_fleet.committed` and `ordinary_sql` serve ordinary uses. `acmi_fleet.shared_eligibility` is the reusable indicative assessment for PR4 and PR5. It evaluates the current sealed terms, fleet division, ownership, lease, operational status, maintenance and existing exclusive commitment. The Shared Fleet display reports indicative counts by eligible type. Capacity remains available to ordinary operations until a future authorized operation books an aircraft. Future PR5 claims need their own transaction checks for eligibility, pilot qualifications, location and reservation. No PR3 action creates a customer booking.

## Dedicated lifecycle

- Authorized staff can assign from award through an eligible current state, including before the effective date. PAC-owned and dry-leased airframes are supported. The approved quantity stays capped by the existing agreement. A known dry-lease end must cover the agreement's exclusive end. PAC's ordinary month-to-month dry leases have no fixed end date. Existing rent and wet-lease expiry remain under Fleet Market.
- Airframe bookings, open fixed-tail offers, pending manual reports, maintenance and AOG restrictions are checked before dedication. Recoverable tracking retains its current booking as its owner, including a persisted checkpoint. Open fixed-tail offers follow their normal expiry and claim rules. Resolve incompatible records through their existing workflow. An eligible tail away from base is assignable and flagged for positioning, with its current location retained.
- A replacement is validated against the current sealed terms while the old assignment is still held. Substitution keeps the applicable terms version and count. If a future terms amendment changes the current version, the existing assignment remains held and needs explicit review.
- A release requires the open assignment on the specified contract, a reason and confirmation. A reserved or recoverable flight or unresolved manual report blocks release and substitution. The release itself changes only commercial records. An airframe can still need maintenance after release.
- Expired, suspended, draining, completed and terminated agreements retain their assignments and deny new dedication. Authorized staff can release once operational dependencies are resolved. Staff should review a dry lease that now ends before its agreement. Current availability does not extend a lease.
- Maintenance work, heavy checks, grounding, AOG repairs and accounting use existing authorities during a dedication. An AOG recovery offer can carry parts to the dedicated aircraft on a different eligible tail or by the existing vendor fallback. Human and Shop ferry paths lack a verified ACMI operation identity. PR3 restricts them for dedicated assets. PR4 or PR5 must supply a transactionally checked contract association before an authorized dedicated ferry can be offered.

## Protection inventory

| Authority | Protection |
|---|---|
| Legacy scheduled, SOC dated, live and dynamic missions, ordinary charters, tours, rotations, relief, human ferry, group assignment flights, heritage and substitute types | These resolve to `app.commit_booking` and the existing tail claim. Validation uses the actual asset, including the modern tail behind heritage, inside the existing booking/cargo writer transaction. Dated discovery uses the same commercial exclusion for ready tails. |
| Bookings with optional airframe enforcement | A type with a dedicated tail requires an explicit uncommitted PAC asset for new ordinary bookings. Existing ambiguous bookings of that type must close before dedication. Other type-only bookings and partner-supplied aircraft continue through their existing paths. Explicit or filed registration references on a tail-less booking are checked against commitments. |
| Checkrides | Fleet-funded training claims use the shared tail authority. Dedicated training without a PAC fleet identity retains its existing training workflow. |
| Offer generation and aircraft suggestions | Regular ferry, remote check ferry, Bring It Home, urgent/AOG and career suggestions filter held assets. The mission worker validates the active commitment snapshot during atomic publish, closing the race between reading a candidate and publishing a fixed offer. |
| Shop ferry and automated Bring It Home | Quote and confirmation use the existing repositioning terms check. Confirmation revalidates under its writer lock before the flight, wallet and inventory changes. |
| Staff aircraft operations | Staff Fleet rejects manual relocation, type/status/reset edits and removal while a tail is held. Legitimate re-registration retains asset identity. Fleet type retirement and heritage conversion take the same SQLite writer lock as assignment when changing fleet configuration. |
| Fleet Market | Sale and discretionary lease return recheck the asset before financial effects or deletion. Mandatory wet-lease expiry continues for these ineligible ownership classes. |
| Manual PIREPs | Submission checks committed assets before creating a report that can move them on approval. Pending existing manual reports prevent acquisition or release while the movement is unresolved. Regular PIREP filing and checkpoint ownership continue through the booking lifecycle. |
| Maintenance, airframe fuel, dispatch, communications, automated accounting | Existing operational writers remain authoritative. The commitment path only writes its own records, contract revision and audit event. |

Crew coordination posts can advertise a flight or aircraft type. They claim no airframe. Aircraft booking still goes through the same fleet guard. Warehouse custody, exact booking-owned cargo reservations, Bridge custody, onward rollover and PIREP effects remain with DC-01 and the existing booking lifecycle. FIN-01 stays a read-only projection over its existing ledger and flight sources. Commitment ID, contract, terms, timestamps and asset are available for future reporting. An assignment contributes no earned revenue or aircraft cost.

## Staff and feature control

In Staff Roles, grant **Inspect ACMI contracts** and **Manage ACMI aircraft commitments** to a role and assign it to the operator. Site Administrators have the existing full Staff grant. Scheduler and Observer defaults remain scoped. The command uses the existing ACMI session, same-origin and CSRF validation. Fleet staff can see contract name, operating base and ordinary availability restrictions in the roster. Pilot responses show a generic commercially committed indicator.

`acmi_enabled` controls staff administration and defaults off. Turning it off leaves existing commitments protected in ordinary workflows. An authorized operator can temporarily restore administration, inspect the restrictions and explicitly release eligible commitments before disabling it again. The SOC publication guard remains in force in either mode.

## Staging and rollback

1. Follow the private staging update instructions and use a synthetic data directory. Record the code SHA, take a backup and verify SQLite integrity before the upgrade. Use existing ACMI administration with `acmi_enabled=true` in staging only. [Staging deployment](../deploy/DEPLOY.md#the-test-copy-stagingpac-vacom)
2. As CEO, grant the two ACMI aircraft permissions through Staff Roles. Sign in with that role. Open Staff → Company → ACMI Contracts → Inspect. Use an awarded synthetic UPS RFD agreement, one B752F approved, KRFD base and $9,000 per block hour, or equivalent.
3. Assign a parked tail. Check capacity and positioning status in Inspect and the commercial assignment in Staff Fleet. Verify ordinary booking, delivery quote and another dedicated agreement reject this aircraft even when ordinary airframe enforcement is off.
4. Substitute another eligible airframe, then explicitly release it. Check both assignment history entries and restored ordinary availability when operationally eligible. Inspect fuel, maintenance, treasury, AWBs and scheduled sectors for unintended changes.
5. Repeat the commercial inspection for Shared Fleet and all three service models. Confirm that indicative capacity produces no hold and that SOC still blocks managed contract publication. Disable administration after verifying an existing dedication is still protected, re-enable it to release test assignments, then return the flag and staff roles to their prior settings.
6. Schema preparation rolls back atomically on failure. SQLite backup and restore carry commitments and protection triggers. For code rollback, explicitly release and verify that no current commitments remain before running older code on the database. Older code does not enforce every application-level guard. Preserve a backup of assignment history, and coordinate restoration with the existing deployment procedure while writes are paused. A backup rollback also rolls back later operational writes and requires owner authorization.

Owner staging acceptance and any production-data reconciliation remain separate. A production rollout should review unresolved fixed-tail offers, currently parked lease expirations and any unusual legacy state before operational use. PR4 and PR5 are subsequent scope.

## Synthetic performance comparison

40 warmed samples per case on the same local host and SQLite deployment style, with 80 added equivalent B733F aircraft. The held cases use ten commitments across five agreements. The benchmark requested the pilot fleet roster, ran the dated discovery availability query, and submitted an ordinary `PAC1022` booking on a free aircraft. Each booking was canceled outside the timed interval. Measurements are median / p95 in milliseconds and describe a synthetic dataset.

| Configuration | Fleet roster API | Dated availability query | Ordinary booking API |
|---|---:|---:|---:|
| Upstream `9377c56` | 44.57 / 50.93 | 5.09 / 5.67 | 88.77 / 116.99 |
| ACMI off, no commitments | 47.55 / 55.72 | 5.53 / 6.58 | 91.79 / 119.90 |
| ACMI on, no commitments | 47.27 / 56.85 | 5.56 / 6.38 | 90.43 / 125.58 |
| ACMI on, ten commitments | 46.67 / 53.30 | 5.52 / 6.12 | 90.90 / 120.68 |
| ACMI off, ten commitments | 46.87 / 53.20 | 5.36 / 6.25 | 86.56 / 128.10 |

The median fleet roster cost rose by about 2–3 ms and the median dated predicate cost by less than 0.5 ms in the sample. Ordinary booking medians ranged from about 2 ms faster to 3 ms slower than upstream, with higher sampled p95 values. These short runs include SQLite and request overhead and do not isolate tail-guard cost from local timing variation. The pilot projection uses one indexed commitment query per roster, and SOC adds indexed guard lookups to its existing availability queries. No worker or polling frequency changes.

The exact upstream application-generated database was upgraded and reinitialized with SQLite foreign keys on and off. An injected failure rolled back the new objects and preserved existing rows. The existing airframe table received the Fleet Market columns in that fixture. [Synthetic staging-mode screenshots](acmi-03-screenshots)
