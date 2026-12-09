"""Where PAC's missions come from.

Each scenario is a kind of real air-cargo work: who ships what, from where to where, and when in the year it happens.
The mission board draws from these to keep a living board: a couple of weeks of work at any time, different every
few days, with seasonal work appearing in its season. Airports are real ICAO codes; any that aren't in PAC's airport
data, or can't be reached by the fleet, are simply skipped.

max_lbs caps the load where real shipments are small (isotopes, art, AOG parts), whatever the aircraft.
With volumetric loading enabled, load targets a fraction of usable cargo volume for eligible scenarios.
Placeholders in titles and briefings: {o} {d} origin/destination ICAO, {oc} {dc} cities, {cargo} ({Cargo} capitalized),
{month}, and {challenge}: what makes the airport hard (CHALLENGES).

Optional scenario fields: "ferry" (no cargo, pays the ferry bonus), "types" (only these aircraft), "challenge" (the
airport note goes into the briefing and the dossier), "handling" (special-cargo handling notes for the dossier) and
"fixed_consignment" (keep weight-based loading for dedicated shipments, live animals and outsize work).
"""

ANY = "*"  # "from wherever the pilot is" (or a hub): generic work

SCENARIOS = [
    # ------------------------------------------------------------------ humanitarian and disaster relief (seasonal)
    {"key": "hurricane", "category": "Humanitarian", "priority": "Critical", "months": [6, 7, 8, 9, 10, 11], "weight": 3, "size": "heavy",
     "from": ["KMIA", "KCVG", "KIAH"], "to": ["TJSJ", "MDSD", "MKJP", "MTPP", "TBPB", "TFFR", "MYNN", "MDPC", "TNCM", "TAPA", "MBPV"],
     "cargo": ["Generators, water purification units and tarpaulins", "Emergency shelter kits and solar lanterns", "Field hospital supplies and water",
               "Satellite phones, generators and medical stock"],
     "load": (0.6, 0.9),
     "titles": ["Hurricane relief for {dc}", "Storm recovery: {cargo_short} to {dc}", "{dc} after the hurricane"],
     "briefs": ["A hurricane has passed over {dc} and the power is still out across much of the island. Relief agencies have staged {cargo} at {oc}. "
                "Expect a congested ramp, long offload times and ATC delays; carry holding fuel and brief the diversion.",
                "Aid groups need {cargo} in {dc} while roads are still being cleared. The airport is open on generator power with a reduced ATC service. "
                "Plan for a busy apron and delays on arrival."]},
    {"key": "typhoon", "category": "Humanitarian", "priority": "Critical", "months": [7, 8, 9, 10, 11], "weight": 2, "size": "heavy",
     "from": ["VHHH", "WSSS", "RJAA"], "to": ["RPLL", "RPVM", "VVDN", "RCTP", "RPMD"],
     "cargo": ["Rice, water and emergency shelter kits", "Medical supplies and water purification tablets", "Generators and tarpaulins"],
     "load": (0.6, 0.9), "titles": ["Typhoon relief for {dc}", "After the typhoon: supplies to {dc}"],
     "briefs": ["A typhoon has hit near {dc}, flooding low-lying districts. {oc} has gathered {cargo} for the relief effort. "
                "Expect gusty crosswinds and showers lingering on arrival."]},
    {"key": "monsoon", "category": "Humanitarian", "priority": "High", "months": [6, 7, 8, 9], "weight": 2, "size": "heavy",
     "from": ["OMDW", "OTHH", "OMDB"], "to": ["VABB", "VECC", "VGHS", "OPKC", "OPLA", "VEGT"],
     "cargo": ["Water purification units and oral rehydration salts", "Emergency food rations and shelter kits", "Boats, pumps and medical supplies"],
     "load": (0.55, 0.85), "titles": ["Monsoon flood relief for {dc}", "Flood response: {cargo_short} to {dc}"],
     "briefs": ["Monsoon flooding around {dc} has displaced thousands. Agencies in the Gulf have consolidated {cargo} at {oc}. "
                "Expect heavy showers, low cloud and wet runways; check the TAF closely."]},
    {"key": "earthquake", "category": "Humanitarian", "priority": "Critical", "months": None, "weight": 1, "size": "heavy",
     "from": ["LIMC", "OMDW", "KMIA", "LTFM"], "to": ["LTAC", "VNKT", "MGGT", "SEQM", "MMMX", "SCEL", "SPJC"],
     "cargo": ["Search and rescue equipment and field hospital kits", "Tents, blankets and water", "Medical supplies and generators"],
     "load": (0.5, 0.85), "titles": ["Earthquake response: {dc}", "Search and rescue support to {dc}"],
     "briefs": ["A strong earthquake has struck near {dc}. Rescue teams need {cargo} within the first days. "
                "The airport is open but the terminal is damaged; expect handling delays and a cramped ramp."]},
    {"key": "wildfire_north", "category": "Humanitarian", "priority": "High", "months": [6, 7, 8, 9], "weight": 2, "size": "medium",
     "from": ["KCVG", "LIMC", "EDDP", "CYYZ"], "to": ["LGAV", "LPPT", "CYVR", "KSMF", "LEMD", "KBOI"],
     "cargo": ["Fire retardant concentrate and pump equipment", "Firefighting hoses, pumps and protective gear"],
     "load": (0.5, 0.85), "titles": ["Wildfire support for {dc}", "Firefighting equipment to {dc}"],
     "briefs": ["Wildfires are burning near {dc} and crews are running short of {cargo}. Expect smoke haze, reduced visibility and gusty winds on approach."]},
    {"key": "wildfire_south", "category": "Humanitarian", "priority": "High", "months": [12, 1, 2], "weight": 2, "size": "medium",
     "from": ["WSSS", "NZAA", "YPPH"], "to": ["YSSY", "YMML", "YBBN", "YPAD"],
     "cargo": ["Fire retardant concentrate and pump equipment", "Firefighting hoses, pumps and protective gear"],
     "load": (0.5, 0.85), "titles": ["Bushfire support for {dc}"],
     "briefs": ["Bushfires near {dc} have stretched local supplies. Fly in {cargo}; expect smoke, high temperatures and density altitude to watch on departure."]},
    {"key": "food_aid", "category": "Humanitarian", "priority": "High", "months": None, "weight": 1, "size": "heavy",
     "from": ["OMDW", "HKJK", "LIMC"], "to": ["HAAB", "FTTJ", "GQNO", "HKJK", "FMMI", "HUEN"],
     "cargo": ["Fortified food rations and therapeutic food", "Emergency food and water treatment"],
     "load": (0.65, 0.9), "titles": ["Food aid to {dc}", "Nutrition supplies for {dc}"],
     "briefs": ["Aid agencies have a food emergency in the region around {dc}. Fly {cargo} from {oc}. Expect basic ground handling and hot conditions."]},

    # ------------------------------------------------------------------ medical
    {"key": "outbreak", "max_lbs": 55000, "category": "Medical", "priority": "Critical", "months": None, "weight": 2, "size": "medium",
     "from": ["EBBR", "LFPG", "LIMC"], "to": ["FZAA", "FMMI", "DNMM", "HTDA", "GOOY", "HUEN"],
     "cargo": ["Outbreak vaccines in cold-chain containers", "Oral cholera vaccine and rehydration supplies", "Test kits and protective equipment"],
     "load": (0.3, 0.6), "titles": ["Outbreak response: vaccines to {dc}", "Cold chain to {dc}"],
     "briefs": ["Health authorities in {dc} are containing an outbreak and need {cargo}. The containers hold 2 to 8 °C; "
                "keep the ground time short at both ends."]},
    {"key": "vaccines", "max_lbs": 55000, "category": "Medical", "priority": "High", "months": None, "weight": 2, "size": "medium",
     "from": ["EBBR", "LSZH", "LIMC", "KMEM"], "to": ["VIDP", "VGHS", "OPKC", "OMDW", "OEJN", "HECA"],
     "cargo": ["Routine childhood vaccines in temperature-controlled containers", "Insulin and biologics, 2 to 8 °C"],
     "load": (0.3, 0.6), "titles": ["Cold chain: {cargo_short} to {dc}", "Vaccines for {dc}"],
     "briefs": ["A national immunization campaign around {dc} needs {cargo}. Every container is logged; a temperature excursion spoils the shipment."]},
    {"key": "isotopes", "fixed_consignment": True, "max_lbs": 6000, "category": "Medical", "priority": "Critical", "months": None, "weight": 1, "size": "small",
     "from": ["EHAM", "EBBR"], "to": ["LIMC", "EDDF", "LEMD", "EGLL", "LFPG", "LOWW"],
     "cargo": ["Medical isotopes in shielded containers"], "load": (0.1, 0.3),
     "titles": ["Medical isotopes to {dc}", "Half-life run: {oc} to {dc}"],
     "briefs": ["Hospitals in {dc} are waiting for medical isotopes from the reactors near {oc}. They decay by the hour: "
                "every minute of delay is a scan that doesn't happen. Expect radioactive material handling at both ends."]},
    {"key": "plasma", "max_lbs": 70000, "category": "Medical", "priority": "High", "months": None, "weight": 1, "size": "medium",
     "from": ["KCVG", "KMEM", "KIND"], "to": ["EDDF", "LIMC", "EBBR", "LSZH", "LOWW"],
     "cargo": ["Frozen blood plasma for fractionation"], "load": (0.4, 0.7),
     "titles": ["Plasma to {dc}", "Frozen plasma: {oc} to {dc}"],
     "briefs": ["A fractionation plant near {dc} turns plasma into medicines. This load must stay frozen; the dry ice is declared on the NOTOC."]},

    # ------------------------------------------------------------------ perishables and seasonal trade
    {"key": "valentine", "market_driven": True, "category": "Premium", "priority": "High", "months": [1, 2], "weight": 4, "size": "heavy",
     "from": ["SKBO", "SEQM"], "to": ["KMIA"],
     "cargo": ["Fresh-cut roses and carnations", "Roses for Valentine's Day"], "load": (0.75, 0.95),
     "titles": ["Valentine's roses: {oc} to Miami", "Flower season: {oc} to {d}"],
     "briefs": ["It's the busiest flower season of the year: growers around {oc} are cutting roses for Valentine's Day. "
                "The boxes are pre-cooled and must stay cold; Miami customs and agriculture inspection are waiting. Expect a packed ramp."]},
    {"key": "mothers_day", "market_driven": True, "category": "Premium", "priority": "High", "months": [4, 5], "weight": 3, "size": "heavy",
     "from": ["HKJK", "SKBO"], "to": ["EHAM", "KMIA", "EGLL"],
     "cargo": ["Fresh-cut roses and summer flowers"], "load": (0.75, 0.95),
     "titles": ["Mother's Day flowers to {dc}"],
     "briefs": ["Flower demand peaks before Mother's Day. Growers near {oc} have cut roses for the auctions and wholesalers at {dc}. Keep them cold."]},
    {"key": "cherries", "market_driven": True, "category": "Premium", "priority": "High", "months": [12, 1, 2], "weight": 3, "size": "heavy",
     "from": ["SCEL"], "to": ["KLAX", "KMIA", "SBGR"],
     "cargo": ["Chilean cherries for Chinese New Year"], "load": (0.75, 0.95),
     "titles": ["Cherry season: {oc} to {dc}", "Chilean cherries, first leg to {dc}"],
     "briefs": ["Cherries are Chile's star export before Chinese New Year. This first leg takes them from {oc} to {dc} to connect with flights to Asia. "
                "Fresh fruit: keep the hold cool and the transit short."]},
    {"key": "salmon", "market_driven": True, "category": "Express", "priority": "High", "months": None, "weight": 2, "size": "heavy",
     "from": ["ENGM", "ENBR"], "to": ["OMDW", "OTHH", "LIMC", "EDDP", "LTFM"],
     "cargo": ["Fresh Norwegian salmon on ice"], "load": (0.7, 0.95),
     "titles": ["Fresh salmon: {oc} to {dc}", "Norwegian seafood to {dc}"],
     "briefs": ["Salmon harvested yesterday on the Norwegian coast is packed on ice at {oc} for markets around {dc}. It sells by the hour: don't hang about."]},
    {"key": "beaujolais", "market_driven": True, "category": "Premium", "priority": "Standard", "months": [11], "weight": 2, "size": "medium",
     "from": ["LFLL", "LFPG"], "to": ["RJAA", "KJFK", "OMDW", "VHHH"],
     "cargo": ["Beaujolais Nouveau for release day"], "load": (0.5, 0.85),
     "titles": ["Beaujolais Nouveau to {dc}"],
     "briefs": ["The new Beaujolais is released on the third Thursday of November, and importers in {dc} want it on the shelves that morning. "
                "Fragile, high-value cargo: handle with care."]},
    {"key": "lobster", "fixed_consignment": True, "category": "Premium", "priority": "High", "months": [12, 1, 2, 3, 4, 5], "weight": 1, "size": "medium",
     "from": ["CYHZ"], "to": ["LFPG", "EHAM", "EDDF", "LIMC"],
     "cargo": ["Live lobsters in chilled boxes"], "load": (0.5, 0.85),
     "titles": ["Live lobsters: {oc} to {dc}"],
     "briefs": ["Atlantic lobster season. Live animals in chilled boxes for restaurants and markets around {dc}: keep the hold cool and the transit short."]},
    {"key": "kenya_veg", "market_driven": True, "category": "Express", "priority": "Standard", "months": None, "weight": 1, "size": "heavy",
     "from": ["HKJK"], "to": ["EGLL", "EHAM", "EBLG", "EDDF"],
     "cargo": ["Fresh vegetables and avocados"], "load": (0.7, 0.95),
     "titles": ["Fresh produce: Nairobi to {dc}"],
     "briefs": ["Kenyan growers ship green beans, peas and avocados to European supermarkets overnight. The {dc} distribution centers are waiting."]},
    {"key": "asparagus", "market_driven": True, "category": "Express", "priority": "Standard", "months": None, "weight": 1, "size": "heavy",
     "from": ["SPJC"], "to": ["KMIA", "KLAX"],
     "cargo": ["Fresh asparagus and blueberries"], "load": (0.7, 0.95),
     "titles": ["Peruvian produce: Lima to {dc}"],
     "briefs": ["Peru supplies the US with asparagus and blueberries all year. Pre-cooled pallets are ready at {oc}; Miami inspection is booked."]},

    # ------------------------------------------------------------------ industry, heavy lift and time-critical
    {"key": "aog_engine", "fixed_consignment": True, "max_lbs": 45000, "category": "Heavy lift", "priority": "Critical", "months": None, "weight": 2, "size": "heavy",
     "from": ["KCVG", "LIMC", "OMDW", "VHHH", "KMIA", "PANC"], "to": ANY,
     "cargo": ["A replacement engine on its transport stand", "A spare engine and tooling for an AOG airliner"], "load": (0.25, 0.5),
     "titles": ["AOG: replacement engine to {dc}", "Engine change: {oc} to {dc}"],
     "briefs": ["An airliner is grounded at {dc} with an engine failure: aircraft on ground. The spare engine and its stand are waiting at {oc}. "
                "Every hour on the ground costs the operator dearly. The engine is outsized: main deck only."]},
    {"key": "semiconductor", "fixed_consignment": True, "max_lbs": 60000, "category": "Express", "priority": "Critical", "months": None, "weight": 2, "size": "medium",
     "from": ["RCTP", "RKSI", "WSSS"], "to": ["WMKP", "VTBS", "RJAA", "RCTP", "ZSPD"],
     "cargo": ["Wafer-fab tooling and spare parts", "Semiconductor production equipment"], "load": (0.4, 0.75),
     "titles": ["Chip line down: tooling to {dc}", "Wafer-fab parts: {oc} to {dc}"],
     "briefs": ["A chip plant near {dc} has a production line stopped for want of {cargo}. Precision equipment: smooth handling, no hard landing."]},
    {"key": "automotive", "category": "Express", "priority": "High", "months": None, "weight": 2, "size": "medium",
     "from": ["EDDP", "EDDF", "LIMC", "KCVG"], "to": ["LTFM", "LHBP", "LKPR", "EPWA", "MMQT", "MMMY", "KDTW"],
     "cargo": ["Just-in-time automotive parts", "Engine control units and wiring harnesses"], "load": (0.5, 0.85),
     "titles": ["Line-side parts to {dc}", "Automotive just-in-time: {oc} to {dc}"],
     "briefs": ["A car plant near {dc} runs on just-in-time parts and its stock is down to hours. If these {cargo_low} don't arrive, the line stops."]},
    {"key": "satellite", "fixed_consignment": True, "max_lbs": 55000, "category": "Heavy lift", "priority": "Critical", "months": None, "weight": 1, "size": "heavy",
     "from": ["LFBO", "KLAX", "EDDM"], "to": ["SOCA", "KMLB"],
     "cargo": ["A communications satellite in its climate-controlled container"], "load": (0.3, 0.55),
     "titles": ["Satellite to the launch site: {dc}", "Launch campaign: {oc} to {dc}"],
     "briefs": ["A satellite is going to the launch site near {dc}. The container is temperature and humidity controlled and fitted with shock sensors: "
                "the gentlest landing you can make."]},
    {"key": "oil_gas", "fixed_consignment": True, "category": "Heavy lift", "priority": "High", "months": None, "weight": 1, "size": "heavy",
     "from": ["KIAH", "EGPD", "OMAA"], "to": ["OMAA", "SBGL", "DNPO", "EGPD", "OTHH", "UATG"],
     "cargo": ["Wellhead and drilling equipment", "Replacement pumps and spares for an offshore platform"], "load": (0.6, 0.9),
     "titles": ["Oilfield equipment to {dc}", "Heavy lift: {oc} to {dc}"],
     "briefs": ["A production platform supplied from {dc} is shut in until {cargo_low} arrives. Heavy, dense pieces: check the floor loading and the load sheet carefully."]},
    {"key": "power", "fixed_consignment": True, "category": "Heavy lift", "priority": "High", "months": None, "weight": 1, "size": "heavy",
     "from": ["EDDP", "LIMC", "KCVG"], "to": ["OMAA", "OEJN", "HECA", "LTFM", "MMMX"],
     "cargo": ["A power transformer core for a desalination plant", "Turbine components for a power station"], "load": (0.6, 0.9),
     "titles": ["Power plant parts to {dc}"],
     "briefs": ["A power station near {dc} is waiting on {cargo_low}. A single heavy piece: the loadmaster will brief the restraint and the floor loading."]},
    {"key": "antarctic", "category": "Heavy lift", "priority": "High", "months": [9, 10, 11, 12, 1], "weight": 2, "size": "heavy",
     "from": ["YSSY", "YMML", "NZAA"], "to": ["NZCH"],
     "cargo": ["Antarctic program supplies and science equipment"], "load": (0.6, 0.9),
     "titles": ["Antarctic season: supplies to Christchurch"],
     "briefs": ["Christchurch is the gateway to the Antarctic research stations. This season's science equipment and supplies are staged there for the ice flights."]},
    {"key": "motorsport", "fixed_consignment": True, "category": "Premium", "priority": "High", "months": [3, 4, 5, 6, 7, 8, 9, 10, 11], "weight": 2, "size": "heavy",
     "from": ["OBBI", "OEJN", "YMML", "RJGG", "ZSPD", "CYUL", "KMIA", "KAUS", "MMMX", "SBGR", "KLAS", "OTHH", "OMAA"],
     "to": ["OBBI", "OEJN", "YMML", "RJGG", "ZSPD", "CYUL", "KMIA", "KAUS", "MMMX", "SBGR", "KLAS", "OTHH", "OMAA"],
     "cargo": ["Formula 1 race cars, pit wall and garage freight", "A Grand Prix team's cars, pit gear and paddock freight"], "load": (0.35, 0.6),
     "titles": ["Race flyaway: {oc} to {dc}", "Grand Prix freight: {oc} to {dc}", "Back-to-back: team move to {dc}"],
     "briefs": ["Scuderia Ferrari races at {dc} next weekend, straight off the round at {oc}. Their two cars, pit wall and garage have to clear customs and be built before the cars are unloaded. Outsized and high value: main deck only, careful restraint, no hard landing.",
                "McLaren's flyaway freight moves from {oc} to {dc} for the next Grand Prix. Cars, tyres and paddock equipment on a tight back-to-back turnaround, the garage goes up before the cars arrive.",
                "Red Bull Racing's team move: cars, pit wall and hospitality from {oc} to {dc}. A back-to-back weekend leaves no slack, so the freight has to be on the ground on schedule.",
                "Mercedes-AMG Petronas is on a flyaway round at {dc}, their cars and garage flying in from {oc}. Irreplaceable outsized pieces: gentle handling and a smooth landing."]},

    # ------------------------------------------------------------------ premium and special
    {"key": "racehorses", "fixed_consignment": True, "max_lbs": 40000, "category": "Premium", "priority": "High", "months": [2, 3, 5, 6, 10, 11], "weight": 1, "size": "heavy",
     "from": ["EIDW", "EGLL", "KJFK", "OMDW"], "to": ["OMDB", "EGLL", "KJFK", "EIDW"],
     "cargo": ["Thoroughbred racehorses in jet stalls, with grooms"], "load": (0.3, 0.5),
     "titles": ["Racehorses to {dc}", "Equine charter: {oc} to {dc}"],
     "briefs": ["Thoroughbreds heading to a big race meeting near {dc}, traveling in jet stalls with their grooms. Smooth climbs and descents, "
                "gentle braking, and a careful eye on the hold temperature."]},
    {"key": "supercars", "fixed_consignment": True, "max_lbs": 55000, "category": "Premium", "priority": "Standard", "months": None, "weight": 1, "size": "heavy",
     "from": ["LIPE", "LIMC", "EDDS"], "to": ["OMDW", "KJFK", "KLAX", "VHHH"],
     "cargo": ["Show cars for an international motor show"], "load": (0.4, 0.7),
     "titles": ["Motor show cars to {dc}"],
     "briefs": ["Hand-built show cars for a motor show near {dc}. They're irreplaceable: gentle handling, no hard landing."]},
    {"key": "art", "fixed_consignment": True, "max_lbs": 25000, "category": "Premium", "priority": "High", "months": None, "weight": 1, "size": "medium",
     "from": ["LIRF", "LFPG", "EGLL", "EHAM"], "to": ["KJFK", "OMDW", "VHHH", "RJAA"],
     "cargo": ["Paintings and sculpture in climate-controlled crates, with a courier"], "load": (0.2, 0.4),
     "titles": ["Exhibition loan to {dc}", "Fine art: {oc} to {dc}"],
     "briefs": ["A museum loan for an exhibition in {dc}, traveling with the lender's courier. Climate-controlled crates: no rough handling, no hard landing."]},

    # ------------------------------------------------------------------ express and mail
    {"key": "ecommerce_peak", "market_driven": True, "category": "Express", "priority": "High", "months": [11, 12], "weight": 3, "size": "heavy",
     "from": ["VHHH", "ZGGG", "KCVG", "EDDP"], "to": ANY,
     "cargo": ["Peak-season e-commerce parcels", "Online orders for the holiday rush"], "load": (0.75, 0.95),
     "titles": ["Peak season: parcels to {dc}", "Holiday rush: {oc} to {dc}"],
     "briefs": ["The holiday parcel peak is on and the sort at {oc} is overflowing. Get these {cargo_low} to {dc} for next-day delivery."]},
    {"key": "mail", "market_driven": True, "category": "Express", "priority": "Standard", "months": None, "weight": 2, "size": "medium",
     "from": ANY, "to": ANY,
     "cargo": ["Mail and express documents", "Express parcels and mail"], "load": (0.5, 0.85),
     "titles": ["Mail backlog: {oc} to {dc}", "Express run to {dc}"],
     "briefs": ["Yesterday's weather left a backlog of {cargo_low} at {oc}. Clear it to {dc} before the morning sort."]},
    {"key": "pharma", "market_driven": True, "max_lbs": 60000, "category": "Medical", "priority": "High", "months": None, "weight": 2, "size": "medium",
     "from": ANY, "to": ANY,
     "cargo": ["Temperature-controlled pharmaceuticals", "Clinical trial supplies, 2 to 8 °C"], "load": (0.3, 0.65),
     "titles": ["Cold chain: {oc} to {dc}", "Pharma consignment to {dc}"],
     "briefs": ["A pharmaceutical consignment for distributors around {dc}. Temperature-controlled containers: keep ground time short and the hold cool."]},
    {"key": "aog_parts", "fixed_consignment": True, "max_lbs": 15000, "category": "Express", "priority": "Critical", "months": None, "weight": 2, "size": "small",
     "from": ANY, "to": ANY,
     "cargo": ["Aircraft spare parts for an AOG repair", "A landing gear actuator and avionics for an AOG airliner"], "load": (0.15, 0.4),
     "titles": ["AOG parts to {dc}", "Aircraft on ground: parts to {dc}"],
     "briefs": ["An airliner is stuck at {dc} waiting for {cargo_low}. The engineers are standing by: every hour counts."]},
    # ------------------------------------------------------------------ challenging airports
    # Each pairs nearby origins with airports that test the pilot: altitude, terrain, short or gravel strips, polar weather,
    # remote islands with no alternate. The airport's own note (CHALLENGES below) goes into the briefing and the dossier.
    {"key": "challenge_andes", "challenge": True, "category": "Challenge", "priority": "High", "months": None, "weight": 2, "size": "small",
     "from": ["SPJC", "SLVR", "SCEL", "SKBO", "SEGU"], "to": ["SLLP", "SPZO", "SEQM"],
     "cargo": ["Medical supplies and mining spares", "Hotel and tourism supplies", "Generators and water treatment equipment", "Fresh produce and mail"],
     "load": (0.35, 0.7), "titles": ["High and hot: {cargo_short} to {dc}", "Into the Andes: {oc} to {dc}"],
     "briefs": ["{Cargo} for {dc}. {challenge} Plan the weights with care: the load is light for a reason."]},
    {"key": "challenge_himalaya", "challenge": True, "category": "Challenge", "priority": "High", "months": None, "weight": 2, "size": "small",
     "from": ["VIDP", "VECC", "VNKT", "ZUUU", "VABB"], "to": ["VNKT", "VQPR", "VILH", "ZULS"],
     "cargo": ["Relief stock and medical supplies", "Mountaineering expedition freight", "Building materials and solar panels", "Food, mail and spares"],
     "load": (0.3, 0.65), "titles": ["Himalayan supply run to {dc}", "Mountain approach: {oc} to {dc}"],
     "briefs": ["{Cargo} for {dc}. {challenge} Brief the missed approach and the escape route before you go."]},
    {"key": "challenge_alpine", "challenge": True, "category": "Challenge", "priority": "Standard", "months": None, "weight": 2, "size": "small",
     "from": ["LIMC", "EDDP", "EGSS", "EBLG", "LEMD", "LPPT"], "to": ["LOWI", "LXGB", "LPMA", "LSGS"],
     "cargo": ["Express parcels and mail", "Hotel and resort supplies", "Pharmaceuticals and medical stock", "Retail goods"],
     "load": (0.4, 0.75), "titles": ["Tricky approach: {cargo_short} to {dc}", "{dc}: one for the logbook"],
     "briefs": ["{Cargo} for {dc}. {challenge}"]},
    {"key": "challenge_rockies", "challenge": True, "category": "Challenge", "priority": "Standard", "months": None, "weight": 1, "size": "small",
     "from": ["KDEN", "KSLC", "KCVG", "KDFW", "KPHX"], "to": ["KASE", "KEGE", "KJAC"],
     "cargo": ["Resort supplies and fresh food", "Ski-season express parcels", "Hospital supplies and spares"],
     "load": (0.4, 0.75), "titles": ["Mountain resort run to {dc}", "Into the Rockies: {oc} to {dc}"],
     "briefs": ["{Cargo} for {dc}. {challenge}"]},
    {"key": "challenge_alaska", "challenge": True, "category": "Challenge", "priority": "High", "months": None, "weight": 2, "size": "small",
     "from": ["PANC", "PAFA"], "to": ["PABR", "PASC", "PAOT", "PADQ", "PAJN", "PAKT", "PAOM", "PABE"],
     "cargo": ["Village resupply: food, fuel parts and mail", "Oil-field spares and camp supplies", "Medical supplies for the clinic", "Building materials"],
     "load": (0.45, 0.8), "titles": ["Bush run to {dc}", "Alaska: {cargo_short} to {dc}"],
     "briefs": ["{Cargo} for {dc}. {challenge} There are no roads in: if you don't bring it, nobody does."]},
    {"key": "challenge_arctic", "challenge": True, "category": "Challenge", "priority": "High", "months": None, "weight": 2, "size": "small",
     "from": ["CYUL", "CYFB", "CYEG", "BIKF", "EKCH", "ENTC", "ENGM"], "to": ["CYRB", "CYFB", "BGGH", "BGSF", "ENSB", "CYZF"],
     "cargo": ["Research station supplies", "Arctic community resupply", "Fuel spares, food and mail", "Scientific instruments and cold-weather gear"],
     "load": (0.45, 0.8), "titles": ["High Arctic: supplies to {dc}", "North of 60: {oc} to {dc}"],
     "briefs": ["{Cargo} for {dc}. {challenge}"]},
    {"key": "challenge_islands", "challenge": True, "category": "Challenge", "priority": "Standard", "months": None, "weight": 2, "size": "medium",
     "from": ["KMIA", "TJSJ", "SCEL", "SEGU", "NZAA", "YBBN", "NTAA"], "to": ["TNCM", "SCIP", "SEGS", "NZQN", "AYMH", "NTGJ"],
     "cargo": ["Island resupply", "Resort and hotel supplies", "Fuel spares, food and mail", "Medical supplies"],
     "load": (0.4, 0.75), "titles": ["Remote runway: {cargo_short} to {dc}", "{dc}: island run"],
     "briefs": ["{Cargo} for {dc}. {challenge}"]},

    # ------------------------------------------------------------------ special cargo: handling the pilot has to plan for
    {"key": "dg_batteries", "market_driven": True, "category": "Special cargo", "priority": "Standard", "months": None, "weight": 2, "size": "heavy",
     "from": ["VHHH", "ZGSZ", "RKSI", "RCTP", "ZSPD"], "to": ["PANC", "KCVG", "EDDP", "LIMC", "OMDW", "KLAX"],
     "cargo": ["Lithium-ion batteries (UN3480, Class 9)", "Battery packs for electric vehicles (UN3480, Class 9)", "Power banks and spare cells (UN3480/UN3090)"],
     "load": (0.5, 0.85), "titles": ["Dangerous goods: batteries to {dc}", "Class 9 freight: {oc} to {dc}"],
     "handling": {"label": "Dangerous goods · Cargo aircraft only",
                  "notes": ["Lithium batteries are Cargo Aircraft Only: check the NOTOC before you sign for the load.",
                            "Know where the DG positions are and brief the fire drill: a battery fire can reignite.",
                            "Plan an en-route diversion field you could reach quickly."]},
     "briefs": ["{Cargo} for distributors around {dc}. Dangerous goods: the NOTOC lists every package and its position."]},
    {"key": "dg_chemicals", "market_driven": True, "category": "Special cargo", "priority": "Standard", "months": None, "weight": 1, "size": "medium",
     "from": ["KIAH", "EHAM", "EDDF", "OMDW"], "to": ["OERK", "OTHH", "SBGR", "DNMM", "ORER", "SYCJ"],
     "cargo": ["Oil-field chemicals (Class 8 corrosives)", "Industrial gases in cylinders (Class 2.2)", "Paints and resins (Class 3 flammable liquids)"],
     "load": (0.35, 0.7), "titles": ["Hazmat consignment to {dc}", "Dangerous goods: {oc} to {dc}"],
     "handling": {"label": "Dangerous goods",
                  "notes": ["Check the NOTOC: class, quantity and position of every dangerous-goods package.",
                            "No smoking, no naked flames near the hold, and report any leak or smell at once.",
                            "Ground crew need the NOTOC on arrival before they open the doors."]},
     "briefs": ["{Cargo} for industry around {dc}. It travels as declared dangerous goods, so the paperwork matters as much as the flying."]},
    {"key": "live_cattle", "fixed_consignment": True, "category": "Special cargo", "priority": "High", "months": None, "weight": 1, "size": "heavy",
     "from": ["YMML", "NZCH", "KORD", "EINN", "LIMC"], "to": ["ZBAA", "OPKC", "OERK", "VTBS", "LTFM"],
     "cargo": ["Pregnant dairy heifers in livestock pens", "Breeding cattle with stockmen aboard", "Breeding sheep and goats"],
     "load": (0.45, 0.7), "titles": ["Livestock flight to {dc}", "Breeding stock: {oc} to {dc}"],
     "handling": {"label": "Live animals",
                  "notes": ["Keep the hold ventilated and between 10 and 20 °C: animals give off a lot of heat.",
                            "Gentle climbs, descents and braking. Stockmen ride along and may ask you to adjust the temperature.",
                            "Plan the shortest sensible ground time; animals can't wait on a hot ramp."]},
     "briefs": ["{Cargo} for a farming program near {dc}. Livestock flights are flown gently and kept cool."]},
    {"key": "zoo_transfer", "fixed_consignment": True, "max_lbs": 30000, "category": "Special cargo", "priority": "High", "months": None, "weight": 1, "size": "medium",
     "from": ["FAOR", "HKJK", "EHAM", "KMIA", "YSSY"], "to": ["LIMC", "EGSS", "KCVG", "ZSPD", "OMDW", "WSSS"],
     "cargo": ["A rhino in a reinforced crate", "Zoo animals for a breeding program", "Endangered tortoises and birds"],
     "load": (0.1, 0.3), "titles": ["Zoo transfer to {dc}", "Conservation flight: {oc} to {dc}"],
     "handling": {"label": "Live animals · Keepers aboard",
                  "notes": ["Keepers fly with the animals. Keep the cabin and hold calm: smooth inputs, no steep turns.",
                            "Hold temperature as briefed, and keep the engines quiet on the ramp where you can.",
                            "Expect a vet to meet the aircraft on arrival."]},
     "briefs": ["{Cargo}, traveling with their keepers to a conservation center near {dc}. A stressed animal is a sick animal: fly it as smoothly as you can."]},
    {"key": "valuables", "fixed_consignment": True, "max_lbs": 20000, "category": "Special cargo", "priority": "High", "months": None, "weight": 1, "size": "small",
     "from": ["LSZH", "EGLL", "OMDW", "FAOR", "KJFK"], "to": ["VHHH", "WSSS", "OMDW", "LSZH", "VABB", "EGLL"],
     "cargo": ["Gold bullion", "Banknotes from the printer", "Cut diamonds and jewelry", "Precious metals"],
     "load": (0.05, 0.2), "titles": ["Secure consignment to {dc}", "Valuables: {oc} to {dc}"],
     "handling": {"label": "Valuable cargo · Secure handling",
                  "notes": ["Armed security meet the aircraft. Park where you're told and keep the doors shut until they're in place.",
                            "Don't discuss the load on frequency: it's 'valuable cargo' on the radio, nothing more.",
                            "No diversion without telling the company: security has to follow you."]},
     "briefs": ["{Cargo}, consigned to a client in {dc}. The load is small and worth more than the aircraft."]},
    {"key": "outsize", "fixed_consignment": True, "category": "Special cargo", "priority": "Standard", "months": None, "weight": 1, "size": "heavy",
     "from": ["KIAH", "LIMC", "EDDF", "PANC", "YPPH"], "to": ["SCEL", "FAOR", "YPPH", "OERK", "SBGR", "CYEG"],
     "cargo": ["Giant mining-truck tires", "A helicopter with its rotor blades removed", "Drilling equipment on oversize pallets", "Industrial turbine sections"],
     "load": (0.55, 0.85), "titles": ["Outsize load to {dc}", "Heavy and awkward: {cargo_short} to {dc}"],
     "handling": {"label": "Outsize cargo",
                  "notes": ["Check the center of gravity on the load sheet: one big piece moves the CG more than you'd think.",
                            "The loadmaster will brief the restraint. Avoid hard braking and abrupt pitch changes.",
                            "Main-deck pieces only: the loaders need the nose or side cargo door."]},
     "briefs": ["{Cargo} for a project near {dc}. It's one of those loads that takes longer to tie down than to fly."]},
    {"key": "tour_gear", "fixed_consignment": True, "category": "Special cargo", "priority": "High", "months": None, "weight": 1, "size": "heavy",
     "from": ["EGSS", "KLAX", "KJFK", "LIMC", "YSSY"], "to": ["SBGR", "MMMX", "RJAA", "LEMD", "SAEZ", "EDDF"],
     "cargo": ["A stadium tour's stage, lighting and sound rig", "Touring motorsport freight and spare engines", "Broadcast equipment for a world sporting event"],
     "load": (0.6, 0.9), "titles": ["Tour freight to {dc}", "The show must go on: {oc} to {dc}"],
     "handling": {"label": "Time-critical charter",
                  "notes": ["The show date is fixed: a late arrival means a canceled event. Plan fuel so you don't have to stop.",
                            "Road cases are heavy and fragile: gentle landing, please.",
                            "The load-in crew meets the aircraft; tell the company your on-block time."]},
     "briefs": ["{Cargo} for the next date in {dc}. The crew needs it on the ramp before the trucks leave."]},

    # ------------------------------------------------------------------ ferry and positioning: no cargo
    {"key": "ferry_mro", "ferry": True, "category": "Ferry", "priority": "Standard", "months": None, "weight": 2, "size": "medium",
     "from": ANY, "to": ["ZSAM", "EINN", "LFLX", "KGYR", "KMHV", "LETL", "VHHH"],
     "cargo": ["Ferry flight (no cargo)"], "load": (0, 0),
     "titles": ["Ferry to heavy maintenance at {dc}", "Positioning for a C-check: {oc} to {dc}"],
     "briefs": ["The aircraft is due a heavy check, and the hangar at {dc} has a slot. Fly it in empty. Without cargo it's light: "
                "expect a quick climb and a long float if you carry too much speed into the flare."]},
    {"key": "ferry_paint", "ferry": True, "category": "Ferry", "priority": "Standard", "months": None, "weight": 1, "size": "medium",
     "from": ["EINN", "LFBT", "KMHV", "EGNX", "LETL"], "to": ["KCVG", "LIMC", "KMIA", "OMDW", "VHHH", "PANC"],
     "cargo": ["Ferry flight (no cargo)"], "load": (0, 0),
     "titles": ["Fresh from the paint shop: {oc} to {dc}", "New PAC colors: ferry to {dc}"],
     "briefs": ["The aircraft has just been repainted in PAC red at {oc}. Bring it home to {dc} for its first revenue flight. "
                "Light and empty: watch the speed on the way down."]},
    {"key": "ferry_delivery", "ferry": True, "category": "Ferry", "priority": "High", "months": None, "weight": 1, "size": "heavy",
     "types": ["B77F", "B763F"],
     "from": ["KPAE", "KBFI"], "to": ["KCVG", "PANC", "LIMC", "KMIA", "VHHH", "OMDW"],
     "cargo": ["Delivery flight: spares kit and flyaway parts only"], "load": (0, 0),
     "titles": ["Delivery flight: new freighter to {dc}", "Factory fresh: {oc} to {dc}"],
     "briefs": ["A new freighter is ready at the factory field. Take delivery and fly it to {dc}. "
                "Only the flyaway kit is aboard, so it's very light; check the take-off speeds and trim carefully."]},
    {"key": "ferry_storage", "ferry": True, "category": "Ferry", "priority": "Standard", "months": None, "weight": 1, "size": "medium",
     "types": ["B722F", "B732F", "B742F", "A306F", "B733F", "MD11F"],
     "from": ["KCVG", "KMIA", "PANC", "KDFW", "KLAX"], "to": ["KVCV", "KROW", "KMZJ"],
     "cargo": ["Ferry flight (no cargo)"], "load": (0, 0),
     "titles": ["To the desert: ferry to {dc}", "Seasonal storage at {dc}"],
     "briefs": ["Demand is down for the season, so this airframe is going into storage at {dc} where the dry air keeps the corrosion away. "
                "One last empty flight before it's wrapped up."]},
    {"key": "positioning", "ferry": True, "category": "Ferry", "priority": "Standard", "months": None, "weight": 2, "size": "medium",
     "from": ["KCVG", "LIMC", "KMIA", "OMDW", "VHHH", "PANC"], "to": ANY,
     "cargo": ["Positioning flight (no cargo)"], "load": (0, 0),
     "titles": ["Positioning for a charter: {oc} to {dc}", "Empty leg to {dc}"],
     "briefs": ["A charter customer has a load waiting at {dc} tomorrow. Position the aircraft there empty so it's ready for the morning."]},

    # ------------------------------------------------------------------ added November 2026: more trades, regions and kinds of work
    # seasonal trade
    {"key": "durian", "market_driven": True, "category": "Premium", "priority": "High", "months": [6, 7, 8], "weight": 2, "size": "heavy",
     "from": ["WMKK", "VTBS"], "to": ["ZGGG", "ZSPD", "VHHH", "ZHCC"],
     "cargo": ["Fresh durian and mangosteen in ventilated crates", "Premium tropical fruit for the Chinese market"], "load": (0.65, 0.9),
     "titles": ["Durian season: {oc} to {dc}", "Fruit rush to {dc}"],
     "briefs": ["Durian season is at its peak and Chinese importers will pay a premium for fruit that arrives within a day of picking. "
                "{Cargo} for {dc}. The hold stays ventilated and cool, and the smell is famous: the loaders will thank you for a quick turn."]},
    {"key": "mango", "market_driven": True, "category": "Premium", "priority": "High", "months": [4, 5, 6, 7], "weight": 2, "size": "heavy",
     "from": ["VABB", "OPKC", "OPLA", "VOMM"], "to": ["OMDB", "EGLL", "OEJN", "OTHH", "EHAM"],
     "cargo": ["Alphonso and Sindhri mangoes in cool containers", "Fresh mangoes for the export season"], "load": (0.6, 0.9),
     "titles": ["Mango season: {oc} to {dc}", "Fresh mangoes for {dc}"],
     "briefs": ["The mango export season is short and the best fruit goes by air. {Cargo} from {oc} for markets in {dc}, cleared through "
                "plant-health inspection before loading. Keep the ground time short: they ripen in the heat."]},
    {"key": "tuna", "market_driven": True, "max_lbs": 50000, "category": "Premium", "priority": "High", "months": None, "weight": 1, "size": "heavy",
     "from": ["PGUM", "PTRO", "NFFN", "WADD"], "to": ["RJAA", "RJTT", "RKSI"],
     "cargo": ["Fresh yellowfin and bigeye tuna on ice for the sashimi market", "Whole fresh tuna in insulated boxes"], "load": (0.35, 0.65),
     "titles": ["Sashimi-grade tuna to {dc}", "Tuna run: {oc} to {dc}"],
     "briefs": ["{Cargo}. Each fish is graded and sold within hours of landing at {dc}, so the price depends on how fresh it arrives. "
                "Ice and fresh fish are declared on the manifest; keep the hold cold."]},
    {"key": "king_crab", "fixed_consignment": True, "category": "Premium", "priority": "High", "months": [10, 11, 12, 1], "weight": 2, "size": "heavy",
     "from": ["PANC", "PADQ"], "to": ["RJAA", "RKSI", "VHHH", "ZSPD"],
     "cargo": ["Live king crab in chilled, oxygenated tanks", "Snow crab and king crab on ice"], "load": (0.45, 0.8),
     "titles": ["King crab season: {oc} to {dc}", "Bering Sea crab to {dc}"],
     "briefs": ["The Bering Sea crab season has opened and Asian buyers want it live. {Cargo} for {dc}. "
                "Cold, short days in Alaska: de-ice before departure and watch the crosswind."]},
    {"key": "fashion_week", "max_lbs": 30000, "category": "Premium", "priority": "High", "months": [2, 3, 9, 10], "weight": 1, "size": "medium",
     "from": ["LIMC", "LFPG", "EGLL"], "to": ["KJFK", "LFPG", "LIMC", "EGLL", "OMDB"],
     "cargo": ["Designer collections on hanging rails", "Runway collections, accessories and show sets"], "load": (0.2, 0.45),
     "titles": ["Fashion week: {oc} to {dc}", "Runway collections to {dc}"],
     "briefs": ["Fashion week is on and the show in {dc} can't open without this season's collections. {Cargo}, hand-carried to the "
                "aircraft by the brand's couriers. Every piece is one of a kind."]},
    {"key": "singles_day", "market_driven": True, "category": "Express", "priority": "High", "months": [10, 11], "weight": 3, "size": "heavy",
     "from": ["ZGSZ", "ZGGG", "ZHCC", "ZSPD"], "to": ["EBLG", "EDDP", "LIMC", "OMDW", "KCVG", "SBKP"],
     "cargo": ["Cross-border e-commerce parcels", "Online orders for the November shopping festival"], "load": (0.75, 0.95),
     "titles": ["11.11 shopping festival: {oc} to {dc}", "E-commerce surge to {dc}"],
     "briefs": ["November 11th is the world's biggest online shopping day and the parcels are leaving China by the planeload. "
                "{Cargo} for the sort center at {dc}. Volumetric freight: the hold fills before it gets heavy."]},
    {"key": "phone_launch", "max_lbs": 70000, "category": "Express", "priority": "Critical", "months": [9, 10], "weight": 2, "size": "heavy",
     "from": ["ZHCC", "ZGSZ", "RCTP"], "to": ["KCVG", "KLAX", "EDDP", "OMDW", "KJFK", "EGLL"],
     "cargo": ["New-model smartphones under embargo", "Launch-day consumer electronics under high security"], "load": (0.5, 0.8),
     "titles": ["Launch day: electronics to {dc}", "Embargoed shipment: {oc} to {dc}"],
     "briefs": ["A new smartphone goes on sale worldwide this week and the stock is flying straight from the factories. {Cargo} for {dc}. "
                "High-value and under embargo: security escorts the pallets on and off, and nobody talks about what's inside."]},
    # industry and logistics
    {"key": "ship_aog", "fixed_consignment": True, "max_lbs": 30000, "category": "Express", "priority": "Critical", "months": None, "weight": 2, "size": "medium",
     "from": ["EHAM", "EDDF", "KCVG", "WSSS", "RKSI"], "to": ["WSSS", "EHRD", "MPTO", "OMDB", "SBGL", "FACT", "ZSPD"],
     "cargo": ["A ship's turbocharger and engine spares", "A replacement propeller-shaft seal kit and tools"], "load": (0.15, 0.4),
     "titles": ["Ship on hold: spares to {dc}", "Marine AOG: {oc} to {dc}"],
     "briefs": ["A container ship is stuck alongside near {dc} with a failed engine part and a berth fee running by the hour. "
                "{Cargo}; a marine engineer meets the aircraft and drives it straight to the quay."]},
    {"key": "data_centre", "max_lbs": 60000, "category": "Express", "priority": "High", "months": None, "weight": 2, "size": "heavy",
     "from": ["RCTP", "ZGSZ", "KSJC", "RKSI"], "to": ["KDFW", "KIAD", "EINN", "ESSA", "WSSS", "OMDB", "KCVG"],
     "cargo": ["AI server racks and GPU modules", "Data-center servers, switches and storage arrays"], "load": (0.4, 0.75),
     "titles": ["Data-center build: {oc} to {dc}", "Server racks to {dc}"],
     "briefs": ["A new data center near {dc} goes live as soon as these racks are installed. {Cargo}: high value and shock-sensitive, "
                "so a smooth flight and the softest landing you can manage."]},
    {"key": "mining_africa", "fixed_consignment": True, "category": "Heavy lift", "priority": "High", "months": None, "weight": 1, "size": "heavy",
     "from": ["FAOR", "OMDW", "EHAM"], "to": ["FLKK", "FZQA", "FBSK", "FYWH", "HTKJ"],
     "cargo": ["Haul-truck tires and drive motors", "Crusher spares and drilling tools for a copper mine"], "load": (0.6, 0.9),
     "titles": ["Mine spares to {dc}", "Mining heavy lift: {oc} to {dc}"],
     "briefs": ["A mine supplied through {dc} has trucks parked for want of {cargo_low}. Dense, awkward pieces: check the floor loading. "
                "Hot afternoons and some high airfields: watch the take-off performance."]},
    {"key": "motorsport_flyaway", "fixed_consignment": True, "max_lbs": 90000, "category": "Premium", "priority": "High", "months": [3, 4, 9, 10, 11, 12], "weight": 1, "size": "heavy",
     "from": ["EGLL", "LIMC", "EDDP"], "to": ["OBBI", "OEJN", "YMML", "WSSS", "KAUS", "MMMX", "SBGR", "KLAS", "OMAA"],
     "cargo": ["Race cars, garage equipment and team spares", "Formula team freight: cars, tools and pit equipment"], "load": (0.55, 0.9),
     "titles": ["Race weekend: team freight to {dc}", "Flyaway race: {oc} to {dc}"],
     "briefs": ["The circus is moving to {dc} for the next race. {Cargo}, palletized the night after the last race and due in the paddock "
                "before the mechanics arrive. Miss the slot and a team starts the weekend without its cars."]},
    # humanitarian and medical
    {"key": "cyclone_indian_ocean", "category": "Humanitarian", "priority": "Critical", "months": [12, 1, 2, 3], "weight": 2, "size": "heavy",
     "from": ["FAOR", "HKJK", "OMDW"], "to": ["FMMI", "FIMP", "FQBR", "FMEE", "FWKI"],
     "cargo": ["Shelter kits, water treatment and food", "Medical supplies and generators", "Tarpaulins, jerrycans and hygiene kits"], "load": (0.6, 0.9),
     "titles": ["Cyclone relief for {dc}", "After the cyclone: supplies to {dc}"],
     "briefs": ["A tropical cyclone has torn through the region around {dc}, flooding towns and cutting roads. {Cargo} staged at {oc}. "
                "Expect showers, gusty winds and a crowded relief ramp on arrival."]},
    {"key": "volcano", "category": "Humanitarian", "priority": "High", "months": None, "weight": 1, "size": "medium",
     "from": ["EHAM", "WSSS", "KMIA", "NZAA"], "to": ["BIKF", "WIII", "MGGT", "WADD", "NVVV"],
     "cargo": ["Respirators, eye protection and water", "Evacuation shelter kits and medical supplies"], "load": (0.45, 0.8),
     "titles": ["Eruption response: supplies to {dc}", "Volcanic ash relief for {dc}"],
     "briefs": ["A volcano near {dc} is erupting and nearby towns are being evacuated. {Cargo} for the response. "
                "Check the volcanic ash advisories before you go and plan a route that stays clear of the plume."]},
    {"key": "mobile_lab", "fixed_consignment": True, "max_lbs": 40000, "category": "Medical", "priority": "Critical", "months": None, "weight": 1, "size": "medium",
     "from": ["EBBR", "LFPG", "KATL"], "to": ["FZAA", "HUEN", "GOBD", "DNKN", "HSSK", "HKJK"],
     "cargo": ["A containerized field laboratory and test reagents", "Outbreak testing equipment and protective gear"], "load": (0.3, 0.6),
     "titles": ["Field laboratory to {dc}", "Outbreak testing: {oc} to {dc}"],
     "briefs": ["Health teams near {dc} need to confirm cases quickly, and the nearest lab is days away. {Cargo}; some reagents are "
                "temperature-controlled and declared on the NOTOC."]},
    # live animals: handling the pilot has to plan for
    {"key": "rhino", "fixed_consignment": True, "max_lbs": 20000, "category": "Special cargo", "priority": "High", "months": [5, 6, 7, 8, 9], "weight": 1, "size": "medium",
     "from": ["FAOR", "FACT"], "to": ["HRYR", "FTTJ", "FWKI", "HUEN"],
     "cargo": ["Rhinos in individual crates for a conservation reintroduction", "Translocated wildlife with veterinary escort"], "load": (0.1, 0.25),
     "titles": ["Conservation flight: rhinos to {dc}", "Wildlife translocation: {oc} to {dc}"],
     "handling": {"label": "Live animals · Vet on board",
                  "notes": ["Sedated animals: keep the cabin and hold temperature steady and avoid long ground holds.",
                            "Smooth climb and descent, gentle braking: the crates are heavy and the animals feel every bump.",
                            "The vet may ask for a change of level: be ready to accommodate."]},
     "briefs": ["{Cargo}, rebuilding a population in a protected reserve near {dc}. Rangers and a vet fly with the crates. "
                "One of the most rewarding flights PAC flies: make it a gentle one."]},
    {"key": "honeybees", "fixed_consignment": True, "max_lbs": 25000, "category": "Special cargo", "priority": "High", "months": [3, 4, 5], "weight": 1, "size": "medium",
     "from": ["CYVR"], "to": ["CYYC", "CYEG", "CYWG", "CYXE", "CYQR"],
     "cargo": ["Package honeybees for spring pollination", "Live queen bees and bee packages in ventilated cartons"], "load": (0.15, 0.35),
     "titles": ["Bees for spring: {oc} to {dc}", "Pollination season: honeybees to {dc}"],
     "handling": {"label": "Live animals · Bees",
                  "notes": ["Bees overheat quickly: keep ground time short and the hold cool, never above about 20 °C.",
                            "No long holds with the packs off on a hot ramp.",
                            "Loaders work in veils at both ends: allow extra time for offload."]},
     "briefs": ["Beekeepers near {dc} lost hives over the winter and need new colonies in time for spring pollination. "
                "{Cargo}, raised through the New Zealand summer, landed overnight at {oc} on the flight from Auckland. "
                "PAC flies the last leg to the prairies before the colonies overheat or run short of feed."]},
    {"key": "day_old_chicks", "fixed_consignment": True, "category": "Special cargo", "priority": "High", "months": None, "weight": 1, "size": "medium",
     "from": ["EHAM", "LFPG", "EDDF"], "to": ["HECA", "OEJN", "OMDW", "HKJK", "DNMM", "OJAI"],
     "cargo": ["Day-old breeder chicks in ventilated boxes", "Hatching eggs and day-old chicks for poultry farms"], "load": (0.3, 0.6),
     "titles": ["Day-old chicks to {dc}", "Live poultry: {oc} to {dc}"],
     "handling": {"label": "Live animals · Temperature critical",
                  "notes": ["Chicks need steady warmth and fresh air: no long ground holds without air conditioning.",
                            "Load last, offload first.", "A smooth flight: boxes are stacked high."]},
     "briefs": ["Breeding stock for poultry farms around {dc}. {Cargo}, hatched yesterday and due at the farms within 72 hours."]},
    # ------------------------------------------------------------------ sports and events: teams, races and tours on the road
    {"key": "football_abroad", "fixed_consignment": True, "max_lbs": 70000, "category": "Sports & events", "priority": "High", "months": [9, 10, 11], "weight": 2, "size": "heavy",
     "from": ["KCVG", "KIND", "KMIA", "KATL", "KJFK", "KDFW", "KMSP", "KDEN", "KSEA", "KBOS", "KORD", "KMCI", "KPHL", "KPIT", "KDTW", "KTPA"],
     "to": ["EGLL", "EGSS", "EDDM", "EDDF", "EDDB", "LEMD", "EIDW", "MMMX", "SBGR"],
     "cargo": ["An American football team's equipment: helmets, pads, sideline gear and medical kit",
               "Team equipment, video gear and training-room supplies for a game abroad"], "load": (0.25, 0.5),
     "teams": {"KBOS": "New England", "KDFW": "Dallas", "KTPA": "Tampa Bay", "KJFK": "New York", "KMSP": "Minnesota"},
     "titles": ["{team}'s football team: equipment to {dcity}", "Game day in {dcity}: {team} football equipment", "American football abroad: {team} to {dcity}"],
     "handling": {"label": "Time-critical sports charter",
                  "notes": ["Game day is fixed: a late arrival means the team plays without its kit. Plan the fuel so you don't need a stop.",
                            "Equipment managers meet the aircraft and want an accurate on-block time from dispatch.",
                            "Road cases and medical gear: smooth flight and a gentle landing."]},
     "briefs": ["{team}'s pro football team is playing a regular-season game in {dcity}, and its equipment flies separately from the players. "
                "{Cargo}: 30 tons of road cases, from helmets to the sideline heaters. The equipment staff need a full day to set up the locker room."]},
    {"key": "basketball_abroad", "fixed_consignment": True, "max_lbs": 25000, "category": "Sports & events", "priority": "High", "months": [10, 11, 12, 1], "weight": 1, "size": "heavy",
     "from": ["KJFK", "KBOS", "KMIA", "KORD", "KLAX", "KSFO", "KDFW", "KATL", "KDEN"], "to": ["LFPG", "EGLL", "MMMX", "OMAA", "EDDB"],
     "cargo": ["A basketball team's equipment, training gear and medical kit", "Team equipment and broadcast kit for a game abroad"], "load": (0.15, 0.35),
     "teams": {"KSFO": "the Bay Area", "KDFW": "Dallas", "KJFK": "New York"},
     "titles": ["{team}'s basketball team: equipment to {dcity}", "Tip-off in {dcity}: {team} team freight"],
     "handling": {"label": "Time-critical sports charter",
                  "notes": ["Game day is fixed: a late arrival means the team plays without its kit. Plan the fuel so you don't need a stop.",
                            "Equipment managers meet the aircraft and want an accurate on-block time from dispatch.",
                            "Road cases and medical gear: smooth flight and a gentle landing."]},
     "briefs": ["{team}'s pro basketball team is playing a regular-season game abroad in {dcity}. {Cargo}, flying ahead of the players so the locker room is ready."]},
    {"key": "baseball_abroad", "fixed_consignment": True, "max_lbs": 35000, "category": "Sports & events", "priority": "High", "months": [3, 4, 6], "weight": 1, "size": "heavy",
     "from": ["KLAX", "KSFO", "KSEA", "KJFK", "KBOS", "KCVG", "KORD"], "to": ["RJTT", "RJAA", "RKSI", "EGLL", "MMMX"],
     "cargo": ["Baseball team equipment: bats, gloves, catcher's gear and training-room supplies", "Team equipment and spare uniforms for a series abroad"],
     "load": (0.2, 0.4), "teams": {"KSFO": "San Francisco", "KJFK": "New York"},
     "titles": ["{team}'s baseball team: series in {dcity}", "Baseball goes overseas: {team} freight to {dcity}"],
     "handling": {"label": "Time-critical sports charter",
                  "notes": ["Game day is fixed: a late arrival means the team plays without its kit. Plan the fuel so you don't need a stop.",
                            "Equipment managers meet the aircraft and want an accurate on-block time from dispatch.",
                            "Road cases and medical gear: smooth flight and a gentle landing."]},
     "briefs": ["{team}'s pro baseball team is opening a series in {dcity}. {Cargo}, plus the clubhouse staff's kit, all on one flight."]},
    {"key": "hockey_abroad", "fixed_consignment": True, "max_lbs": 35000, "category": "Sports & events", "priority": "High", "months": [10, 11, 1, 2, 3], "weight": 1, "size": "heavy",
     "from": ["CYYZ", "CYUL", "CYVR", "KBOS", "KDTW", "KPIT", "KMSP"], "to": ["ESSA", "EFHK", "LKPR", "EDDB", "EGLL"],
     "cargo": ["Ice hockey team equipment: sticks, skates, pads and the skate-sharpening machine", "Hockey team gear and medical kit"],
     "load": (0.15, 0.35), "teams": {"KMSP": "Minnesota"},
     "titles": ["{team}'s hockey team: equipment to {dcity}", "Faceoff in {dcity}: {team} team freight"],
     "handling": {"label": "Time-critical sports charter",
                  "notes": ["Game day is fixed: a late arrival means the team plays without its kit. Plan the fuel so you don't need a stop.",
                            "Equipment managers meet the aircraft and want an accurate on-block time from dispatch.",
                            "Road cases and medical gear: smooth flight and a gentle landing."]},
     "briefs": ["{team}'s pro hockey team is playing regular-season games in {dcity}. {Cargo}; the equipment managers travel with it."]},
    {"key": "soccer_tour", "fixed_consignment": True, "max_lbs": 30000, "category": "Sports & events", "priority": "High", "months": [7, 8], "weight": 2, "size": "heavy",
     "from": ["EGLL", "LEMD", "LEBL", "LIMC", "EDDM", "LFPG"], "to": ["KJFK", "KLAX", "KMIA", "KATL", "WSSS", "RJAA", "VHHH", "YMML", "RKSI"],
     "cargo": ["A European football club's summer-tour kit, training equipment and medical gear", "Club kit, merchandise and recovery equipment for a pre-season tour"],
     "load": (0.2, 0.45), "titles": ["Pre-season tour: a {team} club's kit to {dcity}", "Summer tour: {team} to {dcity}"],
     "handling": {"label": "Time-critical sports charter",
                  "notes": ["Game day is fixed: a late arrival means the team plays without its kit. Plan the fuel so you don't need a stop.",
                            "Equipment managers meet the aircraft and want an accurate on-block time from dispatch.",
                            "Road cases and medical gear: smooth flight and a gentle landing."]},
     "briefs": ["One of {team}'s top football clubs is starting its pre-season tour in {dcity}. {Cargo}: the kit men need it in the stadium before the first open training."]},
    {"key": "nascar_abroad", "fixed_consignment": True, "max_lbs": 120000, "category": "Sports & events", "priority": "High", "months": [5, 6], "weight": 1, "size": "heavy",
     "from": ["KCLT"], "to": ["MMMX"],
     "cargo": ["Stock cars, spare engines and pit equipment for a race abroad", "Race teams' cars, tools and garage equipment"], "load": (0.5, 0.85),
     "titles": ["Stock cars to {dc}", "Race abroad: the field flies from {oc} to {dc}"],
     "handling": {"label": "Race cars · Dangerous goods",
                  "notes": ["Fuel is drained, but batteries and fire suppression bottles are on the NOTOC.",
                            "Each car is strapped to its own pallet: the loadmaster will brief the restraint.",
                            "The race weekend can't move: plan fuel to avoid a stop."]},
     "briefs": ["Stock car teams usually travel by road from the Charlotte shops, but this race is abroad, in {dc}, so the whole field flies. "
                "{Cargo}, loaded the night after the last race."]},
    {"key": "motorbike_flyaway", "fixed_consignment": True, "max_lbs": 110000, "category": "Sports & events", "priority": "High", "months": [2, 3, 4, 9, 10, 11], "weight": 1, "size": "heavy",
     "from": ["LIMC", "LEBL", "LIRF"], "to": ["OTHH", "WMKK", "YMML", "RJAA", "VTUO", "SBGR", "LEVC"],
     "cargo": ["Grand prix motorcycles, spare engines and team garage equipment", "Motorcycle racing freight and hospitality kit"], "load": (0.5, 0.85),
     "titles": ["Bike racing flyaway: {oc} to {dc}", "Grand prix bikes to {dc}"],
     "handling": {"label": "Time-critical sports charter",
                  "notes": ["Game day is fixed: a late arrival means the team plays without its kit. Plan the fuel so you don't need a stop.",
                            "Equipment managers meet the aircraft and want an accurate on-block time from dispatch.",
                            "Road cases and medical gear: smooth flight and a gentle landing."]},
     "briefs": ["Motorcycle grand prix racing goes to {dc} next. {Cargo} for the paddock, due before the teams arrive to build the garages."]},
    {"key": "winter_sports", "fixed_consignment": True, "max_lbs": 25000, "category": "Sports & events", "priority": "High", "months": [11, 12, 1, 2, 3], "weight": 1, "size": "medium",
     "from": ["LSZH", "LOWW", "EDDM", "ENGM", "LIMC"], "to": ["CYVR", "KSLC", "KALB", "RKSI", "ZBAA", "ENGM", "LSZH"],
     "cargo": ["Bobsleds, luge sleds and ski racing equipment", "National ski team equipment, waxing kits and timing gear"], "load": (0.15, 0.35),
     "titles": ["World Cup circuit: sleds and skis to {dc}", "Winter sports freight: {oc} to {dc}"],
     "handling": {"label": "Fragile sports equipment",
                  "notes": ["Bobsleds are long, light and expensive: main deck only, no stacking.",
                            "Cold-weather destination: de-ice before departure and plan for snow on arrival."]},
     "briefs": ["The winter World Cup circuit moves to {dc}. {Cargo} for the national teams, who arrive the day after."]},
    {"key": "showjumping", "fixed_consignment": True, "max_lbs": 45000, "category": "Sports & events", "priority": "High", "months": [1, 2, 3, 4, 10, 11, 12], "weight": 1, "size": "heavy",
     "from": ["EHAM", "EBLG", "LFPG", "EGLL"], "to": ["OMDB", "KMIA", "OERK", "KJFK", "LEMD"],
     "cargo": ["Show-jumping horses in jet stalls, with grooms and a vet", "International show horses and tack"], "load": (0.25, 0.45),
     "titles": ["Show horses to {dc}", "Equestrian tour: {oc} to {dc}"],
     "handling": {"label": "Live animals · Grooms on board",
                  "notes": ["Horses feel every bump: smooth climb and descent, gentle braking.",
                            "Keep the hold temperature steady and avoid long ground holds.",
                            "Grooms may ask for a change of level: be ready to accommodate."]},
     "briefs": ["The international show-jumping tour moves to {dc}. {Cargo}; each horse is worth more than the aircraft's engines."]},
    {"key": "stadium_tour", "fixed_consignment": True, "category": "Sports & events", "priority": "High", "months": None, "weight": 2, "size": "heavy",
     "from": ["KLAX", "EGSS", "KJFK", "EHAM", "YSSY"], "to": ["RJAA", "YSSY", "YMML", "NZAA", "SBGR", "SAEZ", "SCEL", "MMMX", "WSSS", "RKSI", "OMDB", "FAOR"],
     "cargo": ["A stadium tour's stage, video screens, lighting and sound", "Concert production: staging, rigging and backline"], "load": (0.65, 0.95),
     "titles": ["World tour: the show flies to {dc}", "Stadium tour: {oc} to {dc}"],
     "handling": {"label": "Time-critical charter",
                  "notes": ["The show date is fixed and sold out: a late arrival cancels the concert.",
                            "Road cases are dense and fragile: check the floor loading and land gently.",
                            "The production crew meets the aircraft; tell dispatch your on-block time."]},
     "briefs": ["A global stadium tour plays {dc} in three days and the whole production is on this flight. {Cargo}: "
                "the riggers start building the stage the morning after you land."]},

    # one more set of challenging airports
    {"key": "challenge_africa", "challenge": True, "category": "Challenge", "priority": "High", "months": None, "weight": 2, "size": "small",
     "from": ["FAOR", "FACT", "HKJK", "HAAB", "FYWH"], "to": ["FHSH", "HAAB", "FXMM", "FYWH"],
     "cargo": ["Regional resupply: food, medicine and mail", "Mining and construction spares", "Hospital supplies", "Fresh produce and parcels"],
     "load": (0.35, 0.7), "titles": ["Hot and high: {cargo_short} to {dc}", "Africa challenge: {oc} to {dc}"],
     "briefs": ["{Cargo} for {dc}. {challenge}"]},
]

