# Strategic exports and concurrent stocking

[Draft PR #271](https://github.com/joemcf09/pac-acars/pull/271)

The ordinary stock pass runs before the strategic pass. The strategic pass reads actual ordinary receipts, transfer occupancy and the outbound queue from the writer transaction. In floor mode, ordinary receipts credited in the same region reduce the unmet target. In additional mode, same-day ordinary receipts are excluded from the credit. Eligible carried-over strategic inventory and strategic receipts still account against their separate limits. Both modes share the physical warehouse ceiling and whole-AWB loading checks.

An optimization that lets the first ordinary window fill more of the warehouse changes how much is left for strategic generation. The constrained reference fixture reproduced this. The original runtime deferred ordinary markets at its processing cutoff, leaving a first-window strategic opportunity. The Addendum 06 runtime finished many more ordinary markets before the strategic phase. At two priority origins, this exhausted the available warehouse headroom. Reversing the ordering or reserving warehouse space for strategic freight would change the shared-capacity policy and needs a separate owner decision.

The daily planner now measures its CPU budget on the worker thread. CPU consumed by a concurrent release or PIREP no longer exhausts that budget. Elapsed and writer deadlines still apply. Within the strategic write transaction, a successful admission updates the first commercial sector's queued weight so that a later source sees it when considering the same connecting sector. Regional diagnostics include eligible pounds, credits, pressure, admitted pounds and rejection reasons. They distinguish floor and additional mode. The application does not use these diagnostics to set demand.

The physical-warehouse and receipt indexes read active rows and the original intake events more directly. Selected release reads look up the requested AWB identifiers first, and booked manifests read the selected records in a single query before validating all reservations. Packing reuses numeric limits from the shipped equipment catalogue; it still builds and checks the entire physical manifest. No available cargo, occupancy, claim or reservation list is cached between requests.

## Configuration and rollback

Use Staff Feature Management for the existing independent controls. Default-off warehouse experimentation still requires the deployment opt-in and an explicitly saved soft profile. Departure-backed generation and unused-AWB retention stay off for the validation. Keep the ordinary and strategic controls independent. Disable a producer or restore the previous saved warehouse setting through Staff Feature Management before restarting the opted-in worker. Persisted AWBs, reservations, deadlines, releases and commercial terms stay in the existing tables. The new indexes can remain in SQLite across rollback and contain no new forecasts or commitments.

The retained economic replays remain pinned to their original revision. The observed outbound losses from PANC to RKSI, VHHH and ZBAA remain Airline Planning Studio findings. This work does not change the network or rerun its economics.
