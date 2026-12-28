# DC-04I/J integration with AIRSPACE-01 and ADM-02

## Merge compatibility

The trials started from #248 at `60e0eee`, #253 at `61eafba` and ADM-02 as merged in `bfe1bd9`. Both ADM-02 then AIRSPACE-01 and AIRSPACE-01 then ADM-02 produced one textual conflict in `otto.release_inputs`. After resolution both produced the same tracked tree, `a8539ff57a96653a2a9c121ed51c58c19641af21`, before this review document. The final reconciliation uses upstream main `a0ec2de`, containing both independently merged PRs.

| Area | Integrated behavior |
| --- | --- |
| Otto input, estimate and release | The same effective departure drives preferred or estimated navigation, the release window and cargo arrival. Cargo ranking receives departure plus the fitted block time. Review assesses the selected geometry over the fitted time window. Commit and departure revalidate policy, including a delayed departure. |
| SimBrief | The imported OFP is assessed over its filed block time. The selected AWBs remain bound to the validated OFP and release. Replanning a route or changing the cargo selection still requires the existing validation flow. |
| Positioning | The worker checks the frozen preferred or OFP geometry. Removing the duplicate OFP-only check prevents a preferred route from being rejected based on a different direct line. A restricted onward sector remains on hold. |
| Stocking and demand | Published restrictions remove locally restricted airports from stocking, manual stock and demand-preview paths. A projected through service also checks its physical stops. A blocked technical-stop variant is removed before lift, opportunity and transit-time calculations. An eligible alternate remains available. The stocking filter uses the current airport policy. It does not act as advance airspace clearance for a future flight. |
| Rotation and custody | The departure clock also feeds the next commercial arrival calculation. A restriction applied at a technical stop holds the onward release with the original AWB aboard and recognition deferred. |
| Authorization and diagnostics | The merged Observer inventory and role tests cover independent AIRSPACE views and mutations, the existing Cargo Integrity restrictions, and the protected ADM-02 routes. ADM-02 captures diagnostics independently and does not change airspace or commercial configuration. |

The two commercial controls still default to off. Airspace enforcement uses its own policy and existing site setting. Its worker, planning, release and custody checks do not depend on either commercial control. The regressions exercise dated restrictions, access under both commercial settings, alternate stocking paths, and a held onward sector with unchanged AWB custody.

The stock-worker concurrency fixture now uses an isolated settings file. This exercises the strict reader introduced by AIRSPACE-01 during database preparation and retains the assertion that ACARS can write while stocking plans.

## Owner staging

Keep the two commercial controls off for the infrastructure rollout. Confirm the intended airspace enforcement setting and review the active restrictions, effective times, expiry and local operating policy on an isolated approved copy. Check an actual preferred route and a supplied SimBrief OFP against the staged catalogue. Exercise one technical stop with a restriction published before onward release and verify the hold, original ownership and deferred settlement. Check local shed capacity for pending partner freight and the explicit Cargo Integrity repair authority. Use ADM-02 through its own authorized staging workflow.

The existing staging gaps for PAC1002, production inventory and the operating timetable remain open. The integration tests use synthetic airspace, cargo and schedules. Commercial activation still requires separate owner acceptance. [Cargo activation checklist](controlled-activation.md)
