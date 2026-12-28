# Verification, deployment and owner acceptance

## Synthetic verification

The normal comparison verifies the actual HTTP and database entry points. Focused coverage verifies overlapping Fleet and home requests share housekeeping and the next independent request still checks for work. It compares Maintenance display restrictions to the authoritative restriction function, checks per-type program reuse, verifies the first Otto receipt and fallbacks for legacy and malformed records, and checks ordered explicit selection. Chromium verifies one parked-fleet draw with a fresh snapshot. The diagnostics regression verifies route-name logging, the global bound, and omission of request values. The inventory regression verifies read-only access, correct counts and index attribution.

The registered suites include ACARS booking and PIREP filing/acceptance, scheduled and unscheduled Otto, technical stops, cargo movement and replay, DC-04 tariffs, Interline financial treatments, FIN-03 economics, publication and reporting, ACMI commitments, Basic and Advanced SOC, maintenance and return-to-service, Staff access, achievements and relief recognition, and worker recovery. See the PR checks for the final head and the results table in [performance](performance.md).

## Upgrade, rollout and rollback

Apply the standard deploy only after final-head checks and owner staging acceptance. The changes reuse the integrated schema. On a private copy, first boot the baseline, confirm report counts and balances, start the candidate and repeat the checks. Exercise one full cycle of human and Otto settlement, release, cancellation, recovery and retry. Compare archived statements and audit trails against independently retained evidence. Keep the verified predeployment snapshot and deployment manifests. Capture a fresh verified snapshot if recovery is needed after the candidate has written records.

Code rollback follows `deploy/rollback.sh` in the release layout. Switch to the previous release using the deployment guide and run its health checks. The new release does not require a new migration, index, journal setting, enabled feature or worker timing change. To switch off slow API logging remove the optional `PAC_SLOW_API_MS` setting and restart only through the normal deployment process. Do not restore an older data snapshot over new writes without an explicit owner recovery decision.

## Owner staging checklist

- [ ] Use a representative authorized copy and block external sends, including partner integrations. Confirm final-head CI for backend, Chromium, Linux packaging and Windows packaging.
- [ ] Capture current and earlier table inventory, daily logbook/artifact growth, journal size and realistic backup size. Validate disk headroom for one, three and five years and document accepted recovery-point and recovery-time targets.
- [ ] Restore an off-host backup into an isolated directory. Verify original PIREPs, Otto sectors, Finance ledger and published statements, AWB custody, maintenance and achievements. Check both separately stored Investor Relations files and private support records against expectations.
- [ ] Validate homepage, booking, ACARS filing and acceptance, Staff operations, Fleet/Maintenance, Otto, SOC and reports with real staging data and representative permissions. Compare rows, totals and record IDs against the baseline on matching UTC windows.
- [ ] Verify scheduled and unscheduled Otto and a technical stop, handoff/retry behavior, settlement exact-once, ACMI and cargo pricing, and maintenance return-to-service. Compare with a resumed or restarted worker.
- [ ] Exercise concurrent peak reporting with normal booking/settlement operations and observe request tails, retries, lock events and reporting completeness. Repeat an idle-to-peak run of representative duration and a mobile browser session.
- [ ] Record the merge decision and have the owner perform the deployment.

**Current recommendation is NO-GO for production rollout until the owner staging checks and final-head CI pass.** Synthetic coverage cannot resolve production report capacity or recovery completeness.
