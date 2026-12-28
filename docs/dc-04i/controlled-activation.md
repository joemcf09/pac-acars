# DC-04I/J/K controlled activation

The draft uses two independent commercial controls in the existing Staff Feature Management workspace. Both default to off, including on a site with Unified Persistent Cargo already enabled. Old settings files need no migration. Only a Site Administrator can change the two controls through the existing confirmation, revision check and audit workflow. A feature change applies prospectively. Existing bookings, issued promises and recognized money retain their recorded terms.

| Work | Default deployment behavior |
| --- | --- |
| Freight Opportunities inventory controls | Available to authorized staff when Unified Persistent Cargo is enabled. Stock, release and targeted withdrawal still require the current preview and confirmation. Existing custody and congestion rules apply. |
| Station AWB counts | The station list and count queries are available with the existing visibility rules. Reading them does not reserve or alter cargo. |
| Warehouse custody | The view reconciles airborne and retained-onboard cargo separately from shed inventory. Conservatively reserved space remains distinct from physical occupancy. Awaiting-partner freight still in local custody counts against the shed until handoff completes. This protective accounting correction can reduce admission headroom compared with upstream when that inventory exists. |
| Cargo Integrity diagnostics | Authorized staff can inspect current evidence, reconcile findings and use an isolated diagnostic copy. An audit scan updates audit evidence only. |
| Cargo Integrity repairs | CEO or Site Administrator authority, current evidence, a signed preview, an administrative reason and explicit per-operation confirmation are required. Evidence is rechecked before writing. Ambiguous and protected records stay unresolved or protected. There is no scheduled repair. |
| Background worker health | Staff can observe the worker and its actual deadlines. Ordinary scheduled operational work continues with its existing permissions. |
| Diagnostic snapshots and database storage | [ADM-02](https://github.com/joemcf09/pac-acars/pull/252) delivers sanitized export and bounded storage analysis independently. Existing backup authority controls full disaster recovery. Export records an administrative audit trail. The exporter and storage analysis have no cargo write or feature-activation path. |
| Revised commercial allocation | Off. When explicitly enabled, new tenders on through services share the lift allocation and new promises account for minimum complete transit. |
| Revised cargo dispatch | Off. When explicitly enabled, automatic loading considers promise feasibility and places a detour bound on inferred reroutes. |

The two commercial controls require Unified Persistent Cargo. With the controls off, stocking uses upstream allocation and promise rules, and release uses upstream deadline ordering and inferred reroute eligibility. Existing protections for exact manifests, transfers, technical stops, Interline custody and booked customer assignments remain authoritative. The two controls do not enable one another, change historical AWBs or gate reporting.

## Matched verification

Use the same Scenario B roster, maintenance handling, demand profile, tariff settings and random seeds against the upstream revision and the PR with both controls off. The replay runs Unified Persistent Cargo with its existing schedule-independent option enabled, so it exercises the commercial paths that would otherwise be hidden by disabling Unified entirely. Use the upstream-compatible harness without the new warehouse report when checking out main. Measure 45 stocking days and two runout days with seeds 231 and 946.

```sh
python tools/otto_corridor_replay.py --scenario B --seed 231 --days 45 \
  --return-to-service --priority upstream --output default-231.json
```

Repeat for seed 946 and compare flow, 45 rotation releases, 180 flight sectors, revenues, cost, recognized AWB cents, contribution and treasury reconciliation. Record differences in protected inventory and observable reporting separately from commercial-policy differences. Keep partner freight in the warehouse headroom even when commercial experiments are off. The PR verification records the numerical comparisons on the integrated head.

## Owner staging and release conditions

- On an isolated approved copy, confirm both commercial switches are off after deployment. Verify the existing Unified, schedule-independent demand, tariff and role settings remain as expected. Exercise one through departure and feeder, a mature reservation, and representative cargo awaiting partner pickup. Compare stocks, exact manifests and reconciled balances before enabling any policy.
- Verify physical custody and conservative headroom during a retained aircraft stop and pending partner handoff. In particular, validate the additional awaiting-partner space against actual file or local acceptance evidence. Protect unpaid and unsigned partner cases. Leave corrections to records under a separate signed remediation.
- Verify Site Administrator and CEO access on the authorized ADM-02 staging site. Compare operational cargo tables and saved settings before and after. Use the [diagnostic workflow](https://github.com/joemcf09/pac-acars/pull/252) and verify only approved recipients receive the archive.
- Keep both policy controls off for any infrastructure-only release. Enable each only after a separate owner acceptance review of its economics and routing. Withdrawing approval affects new tenders or releases. Continue honoring already issued commitments. Use the existing [owner staging procedure](../dc-04j/verification.md) for confirmed stale cargo repairs.
- The production warehouse discrepancies, PAC1002's 16 excluded AWBs, the live operating timetable, and real worker contention still need the owner-authorized inputs. The fixture evidence supports comparison against upstream and cannot enumerate the missing production records.

The [commercial activation decision](final-acceptance.md) covers the enabled policies and their economics. Controlled infrastructure and custody review does not authorize them for production.
