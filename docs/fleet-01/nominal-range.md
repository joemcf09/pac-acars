# Nominal range and simulated aircraft performance

FLEET-01 keeps the fleet `range_nm` values as planning references. SOC may publish an equipment assignment above that figure. PAC checks the fuel and weight plan when a pilot or Otto prepares an individual simulated release.

## EDDK to KCVG import

The same two-row CSV was submitted through the SOC import API in separate temporary databases, first on `fa0afc6` and then with the range addendum. The route is 3,708 NM in PAC and the B767-300F fleet reference is 3,250 NM. The CSV used the existing format and assigned `B763F` to both rows.

| CSV service | Before | With the addendum |
| --- | --- | --- |
| Basic | Dry run rejected the assignment. No draft. | Dry run showed a non-blocking range advisory. Draft imported and published. |
| Advanced | Dry run rejected the assignment. No draft. | Dry run showed a non-blocking range advisory. Draft imported and published. |

The publication review retained the advisory. The regression also books the Basic service on the pilot network. A separate human booking on the same sector verifies a reduced payload with the PAC estimate and with a reviewed OFP. A smaller tank capacity and an excessive takeoff weight reject release. The model also rejects a genuinely infeasible nonstop sector. Existing Otto regression coverage exercises estimated and OFP releases, cargo reservations, settlement and tank and weight failures above nominal range.

The full legacy catalogue regression now prepares and normalizes all 1,078 tracked routes in the isolated fixture. The previous implementation left 10 rows for manual review because of nominal range. The test checks service identities and legacy mappings before and after. It also verifies runway, missing fleet references and retired types with separate fixtures.

## Remaining planning restrictions

- Human and Otto fuel checks use the tank capacity recorded for the simulated aircraft, trip, taxi and reserve fuel, and the aircraft's zero fuel, takeoff, landing and structural payload limits. An unavailable or infeasible estimate requires a feasible alternative or a validated OFP. Scheduled and active records keep their existing service and flight identities.
- Cargo demand and candidate selection use a bounded estimate. Published services can remain visible even when an individual candidate needs different equipment, less cargo or further planning. Freight allocation uses the planned payload and the existing cargo volume, packing and transfer rules. Pricing, tariffs and revenue recognition use their existing models.
- Automatic ferries need a feasible estimate for each leg. The search still has company limits on legs, detours and eligible stops. Airports must support the aircraft and any required refuelling. The maintenance comparison evaluates direct positioning only.
- Purpose-specific distances remain where they describe the mission, such as regional short-haul offers, relief airport search radii and road-feeder thresholds.

No database migration or fleet reference data change is required. Custom types can store verified usable fuel capacity in the existing fleet override file. Tests use temporary data and synthetic OFPs. Production schedules, bookings and financial records require no conversion.