# Grand Prix season: each round's race date (month, day) and the airport serving that circuit, in calendar order.
# The "motorsport" flyaway leg appears in the days right after each race, routing from the circuit that just hosted
# to the next round's circuit, so a pilot can follow the season. Legs beyond a freighter's range simply don't appear.
RACE_CALENDAR = [
    (3, 8, "YMML"),    # Australia (Melbourne)
    (3, 22, "ZSPD"),   # China (Shanghai)
    (4, 5, "RJGG"),    # Japan (Suzuka / Chubu Centrair)
    (4, 19, "OBBI"),   # Bahrain
    (5, 3, "OEJN"),    # Saudi Arabia (Jeddah)
    (5, 17, "KMIA"),   # Miami
    (5, 31, "LEBL"),   # Spain (Barcelona)
    (6, 14, "CYUL"),   # Canada (Montreal)
    (6, 28, "LOWW"),   # Austria (Spielberg / Vienna)
    (7, 5, "EGSS"),    # Britain (Silverstone / London Stansted)
    (7, 26, "LHBP"),   # Hungary (Budapest)
    (8, 2, "EBLG"),    # Belgium (Spa / Liège)
    (8, 30, "EHAM"),   # Netherlands (Zandvoort / Amsterdam)
    (9, 6, "LIMC"),    # Italy (Monza / Milan Malpensa)
    (9, 20, "UBBB"),   # Azerbaijan (Baku)
    (10, 4, "WSSS"),   # Singapore
    (10, 18, "KAUS"),  # United States (Austin / COTA)
    (10, 25, "MMMX"),  # Mexico (Mexico City)
    (11, 8, "SBGR"),   # Brazil (São Paulo / Interlagos)
    (11, 21, "KLAS"),  # Las Vegas
    (11, 28, "OTHH"),  # Qatar (Lusail / Doha)
    (12, 6, "OMAA"),   # Abu Dhabi (Yas Marina)
]

