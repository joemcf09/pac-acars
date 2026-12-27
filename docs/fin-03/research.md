# Fleet economics reference

The local reference edition `2025-usd-r1` covers all 13 types in PAC’s shipped fleet catalogue. PAC does not currently ship piston, turboprop, or regional-jet freighter types. The 737-200C, 737 Classic and 737-800BCF cover the short feeder operations in this calibration. The 727, MD-11 and 747 variants retain separate age, crew and engine assumptions. The A330-300P2F retains PAC's existing `A332F` ID.

## Evidence and normalization

| Evidence | Date and original units | Used for | Limitations |
| --- | --- | --- | --- |
| [FAA Economic Values, ch. 4, table 4-7](https://www.faa.gov/sites/faa.gov/files/regulations_policies/policy_guidance/benefit_cost/econ-value-section-4-op-costs.pdf#page=8) | 2020 publication, 2018 DOT Form 41 P-5.2 and BTS T-100, USD per block hour | Cargo engine/size groups, maintenance, crew, fixed cost and funding cross-check | Type group averages pool operators, routes and maintenance accounting. The data do not identify a specific PAC aircraft. |
| [BTS Form 41/T-100 terminology](https://www.transtats.bts.gov/printglossary.asp) | Rolling federal reference, block activity and account classifications | Separation of rent, depreciation, fuel, flight crew and ground service | Reporting categories can differ from PAC's modeled expense and wallet classifications. |
| [BLS CPI-U annual averages](https://www.bls.gov/regions/northeast/data/ConsumerPriceIndexAnnualandSemiAnnual_Table.htm) | 2018 index 251.107, 2025 index 321.943 | Broad 2018 → 2025 USD comparison factor of 1.282 | General inflation sensitivity. Parts, engine shop visits and labor can deviate substantially. |
| [Alton Aviation Consultancy, Cargo Facts Asia](https://cargofactsevents.com/wp-content/uploads/2026/03/Rancy_Zhang_Cargo-Facts-Asia-2026_Alton-Freighter-Value-Snapshot.pdf) | March 2026 slides, representative 2025 market values in USD millions and monthly lease in USD thousands | B738F, B744F, B77F and A332F direct market anchors, B733F proxy | Single vintage per type. Engine condition, lessor, credit and reserves can dominate actual terms. |
| [IBA market observations, July 2024](https://avitrader.com/2024/07/02/iba-forecasts-rise-in-air-cargo-capacity-and-demand-in-2024/) and [IBA February 2023 valuation update](https://device.report/m/fb000990c1ba6d902bf6609af17b5231310334db999d89acfebcf6ceed71d66a.pdf#page=12) | Market USD/month and USD millions | Converted narrowbody and B763F valuation and rent ranges | Relative order and rounding informed the recommendations. No automatic price index. |
| [FedEx FY2025 10-K](https://www.sec.gov/Archives/edgar/data/1048911/000104891125000011/fdx-20250531.htm) | July 2025, consolidated USD and aircraft counts | Freighter mix, depreciation, charges and retirements, modern twin vs legacy ranking | Fleet-wide aggregates and impairment cannot be divided into verified USD/hour for any PAC type. |
| [Boeing planning manuals](https://www.boeing.com/commercial/airports/plan-manuals), [Boeing 747-400 Rev. F](https://www.boeing.com/content/dam/boeing/v2/airports/acaps/747-400_Rev_F.pdf), [Airbus A300-600](https://www.aircraft.airbus.com/sites/default/files/2023-02/Airbus-Commercial-Aircraft-AC-A300-600-Dec-2009.pdf), [Airbus A330 July 2024](https://www.airbus.com/sites/g/files/jlcbta136/files/2024-07/Airbus-A330-Facts-and-Figures-July%202024.pdf) | Manufacturer editions and fuel capacity in mass/volume, aircraft weights and mission characteristics in pounds/kg and nautical miles | Airframe and engine comparability, planning bounds and vintage | Capacity and payload-range charts provide no universal dispatch burn or cost per hour. |
| [EUROCONTROL standard inputs, edition 10](https://www.eurocontrol.int/sites/default/files/2024-05/eurocontrol-standard-inputs-economic-analyses-ed-10.pdf) | 2024, table 19 expresses airline operating costs in 2022 USD per block hour | Aircraft size cross-check and ground/flight cost categories | Passenger service mix, overhead and fuel environment differ from PAC. Keep totals separate from per-line cost estimates. |
| [Miami-Dade FY2025 report](https://www.miamidade.gov/resources/management/documents/performance/quarterly-reports/FY2024-25/Q4/aviation.pdf), [EUROCONTROL 2025 route unit rates](https://www.eurocontrol.int/sites/default/files/2024-12/circ-2025-01-eurocontrol-route-charges-system.pdf) | FY2025 MIA USD per 1,000 lb landed weight, 2025 route tariffs in EUR per applicable service unit | Tests that the retained landing and navigation coefficients are abstractions | MIA’s published $1.65 uses landed weight. PAC's USD 5 uses MTOW and applies across the network. EUR rates vary by airspace, weight and distance. No FX conversion is needed for qualitative cross-checks. |

### Recommended parameters

**Ownership.** Illustrative annual capital recovery is about 8–10% of a rounded representative hull value, divided by **3,000 fixed reference hours** for unit conversion. These hours are only a way to translate public annual amounts into the scale of a virtual flight hour. The runtime uses a fixed USD/BH rate regardless of utilization. The 747-400F’s $38.6m example at an 11% vintage-risk allowance gives roughly $1,415/BH, rounded toward $1,450. The 777F’s $113.5m example at roughly 8.3% gives $3,150/BH. The allowance represents depreciation and a capital/financing hurdle in management economics. Acquisition, sales and separate insurance premiums already appear in the company books. The rate creates no insurance bill or interest payment.

**Dry rent.** Representative published monthly rent divided by approximately **175–205 fixed reference hours** provides the unit scale, rounded by type. The $190k 737-800BCF example gives about $1,100/BH, $430k 747-400F gives about $2,450/BH and $910k 777F gives about $4,500/BH. The rent allocation excludes crew, fuel, airport, maintenance and insurance service. The actual calendar rent on existing contracts is accounted for separately. Legacy quotes with thin markets use broad proxies and have low confidence.

**Maintenance.** Converted FAA cargo benchmarks in 2025 USD are about $2,546/BH for widebody twins, $6,095/BH for trijets and $3,009/BH for four-engine widebodies. FAA cargo narrowbody buckets span approximately $726–$3,651/BH. The final estimates blend those bands with PAC’s current hierarchy. They retain a premium for legacy four-engine aircraft, an age premium on the A300 and classic 737, and a large MD-11 reserve proxy. Modern B77F and B748F maintenance remains materially above the feeder fleet. These are operating allowances for recurring utilization-related maintenance. Separate incident and insurance treatment still applies.

**Crew.** The 2018 FAA cargo buckets report about $1,567–$2,302/BH before normalization. PAC retains a smaller USD $1,050–$1,850/BH allowance for modeled flight-deck services, relief crews and staffing. The current $425/BH augmentation above eight hours is retained. The crew proxy and the simulated human compensation ledger follow their existing distinct roles. Comparable commercial flights use the same crew assumption under either operator.

**Fuel, handling, landing and navigation.** The existing type-specific modeled burn is retained pending evidence that supports changing the planning model. The more reliable measurements are ACARS OUT and IN fuel or an available SimBrief trip and taxi plan. The release charges modeled trip and taxi burn and excludes reserve and remaining fuel. Fuel is valued in USD/US gal at 6.7 lb/US gal in the legacy PAC Jet A proxy. Cargo handling uses physical kilograms at $0.12/kg total, independent of tariff chargeable weight. The landing charge is $5 per 1,000 lb aircraft MTOW. Navigation is $0.65 per great-circle nm times the square root of MTOW divided by 100,000 lb. These latter three are inherited local estimates. Confidence is low for any named airport invoice and moderate for retaining a fleet size gradient. Replacing them with airport-specific tariffs requires a separately verified station coverage and cost study.

## Existing and proposed

Current values are the shipped upstream operating defaults at `71f4e375`, before Staff overrides. The earlier source inputs used by cost-plus pricing are preserved separately. Prior dry lease had no hourly flight allocation and its rent is posted to the company ledger. Every proposed rate in this table is a rounded PAC recommendation. Public data are contextual inputs. [Machine-readable reference](../../data/fleet_economics.json)

| Type | Model burn, lb/h | Maintenance, USD/BH | Owned, USD/BH | Dry lease, USD/BH | Crew, USD/BH | Confidence |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| B732F | 5,600 | 2,200 → 2,200 | 267 → 250 | 0 → 350 | 950 → 1,050 | Low |
| B733F | 5,000 | 1,900 → 1,900 | 450 → 400 | 0 → 600 | 950 → 1,050 | Low |
| B738F | 5,300 | 1,600 → 1,600 | 840 → 700 | 0 → 1,100 | 950 → 1,050 | Medium |
| B722F | 9,500 | 3,300 → 3,300 | 367 → 300 | 0 → 450 | 1,450 → 1,550 | Low |
| B752F | 7,200 | 2,550 → 2,300 | 760 → 700 | 0 → 1,100 | 1,100 → 1,200 | Medium-low |
| B763F | 11,000 | 2,500 → 2,500 | 1,400 → 950 | 0 → 1,650 | 1,250 → 1,350 | Medium |
| B77F | 16,700 | 3,500 → 3,000 | 2,833 → 3,150 | 0 → 4,500 | 1,500 → 1,600 | Medium |
| B742F | 25,000 | 6,100 → 5,700 | 875 → 600 | 0 → 950 | 1,750 → 1,850 | Low |
| B744F | 23,600 | 4,800 → 4,400 | 1,800 → 1,450 | 0 → 2,450 | 1,500 → 1,600 | Medium-low |
| B748F | 22,500 | 4,300 → 3,900 | 3,500 → 3,900 | 0 → 5,000 | 1,500 → 1,600 | Low |
| MD11F | 15,700 | 5,300 → 5,500 | 909 → 750 | 0 → 1,200 | 1,350 → 1,500 | Low |
| A306F | 11,400 | 3,000 → 3,100 | 636 → 550 | 0 → 850 | 1,250 → 1,350 | Low |
| A332F | 13,400 | 2,900 → 2,800 | 1,491 → 1,700 | 0 → 2,450 | 1,250 → 1,400 | Medium |

Aircraft-specific comparable evidence and confidence are shown in Fleet Types. No new station tariff, equipment definition, certified weight, runway or range limit is part of this calibration.
