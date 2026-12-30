# SB-01 SimBrief and ACARS weight regression

## Incident evidence

The supplied screenshots show PAC2052 from TNCC to MPTO, X‑Plane with the LU 737NG Series, and an external SimBrief B737-800BCF plan for N739PC. The SimBrief latest-OFP endpoint returned the LBS OFP attached to ACARS. Its request ID, sector, date and weights match the screenshot. It identifies the aircraft as PAC B737-200F XP (B732), using PAC's configured 737-200 profile. The raw external KG OFP and desktop booking state were unavailable, so how the 737-200 profile was selected or attached is open.

TNCC–KMIA was separately reported and is covered with a controlled equivalent, including a reviewed offload. The TNCC–MPTO fixture reconstructs the external KG plan's visible fields and uses synthetic reserve and waypoint fuel. Its paired LBS fixture rounds the same physical values into whole pounds. The recorder regression also exercises the confirmed LBS profile and weights. The fixtures use isolated test bookings and PIREPs.

The Fetch screenshot shows the original error from the loaded-payload check with the N739PC fuel order still on screen. The browser regression checks that the rejection remains visible alongside the request controls and shows the required and imported weights in both units.

| Evidence | Calculation and source |
| --- | --- |
| Planned ZFW in desktop ACARS | 79,158 lb from the attached 737-200 OFP. Its 65,288 lb OEW plus 13,870 lb payload equals 79,158 lb. The preflight advisory used the same value and labeled it as loadsheet ZFW. |
| Planned TOW in desktop ACARS | 97,708 lb from the same OFP card. Its implied takeoff fuel is 18,550 lb (97,708 − 79,158). |
| External OFP | FL400, 2h21, alternate MPSM. 45,086 kg ZFW converts to 99,398 lb. 52,859 kg TOW converts to 116,534 lb. The empty weight is 38,782 kg (85,500 lb). |
| Simulator before pushback | 45,104 kg EFB ZFW converts to 99,437 lb and matches the ACARS recorder. 38,800 kg EFB OEW converts to 85,539 lb. The OFP and simulator ZFW difference is 18 kg (40 lb before rounding), equal to their empty-weight difference. |
| Simulator takeoff | The roll reported 116,766 lb gross with 17,329 lb of fuel. Their difference is 99,437 lb ZFW. The OFF message separately captured 116,681 lb actual gross. |
| Old preflight inference | Actual 99,437 lb ZFW minus the attached 737-200 plan's 79,158 lb equals 20,279 lb. ACARS treated a profile and planned-weight discrepancy as a possible duplicate load. |
| Reported external cargo entries | At 2.20462262185 lb/kg, 6,304 kg is 13,897.94 lb (+27.94 lb versus 13,870 lb). 6,250 kg is 13,778.89 lb (−91.11 lb). If 13,870 lb is the released loaded payload, its exact equivalent is 6,291.33 kg and the nearest whole entry is 6,291 kg (13,869.28 lb). Use the load sheet's loaded payload when it lists additional ULD equipment. |

## First affected commits