# The airports the challenge missions use and what makes each one hard. Shown in the briefing and in the dossier.
CHALLENGES = {
    "SLLP": ("High altitude", "El Alto sits at 13,355 ft, the highest international airport in the Americas. True airspeeds are high, "
                              "engines make far less thrust and the runway is long for a reason. Check your take-off performance with care."),
    "SPZO": ("High altitude · Terrain", "Cusco is at 10,860 ft in a narrow valley. Mountains close in on every side, so the departure is a "
                                        "climbing turn: fly the published procedure exactly."),
    "SEQM": ("High altitude", "Quito's new airport is at 7,841 ft with high ground around it. Afternoon storms are common, so arrive in the morning if you can."),
    "VNKT": ("Terrain · High altitude", "Kathmandu sits in a bowl at 4,390 ft ringed by mountains. The approach is steep, the weather turns quickly "
                                        "and there's little room for error on the go-around."),
    "VQPR": ("Visual approach in a valley", "Paro is one of the hardest approaches in the world: a visual approach down a winding valley, "
                                           "with a late turn to the runway. Day and good weather only."),
    "VILH": ("High altitude · Terrain", "Leh is at 10,682 ft among the highest peaks on Earth. Winds pick up after midday, so real operators fly in "
                                        "the morning. One-way runway: land towards the mountains, depart away from them."),
    "ZULS": ("High altitude", "Lhasa is at 11,713 ft in a valley in Tibet. Thin air on take-off and an approach between mountains."),
    "LOWI": ("Terrain · Valley approach", "Innsbruck sits in the Inn valley with the Alps on both sides. Expect turbulence and foehn winds; "
                                          "departures follow tight, published routes out of the valley."),
    "LXGB": ("Short runway · Wind shear", "Gibraltar's 6,000 ft runway crosses a main road and ends in the sea. The Rock throws turbulence and wind "
                                          "shear onto the approach in an easterly."),
    "LPMA": ("Crosswind · Terrain", "Madeira's runway is built out over the sea on columns. Gusty crosswinds off the mountains often close it; "
                                    "have a diversion planned and the fuel to reach it."),
    "LSGS": ("Terrain · Valley approach", "Sion is deep in the Rhône valley with peaks over 10,000 ft either side. The approach is a curving "
                                          "descent down the valley."),
    "KASE": ("High altitude · Terrain", "Aspen is at 7,820 ft in a narrow valley with a steep approach. Departures are one-way and "
                                        "afternoon winds can close the field."),
    "KEGE": ("High altitude · Terrain", "Eagle is at 6,548 ft with high terrain around it. A demanding missed approach and hot summer afternoons."),
    "KJAC": ("High altitude · Short runway", "Jackson Hole is at 6,451 ft with a 6,300 ft runway inside a national park. Snow and ice in winter."),
    "PABR": ("Arctic", "Utqiagvik is the northernmost town in the US. Expect low visibility, icing and crosswinds, and very little ground support."),
    "PASC": ("Arctic", "Deadhorse serves the Prudhoe Bay oil fields. Arctic weather, a short day in winter and limited alternates."),
    "PAOT": ("Arctic · Short runway", "Kotzebue is above the Arctic Circle with a 6,300 ft runway on the coast. Whiteouts and crosswinds are common."),
    "PADQ": ("Terrain", "Kodiak's main runway points straight at a mountain. Go-arounds need a turn, and the wind off the hills is gusty."),
    "PAJN": ("Terrain · Channel approach", "Juneau's approach follows the Gastineau Channel between steep mountains. Weather minimums are high for a reason."),
    "PAKT": ("Terrain", "Ketchikan's runway is on an island across the channel from town, with mountains close by and frequent rain and low cloud."),
    "PAOM": ("Arctic · Remote", "Nome is on the Bering Sea coast with few alternates. Fog and strong winds come in quickly."),
    "PABE": ("Remote", "Bethel is a hub for dozens of villages with no roads. Weather changes fast across the delta."),
    "CYRB": ("Arctic · Gravel runway", "Resolute Bay is one of the northernmost airports in Canada, with a 6,500 ft gravel runway. Real operators "
                                       "flew 737-200s here with a gravel kit."),
    "CYFB": ("Arctic", "Iqaluit is the gateway to Nunavut. Blowing snow, crosswinds and very cold temperatures for much of the year."),
    "BGGH": ("Arctic · Wind", "Nuuk's new runway is still short for a freighter and the winds off the ice cap are strong and gusty."),
    "BGSF": ("Arctic", "Kangerlussuaq is at the head of a long fjord near the Greenland ice cap: stable but bitterly cold."),
    "ENSB": ("Polar", "Svalbard is at 78° north, one of the northernmost airports with scheduled flights. Polar night for months; plan for "
                      "icy runways and no nearby alternate."),
    "CYZF": ("Subarctic", "Yellowknife supplies the northern diamond mines. Cold-weather operations and ice fog in winter."),
    "TNCM": ("Short runway · Beach approach", "St Maarten's runway starts right behind a busy beach. It's 7,546 ft long: land on the numbers "
                                             "and get on the brakes."),
    "SCIP": ("Remote island · No alternate", "Easter Island is over 2,000 nm from the mainland, one of the most remote airports in the world. "
                                             "There's no alternate within reach: carry island-holding fuel."),
    "SEGS": ("Remote island", "Baltra in the Galápagos is a small airport on a protected island. Limited fuel and handling: tanker what you need."),
    "NZQN": ("Terrain · Short runway", "Queenstown sits between mountain ranges with a 6,204 ft runway. Approaches wind down the valley and "
                                       "the wind can be fierce."),
    "AYMH": ("Terrain · High altitude", "Mount Hagen is at 5,388 ft in the Papua New Guinea highlands. Cloud builds on the ridges by midday."),
    "FHSH": ("Remote island · Wind shear", "St Helena is one of the most remote airports on Earth, on a cliff top in the South Atlantic. "
                                           "Strong wind shear on the approach to runway 20 made it notorious: brief the go-around and carry fuel for a return."),
    "HAAB": ("High altitude", "Addis Ababa is at 7,630 ft. Engines make less thrust and the true airspeed on approach is high: "
                              "check your landing distance and take-off weights carefully, especially in the afternoon heat."),
    "FXMM": ("High altitude · Terrain", "Maseru in Lesotho is at 5,348 ft with mountains to the east. Afternoon thunderstorms build quickly in summer."),
    "FYWH": ("Hot and high", "Windhoek is at 5,640 ft and hot for much of the year. Density altitude bites on take-off: plan the weights with care."),
    "NTGJ": ("Remote island", "Totegegie is a coral motu in the Gambier Islands, far out in the Pacific. The nearest alternate is hours away."),
}

