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

| PAC type | Capacity | Reference |
|---|---:|---|
| B738F, standard-tank 737-800 | 46,062 lb | [Boeing D6-58325-7 Rev C, §2.1.3, 737-800BCF column](https://www.boeing.com/content/dam/boeing/v2/airports/acaps/737NG_REV_C.pdf#page=25) |
| B77F | 320,863 lb | [Boeing D6-58329-2 Rev G, §2.1.1, 777F column](https://www.boeing.com/resources/boeingdotcom/commercial/airports/acaps/777-200LR-300ER-F_Rev_G.pdf#page=16) |
| B748F | 400,217 lb | [Boeing D6-58326-3 Rev E, §2.1.1, 747-8F](https://www.boeing.com/content/dam/boeing/v2/airports/acaps/747-8_Rev_E.pdf#page=13) |

Other fleet types remain on departure-price settlement. These nominal limits describe the documented configuration. PAC does not infer a capacity from MTOW for financial use. Confirm simulator-specific tank configurations and add more documented aircraft types before expanding coverage in Phase 1C.
