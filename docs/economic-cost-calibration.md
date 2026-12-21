# Operating costs and accounting integrity

Upstream baseline `99319b7a1f192c43d265dd3d513eb060c7b064db`. The representative rates come from Phase 0 report 11 and its recommended-aircraft-costs table, archived at assessment commit `2f40d6f`. [Previous and revised rates for all 13 aircraft](economic-cost-calibration.csv)

## What changes

- Owned aircraft retain an hourly capital allocation. Dry-leased aircraft incur the existing rental and retain ordinary crew, maintenance and insurance responsibility. Wet lease covers aircraft, crew, maintenance and insurance. PAC still pays trip fuel, airport, navigation, handling and separately incurred recovery transport. Partner captain-placement pricing and commercial ACMI terms retain their existing behavior.
- Each new AOG financial case links to its originating PIREP. A completed repair posts the case's repair and any separate contractor premium. An offset removes the smaller of the recognized PIREP component for the same work and the posted repair expense. The other PIREP work remains chargeable. For the inspection example, $60,000 on the flight plus $110,000 repair minus $60,000 overlap is $110,000. Review or deletion reconciles the offset in the same transaction. Previously settled cases retain their historical amounts. Open cases can reconcile when their repair first settles. A staff closure without the modeled repair settlement keeps its existing treatment.
- Planned burn and crew, maintenance and owned-aircraft rates use the representative profile for the shipped types. The augmentation proxy is $425/BH above eight block hours. New estimates and automated ferries use modeled fuel. Human filing continues to use existing telemetry and applicable inventory settlement.
- The legacy commercial cost inputs stay separate so calibration does not move the existing cost-plus formula or dedicated/specialist floors. New bookings retain commercial terms and operating inputs. Prior bookings use the pre-calibration cost basis and preserve stored tariff terms. Pre-update releases remain valid. Completed receipts and existing PIREP, wallet and ledger amounts keep their stored history. Prior ferry quotes can settle at their original terms while still valid. A quote that no longer validates under existing expiry or aircraft availability rules requires a new quote.
- No schema migration is required. Existing `fleet_custom.json` overrides take precedence per field. On upgrade, values without a saved override adopt the new defaults for new bookings and ferry quotes. An operator with overrides can keep them or deliberately enter the desired values for burn, maintenance and ownership through the existing Fleet Types editor. The profile supplies the crew assumption. Future operating edits to these types keep their prior commercial inputs separate. Review active bookings and signed quotes during upgrade and allow them to finish on their captured terms.

The existing company reporting scope for per diem, campaign rewards and other wallet categories remains a separate policy. The incident adjustment appears in both the treasury ledger and the staff statement. The current insurance rules apply to PIREP costs and current premiums. This phase does not extend insurance to AOG contracts or change historical balances.

## Representative replay

USD per movement. Ferry rows use modeled burn and include no passenger wallet charge. The dry result omits hourly ownership and the rent remains on the recurring ledger.

| Scenario | Revenue | Previous expense | Revised owned expense | Revised dry expense |
|---|---:|---:|---:|---:|
| B752F representative 550 NM ferry at $3.49/gal | 0 | 20,800 | 17,397 | 15,873 |
| B763F RJAA–PANC ferry at $3.49/gal | 0 | 113,805 | 86,809 | 76,448 |
| B763F N765PC synthetic RJAA–PANC PIREP | 78,499 | 109,834 | 84,393 | 75,284 |

The last row holds fuel at $40,022 and reproduces the reported $31,335 loss. With the implemented owned-aircraft costs the loss is **$5,894**. Phase 0's illustrative **$4,814** loss included an Anchorage tariff of $902 and allocated $78 of periodic insurance to the flight. This implementation retains PAC's $2,060 landing charge and keeps the premium on the company ledger. The difference is $2,060 − $902 − $78 = **$1,080**. The $1,400/BH owned aircraft rate is the Phase 0 recommendation at 250 block hours. Dry lease has its own rental obligations. Apparent trip profit on a dry or wet tail excludes the rent already recognized in the company ledger.

The reported flight was reconstructed from user-supplied amounts. The source PIREP, actual lease and simulator telemetry were outside verification. [Focused reproducible fixture](../tests/test_economic_cost_calibration.py)
