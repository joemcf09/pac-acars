# DC-07C stocking investigation and owner recovery

## Incident and findings

The owner observed a successful stock checkpoint at **December 31, 2026, 21:56:59 EST**, an eligibility time of **22:26:59 EST**, and a failure near **22:41:38 EST**. These correspond to **January 1, 2027, 02:56:59, 03:26:59, and approximately 03:41:38 UTC**. The UTC market period was January 1 (`20819`). Staff displayed roughly 337 stations, 1,405 waiting AWBs and 15.7 million lb of inventory. The reports show that Demand Explorer calculated targets, including VHHH–PANC and PANC–KCVG. They establish neither a successful worker pass nor the state of its journal.

DC-07A and the planned-worker implementation merged in #271. Production warehouse activation merged in #276. ULD-01B #264 and ULD-01B.1 #277 merged at 02:39 and 03:35 UTC that day. The local baseline includes both ULD changes. The deployed release, active worker flags, actual journal, underlying exception and production batch commits remain unverified. This investigation used isolated synthetic data and the owner's observations.

Two defects reproduced locally. **Retained strategic freight stopped ordinary planning** in both integrated compatibility and planned mode. Ordinary stocking's retained freight query omitted the shipment origin. ULD-01B's recorded-onward check needed that origin for a retained strategic route and raised `KeyError: 'origin'`. Demand Explorer uses the warehouse quantities without the stocking path's aircraft revalidation and could continue displaying correctly. Supplying the stored origin restores the existing credit and packing eligibility check. The local traceback does not establish which exception occurred in production.

The second defect affected **planned-mode recovery status**. A failure after a committed batch is recorded in the application status. When an integrated worker using planned admission successfully resumes, the application used to return directly without reporting success. The completed checkpoint records the start of the original batch window, which can be earlier than the failure. Staff could therefore keep reporting an error after the durable checkpoint advanced and the journal was cleared. The regression test reproduces that status on upstream, then confirms the corrected state, a repeated no-op, unchanged AWB identity and a cleared journal. This defect does not establish the cause of the original exception.

## RJAA station recovery

After #277, the owner reported successful manual clear and restock at RJAA, followed by a valid PAC7004 RJAA–PANC B777F automatic allocation. The aircraft selected 29 of 34 route-compatible AWBs, with 213,548 lb net freight and 9,805 lb ULD tare. Gross payload was 223,353 lb against 224,900 lb allowable. The loadsheet showed 99.3% payload, 68% volume, and 37 occupied ULD positions. New automotive AWBs showed GEN and qualified for consolidation.

The **Stock Station** action plans against saved station capacity and regional route budgets, then checks newly proposed tenders. It leaves the daily ledger and automatic checkpoint unchanged. The automatic network worker also tests whether retained strategic-routing AWBs qualify as daily inventory credit. That is the path which lacked the origin. A paired regression uses the authenticated RJAA station action and automatic network stocking on two database copies of the same saved settings, with the same retained strategic AWB and protected reservation. It verifies station-only writes for manual stock, original AWB and reservation preservation in both copies, and correct daily credit and checkpointing for the network worker.

## What Staff and the journal report

**Cargo Demand Management → Overview** displays the last durable checkpoint separately from the worker attempt. A successful eligible window can complete with zero admissions. An eligibility check or an aborted attempt leaves the durable clock alone. When progress committed before a failure, the page reports the saved AWB and batch counts, the planned groups remaining when known, and the cycle. Check the journal for the complete traceback. Staff receives stage, category, mode, UTC time and counts. No exception message or customer data is included in the Staff response.

The generic `Stocking check failed` comes from the integrated timetable watcher when its cargo maintenance callback returns no result. It can also appear when an integrated reservation-release pass fails while a separate dedicated worker owns stocking. For the latter, confirm the dedicated heartbeat and stocking checkpoint independently. A planned attempt starts with database and eligibility checks. It discovers publications, computes stable market targets, prepares ordinary and strategic admissions, performs scoped revalidation and takes the bounded writer for AWB and allowance commits. Each committed batch records progress in the same transaction. The final checkpoint records the window result and clears its markers atomically. The compatibility path prepares the daily window before taking its existing writer and commits its admissions and checkpoint together.

