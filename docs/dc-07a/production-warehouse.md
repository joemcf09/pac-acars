# DC-07B production warehouse capacity

**Soft warehouse capacity** is an independent Site Administrator control under **Staff → Administration → Feature Management → Cargo & Commercial**. It defaults to disabled on upgrade. Changes are audited and apply to the next authoritative stocking decision without a service restart. Unified Persistent Cargo is a prerequisite. Simplified daily scheduled demand determines when a configured setting becomes active for ordinary and strategic native stocking. The legacy generator keeps its existing warehouse rules.

## Activation

1. After the maintainer deploys the standard PAC release, open Feature Management. Confirm Unified Persistent Cargo is enabled and verify the existing status of ordinary and strategic generation. Keep Departure-backed cargo generation and Unused native AWB retention disabled.
2. Enable **Soft warehouse capacity** while simplified daily demand is still disabled. Enter the reason and confirm. Feature Management displays the setting as configured while the effective mode is hard.
3. Follow **Open workspace** to Cargo Demand Management. Its Overview shows the effective admission mode. Enable **Simplified daily scheduled demand** when ready. The workspace will then show **Soft**. In Warehouse stock or Demand Explorer, review normal modeled capacity, current occupancy, generation factor, the overflow allowance and remaining headroom.
4. Confirm ordinary and strategic generation are enabled as intended. Preserve the saved strategic export settings, warehouse overrides, and existing Otto planning and release worker configuration.

The production control uses the fixed, validated curve. Native daily stocking tapers above 70% occupancy, has a 75% generation factor at normal modeled capacity, and reaches zero at the 250% maximum capacity. Whole AWBs still have to fit within the remaining admission limit. Intermediate pressure and normal modeled capacity retain their existing settings.

Production needs no staging or warehouse experiment variables. The old experiment editor is available only on explicitly isolated staging when no Feature Management choice has been saved. An explicit choice takes precedence there too. A saved experimental curve is never used by production.

## Feature rollback

Disable **Soft warehouse capacity** in Feature Management and confirm **Hard** in Cargo Demand Management. The existing hard admission ceiling applies to new admissions, including stations above their normal modeled capacity. Existing AWBs, reservations, through freight, bookings, commercial terms and daily allowances are preserved. Eligible outbound freight can still move. An in-flight stock plan revalidates under the existing writer check. Any already completed batches remain committed once.

An application upgrade needs no data migration for this setting. If a binary rollback is needed, disable the feature first and use the existing PAC deployment rollback process. Keep the shared database and the existing stock-window and Otto-queue rollback safeguards.

Representative-host operational performance remains an outstanding DC-07A monitoring consideration. The isolated DC-07B feature tests and smoke checks provide evidence for this control.
