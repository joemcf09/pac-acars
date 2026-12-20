# Persistent aircraft fuel inventory · Phase 1A

Management → Staff → Fleet → Airframes shows the latest company aircraft fuel inventory. Fuel on board comes from the ACARS IN event. Acquisition value and average cost are estimates. A valid zero remains visible. Missing quantities or values appear as Unknown.

PAC stores the five nullable inventory fields on the airframe row. Existing airframes start with unknown inventory. SQLite backups include these fields. The immutable asset ID follows a registration rename. A deleted aircraft's replacement gets a different asset ID and starts unknown.

The website reads the existing ACARS OUT and IN observations on filing, including when a recording has been restored from a checkpoint. Filing uses the existing aircraft movement transaction and its PIREP effects marker. The latest observation timestamp guards against older writes. Automated ferries, manual aircraft movements, deliveries and staff changes of location or type clear the inventory when no trustworthy arrival observation is available. Demo flights and aircraft operated under outside ownership are excluded from observed company inventory.

Opening inventory uses the departure price already captured in the filed flight's economics. Later flights retain the previous cost basis, add any estimated uplift at that flight's departure price and assign the remaining fuel its share of the combined value. If departure FOB is lower than the previous observation, the corresponding portion of the prior value is removed. Reconciliation uses PAC's 6.7 lb per US gallon and rounds the inventory value to cents. Missing or inconsistent telemetry can leave a known quantity with an unknown value. PAC requires a new cost basis when continuity cannot be established and will keep an unknown basis if it still carries fuel of unknown cost. Tank-capacity checks are limited to a gross sanity check against available fleet MTOW.

These values are informational. The existing financial settlement, signed quotes and payments continue to use their existing inputs. Phase 1B can add modeled arrival observations to the movement handler and should validate fuel capacity and the provenance of fuel carried forward before considering inventory-based settlement.

## Phase 1B

The Fuel Order on the preliminary load sheet uses PAC's block estimate. The imported SimBrief plan and release use the OFP block number as provided, including the reserves already in that number. When existing FOB is unknown the order labels the full block as an estimate. If FOB exceeds the plan, the order reports the surplus and zero uplift. The pilot loads the total planned block fuel in the simulator as usual.

The staff policy **Use persistent fuel inventory for financial settlement** starts off. When enabled, the filing transaction checks the recorded aircraft identity, station, prior filed movement, observation order, usable capacity and acquisition value. The prior stock plus the estimated uplift establish a weighted average. PAC expenses only the fuel burned. An arrival keeps the remaining acquisition value. A lower OUT quantity removes the proportional value of the missing fuel without a refund. The PIREP stores the method, inputs and expense. The departure airport price retains its existing meaning.

Upgrade adds a continuity flag to the airframe row. A movement clears the flag independently of the observation write. A successful filing with a consistent OUT and IN pair can establish continuity. Pre-upgrade observations remain visible and require a new filing before they establish a trusted cost basis. Parked observations have no age cutoff. A movement without a new valid observation leaves the existing departure-price settlement in effect.

### Verified nominal usable capacity

PAC uses these nominal usable tank capacities to validate fuel orders and inventory settlement. Permissible fuel on a particular flight also depends on the aircraft weight and payload limits. The table takes published pound figures as given, including Airbus figures based on 0.785 kg/L and Boeing figures near 6.7 lb per US gallon. For the MD-11F source, which gives volume, PAC converts at 6.7 lb per US gallon and rounds down to a whole pound.