## Owner read-only evidence

On the authorized host, determine the actual service and drop-ins before using `journalctl`. For example, after confirming the real unit, Joe can run:

```sh
sudo systemctl show "$pac_unit" -p FragmentPath -p DropInPaths -p User -p MainPID -p ActiveEnterTimestamp
sudo journalctl -u "$pac_unit" --utc --since '2027-01-01 02:50:00 UTC' --until '2027-01-01 03:50:00 UTC' --no-pager
```

Share the full traceback with sensitive values removed. Include the deployed release ID and commit, service restart times, effective feature choices, effective `PAC_CARGO_WORKER` and `PAC_CARGO_ADMISSION`, the worker heartbeat and last successful checkpoint, and the presence of memory or disk pressure. If a separate unit supervises the worker, collect its journal too. Share allowlisted configuration values only. Avoid exporting all environment variables, raw request payloads or cargo records.

Open the configured logbook read-only with normal WAL visibility, such as `sqlite3 -readonly "$pac_logbook"`. First check tables and columns because older releases may lack the journal or result JSON.

```sql
SELECT name FROM sqlite_schema
WHERE type='table' AND name IN ('cargo_orders_state','cargo_stock_batches','cargo_daily_markets');
PRAGMA table_info(cargo_orders_state);
PRAGMA table_info(cargo_stock_batches);
```

For the current schema, use these aggregate-only checks:

```sql
SELECT datetime(last,'unixepoch') AS last_stocked_utc, unified,
       json_extract(last_result,'$.created') AS admitted,
       json_extract(last_result,'$.daily_markets_visited') AS markets_visited
FROM cargo_orders_state WHERE id=1;

SELECT datetime(cycle,'unixepoch') AS cycle_utc, COUNT(*) AS committed_batches,
       SUM(ordinary_awbs) AS ordinary_awbs, SUM(strategic_awbs) AS strategic_awbs,
       SUM(markets) AS markets
FROM cargo_stock_batches GROUP BY cycle ORDER BY cycle;

SELECT date(period * 86400,'unixepoch') AS market_day_utc, COUNT(*) AS markets,
       SUM(generated_lbs) AS generated_lbs
FROM cargo_daily_markets
WHERE period >= CAST(strftime('%s','2027-01-01') AS INTEGER) / 86400
GROUP BY period ORDER BY period;
```

## Deployment and rollback

After maintainer approval, use the normal release and backup procedure. The package deploy restarts PAC as usual. The change requires no schema migration and no separate restart to clear an error after a recovered checkpoint. Keep Unified Persistent Cargo active. Leave daily demand, soft capacity, and other settings as saved while investigating.

Before a binary rollback or any generator change, inspect the journal. A nonempty journal calls for confirmation of the pending cycle and its committed quantities. The planned worker resumes pending batches in the same UTC day. At midnight the next window uses its own market ledger and preserves prior AWBs and allowances. Historical journal rows require evidence review before any proposed repair. Do not delete journals, reset the stock clock or allowances, or manually recreate freight. Switching simplified daily demand off makes the production soft warehouse control inactive and selects the former generator, which cannot resume a planned daily window. Use the existing Otto rollback process if the target crosses the queued-execution boundary.

Watch three consecutive eligible production windows. Check that each final checkpoint advances, retry status clears after recovery, planned journal counts reconcile, and eligible ordinary and strategic markets receive fresh `ORDER_RECEIVED` entries when headroom and allowance permit. A valid zero-admission window should still complete. The existing Staff workspaces and read-only aggregate receipts can confirm this without triggering a restock. Production recovery acceptance remains with the owner after those checks.