| Commit | Confirmed behavior |
| --- | --- |
| `e0e2d68` | The first checked-in OFP parser treated absent or unexpected unit metadata as pounds and used a truncated kilogram factor. Explicit KG/KGS documents were already converted. Import also switched to another permitted aircraft type to match the OFP. In the controlled TNCC–MPTO reproduction, upstream switched the selected B738F to B732F with no error. The hotfix preserves the reviewed B738F and reports the conflicting type. The saved incident booking was unavailable to establish whether that switch occurred in service. |
| `bb3c1a4` (#98) | Offloading after dispatch generation could subtract offloaded weight from OFP weights that already reflected the lighter load. The reviewed-load path now packs the reviewed cargo with its offloads before attaching the normalized OFP figures. |
| `9016ff2` (#147) | The recorded plan took precedence in preflight, was labeled as the loadsheet, and excess simulator ZFW triggered a duplicate-load instruction. The same branch could mask the structural warning. Takeoff roll and OFF messages already read simulator gross weight directly. |
| `fca6695` (#231) | Added the fixed 2 lb Unified Persistent Cargo gate, sent selected AWBs without the reviewed seed and offloads in both Generate and Fetch, and used net cargo in the booked-flight SimBrief handoff. |
| `47d445d` (#240) | Capped available payload room at the rounded OFP payload, allowing a physically valid cargo load to be rejected when a rounded KG plan reported slightly less than the manifest. The new reviewed and unified paths check actual physical headroom and compare the OFP representation separately. |
| `74a6292` (#260) | Changed the matching target from net AWB weight to loaded payload including ULD tare. The booked-flight Generate handoff still used net. Added the missing-tare advisory. |
| `fd3ec4a` (#263) | Consolidation added another way for equipment tare to differ from net freight. Amendments began freezing protected cargo, with the 2 lb gate still applied. |
| `9444cda` (#265), `35b7c43` (#267) | Reviewed the planning, fleet and Otto diffs. Neither introduced a new weight conversion or changed the identified OFP rejection and recorder branches. |

## Behavior and coverage

Fetch uses the latest account JSON. Generate retrieves XML by plan ID. The planning browser sends the same reviewed identifiers, airframe, seed, AWBs, offloads and load revision with both operations. The server reconstructs that specific preview and compares its physical revision. Booking freezes the verified positions and AWBs before applying OFP weights. OFP amendments preserve booked positions, AWBs, equipment and dangerous goods. A payload mismatch reports net freight, ULD tare, required loaded payload, imported payload and the difference in both units.

New imports keep the original declared unit separately from the canonical pound fields. Missing, unsupported or contradictory declarations are rejected. Unit labels alone cannot establish whether an otherwise internally consistent exporter mislabeled every quantity. PAC uses the payload's observed precision and a nearest whole-unit input allowance. The maximum combined allowance is 1 lb for LBS or 2.20462262185 lb for whole KGS. Physical headroom, structural limits and cargo custody checks remain in force. Older normalized bookings and clients without source metadata retain the existing 2 lb comparison.

The supported standard X‑Plane datarefs report kilograms and are converted once. MSFS SimConnect requests both weights in pounds. Simulated regression tests exercise both adapter contracts, the warnings and the PIREP path. Aircraft add-ons must supply correct values to the simulator's standard weight variables. ACARS identifies the planned aircraft profile when it has a discrepancy. It can distinguish a profile mismatch when the booked and OFP types are both available. X‑Plane weight telemetry alone cannot identify the loaded aircraft type.

## Heritage compatibility

SimBrief generation, OFP identity checks, loadsheet limits, ACARS performance and the PIREP aircraft type use the selected Heritage type. The assigned tail still supplies its registration, rank and rating eligibility, operating terms and reservation. Fleet hours, cycles, maintenance counters and location follow that same tail. A matching custom SimBrief profile is accepted when its aircraft type matches the selected Heritage type. An OFP for the assigned modern type is rejected without switching the selection, including an import that predates load revisions.

The regression fixtures use all seven substitutions published by PAC on 30 December 2026. [PAC fleet configuration](https://pac-va.com/api/fleet)

| Heritage type flown | Assigned fleet types |
| --- | --- |
| B722F | B738F |
| B732F | B738F |
| B733F | B738F |
| B742F | B744F, B748F, MD11F |
| R722F | B738F |

The published R722F profile has no verified usable fuel capacity. SimBrief supports the standard R722 profile. The positive regression uses a synthetic capacity for the isolated R722F fixture, and a separate check confirms that PAC blocks release when the capacity is absent. Staff need to enter the simulator aircraft's verified usable capacity to exercise that release in staging. [SimBrief aircraft types](https://www.simbrief.com/home/index.php?page=aircraft&sort=code)

## Owner staging acceptance

1. Review the draft PR and confirm the backend, Chromium, Linux and Windows checks against its head. Deploy the server build to staging.
2. Use the same tail, 737-800BCF type and approved cargo on TNCC–MPTO and TNCC–KMIA. Keep the raw LBS and KGS reports for each, including the original external KG plan if the pilot can export it. Check Generate, Fetch, manual JSON/XML and the watcher, then verify their stored OFP ID, aircraft profile, declaration, route, alternate, fuel and weights.
3. Use both the PAC and pilot-owned SimBrief profiles. Check scheduled service revision, selected AWBs, consolidated equipment and offloads from preview through booking and release. Repeat for a mission, urgent job, charter, an existing booking and an Otto import. Exercise Unified Persistent Cargo on and off. Check that the 6,304 and 6,250 kg examples are rejected for a released 13,870 lb load and that the displayed rounded entry is accepted.
4. Sign and fly the staging release with the Windows 1.4.6.1 build in the reported X‑Plane aircraft and with a supported MSFS aircraft. If applicable, repeat X‑Plane on Linux. Compare ZFW, gross weight and fuel before pushback, at takeoff and in the submitted staging PIREP. Exercise an overweight test, missing tare, a stale plan and a correctly loaded plan. Keep the original and amended reports with the staging evidence.
5. On eligible long-runway staging routes, exercise all seven Heritage substitutions in the table. Select the Heritage aircraft and an eligible modern tail. Verify that Generate sends the Heritage profile and the assigned registration. Fetch a matching KGS OFP and import its LBS equivalent. Try a modern-type OFP for the same tail and confirm the selected type and tail stay put. Repeat the fuel and load review for a wet-leased substitute. Before the R722F release test, confirm Staff has entered verified usable fuel capacity for the simulator add-on.
6. Check that the release and ULD diagram use the Heritage type's limits. Start ACARS with a matching release, then compare preflight and takeoff weights. File the staging PIREP and confirm it records the Heritage type. Verify the registration, fleet hours, cycle, maintenance movement and destination all belong to the assigned modern airframe. Also attempt a booking on an ineligible tail or restricted mission and confirm the existing eligibility checks refuse it.
7. Publish the new desktop installers after acceptance. The website fixes imports and cargo handling for existing clients. The revised preflight advisory and stale-release refresh/start checks require the desktop update.