# what each partner typically flies (for crew-hire requests)
PARTNER_CARGO = {
    "fedex": ["Express parcels", "Healthcare shipments, 2 to 8 °C", "Overnight documents", "E-commerce parcels", "Priority freight"],
    "ups": ["E-commerce parcels", "Healthcare and life sciences", "Next-day air parcels", "Automotive parts", "Retail replenishment"],
    "qatar": ["Pharmaceuticals in active containers", "Fresh perishables", "Live animals", "Oil and gas equipment", "General cargo"],
    "emirates": ["Fresh perishables", "Pharmaceuticals", "E-commerce parcels", "Valuables and precious metals", "General cargo"],
    "cathay": ["Electronics and smartphones", "Fresh seafood", "E-commerce parcels", "Luxury goods", "Pharmaceuticals"],
    "atlas": ["Outsize charter cargo", "Aircraft engines", "Humanitarian charter", "Automotive parts", "Project cargo"],
}

# Team home cities for the sports missions: how fans name them (PAC names the city, never the team, so no league marks are used).
# A scenario's own "teams" map wins where a sport differs (football's New England, basketball's Bay Area).
TEAM_CITY = {"KCVG": "Cincinnati", "KJFK": "New York", "KMSP": "Minneapolis", "KDFW": "Dallas-Fort Worth", "KATL": "Atlanta", "KIND": "Indianapolis",
             "KPIT": "Pittsburgh", "KDTW": "Detroit", "KMCI": "Kansas City", "KPHL": "Philadelphia", "KTPA": "Tampa", "KSEA": "Seattle",
             "KBOS": "Boston", "KORD": "Chicago", "KDEN": "Denver", "KMIA": "Miami", "KLAX": "Los Angeles", "KSFO": "San Francisco",
             "CYYZ": "Toronto", "CYUL": "Montréal", "CYVR": "Vancouver", "EGLL": "London", "LEMD": "Madrid", "LEBL": "Barcelona",
             "LIMC": "Milan", "EDDM": "Munich", "LFPG": "Paris"}

