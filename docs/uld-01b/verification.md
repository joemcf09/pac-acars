# ULD-01B verification and owner decisions

Draft PR #264 incorporates upstream main through DC-07B, including the owner-controlled warehouse capacity and shared sticky dispatch summary, the SimBrief and ACARS physical weight fixes, and the existing queued planning and scoped revalidation paths.

## Packing and custody

- The controlled B744F envelope case puts nine small groups ahead of 30 main-deck-only groups. Main-deck-first rejects the full selection. The bounded position retry accepts 39 of 39 whole AWBs and occupies 30 main and nine lower positions. Total cargo is 135,000 lb and 501.3 m³. The test checks physical margins, exact pieces, and deterministic allocation. This controlled case is separate from the owner-reported PAC7005 loadsheet.
- The fleet check uses all 13 PAC types on controlled domestic, transpacific, European and South American fixtures. It includes high density, low density, an individual heavy piece, a common unloading point, and temperature-controlled freight. The existing ULD-01A suite provides both limiting-resource cases for each aircraft.
- The commercial transfer test uses the normal persistent cargo arrival transaction and the Human and Otto cargo selectors. A three-AWB unit remains intact at PANC with its original identity and tare. A missing AWB, different unloading point, or unsupported receiver requires ordinary rebuild. Delivered shipments end with exactly one inbound and one outbound movement per AWB.
- Technical-stop continuation, SimBrief and ACARS gross weight, signed release revision, proprietary-aircraft limits, and Treasury recognition remain covered by the existing rotation, ULD lifecycle, and weight suites.
- The historical classification and exact PAC7005 owner gate is documented alongside the diagnostic snapshot review. [PAC7005 capture evidence](capture-evidence.md)

## Owner rollout and rollback

1. Check the PR's backend, Chromium, Linux and Windows jobs before considering a merge.
2. On an approved staging copy, use the existing versioned deployment procedure. Export Cargo Integrity v2 and repeat PAC7005 using the original seven AWBs if available. Compare accepted freight, deck assignment, net freight, tare, and payload in both dispatch workflows.
3. Before approving a production deployment, verify the Human loadsheet and Otto release against the same cargo and aircraft, including custody after cancellation and expiry. Exercise one commercial transfer, one warehouse rebuild and one technical stop. Verify recognized freight revenue and the SimBrief and ACARS gross payload.
4. If a staging acceptance check fails, use the existing versioned rollback to select the previous working release. Keep shared SQLite files and committed manifests. This change adds fields to existing arrival movement JSON and requires no table migration. The older release can continue packing the original AWBs using its existing source records.

[Versioned release and rollback procedure](../../deploy/DEPLOY.md#versioned-releases-and-rollback)

## Owner decision matrix

| Decision | Review evidence | Gate |
| --- | --- | --- |
| Technical merge | Required checks on the draft and the local server artifact and rollback verification | Owner merge approval |
| Packing correctness | All-fleet controlled cases, the PAC7005 projected replay, and matched regression results | Exact operational replay awaits a restricted staging capture |
| Compatibility | Conservative PAC handling matrix and public source references | No new DG approval. Review updated warehouse classifications when evidence is available |
| Financial and custody integrity | Whole-AWB reconciliation, commercial and technical stops, and existing Treasury checks | Staging spot-check of a live-shaped release and settlement |
| Performance | Matched candidate populations and two consecutive stocking windows | Compare Human and ACARS p95 against the requested threshold |
| Deployment | Existing staging and rollback workflows | Owner approval. Historical inventory correction needs its own documented dry run and approval |

## Proposed PAC Roadmap entry

ULD-01B remains in draft #264. Record the bounded packing and intact native ULD handover checks, the compatibility policy, and the exact PAC7005 classification and release acceptance still requiring owner staging. Projects access was denied for the private PAC Roadmap.
