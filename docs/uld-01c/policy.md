# Compatibility policy and operational safeguards

`uld-01c-v1` is a PAC simulation policy. The operating bands, package protocols and equipment lists apply to these controlled simulated records. Airline-approved loading procedures and actual carrier, airport, equipment and regulatory requirements govern real cargo.

| Handling | Shared-position rule |
| --- | --- |
| Ordinary and priority markings | Keep compatible whole pieces in the established common commercial unload and custody group. |
| CRT and validated passive controlled freight | Require a recorded version, recognized provenance, qualified packaging and a profile whose whole operating band is inside the shipment's required band. Combine only the same profile. Active equipment, unknown refrigerants and unresolved product requirements remain restricted. |
| COL, PIL, PER, PEF and PES | Require the appropriate validated chilled, produce, flower, leakproof seafood or frozen profile. PIL with active equipment stays dedicated. Flower packages also need a verified no-stack footprint. Shelf-stable food uses a separate closed-package class. Chilled and frozen food stay in their own qualified food-only group. |
| VAL | Require screened native stock, matching escort and seal protocols and documented monitored custody. Use compatible enclosed equipment. Tamper-evident ULDs, external custody and unknown security stay restricted. |
| HEA, BIG and FRA | Use verified upright dimensions and independently restrained, distributed loads. Sharing uses a straight, unstacked row of identical footprint and height within the equipment floor and position contour. The packer also enforces whole-piece, gross, cube, compartment, deck and aircraft limits. Unverified, non-uniform or indivisible packages follow the individual fit and restriction path. |
| ELI, ELM, DGR, RLI and other DG or review markings | Keep existing restrictions, declarations and NOTOC. Battery-free evidence cannot clear a conflicting unit or AWB declaration. No new DG sharing permission. |
| AVI, HEG, HUM, LHO and WET | Keep existing specialized handling. |
| Sealed, prebuilt, active, contract, retained or externally controlled | Keep independent protections and the committed ULD or named equipment as applicable. |

The authoritative packer evaluates overlapping codes together. A proposal can satisfy its temperature profile and still fail DG, security, custody, footprint or equipment checks. A ULD can serve different AWB final destinations when the authoritative commercial breakdown station matches. A native future interline handoff uses the established guarded origin-custody exception. Complete inbound units can continue intact under the existing transfer rules. Retained technical-stop positions remain committed.

## Stored evidence

The `uld_compatibility` object may live on the AWB or on a handling unit. When present on both, the records must agree. It includes the policy version and provenance, and only the relevant qualification fields. Temperature uses a profile, required Celsius bounds, package protocol, active-unit and refrigerant markers. The policy defines the validated simulation band independently of the requested range. Security uses the monitored-container profile with the existing AWB security status. Physical sharing uses verified dimensions on the unit, a documented distributed load and independent restraints. Unknown versions and unsupported combinations require review.

New simulated native orders use `pac_simulated_catalogue` provenance only for explicitly modeled cases. Known antistatic semiconductor cartons and protected ambient medicine cartons qualify under their documented CRT model. Matching shelf-stable packaged food retains its existing class. Unverified FOUP packaging, specific pharma requirements, conflicting battery evidence, restricted custody and genuine DG retain the independent protections. The prospective change adds metadata after admission and leaves stored package dimensions, commercial terms and tariff inputs intact.

`pac_reviewed_evidence` is used by controlled fixtures for explicit supplied evidence. There is no Staff write endpoint or automatic migration for historical or partner-supplied stock.

## Read-only inventory assessment

Open the Cargo Integrity historical handling panel and select a station. The paged table shows commodity, markings, custody, restriction and policy version. For all airports, export from a consistent authorized SQLite snapshot.

```sh
python tools/uld_inventory_assessment.py authorized-snapshot.db > uld-restrictions.jsonl
```

The command opens the snapshot in read-only mode and streams one record per restricted warehouse AWB. An optional `--station RCTP` narrows the inventory. A correction candidate has affirmative structured support from the original retained record, documented native custody and no higher-priority restriction. It still requires manual review and approval of a separate dry run. Protected, reserved, manifested, airborne, transferred, settled and externally controlled cargo may not be rewritten by this workflow.

## Reproduce the comparisons

```sh
python tools/audit_uld01c.py docs/uld-01c/restriction-inventory.json
python tools/uld01c_probes.py --checkout path-to-main routes-main.json
python tools/uld01c_probes.py routes-candidate.json
python tools/uld01c_probes.py --freeze matched-warehouse.json.gz
python tools/benchmark_electronics_uld.py --checkout path-to-checkout \
  --release-probes-only --report-load-quality --mix temperature \
  --sizes 40 160 320 640 --repeats 12 \
  --warehouse-fixture matched-warehouse.json.gz --output packing-temperature.json
```

Repeat the packing comparison for electronics, temperature, mixed special handling and mixed native/interline inventories. Use the same host, CPU assignment, frozen stock and policy settings. The operational comparison preserves the 10% incremental p95 objective and 8.56 s absolute writer-hold ceiling. The fixture records are synthetic, and the tools do not need production inventory.

The sustained comparison uses two disposable SQLite databases, equivalent pinned cores on one host, the same stored mixed fixture, and a real Otto queue worker in each arm. Both use the existing legacy stock worker in WAL. Twenty authenticated Human planning sessions repeat their requests in paced bursts across three 30-minute stocking windows. ACARS live-position and checkpoint traffic, Human booking and cancellation, and Otto planning and release overlap with stocking. Additional controls use ordinary inventory and the existing dedicated/planned stock configuration. The separate interline integration test holds synthetic Bridge intake and handoff calls open during a Human preview and then checks idempotent retry, custody and settlement.

## Upgrade and guarded rollback

Build candidate and upstream server ZIPs with the existing `tools/deploy.py --dry-run` package builder in separate checkout and temporary directories. Inspect the archive for the candidate `uld_compatibility.py`, current reference data and the deploy scripts. Keep the ZIP hash with the test record.

Use the `tests/deploy` loopback harness with an isolated release root, shared data directory, and fake service hooks. The actual `deploy/update.sh` and `deploy/rollback.sh` then operate only on the disposable release root. Start the upstream ZIP, seed a booking, a committed ULD, a checkpoint, an interline handoff, a historical PIREP, a reserved AWB and feature settings, then capture their logical digest. Upgrade to the candidate ZIP and check `/up` and the digest. Exercise an application restart, automatic rollback from a deliberately broken fixture, a blocked dependency build and manual rollback to the upstream ZIP. Keep the prior data digest and both ZIP hashes with the lifecycle evidence. Operational staging and production release remain owner decisions.