# The city a game or tour stop is in, rather than the airport (so "a game in London", not "in London Stansted")
VENUE_CITY = {"EGLL": "London", "EGSS": "London", "EDDM": "Munich", "EDDF": "Frankfurt", "EDDB": "Berlin", "LEMD": "Madrid", "EIDW": "Dublin",
              "MMMX": "Mexico City", "SBGR": "São Paulo", "LFPG": "Paris", "OMAA": "Abu Dhabi", "RJTT": "Tokyo", "RJAA": "Tokyo", "RKSI": "Seoul",
              "ESSA": "Stockholm", "EFHK": "Helsinki", "LKPR": "Prague", "KJFK": "New York", "KLAX": "Los Angeles", "KMIA": "Miami",
              "KATL": "Atlanta", "WSSS": "Singapore", "VHHH": "Hong Kong", "YMML": "Melbourne"}

# Better names than the airport data gives for a few places the missions use
PLACE = {"ZULS": "Lhasa", "SLLP": "La Paz", "SEGS": "the Galápagos", "SCIP": "Easter Island", "NTGJ": "the Gambier Islands",
         "ENSB": "Svalbard", "KPAE": "Everett", "KBFI": "Boeing Field", "LXGB": "Gibraltar", "LPMA": "Madeira", "TNCM": "St Maarten",
         "AYMH": "Mount Hagen", "PABR": "Utqiagvik", "KGYR": "Goodyear", "KMHV": "Mojave", "KVCV": "Victorville", "KMZJ": "Marana",
         "LFLX": "Châteauroux", "EINN": "Shannon", "LFBT": "Tarbes", "LETL": "Teruel"}
