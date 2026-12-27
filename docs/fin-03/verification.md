# Integration and verification

## Baseline and dependency status

| Dependency | Verified status | FIN-03 integration |
| --- | --- | --- |
| DC-FIN-01 (#218) and FIN-01/02 (#209, #210) | In the upstream base | Retain per-AWB earning, treasury classification, investor publication and pilot-pay reconciliation paths. |
| DC-03 (#231), Otto (#219 and follow-ups), DC-03A (#236) and MX-01/02 (#235) | In the upstream base | Use current persistent cargo, packing, dispatch, flight settlement, maintenance state and incident overlap. |
| DC-03B (#237), payment integrity, head `59879032b0b039f743584de898454f9f6cc19e7c` | Open against main | Disposable integration touched Otto entitlement projection, priority presentation, and permissions route inventories. The overlap was resolved locally preserving the unresolved-entitlement state. The two DC-03B backend suites and FIN-03 lifecycle suite passed together. |
| DC-04 (#238), commodity and tariffs, head `851a743a4e0befddbb878d4e15e6ba266dbe2ab4` | Open against main | Disposable integration required the union of each PR's reference-file packaging lists in three files. Both commercial switches were evaluated using the original replay and the staged operating comparison. |

The disposable integration commits are verification fixtures. The single FIN-03 draft PR is against upstream main. Rebase and repeat the combined dependency checks after the owning PRs merge.

## Test record

- The first draft head `818132330c41d1b6f1eefbc918105bf513d2cd21` passed the hosted backend suite, Chromium suite, Arch x86-64 ACARS package and Windows installer/ZIP checks. [Hosted run](https://github.com/joemcf09/pac-acars/actions/runs/52134046501)
- The revised `060c7b996ad7a301012670ca26d409f57c826d7c` head passed the same four checks after the planning estimates, human pay presentation and stricter replay rotation matching were added. [Hosted run](https://github.com/joemcf09/pac-acars/actions/runs/52135384115)
- Local backend invocation completed 218/218 with the Cloud loopback proxy exclusion applied. The focused FIN-03 test covers all 13 profiles, ownership and missing designations, type/asset priority, proportional utilization, units, fuel revaluation, carrier placement, configuration, legacy booking preservation, a human release plus Otto settlement, retry and company cash reconciliation.
- The isolated FIN-03 Chromium exercise covered existing Staff Fleet Types and Airframes, reference filtering/sorting, representative economics preview, owner activation, tail override and separate calendar rent display.
- The local package built and passed the unprivileged Linux installer exercise. The hosted Windows runner built and tested the installer and ZIP.
- The release-layout staging harness migrated flat data, deployed the next release, served its health check and rolled back with the data sentinel intact. The Cloud container denied creation of `/run/systemd/` during the native unit check. Its first one-second post-start health probe also failed. The later health check succeeded on the rolled-back migrated release. Owner staging remains required.
- Some local Chromium legacy integrations failed in the Cloud runtime. The detached upstream checkout reproduced the ACARS native browser theme failure and the Otto home-board failure. The latter displays “No approved upstream IPv4 address” in this runtime. The corresponding hosted Chromium suite passed on the first draft head. Keep the hosted exact-head report as the reference for the draft.

## Acceptance decisions

- **Merge** — Keep the PR draft while awaiting #237, #238 and the combined dependency verification. Require the hosted checks for the final head.
- **Staging** — Exercise the owner-reviewed configuration on an authorized sanitized copy. Resolve designation coverage and confirm lease liabilities, maintenance exposure and a genuine ledger reconciliation.
- **Production** — Deploy in the existing mode unless the owner separately approves activation. Leave historical records and any committed terms intact. An increase in cost visibility or a positive synthetic period does not establish a production cash reserve.