| PAC type | Capacity | Nominal configuration and source |
|---|---:|---|
| B722F | 54,200 lb | 727-200 Advanced basic specification, 8,090 US gal. Excludes optional fuel. [Boeing D6-58324, §2.1, p. 11](https://www.boeing.com/content/dam/boeing/v2/airports/acaps/727.pdf#page=17) |
| B732F | 34,572 lb | Advanced 737-200C/QC basic tanks, 5,160 US gal. [Boeing D6-58325-6 Rev E, §2.1.5](https://www.boeing.com/content/dam/boeing/v2/airports/acaps/737CL_REV_E.pdf#page=26) |
| B733F | 35,584 lb | 737-300 donor airframe, 5,311 US gal. Excludes optional auxiliary tanks. [Boeing D6-58325-6 Rev E, §2.1.6](https://www.boeing.com/content/dam/boeing/v2/airports/acaps/737CL_REV_E.pdf#page=27) |
| B738F | 46,062 lb | Standard-tank 737-800BCF. [Boeing D6-58325-7 Rev C, §2.1.3, 737-800BCF column](https://www.boeing.com/content/dam/boeing/v2/airports/acaps/737NG_REV_C.pdf#page=25) |
| B742F | 351,150 lb | 747-200F JT9D-7Q, 52,410 US gal. Uses Boeing's 833,000 lb takeoff-weight configuration and excludes engine injection water. [Boeing D6-58326, §2.1.5](https://www.boeing.com/content/dam/boeing/v2/airports/acaps/747_123sp.pdf#page=23) |
| B744F | 361,699 lb | 747-400 Freighter with GE engines, 53,985 US gal. Excludes optional tail fuel. [Boeing D6-58326-1 Rev F, §2.1.7](https://www.boeing.com/content/dam/boeing/v2/airports/acaps/747-400_Rev_F.pdf#page=25) |
| B748F | 400,217 lb | 747-8F. [Boeing D6-58326-3 Rev E, §2.1.1](https://www.boeing.com/content/dam/boeing/v2/airports/acaps/747-8_Rev_E.pdf#page=13) |
| B752F | 75,549 lb | Standard-tank 757-200 donor airframe for the 757-200SF conversion, 11,276 US gal. Boeing lists the same capacity for the factory 757-200PF. [Boeing D6-58327 Rev H, §§2.1.1–2.1.3](https://www.boeing.com/content/dam/boeing/v2/airports/acaps/757_Rev_H.pdf#page=18) |
| B763F | 161,738 lb | Factory 767-300F with GE, PW or RR engines, 24,140 US gal. [Boeing D6-58328 Rev K, §2.1.5](https://www.boeing.com/content/dam/boeing/v2/airports/acaps/767_REV_K.pdf#page=26) |
| B77F | 320,863 lb | 777F. [Boeing D6-58329-2 Rev G, §2.1.1, 777F column](https://www.boeing.com/resources/boeingdotcom/commercial/airports/acaps/777-200LR-300ER-F_Rev_G.pdf#page=16) |
| A306F | 117,958 lb | A300F4-600R freighter, 68,160 L. [Airbus A300F4-600 Airport Planning, ch. 2.1, p. 2](https://www.airbus.com/sites/g/files/jlcbta136/files/2021-11/Airbus-Commercial-Aircraft-AC-A300F4-600-Dec-2009.pdf#page=16) |
| A332F | 168,787 lb | PAC's A330-300P2F uses the two-tank A330-300 baseline, 97,530 L in the wings and trim tank, with no active center tank. The conversion retains the applicable base-aircraft limits. [Airbus A330 Airport Planning, §2-1-1](https://www.aircraft.airbus.com/sites/default/files/2025-12/AC_A330_20251201.pdf#page=50) · [EASA A330P2F STC 10063798, §§8–9](https://www.easa.europa.eu/sites/default/files/dfu/A330P2F%20STCDS_Rev09_for%20STC_Rev_18%20dated%2015-Jan-2021.pdf#page=9) |
| MD11F | 258,720 lb | Standard MD-11F, 38,615 US gal. Excludes the larger extended-range configuration. [Boeing MD-11F Performance Summary, June 2007](https://www.boeing.com/content/dam/boeing/boeingdotcom/company/about_bca/startup/pdf/freighters/MD11f.pdf#page=14) |

FlightFactor identifies its X-Plane cargo models as the 757-200SF and the 767-300F. PAC uses the documented nominal configurations above. The add-ons' loader limits and any custom tank configurations still need in-simulator verification. [FlightFactor 757 Extended](https://store.x-plane.org/Boeing-757-v2-Professional-Extended_p_697.html) · [FlightFactor 767 Extended](https://store.x-plane.org/Boeing-767-Professional-Extended_p_895.html)

A type without a documented capacity, or a flight with observations outside its configured capacity, still uses departure-price settlement.
