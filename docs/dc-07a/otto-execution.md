# Bounded Otto execution

PR #271 includes a staging opt-in for reviewed Otto releases in PAC’s existing SQLite database. An HTTP 202 confirms durable admission. Staff can inspect request age, progress, worker health, and the resulting flight in **Otto Operations → Active Operations → Dispatch queue**.

| Entry point | Work |
| --- | --- |
| Staff scheduled dispatch, including Basic and dated Advanced SOC | Reviewed releases enter the same queue. Current timetable automation publishes opportunities. The audit found no independent Basic or Advanced auto-release caller. |
| Staff unscheduled positioning or cargo dispatch | The first release enters the queue. Previously reviewed positioning sectors transfer the aircraft hold in the existing settlement transaction. |
| Staff approval of a rotation and a due ground turn | Both enter the queue. A ground turn already has an operating slot, and sealed AWBs stay in rotation custody while it waits. Staff can resume a held turn through rotation recovery. |
| Automatic allocation, preferred route evaluation, packing and estimated planning | The release worker performs these steps within its planning limit. Existing caution and manifest review rules apply. |
| Requested Staff loadsheet, review, SimBrief import and opportunity inspection | Existing interactive preview endpoints remain available. Viewing an opportunity never starts a release. |
| Departure, active flight progression, custody and settlement | The existing independent progression watcher continues. Due flight transitions take precedence over staging a new ground turn. |
| Ordinary and strategic stocking | The dedicated cargo worker keeps its generation cadence. Otto defers new planning during a fresh dedicated stocking admission phase. |

Queue acceptance claims neither aircraft nor AWBs. Pending first releases count against the configured operating limit. The queue orders eligible work by next eligible time and age. Bounded retries let other eligible requests advance. Cancelling an uncommitted continuation holds its rotation and retains sealed freight. Committed flights still use the existing recovery action.

An exclusive operating-system lock owns one queue process for the database. Each claimed request gets an ownership token. The worker verifies that token in the final transaction that writes the flight, cargo claims, audit and queue result. A worker restart recovers intermediate states only after acquiring the process lock. After a successful commit, the durable queue result prevents another release.

Planning uses a read-only SQLite snapshot. Following a concurrent write, the worker checks the SQL results used by the plan within a bounded writer budget. If inputs differ, it retries outside the writer. Settings and fleet state are also checked. The existing authoritative transaction applies current route, airspace, aircraft, booking and cargo rules. A changed release review requires a fresh Staff review.

Request time, queue entry, scheduled departure, actual release and actual departure are recorded separately. Estimated arrival moves with actual departure. Cargo deadlines retain the original agreement. Dated SOC releases retain the published operating window. An expired positioning itinerary or invalid OFP requires a fresh review.

## Staging operation

Use [pac-otto-worker.conf](../../deploy/pac-otto-worker.conf) on an authorized isolated staging service. `PAC_OTTO_EXECUTION` accepts `inline` (compatibility default), `queued`, or `drain`. `PAC_OTTO_QUEUE_LIMIT` defaults to 40. `PAC_OTTO_PLANNERS` and `PAC_OTTO_COMMITTERS` independently default to one, with a maximum of four each. Feature Management controls the aircraft limit independently. SQLite serializes the authoritative writes.

The app supervises its release subprocess at Linux nice level 7. The dedicated cargo worker retains nice level 5. The drop-in and parent exit handling stop the worker when the service stops. The worker rejects duplicate owners and publishes its database identity and heartbeat in `otto-worker-health.json`. A heartbeat older than 30 seconds shows as unavailable. For local Windows development, set the same environment on the web process and start it through the normal PAC entry point, or use `python otto_worker.py` beside an isolated WSGI web process. Use one supervisor per database.

Build the server artifact with `python tools/deploy.py --dry-run`. Install the archive in the existing staging release layout, using a separate `PAC_DATA_DIR` with synthetic fixtures. Keep `PAC_STAGING=1`, use WAL via the existing database workflow, apply the Otto and cargo worker drop-ins, and restart staging. Verify `/up`, the queue heartbeat, one Staff release through departure, and at least one dedicated stock window. The owner evidence includes the matched HTTP harness and exact reference revisions. Match the PAC host’s CPU, memory, SQLite mode, storage and web thread configuration before using its results for acceptance.

Disabling Otto dispatch pauses pending releases. Already committed flights continue to progress and settle. Staff can inspect and cancel pending work while admission is closed.

## Rollback

1. Run `./.venv/bin/python otto_worker.py --seal` with the current release, service account and isolated `PAC_DATA_DIR`. The seal closes first-release admission and pauses new ground-turn queue entries during the switch.
2. Allow the existing worker to drain the queue, or cancel each remaining uncommitted request in Staff with a recorded reason. Use rotation recovery to interrupt or resume an existing ground turn.
3. Use the current release’s `deploy/rollback.sh` to select the pre-queue release. The script checks the seal and outstanding states before changing release links. Committed flights and historical queue records stay in shared storage. Clear the Otto drop-in when returning to the older release.
4. Verify `/up`, active aircraft and custody on the restored release. If the rollback is aborted or the health gate restores the current release, use `./.venv/bin/python otto_worker.py --unseal` when it is safe to reopen admission. Recheck the retained queue when upgrading again.

Production activation remains **NO-GO**.

