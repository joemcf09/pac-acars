# SOC CSV flight-number conflict resolution

The **Automatically resolve flight-number conflicts** checkbox is on by default in **Import and export**. The dry run holds valid requested flight numbers for the whole file before trying alternatives. It uses registered number blocks in the original namespace and retains the weekday pattern when a shared Advanced flight number is replaced. It prefers compatible adjacent numbers for unambiguous outbound and return pairs. Where two otherwise valid services request the same number, the first service in the CSV keeps it. Compatible finite Advanced services in separate imports may still reuse a number under the existing operating-day and timing rules.

A confirmation saves the reviewed definitions as drafts. If the suggested number becomes unavailable before confirmation, run the dry run again. If the preview offers **Import eligible drafts and skip unresolved**, the confirmation displays the number of excluded services. Fix invalid input rows before importing. Use the existing commercial allocation workflow for ACMI-managed schedules and review publication separately.

## Representative ABX import

The repeatable test creates a synthetic 25-service ABX CSV with Basic and Advanced B767-300F schedules. It uses the tracked PAC221 mission reservation and seeds the other number commitments in a temporary database.

Before this change, the dry run identified PAC221 as a conflict and offered no confirmation for the file. The nominal range advisory was already visible. With automatic resolution on, the dry run now reviews all 25 drafts together.

| Review item | Verified result |
| --- | --- |
| PAC221 requested for EDDK–KCVG | Review proposes **PAC225** next to its retained reciprocal PAC226. The preview reports the original PAC mission reservation. |
| PAC223 requested for an Advanced service | Review proposes **PAC251** and retains its operating days. The preview identifies the existing draft. |
| Remaining 23 requested numbers | All 23 are kept. The 25 assignments are unique and remain in `PAC`. |
| Nominal range | The 3,708 NM EDDK–KCVG service displays a warning against the B767-300F's existing 3,250 NM reference. |
| Confirmation and publication | The confirmation saves the 25 reviewed drafts. A separate publication review publishes them. Reimport before and after publication resolves to the same 25 services. |

The automated tests also cover reserved blocks, parity, protected commercial allocations, existing publications and active bookings, preservation of historical flight data, exhaustion, explicit partial confirmation, and simultaneous reviews for the same replacement. A stale confirmation requires a new dry run. Reimport after Staff edit the original draft opens that existing service for review. The implementation uses the existing CSV source mapping, audit and command receipts. It requires no database migration or CSV schema change.
