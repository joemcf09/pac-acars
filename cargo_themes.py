"""What each themed mission actually carries.

The job board (va.JOB_TEMPLATES) and urgent requests (va.URGENT_KINDS) each have a theme. A theme's manifest is written
out here item by item, so the load sheet, air waybills and NOTOC carry the mission's own freight: a circus flies its big
top, king poles and props, never relief tarpaulins picked up by a keyword. Scheduled routes and the seasonal scenarios
(missiongen) have no theme and fall back to dispatch.pool_for's keyword pools.

Each item: (contents, SHC codes, dangerous-goods key from dispatch.DG or None, most units per flight or None,
            HS code, customs description, packing, typical density kg/m3)
"sector" picks the kind of company that ships and receives it (companies.py) and the air waybill's service.
"""

# fmt: off
JOB = {
    # ---------------------------------------------------------------- live animals
    "Racehorses": {"sector": "racehorses", "items": [
        ("Thoroughbred racehorses in jet stalls, grooms aboard", ["AVI"], None, None, "0101.21", "PURE-BRED BREEDING HORSES", "JET STALLS (3 HORSES PER STALL)", 230),
        ("Tack, feed and grooms' equipment", ["GEN"], None, 1, "4201.00", "SADDLERY AND HARNESS, FEED", "TRUNKS AND BALES ON PALLET", 200)]},
    "Zoo": {"sector": "zoo", "items": [
        ("Zoo animals in IATA LAR crates, keepers aboard", ["AVI"], None, None, "0106.19", "LIVE MAMMALS FOR ZOOLOGICAL BREEDING PROGRAM", "IATA LAR-COMPLIANT CRATES", 180),
        ("Animal feed and keepers' kit", ["GEN"], None, 1, "2309.90", "PREPARATIONS FOR ANIMAL FEEDING", "SACKS AND CARTONS", 450)]},
    "Cattle": {"sector": "livestock", "items": [
        ("Pedigree breeding cattle in livestock stalls", ["AVI"], None, None, "0102.21", "PURE-BRED BREEDING CATTLE", "LIVESTOCK STALLS WITH DROPPINGS TRAYS", 260),
        ("Hay, feed and stockmen's equipment", ["GEN"], None, 1, "1214.90", "FODDER AND HAY", "BALES ON PALLET", 220)]},
    "Dogs": {"sector": "livestock", "items": [
        ("Sled dogs in IATA LAR kennels, handlers aboard", ["AVI"], None, None, "0106.19", "LIVE DOGS (WORKING SLED DOGS)", "IATA LAR-COMPLIANT KENNELS", 120),
        ("Sleds, harnesses and dog food", ["GEN"], None, 2, "9506.99", "SLEDS AND HARNESSES, DOG FOOD", "CRATES AND SACKS", 200)]},
    "Dolphins": {"sector": "zoo", "items": [
        ("Dolphins in water-filled transport tanks, vets aboard", ["AVI", "HEA"], None, 2, "0106.12", "LIVE DOLPHINS (CETACEANS)", "LINED TRANSPORT TANKS WITH SLINGS", 900),
        ("Life-support pumps, seawater and vets' kit", ["GEN"], None, None, "8413.70", "PUMPS AND VETERINARY EQUIPMENT", "CRATES AND DRUMS", 500)]},
    "Bees": {"sector": "livestock", "items": [
        ("Honeybee colonies in ventilated hives", ["AVI"], None, None, "0106.41", "LIVE BEES (POLLINATION COLONIES)", "VENTILATED HIVES, NETTED", 160)]},
    "Penguins": {"sector": "zoo", "items": [
        ("Penguins in chilled IATA LAR crates, keepers aboard", ["AVI", "COL"], None, None, "0106.39", "LIVE BIRDS (PENGUINS) FOR AQUARIUM", "CHILLED IATA LAR CRATES", 140),
        ("Frozen fish feed", ["PER", "EAT"], "ice", 1, "0303.89", "FROZEN FISH FOR ANIMAL FEED", "INSULATED BOXES WITH DRY ICE", 600)]},
    "Rodeo": {"sector": "racehorses", "items": [
        ("Rodeo horses in jet stalls, handlers aboard", ["AVI"], None, None, "0101.29", "LIVE HORSES (RODEO STOCK)", "JET STALLS", 230),
        ("Bucking bulls in livestock stalls", ["AVI"], None, None, "0102.29", "LIVE BULLS (RODEO STOCK)", "LIVESTOCK STALLS", 280),
        ("Saddles, tack and chute gear", ["GEN"], None, 1, "4201.00", "SADDLERY, TACK AND ARENA EQUIPMENT", "TRUNKS ON PALLET", 220)]},

    # ---------------------------------------------------------------- sport, events and touring
    "Motorsport": {"sector": "tour", "items": [
        ("Race cars in fitted transport cradles", ["BIG", "VAL"], None, 2, "8703.80", "RACING CARS FOR COMPETITION, TEMPORARY EXPORT", "FITTED CRADLES, CAR COVERED", 110),
        ("Pit wall, garage and paddock equipment", ["GEN"], None, None, "9406.90", "GARAGE PANELS, PIT EQUIPMENT", "FLIGHT CASES ON PALLETS", 200),
        ("Tyres, drained fuel cells and car spares", ["GEN"], None, 2, "4011.10", "RACING TYRES AND CAR SPARES", "TYRE RACKS AND CASES", 300),
        ("Team IT and timing systems", ["ELI"], None, 1, "8471.50", "COMPUTERS AND TIMING SYSTEMS", "FLIGHT CASES", 220)]},
    "Teamkit": {"sector": "tour", "items": [
        ("Team equipment trunks: uniforms and playing kit", ["GEN"], None, None, "6211.33", "SPORTS UNIFORMS AND EQUIPMENT", "EQUIPMENT TRUNKS ON PALLETS", 150),
        ("Team medical and training-room kit", ["GEN"], None, 1, "9019.10", "PHYSIOTHERAPY AND MEDICAL EQUIPMENT", "FLIGHT CASES", 220),
        ("Video and analytics gear", ["ELI"], None, 1, "8525.89", "VIDEO CAMERAS AND COMPUTERS", "FLIGHT CASES", 200)]},
    "Concert": {"sector": "tour", "items": [
        ("Stage lighting rig in road cases", ["GEN"], None, None, "9405.42", "STAGE LIGHTING AND TOURING EQUIPMENT", "ROAD CASES ON WHEELS", 220),
        ("PA system: line arrays and amplifiers", ["GEN"], None, None, "8518.22", "LOUDSPEAKERS AND AMPLIFIERS", "ROAD CASES ON WHEELS", 260),
        ("Stage set, video wall panels and backline", ["ELI"], None, None, "8528.59", "LED VIDEO PANELS AND MUSICAL INSTRUMENTS", "ROAD CASES ON WHEELS", 240)]},
    "Film": {"sector": "tour", "items": [
        ("Camera packages and lenses in flight cases", ["VAL", "ELI"], None, 2, "8525.89", "DIGITAL CINEMA CAMERAS AND LENSES", "FLIGHT CASES", 200),
        ("Film lighting and grip equipment", ["GEN"], None, None, "9405.42", "FILM LIGHTING AND GRIP EQUIPMENT", "ROAD CASES AND CARTS", 240),
        ("Wardrobe, props and set dressing", ["GEN"], None, None, "9505.90", "COSTUMES, PROPS AND SET DRESSING", "WARDROBE BOXES AND CRATES", 110)]},
    "Olympics": {"sector": "tour", "items": [
        ("Broadcast cameras and lenses in flight cases", ["VAL", "ELI"], None, None, "8525.89", "TELEVISION CAMERAS AND LENSES", "FLIGHT CASES", 200),
        ("Outside-broadcast racks and vision mixers", ["ELI"], None, None, "8543.70", "BROADCAST SWITCHING EQUIPMENT", "SHOCK-MOUNTED RACK CASES", 260),
        ("Cable drums and camera mounts", ["GEN"], None, None, "8544.42", "BROADCAST CABLE ON DRUMS, CAMERA MOUNTS", "DRUMS AND CASES ON PALLETS", 450)]},
    "Golf": {"sector": "tour", "items": [
        ("Tournament scoreboards and leaderboards", ["BIG"], None, 2, "8531.20", "ELECTRONIC SCOREBOARDS", "CRATES", 180),
        ("Hospitality marquees and furniture", ["GEN"], None, None, "6306.29", "MARQUEES AND EVENT FURNITURE", "BAGS AND CRATES ON PALLETS", 200),
        ("Course ropes, signage and grandstand parts", ["GEN"], None, None, "7308.90", "GRANDSTAND STRUCTURES AND SIGNAGE", "STEEL FRAMES AND CRATES", 400)]},
    "Tennis": {"sector": "tour", "items": [
        ("Portable court surface rolls", ["HEA"], None, None, "3918.10", "SPORTS SURFACING IN ROLLS", "ROLLS ON PALLETS", 600),
        ("Nets, umpire chairs and court equipment", ["GEN"], None, None, "9506.59", "TENNIS COURT EQUIPMENT", "CRATES", 200),
        ("Players' kit and racket stringing machines", ["GEN"], None, 1, "9506.51", "TENNIS RACKETS AND STRINGING MACHINES", "FLIGHT CASES", 180)]},
    "Cycling": {"sector": "tour", "items": [
        ("Team race bikes in bike boxes", ["VAL"], None, None, "8712.00", "RACING BICYCLES", "BIKE BOXES ON PALLETS", 90),
        ("Wheels, spare frames and mechanics' tools", ["GEN"], None, None, "8714.92", "BICYCLE WHEELS, FRAMES AND TOOLS", "CRATES AND CASES", 180),
        ("Team clothing and nutrition", ["GEN"], None, 1, "6112.20", "CYCLING CLOTHING AND SPORTS NUTRITION", "CARTONS ON PALLETS", 200)]},
    "Esports": {"sector": "tour", "items": [
        ("Gaming rigs and monitors", ["ELI", "VAL"], None, None, "8471.50", "GAMING COMPUTERS AND MONITORS", "FLIGHT CASES", 180),
        ("LED screens and stage set", ["ELI"], None, None, "8528.59", "LED VIDEO PANELS AND STAGING", "ROAD CASES ON WHEELS", 240),
        ("Stage lighting and audio", ["GEN"], None, None, "9405.42", "STAGE LIGHTING AND AUDIO EQUIPMENT", "ROAD CASES ON WHEELS", 230)]},
    "Circus": {"sector": "tour", "items": [
        ("Big-top canvas and side walls", ["BIG"], None, None, "6306.29", "CIRCUS TENT CANVAS (BIG TOP)", "ROLLED BALES, STRAPPED", 300),
        ("King poles, rigging and trapeze frames", ["BIG", "HEA"], None, None, "7308.90", "TENT POLES AND STEEL RIGGING", "LONG BUNDLES ON PALLETS", 450),
        ("Seating and ring equipment", ["GEN"], None, None, "9401.80", "TIERED SEATING AND RING FITTINGS", "STACKED ON PALLETS", 280),
        ("Costumes, props and show lighting", ["GEN"], None, None, "9505.90", "COSTUMES, PROPS AND LIGHTING", "WARDROBE TRUNKS AND ROAD CASES", 140)]},
    "Expo": {"sector": "tour", "items": [
        ("Exhibition stand modules", ["BIG"], None, None, "9403.20", "EXHIBITION STAND PANELS AND FURNITURE", "CRATES", 180),
        ("Product samples and displays", ["GEN"], None, None, "9999.00", "TRADE SAMPLES UNDER ATA CARNET", "CARTONS AND CASES ON PALLETS", 200),
        ("Screens, lighting and AV kit", ["ELI"], None, None, "8528.59", "DISPLAY SCREENS AND AV EQUIPMENT", "FLIGHT CASES", 220)]},
    "Fashion": {"sector": "fashion", "items": [
        ("Runway collection on hangers", ["VAL"], None, None, "6204.43", "GARMENTS, WOMEN'S DRESSES (COLLECTION SAMPLES)", "GARMENTS ON HANGERS IN WARDROBE BOXES", 80),
        ("Runway set and catwalk sections", ["BIG"], None, None, "9403.60", "STAGE SETS AND CATWALK SECTIONS", "CRATES", 180),
        ("Show lighting and sound", ["GEN"], None, 2, "9405.42", "STAGE LIGHTING AND SOUND EQUIPMENT", "ROAD CASES", 230)]},
    "Violins": {"sector": "tour", "items": [
        ("Orchestral instruments in flight cases", ["VAL"], None, None, "9202.10", "MUSICAL INSTRUMENTS, STRINGED (ORCHESTRA ON TOUR)", "PADDED FLIGHT CASES", 110),
        ("Wardrobe trunks and sheet music", ["GEN"], None, 1, "6203.31", "CONCERT DRESS AND PRINTED MUSIC", "WARDROBE TRUNKS", 140)]},

    # ---------------------------------------------------------------- art, museums and valuables
    "Art": {"sector": "art", "items": [
        ("Artworks in climate-controlled crates, couriers aboard", ["VAL", "CRT"], None, None, "9701.10", "PAINTINGS, ORIGINAL, ON LOAN FOR EXHIBITION", "CLIMATE-CONTROLLED TRAVEL FRAMES IN CRATES", 120)]},
    "Museum2": {"sector": "art", "items": [
        ("Ancient artifacts in shock-logged crates, couriers aboard", ["VAL", "CRT"], None, None, "9706.10", "ANTIQUES OVER 100 YEARS OLD, ON LOAN", "FOAM-CUT CRATES WITH SHOCK LOGGERS", 130),
        ("Display cases and exhibition fit-out", ["GEN"], None, None, "9403.20", "MUSEUM DISPLAY CASES", "CRATES", 200)]},
    "Fossils": {"sector": "art", "items": [
        ("Dinosaur fossils in shock-logged crates", ["VAL", "HEA"], None, None, "9705.21", "PALAEONTOLOGICAL SPECIMENS (FOSSILS), ON LOAN", "FOAM-CUT CRATES WITH SHOCK LOGGERS", 350),
        ("Skeleton mounts and display armatures", ["BIG"], None, None, "7308.90", "STEEL DISPLAY MOUNTS", "CRATES", 250)]},
    "Organ": {"sector": "art", "items": [
        ("Organ pipes in padded crates", ["VAL"], None, None, "9205.90", "PIPE ORGAN PARTS: PIPES", "PADDED CRATES", 120),
        ("Organ console and wind chests", ["BIG", "VAL"], None, 2, "9205.90", "PIPE ORGAN PARTS: CONSOLE AND WIND CHESTS", "CRATES", 220)]},
    "Bullion": {"sector": "valuables", "items": [
        ("Gold bars in sealed cases, under escort", ["VAL"], None, None, "7108.13", "GOLD, SEMI-MANUFACTURED (BARS)", "SEALED STEEL CASES UNDER ESCORT", 900),
        ("Banknotes in sealed cages, under escort", ["VAL"], None, None, "4907.00", "BANKNOTES", "SEALED CAGES UNDER ESCORT", 700)]},
    "Coins": {"sector": "valuables", "items": [
        ("Newly minted coins in sealed bags, under escort", ["VAL", "HEA"], None, None, "7118.90", "COIN, LEGAL TENDER", "SEALED BAGS IN STEEL BOXES", 1100)]},
    "Diplomatic": {"sector": "general", "items": [
        ("Diplomatic cargo under seal, courier aboard", ["VAL"], None, None, "9999.00", "DIPLOMATIC CARGO (VIENNA CONVENTION, NOT OPENED)", "SEALED CRATES", 200)]},
    "Supercar": {"sector": "showcars", "items": [
        ("Hypercars in enclosed car crates", ["VAL", "BIG"], None, None, "8703.80", "MOTOR CARS, NEW, FOR CLIENT DELIVERY", "ENCLOSED CAR CRATES, BATTERY ISOLATED", 120),
        ("Charging equipment and owners' luggage sets", ["ELI"], None, 1, "8504.40", "VEHICLE CHARGERS AND ACCESSORIES", "CARTONS", 250)]},
    "Classic": {"sector": "showcars", "items": [
        ("Classic cars in enclosed car crates, fuel drained", ["VAL", "BIG"], None, None, "8703.23", "MOTOR CARS, COLLECTORS' PIECES OVER 30 YEARS OLD", "ENCLOSED CAR CRATES, FUEL DRAINED, BATTERY DISCONNECTED", 120),
        ("Concours display stands and detailing kit", ["GEN"], None, 1, "9403.20", "DISPLAY STANDS AND CAR CARE KIT", "CRATES", 200)]},

    # ---------------------------------------------------------------- heavy lift and industry
    "Satellite": {"sector": "space", "items": [
        ("Satellite in a clean-room container", ["BIG", "HEA", "VAL"], None, 1, "8802.60", "COMMUNICATIONS SATELLITE", "NITROGEN-PURGED CLEAN-ROOM CONTAINER", 120),
        ("Satellite ground support equipment", ["GEN"], None, None, "8803.90", "SPACECRAFT GROUND SUPPORT EQUIPMENT", "CRATES", 250),
        ("Propellant loading carts, empty and purged", ["GEN"], "gas", 1, "8424.89", "PROPELLANT LOADING EQUIPMENT (EMPTY)", "SKIDS", 300)]},
    "Turbine": {"sector": "energy", "items": [
        ("Wind turbine gearbox", ["HEA", "BIG"], None, 1, "8483.40", "GEARBOX FOR WIND TURBINE", "STEEL SKID, SEA-FASTENED", 1500),
        ("Blade hub assembly", ["HEA", "BIG"], None, 1, "8503.00", "WIND TURBINE HUB", "STEEL FRAME", 700),
        ("Turbine spares and lifting gear", ["GEN"], None, None, "8487.90", "WIND TURBINE SPARE PARTS AND SLINGS", "CRATES", 300)]},
    "Helicopter": {"sector": "helicopter", "items": [
        ("Helicopter on skid frame, rotor blades removed", ["BIG", "HEA"], None, 1, "8802.12", "HELICOPTER, AIR AMBULANCE CONFIGURATION", "ON SKID FRAME, BLADES REMOVED, FUEL DRAINED", 90),
        ("Rotor blades in blade boxes", ["BIG"], None, 1, "8803.20", "PARTS OF HELICOPTERS: ROTOR BLADES", "LONG WOODEN BLADE BOXES", 80),
        ("Medical interior and spares", ["GEN"], None, None, "8803.20", "HELICOPTER MEDICAL INTERIOR AND SPARES", "CRATES", 200)]},
    "Mining": {"sector": "mining", "items": [
        ("Haul-truck tires", ["BIG", "HEA"], None, None, "4011.80", "NEW TIRES FOR MINING VEHICLES", "UNPACKED, STRAPPED TO PALLETS", 500),
        ("Haul-truck final drives and spares", ["HEA"], None, None, "8431.49", "PARTS FOR MINING MACHINERY", "STEEL CRATES", 900)]},
    "Solar": {"sector": "energy", "items": [
        ("Solar panels on pallets", ["GEN"], None, None, "8541.43", "PHOTOVOLTAIC MODULES", "PALLETIZED IN CARTON, EDGE-PROTECTED", 280),
        ("Inverters and combiner boxes", ["HEA"], None, None, "8504.40", "SOLAR INVERTERS", "CRATES", 450),
        ("Mounting rails and cable", ["GEN"], None, None, "7610.90", "ALUMINIUM MOUNTING STRUCTURES AND CABLE", "BUNDLES AND DRUMS", 500)]},
    "Battery": {"sector": "batteries", "items": [
        ("Grid battery modules (UN3480)", ["HEA"], "rli0", None, "8507.60", "LITHIUM-ION ACCUMULATORS FOR GRID STORAGE", "UN-SPECIFICATION STEEL CASES", 650),
        ("Battery racks and control cabinets", ["HEA"], None, None, "8537.10", "BATTERY RACKS AND CONTROL PANELS", "CRATES", 400)]},
    "Rail": {"sector": "general", "items": [
        ("Train bogies on transport frames", ["HEA", "BIG"], None, None, "8607.12", "BOGIES FOR RAILWAY VEHICLES", "STEEL TRANSPORT FRAMES", 1400),
        ("Traction motors", ["HEA"], None, None, "8501.53", "AC TRACTION MOTORS", "STEEL CRADLES", 1600),
        ("Rail vehicle spares", ["GEN"], None, None, "8607.99", "PARTS OF RAILWAY VEHICLES", "CRATES", 400)]},
    "Yacht": {"sector": "general", "items": [
        ("Carbon mast in a long cradle", ["BIG"], None, 1, "8906.90", "YACHT MAST, CARBON FIBRE", "LONG CRADLE, PADDED", 60),
        ("Keel fin and bulb", ["HEA", "BIG"], None, 1, "8906.90", "YACHT KEEL FIN AND LEAD BULB", "STEEL FRAME", 3000),
        ("Sails, rigging and team kit", ["GEN"], None, None, "6306.30", "SAILS AND RIGGING", "SAIL BAGS AND CRATES", 250)]},
    "Bridge": {"sector": "general", "items": [
        ("Steel bridge girder sections", ["HEA", "BIG"], None, None, "7308.10", "STEEL BRIDGE SECTIONS", "UNPACKED, STRAPPED ON SPREADERS", 1200),
        ("Bridge bearings and bolting kits", ["HEA"], None, None, "7308.10", "BRIDGE BEARINGS AND STRUCTURAL BOLTS", "CRATES", 1500)]},
    "Telescope": {"sector": "general", "items": [
        ("Telescope mirror in a shock-logged crate", ["VAL", "BIG"], None, 1, "9002.90", "TELESCOPE PRIMARY MIRROR", "SHOCK-ISOLATED CRATE WITH LOGGERS", 400),
        ("Mirror cell and handling fixtures", ["GEN"], None, None, "9005.90", "TELESCOPE MOUNTING FIXTURES", "CRATES", 400)]},
    "Semicon": {"sector": "semis", "items": [
        ("Lithography tool modules in shock-isolated crates", ["VAL", "BIG", "CRT"], None, None, "8486.20", "MACHINES FOR MANUFACTURING SEMICONDUCTOR DEVICES", "SHOCK-ISOLATED, CLIMATE-CONTROLLED CRATES", 250),
        ("Fab tool spares and vacuum pumps", ["VAL"], None, None, "8486.90", "PARTS OF SEMICONDUCTOR MANUFACTURING MACHINES", "CRATES", 300)]},
    "Aerospace": {"sector": "aog", "items": [
        ("Fuselage sections in transport jigs", ["BIG"], None, None, "8803.30", "PARTS OF AIRPLANES: FUSELAGE SECTIONS", "TRANSPORT JIGS", 60),
        ("Assembly fixtures and fasteners", ["GEN"], None, None, "8803.30", "AIRCRAFT ASSEMBLY FIXTURES AND FASTENERS", "CRATES", 400)]},
    "Robots": {"sector": "electronics", "items": [
        ("Warehouse robots in crates", ["ELI"], "rli", None, "8428.70", "INDUSTRIAL ROBOTS FOR WAREHOUSE AUTOMATION", "CRATES", 250),
        ("Charging racks and controllers", ["GEN"], None, None, "8504.40", "CHARGING STATIONS AND CONTROLLERS", "CRATES", 300)]},
    "Recall": {"sector": "automotive", "items": [
        ("Replacement airbag inflators (recall)", ["GEN"], None, None, "8708.95", "SAFETY AIRBAGS WITH INFLATER SYSTEM", "RETURNABLE STILLAGES", 300),
        ("Replacement control modules (recall)", ["GEN"], None, None, "8537.10", "ELECTRONIC CONTROL UNITS FOR VEHICLES", "ANTI-STATIC CARTONS", 250)]},

    # ---------------------------------------------------------------- express, retail and print
    "Peak": {"sector": "ecommerce", "items": [
        ("E-commerce parcels in containers", ["ECC"], "id8000", None, "9999.00", "CONSOLIDATION AS PER ATTACHED MANIFEST", "POLY BAGS AND CARTONS IN CONTAINERS", 140),
        ("Express parcels", ["COU"], None, None, "9999.00", "CONSOLIDATION AS PER ATTACHED MANIFEST", "PARCELS IN CONTAINERS", 160)]},
    "Mail": {"sector": "mail", "items": [
        ("Mail bags (holiday post)", ["MAL"], None, None, "", "POSTAL ITEMS (UPU CN 38 DELIVERY BILL)", "MAIL BAGS, SEALED BY THE POSTAL OPERATOR", 150),
        ("Postal parcels", ["MAL"], None, None, "", "POSTAL PARCELS (UPU CN 38 DELIVERY BILL)", "SEALED POSTAL CONTAINERS", 160)]},
    "Overflow": {"sector": "express", "items": [
        ("Sorted express parcels in containers", ["COU"], None, None, "9999.00", "CONSOLIDATION AS PER ATTACHED MANIFEST", "PARCELS IN CONTAINERS", 160),
        ("Express documents and small packages", ["COU"], None, None, "9999.00", "DOCUMENTS AND SMALL PACKAGES", "SORTED BAGS IN CONTAINERS", 130)]},
    "Strike": {"sector": "general", "items": [
        ("Consumer goods off the rail network", ["GEN"], None, None, "9999.00", "CONSUMER GOODS AS PER ATTACHED INVOICES", "CARTONS ON PALLETS", 200),
        ("Machinery spares off the rail network", ["GEN"], None, None, "8487.90", "MACHINERY SPARE PARTS", "CRATES", 350),
        ("Packaged food off the rail network", ["EAT"], None, None, "2106.90", "PACKAGED FOODSTUFFS", "CARTONS ON PALLETS", 350)]},
    "Launch": {"sector": "electronics", "items": [
        ("Game consoles in retail cartons", ["ELI", "VAL"], "rli", None, "9504.50", "VIDEO GAME CONSOLES", "RETAIL CARTONS ON SHRINK-WRAPPED PALLETS", 170),
        ("Controllers and launch titles", ["ELI", "VAL"], None, None, "9504.50", "GAME CONTROLLERS AND SOFTWARE", "RETAIL CARTONS ON PALLETS", 180)]},
    "Books": {"sector": "general", "items": [
        ("Books, first print run, under embargo", ["VAL"], None, None, "4901.99", "PRINTED BOOKS", "SHRINK-WRAPPED CARTONS ON PALLETS, SEALED", 450)]},
    "Newspapers": {"sector": "general", "items": [
        ("Newsprint reels", ["HEA"], None, None, "4801.00", "NEWSPRINT IN ROLLS", "ROLLS, END-CAPPED", 600),
        ("Printing plates and ink", ["GEN"], None, 1, "3701.30", "PRINTING PLATES AND INK", "CRATES", 400)]},
    "Uniforms": {"sector": "fashion", "items": [
        ("Cabin crew uniforms on hangers", ["GEN"], None, None, "6204.13", "UNIFORMS", "GARMENTS ON HANGERS IN WARDROBE BOXES", 90),
        ("Galley trolleys and cabin supplies", ["GEN"], None, None, "8803.30", "AIRCRAFT GALLEY TROLLEYS AND CABIN SUPPLIES", "STACKED ON PALLETS", 200)]},

    # ---------------------------------------------------------------- food and perishables
    "Harvest": {"sector": "produce", "items": [
        ("Fresh fruit in ventilated cartons", ["PER", "EAT", "COL"], None, None, "0809.29", "FRESH FRUIT", "VENTILATED CARTONS, PRE-COOLED, ON PALLETS", 280)]},
    "Seafood": {"sector": "seafood", "items": [
        ("Live lobsters in chilled boxes", ["PES", "PER", "COL"], None, None, "0306.32", "LIVE LOBSTERS", "WAXED BOXES WITH SEAWEED AND GEL ICE", 300),
        ("Fresh seafood on ice", ["PES", "PER", "COL"], "ice", None, "0302.89", "FRESH FISH AND SEAFOOD, CHILLED", "INSULATED BOXES WITH GEL ICE / DRY ICE", 320)]},
    "Wine": {"sector": "wine", "items": [
        ("Fine wine in temperature-controlled cases", ["VAL", "CRT", "EAT"], None, None, "2204.21", "WINE OF FRESH GRAPES, IN BOTTLES (AUCTION LOTS)", "WOODEN CASES IN INSULATED PALLET COVERS", 700)]},
    "Chocolate": {"sector": "produce", "items": [
        ("Chocolate in insulated pallets", ["EAT", "CRT"], None, None, "1806.32", "CHOCOLATE", "CARTONS IN INSULATED PALLET COVERS", 450)]},
    "Flowers": {"sector": "flowers", "items": [
        ("Fresh-cut roses", ["PEF", "PER", "COL"], None, None, "0603.11", "FRESH-CUT ROSES", "VENTILATED FLOWER BOXES, PRE-COOLED", 120),
        ("Fresh-cut tulips", ["PEF", "PER", "COL"], None, None, "0603.19", "FRESH-CUT TULIPS", "VENTILATED FLOWER BOXES, PRE-COOLED", 120)]},
    "Truffles": {"sector": "produce", "items": [
        ("Fresh truffles in chilled boxes", ["VAL", "PER", "COL"], None, 1, "0709.56", "TRUFFLES, FRESH", "INSULATED BOXES, CHILLED", 300),
        ("Gourmet foods: cured meats and specialties", ["PER", "EAT", "COL"], None, None, "1601.00", "CURED MEATS AND GOURMET FOODS", "INSULATED CARTONS ON PALLETS", 450)]},
    "Cheese": {"sector": "produce", "items": [
        ("Aged cheese wheels", ["PER", "EAT", "COL"], None, None, "0406.90", "CHEESE, AGED", "CARTONS ON CHILLED PALLETS", 650)]},

    "Isotopes2": {"sector": "isotope", "items": [
        ("Industrial radiography sources in Type B(U) packages", ["RRY"], "rryb", None, "2844.43", "RADIOACTIVE SOURCES FOR INDUSTRIAL RADIOGRAPHY", "TYPE B(U) SHIELDED PACKAGES", 3000),
        ("Radiography cameras and inspection kit", ["GEN"], None, None, "9022.19", "GAMMA RADIOGRAPHY EQUIPMENT (EMPTY)", "CASES", 800)]},
    "Fireworks": {"sector": "general", "items": [
        ("Display fireworks (UN0336, 1.4G)", ["GEN"], "fw", None, "3604.10", "FIREWORKS, DISPLAY", "UN-SPECIFICATION FIBREBOARD BOXES", 450),
        ("Firing systems and mortar racks", ["GEN"], None, None, "8543.70", "ELECTRONIC FIRING SYSTEMS AND MORTAR RACKS (NO EXPLOSIVES)", "CRATES", 300)]},

    # ---------------------------------------------------------------- medical
    "MRI": {"sector": "pharma", "items": [
        ("MRI scanner magnet on shock-logged skid", ["HEA", "BIG", "VAL"], "gas", 1, "9018.13", "MAGNETIC RESONANCE IMAGING APPARATUS", "SHOCK-LOGGED STEEL SKID", 1100),
        ("Scanner electronics cabinets and patient table", ["GEN"], None, None, "9018.13", "PARTS OF MRI APPARATUS", "CRATES", 300)]},
    "Radiopharma": {"sector": "isotope", "items": [
        ("Radiopharmaceuticals in shielded containers", ["RRY"], "rry", None, "2844.43", "RADIOPHARMACEUTICALS", "TYPE A PACKAGES, LEAD-SHIELDED", 1500)]},
    "Insulin": {"sector": "pharma", "items": [
        ("Insulin in active +2/+8 °C containers", ["PIL", "COL"], None, None, "3004.31", "MEDICAMENTS CONTAINING INSULIN", "ACTIVE TEMPERATURE-CONTROLLED CONTAINERS", 180),
        ("Temperature-controlled medicines", ["PIL", "CRT"], None, None, "3004.90", "MEDICAMENTS, PACKAGED FOR RETAIL SALE", "PASSIVE THERMAL PALLET SHIPPERS", 200)]},
    "Blood2": {"sector": "plasma", "items": [
        ("Blood platelets at room temperature", ["PIL", "CRT"], None, None, "3002.12", "BLOOD PLATELETS", "AGITATED THERMAL SHIPPERS (+20 TO +24 C)", 180),
        ("Frozen plasma on dry ice", ["PIL"], "ice", None, "3002.12", "HUMAN PLASMA, FROZEN", "INSULATED SHIPPERS WITH DRY ICE", 300)]},
    "Organs": {"sector": "pharma", "items": [
        ("Donor organ in a transport system, team aboard", ["LHO"], None, 1, "3001.90", "HUMAN ORGAN FOR TRANSPLANT", "ORGAN TRANSPORT SYSTEM", 200),
        ("Transplant team's surgical kit", ["GEN"], None, None, "9018.90", "SURGICAL INSTRUMENTS AND APPLIANCES", "STERILE-PACKED CASES", 200)]},
    "FieldHosp": {"sector": "humanitarian", "items": [
        ("Field hospital modules", ["BIG"], None, None, "9402.90", "MEDICAL FURNITURE AND FIELD HOSPITAL MODULES", "FLAT-PACKED MODULES ON SKIDS", 140),
        ("Hospital generators, fuel drained", ["HEA"], None, None, "8502.11", "GENERATING SETS, DIESEL, FUEL DRAINED", "SKID-MOUNTED, STRAPPED", 380),
        ("Staff tents and medical stock", ["GEN"], None, None, "6306.22", "TENTS AND MEDICAL CONSUMABLES", "BALES AND CARTONS", 220)]},
    "Ventilators": {"sector": "pharma", "items": [
        ("Ventilators in cartons", ["GEN"], None, None, "9019.20", "VENTILATORS AND RESPIRATION APPARATUS", "CARTONS ON SHRINK-WRAPPED PALLETS", 160),
        ("Oxygen concentrators", ["GEN"], None, None, "9019.20", "OXYGEN CONCENTRATORS", "CARTONS ON SHRINK-WRAPPED PALLETS", 200)]},
    "Vaccine2": {"sector": "pharma", "items": [
        ("Veterinary vaccines in active +2/+8 °C containers", ["PIL", "COL"], None, None, "3002.42", "VACCINES FOR VETERINARY MEDICINE", "ACTIVE TEMPERATURE-CONTROLLED CONTAINERS", 180),
        ("Vets' field kits and syringes", ["GEN"], None, 1, "9018.31", "SYRINGES AND VETERINARY FIELD KITS", "CARTONS", 160)]},
    "Dialysis": {"sector": "pharma", "items": [
        ("Dialysis fluid bags", ["HEA"], None, None, "3004.90", "DIALYSIS SOLUTIONS", "CARTONS ON PALLETS", 900),
        ("Dialysis consumables", ["GEN"], None, None, "9018.90", "DIALYSIS FILTERS AND TUBING", "CARTONS ON PALLETS", 180)]},
    "Lab": {"sector": "pharma", "items": [
        ("Containerized field laboratory", ["BIG"], None, 1, "9406.90", "PREFABRICATED LABORATORY MODULE", "ON SKIDS", 200),
        ("Test kits and reagents", ["PIL", "COL"], "ice", None, "3822.19", "DIAGNOSTIC REAGENTS AND TEST KITS", "INSULATED SHIPPERS", 200)]},

    # ---------------------------------------------------------------- humanitarian
    "Wildfire": {"sector": "fire", "items": [
        ("Fire pumps and hoses", ["GEN"], None, None, "8413.70", "FIREFIGHTING PUMPS AND HOSE", "CRATES AND COILS ON PALLETS", 450),
        ("Fire retardant concentrate", ["HEA"], None, None, "3813.00", "FIRE RETARDANT CONCENTRATE", "IBC TOTES", 1100),
        ("Firefighters' protective gear", ["GEN"], None, 2, "6211.33", "PROTECTIVE CLOTHING AND HELMETS", "CARTONS ON PALLETS", 150)]},
    "Shelter": {"sector": "humanitarian", "items": [
        ("Family tents", ["GEN"], None, None, "6306.22", "RELIEF SUPPLIES: FAMILY TENTS", "BALES AND CARTONS, PALLETIZED", 220),
        ("Hygiene kits", ["GEN"], None, None, "3401.11", "HYGIENE KITS", "CARTONS ON PALLETS", 300),
        ("Cooking kits and jerrycans", ["GEN"], None, None, "7323.93", "KITCHEN SETS AND WATER CONTAINERS", "CARTONS ON PALLETS", 200)]},
    "Water": {"sector": "humanitarian", "items": [
        ("Water purification plant modules", ["HEA"], None, None, "8421.21", "WATER FILTERING AND PURIFYING MACHINERY", "WOODEN CRATES", 250),
        ("Generators, fuel drained", ["HEA"], None, None, "8502.11", "GENERATING SETS, DIESEL, FUEL DRAINED", "SKID-MOUNTED, STRAPPED", 380),
        ("Water bladders and distribution kits", ["GEN"], None, None, "3926.90", "WATER BLADDERS AND TAP STANDS", "BALES ON PALLETS", 250)]},
    "Polar": {"sector": "polar", "items": [
        ("Station food stores", ["EAT", "PER"], None, None, "2106.90", "FOODSTUFFS FOR RESEARCH STATION", "CARTONS ON PALLETS", 400),
        ("Station spares and generator parts", ["GEN"], None, None, "8487.90", "MACHINERY SPARE PARTS", "CRATES", 350),
        ("Science equipment", ["VAL"], None, None, "9015.80", "SCIENTIFIC INSTRUMENTS", "SHOCK-MOUNTED CASES", 250),
        ("Cold-weather clothing and field gear", ["GEN"], None, None, "6201.40", "COLD-WEATHER CLOTHING AND FIELD EQUIPMENT", "BALES AND CARTONS", 150)]},
    "Drought": {"sector": "humanitarian", "items": [
        ("Water tanks (collapsible)", ["GEN"], None, None, "3925.10", "COLLAPSIBLE WATER TANKS", "BALES ON PALLETS", 250),
        ("Borehole pumps", ["HEA"], None, None, "8413.70", "SUBMERSIBLE WATER PUMPS", "CRATES", 600),
        ("Water purification units", ["HEA"], None, None, "8421.21", "WATER FILTERING AND PURIFYING MACHINERY", "WOODEN CRATES", 250)]},
    "Refugees": {"sector": "humanitarian", "items": [
        ("Family tents", ["GEN"], None, None, "6306.22", "RELIEF SUPPLIES: FAMILY TENTS", "BALES AND CARTONS, PALLETIZED", 220),
        ("Blankets and sleeping mats", ["GEN"], None, None, "6301.40", "BLANKETS AND SLEEPING MATS", "PRESSED BALES", 200),
        ("Cooking kits and jerrycans", ["GEN"], None, None, "7323.93", "KITCHEN SETS AND WATER CONTAINERS", "CARTONS ON PALLETS", 200)]},
    "Schools": {"sector": "humanitarian", "items": [
        ("School-in-a-box kits", ["GEN"], None, None, "4820.20", "SCHOOL KITS: EXERCISE BOOKS AND STATIONERY", "CARTONS ON PALLETS", 300),
        ("Textbooks", ["GEN"], None, None, "4901.99", "PRINTED TEXTBOOKS", "CARTONS ON PALLETS", 500),
        ("Flat-pack classroom desks", ["GEN"], None, None, "9403.70", "SCHOOL FURNITURE, FLAT-PACKED", "CARTONS ON PALLETS", 250)]},
    "Winterize": {"sector": "humanitarian", "items": [
        ("Winter clothing and blankets", ["GEN"], None, None, "6201.40", "WINTER CLOTHING AND BLANKETS", "PRESSED BALES", 200),
        ("Space heaters and stoves", ["GEN"], None, None, "7321.81", "STOVES AND HEATERS", "CARTONS ON PALLETS", 300),
        ("Insulation kits for shelters", ["GEN"], None, None, "3921.11", "THERMAL INSULATION KITS", "BALES ON PALLETS", 60)]},
    "Cholera": {"sector": "humanitarian", "items": [
        ("Cholera treatment kits", ["GEN"], None, None, "3006.50", "CHOLERA TREATMENT KITS (WHO STANDARD)", "CARTONS ON PALLETS", 250),
        ("Oral rehydration salts", ["GEN"], None, None, "3004.90", "ORAL REHYDRATION SALTS", "CARTONS ON PALLETS", 600),
        ("Water purification tablets and chlorine", ["GEN"], None, None, "3808.94", "WATER PURIFICATION TABLETS", "CARTONS ON PALLETS", 700)]},
    "Search": {"sector": "humanitarian", "items": [
        ("Search and rescue dogs in kennels, handlers aboard", ["AVI"], None, 2, "0106.19", "LIVE DOGS (SEARCH AND RESCUE)", "IATA LAR-COMPLIANT KENNELS", 120),
        ("Rescue tools: cutters, spreaders and shoring", ["HEA"], None, None, "8467.29", "HYDRAULIC RESCUE TOOLS AND SHORING", "CASES ON PALLETS", 500),
        ("Search cameras and acoustic detectors", ["ELI"], None, None, "9015.80", "SEARCH CAMERAS AND LISTENING DEVICES", "PELI CASES", 250),
        ("Team camp and medical stock", ["GEN"], None, None, "6306.22", "TENTS AND MEDICAL CONSUMABLES", "BALES AND CARTONS", 220)]},
    "Election": {"sector": "general", "items": [
        ("Ballot boxes under observer seal", ["VAL"], None, None, "3923.10", "BALLOT BOXES", "SEALED CARTONS UNDER ESCORT", 120),
        ("Voting booths, flat-packed", ["GEN"], None, None, "4823.90", "VOTING BOOTHS", "FLAT-PACKED ON PALLETS", 180),
        ("Ballot papers under seal", ["VAL"], None, None, "4911.99", "PRINTED BALLOT PAPERS", "SEALED CARTONS UNDER ESCORT", 600)]},
}

URGENT = {
    "AOG": {"sector": "aog", "items": [
        ("Spare engine on transport stand", ["AOG", "HEA"], "eng", 1, "8411.12", "TURBOFAN ENGINE ON TRANSPORT STAND", "ENGINE STAND WITH COVER, BOLTED TO PALLET", 300),
        ("Engine change tooling", ["AOG"], None, None, "8803.30", "PARTS OF AIRPLANES: ENGINE CHANGE TOOLING", "WOODEN CRATES AND ATA 300 CASES", 220)]},
    "Medical": {"sector": "plasma", "items": [
        ("Blood products on dry ice", ["PIL"], "ice", None, "3002.12", "HUMAN BLOOD PRODUCTS, FROZEN", "INSULATED SHIPPERS WITH DRY ICE", 300),
        ("Plasma in temperature-controlled containers", ["PIL", "COL"], None, None, "3002.12", "HUMAN PLASMA", "ACTIVE TEMPERATURE-CONTROLLED CONTAINERS", 250)]},
    "Production": {"sector": "automotive", "items": [
        ("Production line components", ["GEN"], None, None, "8708.99", "PARTS FOR A PRODUCTION LINE", "RETURNABLE STILLAGES", 300),
        ("Wiring harnesses and control units", ["GEN"], None, None, "8544.30", "WIRING HARNESSES", "CARTONS ON PALLETS", 250)]},
    "Relief": {"sector": "humanitarian", "items": [
        ("Water purification units", ["HEA"], None, None, "8421.21", "WATER FILTERING AND PURIFYING MACHINERY", "WOODEN CRATES", 250),
        ("Relief supplies: tarpaulins and shelter kits", ["GEN"], None, None, "6306.12", "TARPAULINS AND SHELTER KITS", "BALES AND CARTONS, PALLETIZED", 220),
        ("Emergency food rations", ["EAT"], None, None, "2106.90", "FOOD PREPARATIONS, EMERGENCY RATIONS", "CARTONS ON PALLETS", 350)]},
    "Pharma": {"sector": "pharma", "items": [
        ("Vaccines in active +2/+8 °C containers", ["PIL", "COL"], None, None, "3002.41", "VACCINES FOR HUMAN MEDICINE", "ACTIVE TEMPERATURE-CONTROLLED CONTAINERS", 180),
        ("Syringes and cold boxes", ["GEN"], None, None, "9018.31", "SYRINGES AND VACCINE COLD BOXES", "CARTONS ON PALLETS", 150)]},
    "Marine": {"sector": "energy", "items": [
        ("Ship's turbocharger", ["HEA"], None, 1, "8414.80", "TURBOCHARGER FOR MARINE DIESEL ENGINE", "STEEL CRADLE, CRATED", 1200),
        ("Marine engine spares", ["GEN"], None, None, "8409.99", "PARTS FOR MARINE DIESEL ENGINES", "CRATES", 600)]},
    "Power": {"sector": "energy", "items": [
        ("Transformer bushings", ["HEA", "BIG"], None, None, "8504.90", "PARTS OF TRANSFORMERS: BUSHINGS", "LONG CRATES", 500),
        ("Switchgear cabinets", ["HEA"], None, None, "8535.29", "HIGH-VOLTAGE SWITCHGEAR", "CRATES", 450),
        ("Power cable on drums", ["HEA"], None, None, "8544.60", "MEDIUM-VOLTAGE POWER CABLE", "STEEL DRUMS", 900)]},
    "Wildfire": {"sector": "fire", "items": [
        ("Fire retardant concentrate", ["HEA"], None, None, "3813.00", "FIRE RETARDANT CONCENTRATE", "IBC TOTES", 1100),
        ("Fire pumps and hoses", ["GEN"], None, None, "8413.70", "FIREFIGHTING PUMPS AND HOSE", "CRATES AND COILS ON PALLETS", 450)]},
    "Antivenom": {"sector": "pharma", "items": [
        ("Antivenom in cool boxes", ["PIL", "COL"], None, None, "3002.15", "ANTISERA (ANTIVENOM)", "INSULATED COOL BOXES", 180),
        ("Emergency medicines", ["PIL", "CRT"], None, None, "3004.90", "MEDICAMENTS, PACKAGED", "CARTONS", 200)]},
    "Rescue": {"sector": "humanitarian", "items": [
        ("Search and rescue dogs in kennels, handlers aboard", ["AVI"], None, 2, "0106.19", "LIVE DOGS (SEARCH AND RESCUE)", "IATA LAR-COMPLIANT KENNELS", 120),
        ("Rescue tools: cutters, spreaders and shoring", ["HEA"], None, None, "8467.29", "HYDRAULIC RESCUE TOOLS AND SHORING", "CASES ON PALLETS", 500),
        ("Team medical stock", ["GEN"], None, None, "3006.50", "FIRST-AID AND MEDICAL KITS", "CARTONS", 200)]},
    "Data": {"sector": "electronics", "items": [
        ("Replacement servers in racks", ["ELI", "VAL"], None, None, "8471.50", "SERVERS, RACK-MOUNTED", "SHOCK-PALLETIZED RACKS", 350),
        ("Storage arrays", ["ELI", "VAL"], None, None, "8471.70", "STORAGE UNITS FOR DATA PROCESSING", "CRATES", 300),
        ("Network switches and cabling", ["GEN"], None, None, "8517.62", "NETWORK SWITCHES AND CABLE", "CARTONS", 200)]},
    "Sports": {"sector": "tour", "items": [
        ("Team equipment trunks: uniforms and playing kit", ["GEN"], None, None, "6211.33", "SPORTS UNIFORMS AND EQUIPMENT", "EQUIPMENT TRUNKS ON PALLETS", 150),
        ("Team medical and training-room kit", ["GEN"], None, 1, "9019.10", "PHYSIOTHERAPY AND MEDICAL EQUIPMENT", "FLIGHT CASES", 220)]},
    "Racing": {"sector": "tour", "items": [
        ("Spare chassis in a transport cradle", ["BIG", "VAL"], None, 2, "8706.00", "RACING CAR CHASSIS", "FITTED CRADLE", 110),
        ("Gearboxes and suspension spares", ["VAL"], None, None, "8708.40", "RACING GEARBOXES AND SUSPENSION PARTS", "FLIGHT CASES", 500),
        ("Pit equipment", ["GEN"], None, None, "9406.90", "PIT EQUIPMENT", "FLIGHT CASES ON PALLETS", 200)]},
}
# fmt: on


def theme_key(m):
    """"job:Circus", "urgent:AOG", "short:hatching_eggs"... or None for a mission without a written theme."""
    m = m or {}
    if m.get("urgent_kind") in URGENT:
        return "urgent:" + m["urgent_kind"]
    if m.get("short_heavy") and m.get("scenario") in SHORT:
        return "short:" + m["scenario"]
    if m.get("job_type") in JOB:
        return "job:" + m["job_type"]
    return None


def by_key(key):
    if not key:
        return None
    kind, _, name = key.partition(":")
    return {"urgent": URGENT, "job": JOB, "short": SHORT}.get(kind, {}).get(name)


def theme(m):
    """The theme of a mission (job board, urgent request, short regional widebody story), or None."""
    return by_key(theme_key(m))


def pool(t):
    """The load sheet's pool: (contents, SHC, DG key) plus the unit limit where there is one."""
    return [(it[0], list(it[1]), it[2]) + ((it[3],) if it[3] else ()) for it in t["items"]]




# ---------------------------------------------------------------- the short regional widebody stories (short_heavy_jobs)
SHORT = {
    "factory": {"sector": "general", "items": [
        ("Crated generator components", ["HEA"], None, None, "8503.00", "PARTS OF ELECTRIC GENERATORS", "NUMBERED WOODEN CRATES", 450),
        ("Production-line spares", ["GEN"], None, None, "8487.90", "MACHINERY SPARE PARTS", "CRATES", 350)]},
    "maintenance": {"sector": "aog", "items": [
        ("Engine modules in transport cradles", ["HEA"], None, None, "8411.91", "PARTS OF TURBOJETS: ENGINE MODULES", "TRANSPORT CRADLES, COVERED", 400),
        ("Maintenance tooling cases", ["GEN"], None, None, "8205.59", "AIRCRAFT MAINTENANCE TOOLING", "ATA 300 CASES", 300),
        ("Maintenance spares", ["GEN"], None, None, "8803.30", "PARTS OF AIRPLANES", "WOODEN CRATES", 250)]},
    "power": {"sector": "energy", "items": [
        ("Crated switchgear and electrical components", ["HEA"], None, None, "8535.29", "SWITCHGEAR AND ELECTRICAL COMPONENTS", "CRATES", 450),
        ("Power cable on drums", ["HEA"], None, None, "8544.60", "MEDIUM-VOLTAGE POWER CABLE", "STEEL DRUMS", 900),
        ("Line repair equipment", ["GEN"], None, None, "8425.39", "LINE REPAIR TOOLS AND WINCHES", "CRATES", 400)]},
    "machinery": {"sector": "general", "items": [
        ("Crated machinery subassemblies", ["HEA"], None, None, "8479.90", "PARTS OF MACHINERY: SUBASSEMBLIES", "SEAWORTHY CRATES, SKIDDED", 400),
        ("Industrial spares", ["GEN"], None, None, "8487.90", "MACHINERY SPARE PARTS", "CRATES", 350)]},
    "sort_overflow": {"sector": "express", "items": [
        ("Sorted express parcels in containers", ["COU"], None, None, "9999.00", "CONSOLIDATION AS PER ATTACHED MANIFEST", "PARCELS IN CONTAINERS", 160)]},
    "road_closed": {"sector": "general", "items": [
        ("Palletized truckload freight", ["GEN"], None, None, "9999.00", "CONSUMER GOODS AS PER ATTACHED INVOICES", "SHRINK-WRAPPED PALLETS", 250),
        ("Packaged food and groceries", ["EAT"], None, None, "2106.90", "PACKAGED FOODSTUFFS", "CARTONS ON PALLETS", 350)]},
    "port_bridge": {"sector": "general", "items": [
        ("Urgent container freight, unpacked from the ship", ["GEN"], None, None, "9999.00", "CONSOLIDATED FREIGHT AS PER ATTACHED INVOICES", "PALLETS AND CRATES", 250)]},
    "car_plant": {"sector": "automotive", "items": [
        ("Car seats in sequenced racks", ["GEN"], None, None, "9401.20", "SEATS FOR MOTOR VEHICLES", "RETURNABLE SEQUENCED RACKS", 150),
        ("Dashboard modules in sequenced racks", ["GEN"], None, None, "8708.29", "BODY PARTS: INSTRUMENT PANELS", "RETURNABLE SEQUENCED RACKS", 140),
        ("Wiring looms", ["GEN"], None, None, "8544.30", "WIRING HARNESSES FOR VEHICLES", "STILLAGES", 300)]},
    "store_opening": {"sector": "fashion", "items": [
        ("Retail stock for a store opening", ["GEN"], None, None, "6109.10", "CLOTHING AND RETAIL STOCK", "CARTONS ON PALLETS", 180),
        ("Shop fittings and display units", ["GEN"], None, None, "9403.60", "SHOP FITTINGS AND DISPLAY FURNITURE", "CRATES", 150)]},
    "brewery": {"sector": "general", "items": [
        ("Stainless fermentation tanks", ["BIG"], None, None, "7309.00", "STAINLESS STEEL FERMENTATION TANKS", "ON SKIDS, BLANKED AND WRAPPED", 60),
        ("Brewery fittings and valves", ["GEN"], None, None, "8481.80", "VALVES AND FITTINGS", "CRATES", 400)]},
    "xmas_trees": {"sector": "produce", "items": [
        ("Fresh-cut Christmas trees, netted", ["PER"], None, None, "0604.20", "CHRISTMAS TREES, FRESH CUT", "NETTED, BULK ON PALLETS", 180)]},
    "xmas_market": {"sector": "general", "items": [
        ("Christmas market stalls, flat-packed", ["BIG"], None, None, "9406.10", "PREFABRICATED WOODEN MARKET STALLS", "FLAT-PACKED ON PALLETS", 250),
        ("Crafts and glass decorations", ["GEN"], None, None, "9505.10", "CHRISTMAS DECORATIONS AND CRAFTS", "CARTONS ON PALLETS", 120)]},
    "black_friday": {"sector": "electronics", "items": [
        ("Consumer electronics restock", ["ELI", "VAL"], "rli", None, "8528.72", "TELEVISIONS AND CONSUMER ELECTRONICS", "RETAIL CARTONS ON PALLETS", 170),
        ("Toys and games restock", ["GEN"], None, None, "9503.00", "TOYS AND GAMES", "CARTONS ON PALLETS", 140)]},
    "toy_drive": {"sector": "humanitarian", "items": [
        ("Donated toys and gifts", ["GEN"], None, None, "9503.00", "DONATED TOYS (NO COMMERCIAL VALUE)", "GAYLORD BOXES ON PALLETS", 120)]},
    "lunar_flowers": {"sector": "flowers", "items": [
        ("Peach blossom branches", ["PEF", "PER", "COL"], None, None, "0604.20", "CUT BRANCHES WITH FLOWER BUDS", "VENTILATED BOXES", 100),
        ("Potted orchids and kumquat trees", ["PEF", "PER"], None, None, "0602.90", "LIVE PLANTS IN POTS", "PLANT TROLLEYS, WRAPPED", 150)]},
    "ramadan_dates": {"sector": "produce", "items": [
        ("Premium dates", ["EAT"], None, None, "0804.10", "DATES, FRESH OR DRIED", "GIFT CARTONS ON PALLETS", 500),
        ("Sweets and maamoul", ["EAT"], None, None, "1905.31", "SWEET BISCUITS AND PASTRIES", "CARTONS ON PALLETS", 350)]},
    "snowmaking": {"sector": "general", "items": [
        ("Snow guns and fan guns", ["BIG"], None, None, "8424.89", "SNOWMAKING MACHINES", "CRATES", 250),
        ("Snowmaking pumps and compressors", ["HEA"], None, None, "8414.80", "AIR COMPRESSORS AND PUMPS", "SKID-MOUNTED, STRAPPED", 700)]},
    "harvest_grapes": {"sector": "general", "items": [
        ("Pneumatic grape presses", ["BIG"], None, None, "8435.10", "PRESSES FOR WINE MAKING", "ON SKIDS", 200),
        ("Harvest bins", ["GEN"], None, None, "3923.10", "PLASTIC HARVEST BINS", "NESTED ON PALLETS", 120)]},
    "salmon_season": {"sector": "seafood", "items": [
        ("Fresh salmon on ice", ["PES", "PER", "COL"], "ice", None, "0302.13", "FRESH PACIFIC SALMON, CHILLED", "INSULATED FISH TOTES WITH GEL ICE / DRY ICE", 450)]},
    "hotel_restock": {"sector": "resupply", "items": [
        ("Chilled and frozen food for resorts", ["PER", "EAT", "COL"], "ice", None, "0202.30", "CHILLED AND FROZEN FOODSTUFFS", "INSULATED PALLETS", 450),
        ("Linens and hotel supplies", ["GEN"], None, None, "6302.31", "BED AND BATH LINEN, HOTEL SUPPLIES", "CARTONS ON PALLETS", 200)]},
    "banknotes": {"sector": "valuables", "items": [
        ("Banknotes in sealed cages, under escort", ["VAL"], None, None, "4907.00", "BANKNOTES", "SEALED CAGES UNDER ESCORT", 700)]},
    "exhibition": {"sector": "art", "items": [
        ("Sculptures and paintings in shock-logged crates", ["VAL", "CRT"], None, None, "9701.10", "WORKS OF ART ON LOAN (TOURING EXHIBITION)", "CLIMATE-CONTROLLED CRATES WITH SHOCK LOGGERS", 150),
        ("Climate-controlled display cases", ["GEN"], None, None, "9403.20", "MUSEUM DISPLAY CASES", "CRATES", 200)]},
    "hatching_eggs": {"sector": "livestock", "items": [
        ("Hatching eggs in ventilated trays", ["HEG"], None, None, "0407.11", "FERTILIZED EGGS FOR INCUBATION (HATCHING EGGS)", "VENTILATED TRAYS IN EGG TROLLEYS", 330)]},
    "concert_rig": {"sector": "tour", "items": [
        ("Stage lighting rig in road cases", ["GEN"], None, None, "9405.42", "STAGE LIGHTING AND TOURING EQUIPMENT", "ROAD CASES ON WHEELS", 220),
        ("PA system: line arrays and amplifiers", ["GEN"], None, None, "8518.22", "LOUDSPEAKERS AND AMPLIFIERS", "ROAD CASES ON WHEELS", 260),
        ("Stage set, video wall panels and backline", ["ELI"], None, None, "8528.59", "LED VIDEO PANELS AND MUSICAL INSTRUMENTS", "ROAD CASES ON WHEELS", 240)]},
    "film_kit": {"sector": "tour", "items": [
        ("Camera packages and lenses in flight cases", ["VAL", "ELI"], None, 2, "8525.89", "DIGITAL CINEMA CAMERAS AND LENSES", "FLIGHT CASES", 200),
        ("Film lighting and grip equipment", ["GEN"], None, None, "9405.42", "FILM LIGHTING AND GRIP EQUIPMENT", "ROAD CASES AND CARTS", 240)]},
    "wind_gearbox": {"sector": "energy", "items": [
        ("Wind turbine gearbox", ["HEA", "BIG"], None, 1, "8483.40", "GEARBOX FOR WIND TURBINE", "STEEL SKID, SEA-FASTENED", 1500),
        ("Main bearings and turbine spares", ["HEA"], None, None, "8482.10", "BEARINGS FOR WIND TURBINES", "CRATES", 900)]},
    "f1_kit": {"sector": "tour", "items": [
        ("Pit wall, garage and paddock equipment", ["GEN"], None, None, "9406.90", "GARAGE PANELS, PIT EQUIPMENT", "FLIGHT CASES ON PALLETS", 200),
        ("Tyres, drained fuel cells and car spares", ["GEN"], None, None, "4011.10", "RACING TYRES AND CAR SPARES", "TYRE RACKS AND CASES", 300)]},
    "telecom": {"sector": "electronics", "items": [
        ("Cell tower sections", ["BIG", "HEA"], None, None, "7308.20", "STEEL TOWER SECTIONS", "BUNDLES ON SPREADERS", 500),
        ("Antennas and radio units", ["GEN"], None, None, "8517.71", "ANTENNAS AND RADIO EQUIPMENT", "CRATES", 200),
        ("Tower backup batteries (wet, acid)", ["GEN"], "acid", None, "8507.20", "LEAD-ACID ACCUMULATORS", "UN-SPECIFICATION CRATES", 900)]},
}


# ---------------------------------------------------------------- who ships and who receives, where the sector list doesn't fit
# Same shape as companies.py: (name, places). Places are airports (ICAO), countries, regions (@EU...) or "*". "{city}" is
# the airport's city. A theme's own list replaces the sector's for that side of the waybill.
_NY, _LON, _PAR = ("KJFK", "KLGA", "KEWR"), ("EGLL", "EGKK", "EGSS", "EGLC", "EGGW"), ("LFPG", "LFPO")
_VENUES = [("{city} Fairgrounds", ("US", "CA")), ("{city} Showground", ("GB", "IE", "AU", "NZ")), ("{city} Arena", ("*",)),
           ("{city} Exhibition Centre", ("*",)), ("{city} Civic Center", ("US",))]
_GP = [("Albert Park Circuit", ("YMML",)), ("Shanghai International Circuit", ("ZSPD", "ZSSS")), ("Suzuka Circuit", ("RJGG", "RJBB")),
       ("Bahrain International Circuit", ("OBBI",)), ("Jeddah Corniche Circuit", ("OEJN",)), ("Miami International Autodrome", ("KMIA", "KFLL")),
       ("Circuit de Barcelona-Catalunya", ("LEBL",)), ("Circuit Gilles Villeneuve", ("CYUL",)), ("Red Bull Ring", ("LOWG", "LOWW")),
       ("Silverstone Circuit", ("EGSS", "EGBB", "EGLL")), ("Hungaroring", ("LHBP",)), ("Circuit de Spa-Francorchamps", ("EBLG",)),
       ("Circuit Zandvoort", ("EHAM",)), ("Autodromo Nazionale Monza", ("LIMC", "LIML")), ("Baku City Circuit", ("UBBB",)),
       ("Marina Bay Street Circuit", ("WSSS",)), ("Circuit of the Americas", ("KAUS",)), ("Autódromo Hermanos Rodríguez", ("MMMX",)),
       ("Autódromo José Carlos Pace (Interlagos)", ("SBGR", "SBSP")), ("Las Vegas Strip Circuit", ("KLAS",)), ("Lusail International Circuit", ("OTHH",)),
       ("Yas Marina Circuit", ("OMAA",)), ("Indianapolis Motor Speedway", ("KIND",)), ("Charlotte Motor Speedway", ("KCLT",)),
       ("Sepang International Circuit", ("WMKK",)), ("Race circuit paddock, {city}", ("*",))]
_TEAMS_F1 = [("Scuderia Ferrari", ("IT", "*")), ("Mercedes-AMG Petronas F1 Team", ("GB", "*")), ("Oracle Red Bull Racing", ("GB", "*")),
             ("McLaren F1 Team", ("GB", "*")), ("Aston Martin Aramco F1 Team", ("GB", "*")), ("Formula One Management", ("GB", "*"))]
_HOSP = [("{city} General Hospital", ("US", "CA")), ("{city} University Hospital", ("*",)), ("Regional medical center, {city}", ("*",))]
_PLANT = [("Plant maintenance team, {city}", ("*",)), ("Industrial park receiving, {city}", ("*",))]
_UTILITY = [("Con Edison", _NY), ("Pacific Gas and Electric", ("KSFO", "KOAK", "KSJC", "KSMF")), ("Southern California Edison", ("KLAX", "KONT", "KBUR")),
            ("Florida Power & Light", ("KMIA", "KFLL", "KRSW")), ("Duke Energy", ("KCLT", "KRDU", "KCVG", "KGSO")), ("Georgia Power", ("KATL", "KSAV")),
            ("ComEd", ("KORD", "KMDW")), ("Oncor", ("KDFW", "KDAL")), ("CenterPoint Energy", ("KIAH", "KHOU")), ("Xcel Energy", ("KDEN", "KMSP")),
            ("Hydro-Québec", ("CYUL", "CYQB")), ("Hydro One", ("CYYZ", "CYOW")), ("UK Power Networks", _LON), ("Enedis", ("FR",)), ("E.ON", ("DE",)),
            ("Enel", ("IT",)), ("Iberdrola", ("ES",)), ("Electric utility, {city}", ("*",))]

COMPANIES = {
    "job:Circus": {
        "shippers": [("Ringling Bros. and Barnum & Bailey", ("US",)), ("Big Apple Circus", ("US",)), ("Cirque du Soleil", ("CA", "US", "*")),
                     ("Circus Knie", ("CH",)), ("Circus Krone", ("DE", "AT")), ("Circus Roncalli", ("DE", "AT")), ("Moscow State Circus", ("GB", "IE", "@EU")),
                     ("Zippos Circus", ("GB",)), ("Cirque Pinder", ("FR",)), ("Great Moscow Circus", ("AU", "NZ"))],
        "consignees": _VENUES},
    "job:Rodeo": {
        "shippers": [("Professional Bull Riders (PBR)", ("US", "BR", "AU")), ("Frontier Rodeo Company", ("US",)), ("Calgary Stampede", ("CA",)),
                     ("Professional Rodeo Cowboys Association stock contractor", ("US",)), ("Rodeo stock contractor, {city}", ("*",))],
        "consignees": [("Calgary Stampede", ("CYYC",)), ("Cheyenne Frontier Days", ("KCYS",)), ("National Western Stock Show", ("KDEN",)),
                       ("Houston Livestock Show and Rodeo", ("KIAH", "KHOU")), ("Fort Worth Stock Show & Rodeo", ("KDFW", "KAFW")),
                       ("Barretos Rodeo (Festa do Peão)", ("SBRP", "SBGR"))] + _VENUES},
    "job:Motorsport": {"shippers": _TEAMS_F1, "consignees": _GP},
    "short:f1_kit": {"shippers": _TEAMS_F1, "consignees": _GP},
    "urgent:Racing": {"shippers": _TEAMS_F1 + [("Team Penske", ("US",)), ("Hendrick Motorsports", ("US",))], "consignees": _GP},
    "job:Film": {
        "shippers": [("Panavision", ("US", "GB", "*")), ("ARRI Rental", ("DE", "GB", "US")), ("Keslow Camera", ("US",)), ("Cinelease", ("US",))],
        "consignees": [("Trilith Studios", ("KATL",)), ("Pinewood Studios", _LON), ("Warner Bros. Studios Leavesden", _LON),
                       ("Pinewood Toronto Studios", ("CYYZ",)), ("Film production unit base, {city}", ("*",))]},
    "job:Olympics": {
        "shippers": [("Olympic Broadcasting Services", ("ES", "CH", "*")), ("NBC Sports", ("US",)), ("BBC Sport", ("GB",)), ("NEP Group", ("US", "GB", "AU", "*"))],
        "consignees": [("International Broadcast Centre, {city}", ("*",))]},
    "job:Golf": {
        "shippers": [("PGA Tour", ("US", "CA")), ("DP World Tour", ("GB", "AE", "@EU", "*")), ("LPGA", ("US",))],
        "consignees": [("Augusta National Golf Club", ("KAGS",)), ("Pebble Beach Golf Links", ("KMRY",)), ("TPC Sawgrass", ("KJAX",)),
                       ("Tournament operations, {city} golf course", ("*",))]},
    "job:Tennis": {
        "shippers": [("ATP Tour", ("GB", "US", "*")), ("WTA", ("US", "*")), ("International Tennis Federation", ("GB", "*"))],
        "consignees": [("USTA Billie Jean King National Tennis Center", _NY), ("All England Lawn Tennis Club", _LON), ("Roland-Garros (FFT)", _PAR),
                       ("Melbourne Park (Tennis Australia)", ("YMML",)), ("Indian Wells Tennis Garden", ("KPSP",)), ("Tournament office, {city} tennis center", ("*",))]},
    "job:Cycling": {
        "shippers": [("UAE Team Emirates", ("AE", "*")), ("Team Visma–Lease a Bike", ("NL", "*")), ("INEOS Grenadiers", ("GB", "*")),
                     ("Soudal Quick-Step", ("BE", "*")), ("Lidl-Trek", ("US", "DE", "*"))],
        "consignees": [("Amaury Sport Organisation (A.S.O.), {city} stage start", ("FR",)), ("RCS Sport, {city} stage start", ("IT",)),
                       ("Unipublic, {city} stage start", ("ES",)), ("Stage race organiser, {city}", ("*",))]},
    "job:Esports": {
        "shippers": [("Riot Games", ("US", "*")), ("ESL FACEIT Group", ("DE", "GB", "*")), ("Blizzard Entertainment", ("US",))],
        "consignees": [("{city} Arena", ("*",)), ("{city} Convention Center", ("US", "CA"))]},
    "job:Expo": {
        "shippers": [("Exhibitor freight consolidated by Freeman", ("US", "CA")), ("Exhibitor freight consolidated by GES", ("US", "GB", "AE")),
                     ("Exhibitor freight consolidated by Kuehne+Nagel Fairs & Events", ("*",))],
        "consignees": [("Las Vegas Convention Center", ("KLAS",)), ("Javits Center", _NY), ("McCormick Place", ("KORD", "KMDW")), ("Messe Frankfurt", ("EDDF",)),
                       ("Messe München", ("EDDM",)), ("ExCeL London", _LON), ("Fira Barcelona", ("LEBL",)), ("Dubai World Trade Centre", ("OMDB", "OMDW")),
                       ("{city} Convention Center", ("US", "CA")), ("{city} Exhibition Centre", ("*",))]},
    "job:Fashion": {
        "consignees": [("New York Fashion Week show producer", _NY), ("British Fashion Council (London Fashion Week)", _LON),
                       ("Fédération de la Haute Couture et de la Mode", _PAR), ("Camera Nazionale della Moda Italiana", ("LIMC", "LIML")),
                       ("Fashion week show venue, {city}", ("*",))]},
    "job:Violins": {
        "shippers": [("London Symphony Orchestra", ("*",)), ("Berliner Philharmoniker", ("*",)), ("Vienna Philharmonic", ("*",)),
                     ("New York Philharmonic", ("*",)), ("Chicago Symphony Orchestra", ("*",)), ("Royal Concertgebouw Orchestra", ("*",))],
        "consignees": [("Carnegie Hall", _NY), ("Walt Disney Concert Hall", ("KLAX", "KBUR")), ("Symphony Center", ("KORD", "KMDW")), ("Royal Albert Hall", _LON),
                       ("Philharmonie de Paris", _PAR), ("Elbphilharmonie", ("EDDH",)), ("Musikverein", ("LOWW",)), ("Suntory Hall", ("RJTT", "RJAA")),
                       ("Sydney Opera House", ("YSSY",)), ("{city} concert hall", ("*",))]},
    "job:Fossils": {
        "shippers": [("Natural History Museum, London", _LON), ("Smithsonian National Museum of Natural History", ("KIAD", "KDCA")),
                     ("American Museum of Natural History", _NY), ("Field Museum", ("KORD", "KMDW")), ("Royal Tyrrell Museum", ("CYYC",)),
                     ("Museum für Naturkunde", ("EDDB",)), ("Natural history museum, {city}", ("*",))],
        "consignees": [("Natural History Museum, London", _LON), ("American Museum of Natural History", _NY), ("Field Museum", ("KORD", "KMDW")),
                       ("Natural History Museum of Los Angeles County", ("KLAX", "KBUR")), ("Museum of Natural Sciences, {city}", ("*",))]},
    "job:Organ": {
        "shippers": [("Rieger Orgelbau", ("AT", "*")), ("Orgelbau Klais", ("DE", "*")), ("Harrison & Harrison", ("GB",)), ("Casavant Frères", ("CA",)),
                     ("C.B. Fisk", ("US",)), ("Orgues Létourneau", ("CA",))],
        "consignees": [("{city} Cathedral", ("*",))]},
    "job:Coins": {
        "shippers": [("United States Mint", ("KPHL", "KDEN", "US")), ("Royal Canadian Mint", ("CA",)), ("The Royal Mint", ("GB",)), ("Monnaie de Paris", ("FR",)),
                     ("Royal Australian Mint", ("AU",)), ("The Perth Mint", ("AU",)), ("South African Mint", ("ZA",)), ("Casa de Moneda de México", ("MX",)),
                     ("Bayerisches Hauptmünzamt", ("DE",)), ("State mint, {city}", ("*",))],
        "consignees": [("Central bank currency vault, {city}", ("*",))]},
    "job:Diplomatic": {
        "shippers": [("US Department of State Diplomatic Pouch and Mail", ("US",)), ("Foreign, Commonwealth & Development Office", ("GB",)),
                     ("Auswärtiges Amt", ("DE",)), ("Ministère de l'Europe et des Affaires étrangères", ("FR",)), ("Global Affairs Canada", ("CA",)),
                     ("Ministry of Foreign Affairs diplomatic courier service", ("*",))],
        "consignees": [("Diplomatic mission, {city}", ("*",))]},
    "job:Supercar": {"consignees": [("H.R. Owen", _LON), ("Ferrari of Beverly Hills", ("KLAX", "KBUR")), ("Manhattan Motorcars", _NY),
                                    ("Al Tayer Motors", ("OMDB", "OMDW")), ("Exotic car dealership, {city}", ("*",))]},
    "job:Classic": {
        "shippers": [("RM Sotheby's", ("US", "CA", "GB", "*")), ("Bonhams", ("GB", "US")), ("Gooding Christie's", ("US",)), ("Classic car collection, {city}", ("*",))]},
    "job:Turbine": {"consignees": [("Ørsted", ("DK", "GB")), ("NextEra Energy Resources", ("US",)), ("Iberdrola Renovables", ("ES",)), ("RWE Renewables", ("DE",)),
                                   ("EDF Renewables", ("FR",)), ("Wind farm site office, {city}", ("*",))]},
    "short:wind_gearbox": {"consignees": [("Ørsted", ("DK", "GB")), ("NextEra Energy Resources", ("US",)), ("Iberdrola Renovables", ("ES",)),
                                          ("RWE Renewables", ("DE",)), ("Wind farm site office, {city}", ("*",))]},
    "job:Solar": {
        "shippers": [("First Solar", ("US",)), ("Canadian Solar", ("CA", "CN")), ("JinkoSolar", ("CN",)), ("LONGi Green Energy", ("CN",)),
                     ("SMA Solar Technology", ("DE",)), ("Solar module distributor, {city}", ("*",))],
        "consignees": [("NextEra Energy Resources", ("US",)), ("Enel Green Power", ("IT", "@SA")), ("Masdar", ("AE",)), ("Solar farm construction site, {city}", ("*",))]},
    "job:Rail": {
        "shippers": [("Siemens Mobility", ("DE", "*")), ("Alstom", ("FR", "*")), ("Stadler Rail", ("CH",)), ("Hitachi Rail", ("JP", "IT", "GB")),
                     ("CRRC", ("CN",)), ("Wabtec", ("US",))],
        "consignees": [("MTA New York City Transit", _NY), ("Transport for London", _LON), ("RATP", _PAR), ("BVG Berlin", ("EDDB",)), ("MTR Corporation", ("VHHH",)),
                       ("SMRT Trains", ("WSSS",)), ("Chicago Transit Authority", ("KORD", "KMDW")), ("WMATA", ("KIAD", "KDCA")), ("Metro operator, {city}", ("*",))]},
    "job:Yacht": {
        "shippers": [("North Sails", ("US", "NZ", "*")), ("Emirates Team New Zealand", ("NZ",)), ("INEOS Britannia", ("GB",)), ("Racing yacht team, {city}", ("*",))],
        "consignees": [("Regatta village, {city}", ("*",)), ("{city} Yacht Club", ("*",))]},
    "job:Bridge": {
        "shippers": [("Mabey Bridge", ("GB", "*")), ("Acrow Bridge", ("US", "*")), ("Nucor", ("US",)), ("ArcelorMittal", ("LU", "@EU", "*"))],
        "consignees": [("State Department of Transportation, {city} district", ("US",)), ("Highways authority, {city}", ("*",))]},
    "job:Telescope": {
        "shippers": [("Richard F. Caris Mirror Lab (University of Arizona)", ("KTUS",)), ("Safran Reosc", ("FR",)), ("Schott", ("DE",)), ("Corning", ("US",)), ("Optics manufacturer, {city}", ("*",))],
        "consignees": [("Mauna Kea Observatories", ("PHTO", "PHKO")), ("European Southern Observatory (Paranal)", ("SCFA",)),
                       ("Vera C. Rubin Observatory (Cerro Pachón)", ("SCSE",)), ("Roque de los Muchachos Observatory", ("GCLA",)),
                       ("Teide Observatory", ("GCXO", "GCTS")), ("Southern African Large Telescope", ("FACT",)), ("Kitt Peak National Observatory", ("KTUS",)),
                       ("Siding Spring Observatory", ("YSDU",)), ("Observatory, {city}", ("*",))]},
    "job:Aerospace": {
        "shippers": [("Spirit AeroSystems", ("KICT", "US")), ("Leonardo Aerostrutture", ("LIBG", "LIRN", "IT")), ("Kawasaki Heavy Industries", ("JP",)),
                     ("Mitsubishi Heavy Industries", ("JP",)), ("Airbus Hamburg", ("EDHI", "EDDH")), ("Airbus Saint-Nazaire", ("LFRS",)),
                     ("Aerostructures plant, {city}", ("*",))],
        "consignees": [("Boeing Everett Factory", ("KPAE",)), ("Boeing South Carolina", ("KCHS",)), ("Airbus Toulouse final assembly", ("LFBO",)),
                       ("Airbus Hamburg final assembly", ("EDHI", "EDDH")), ("Airbus Mobile final assembly", ("KMOB",)), ("Airbus Tianjin final assembly", ("ZBTJ",)),
                       ("Airbus Canada (Mirabel)", ("CYMX",)), ("Embraer São José dos Campos", ("SBSJ",)), ("Aircraft assembly line, {city}", ("*",))]},
    "job:Robots": {
        "shippers": [("Symbotic", ("US",)), ("Locus Robotics", ("US",)), ("AutoStore", ("NO", "*")), ("Ocado Technology", ("GB",)), ("Geek+", ("CN", "*"))],
        "consignees": [("Amazon fulfillment center {city}", ("US", "DE", "GB", "JP", "CA")), ("Walmart distribution center, {city}", ("US",)),
                       ("Automated warehouse, {city}", ("*",))]},
    "job:Recall": {"consignees": [("Dealer parts distribution center, {city}", ("*",))]},
    "job:Launch": {"shippers": [("Sony Interactive Entertainment", ("JP", "US", "*")), ("Nintendo", ("JP", "*")), ("Microsoft Xbox", ("US", "*"))]},
    "job:Books": {
        "shippers": [("Penguin Random House", ("US", "GB", "*")), ("HarperCollins", ("US", "GB")), ("Hachette Book Group", ("US", "FR")), ("Bloomsbury", ("GB",)),
                     ("Simon & Schuster", ("US",))],
        "consignees": [("Ingram Content Group", ("US",)), ("Amazon fulfillment center {city}", ("US", "GB", "DE", "CA")), ("Gardners Books", ("GB",)),
                       ("Book distribution center, {city}", ("*",))]},
    "job:Newspapers": {
        "shippers": [("Resolute Forest Products", ("CA", "US")), ("Norske Skog", ("NO", "*")), ("UPM Communication Papers", ("FI", "DE")),
                     ("Stora Enso", ("FI", "SE"))],
        "consignees": [("Newspaper printing plant, {city}", ("*",))]},
    "job:Uniforms": {
        "shippers": [("Cintas", ("US",)), ("Safran Cabin", ("FR", "US")), ("Collins Aerospace (galley equipment)", ("US", "DE")), ("Jamco", ("JP",)), ("Uniform and cabin supplier, {city}", ("*",))],
        "consignees": [("Airline launch team, {city}", ("*",))]},
    "job:Chocolate": {
        "shippers": [("Lindt & Sprüngli", ("CH", "US", "DE")), ("Barry Callebaut", ("BE", "CH", "*")), ("Ferrero", ("IT", "DE")), ("Godiva", ("BE",)),
                     ("Neuhaus", ("BE",)), ("Hershey", ("US",)), ("Mars Wrigley", ("US", "GB"))]},
    "job:Cheese": {
        "shippers": [("Consorzio del Formaggio Parmigiano Reggiano", ("IT",)), ("Lactalis", ("FR", "IT")), ("Emmi", ("CH",)), ("FrieslandCampina", ("NL",)),
                     ("Arla Foods", ("DK", "SE", "GB")), ("Tillamook County Creamery Association", ("US",)), ("Cabot Creamery", ("US",)),
                     ("Saputo", ("CA",)), ("Fonterra", ("NZ",)), ("Cheese exporter, {city}", ("*",))]},
    "job:Truffles": {
        "shippers": [("Urbani Tartufi", ("IT", "US")), ("Sabatino Tartufi", ("IT", "US")), ("Tartufi Morra", ("IT",)), ("Plantin", ("FR",)), ("Truffle Hill", ("AU",)), ("Truffle merchant, {city}", ("*",))],
        "consignees": [("Fine-food importer, {city}", ("*",))]},
    "job:Wine": {"consignees": [("Christie's Wine", _NY + _LON + ("VHHH",)), ("Sotheby's Wine", _NY + _LON + ("VHHH",)), ("Zachys", _NY),
                                ("Acker Wines", _NY + ("VHHH",)), ("Baghera Wines", ("LSGG",)), ("Wine auction house, {city}", ("*",))]},
    "job:MRI": {"shippers": [("Siemens Healthineers", ("DE", "US", "*")), ("GE HealthCare", ("US", "*")), ("Philips Healthcare", ("NL", "US")),
                             ("Canon Medical Systems", ("JP",))], "consignees": _HOSP},
    "job:Organs": {"shippers": [("Organ procurement organization, {city}", ("*",))], "consignees": [("Transplant center, {city}", ("*",))]},
    "job:Ventilators": {"shippers": [("Philips Respironics", ("US", "NL")), ("Medtronic", ("US", "IE", "*")), ("ResMed", ("AU", "US", "SG")),
                                     ("Drägerwerk", ("DE",)), ("Hamilton Medical", ("CH",))], "consignees": _HOSP},
    "job:Vaccine2": {"shippers": [("Zoetis", ("US", "*")), ("Boehringer Ingelheim Animal Health", ("DE", "FR")), ("MSD Animal Health", ("US", "NL")),
                                  ("Ceva Santé Animale", ("FR",))], "consignees": [("State veterinary service, {city}", ("*",))]},
    "job:Dialysis": {"shippers": [("Fresenius Medical Care", ("DE", "US", "*")), ("Baxter", ("US",)), ("B. Braun", ("DE",))],
                     "consignees": [("DaVita", ("US",)), ("Dialysis clinic network, {city}", ("*",))]},
    "job:Election": {"shippers": [("UNDP electoral assistance", ("*",)), ("International Foundation for Electoral Systems (IFES)", ("US", "*"))],
                     "consignees": [("National electoral commission, {city}", ("*",))]},
    "job:Search": {"shippers": [("USAID Urban Search and Rescue (Fairfax County)", ("US",)), ("UK International Search and Rescue", ("GB",)),
                                ("I.S.A.R. Germany", ("DE",)), ("Urban search and rescue team, {city}", ("*",))],
                   "consignees": [("Emergency operations center, {city}", ("*",))]},
    "urgent:Rescue": {"shippers": [("USAID Urban Search and Rescue (Fairfax County)", ("US",)), ("UK International Search and Rescue", ("GB",)),
                                   ("I.S.A.R. Germany", ("DE",)), ("Urban search and rescue team, {city}", ("*",))],
                      "consignees": [("Emergency operations center, {city}", ("*",))]},
    "job:Dogs": {"shippers": [("Sled-dog kennel, {city}", ("*",))],
                 "consignees": [("Iditarod Trail Committee", ("PANC", "PAOM")), ("Yukon Quest", ("CYXY", "PAFA")), ("Finnmarksløpet", ("ENAT",)),
                                ("Sled-dog race organiser, {city}", ("*",))]},
    "job:Bees": {"shippers": [("Olivarez Honey Bees", ("US",)), ("Koehnen & Sons", ("US",)), ("Arataki Honey", ("NZ",)), ("Apiary, {city}", ("*",))],
                 "consignees": [("Blue Diamond Growers", ("US",)), ("Orchard pollination contractor, {city}", ("*",))]},
    "job:Dolphins": {"consignees": [("SeaWorld Orlando", ("KMCO",)), ("SeaWorld San Diego", ("KSAN",)), ("Georgia Aquarium", ("KATL",)),
                                    ("Marine sanctuary, {city}", ("*",))]},
    "job:Penguins": {"consignees": [("Georgia Aquarium", ("KATL",)), ("Monterey Bay Aquarium", ("KMRY", "KSJC")), ("SEA LIFE London Aquarium", _LON),
                                    ("Oceanogràfic Valencia", ("LEVC",)), ("{city} Aquarium", ("*",))]},
    "job:Teamkit": {"consignees": [("Team stadium equipment staff, {city}", ("*",))]},
    "urgent:Sports": {"consignees": [("Team stadium equipment staff, {city}", ("*",))]},
    "urgent:Data": {"shippers": [("Dell Technologies", ("US", "IE", "MY", "*")), ("Hewlett Packard Enterprise", ("US",)), ("Supermicro", ("US", "TW", "NL")),
                                 ("Lenovo", ("CN", "HU"))],
                    "consignees": [("Equinix {city} data center", ("*",)), ("Digital Realty, {city}", ("US", "GB", "NL", "SG"))]},
    "urgent:Marine": {"shippers": [("Wärtsilä", ("FI", "*")), ("MAN Energy Solutions", ("DE", "*")), ("ABB Turbocharging", ("CH", "*"))],
                      "consignees": [("Ship's agent, port of {city}", ("*",))]},
    "urgent:Power": {"consignees": _UTILITY},
    "short:power": {"consignees": _UTILITY},
    "urgent:Medical": {"consignees": _HOSP},
    "short:factory": {"consignees": _PLANT},
    "short:machinery": {"consignees": _PLANT},
    "short:brewery": {"shippers": [("Paul Mueller Company", ("US",)), ("JV Northwest", ("US",)), ("Krones", ("DE",)), ("GEA Brewery Systems", ("DE", "*"))],
                      "consignees": [("Craft brewery, {city}", ("*",))]},
    "short:xmas_trees": {"shippers": [("Holiday Tree Farms", ("US",)), ("Noble Mountain Tree Farm", ("US",)), ("Christmas tree grower, {city}", ("*",))],
                         "consignees": [("Home Depot", ("US",)), ("Lowe's", ("US", "CA")), ("Christmas tree market, {city}", ("*",))]},
    "short:xmas_market": {"shippers": [("Market stallholders' cooperative, {city}", ("*",))], "consignees": [("{city} Christmas market", ("*",))]},
    "short:toy_drive": {"shippers": [("Toys for Tots (US Marine Corps Reserve)", ("US",)), ("The Salvation Army", ("*",))],
                        "consignees": [("The Salvation Army, {city}", ("*",)), ("Toy drive warehouse, {city}", ("*",))]},
    "short:ramadan_dates": {"shippers": [("Bateel", ("AE", "SA")), ("Al Barakah Dates", ("AE",)), ("Date packing house, {city}", ("*",))]},
    "short:snowmaking": {"shippers": [("TechnoAlpin", ("IT", "AT", "*")), ("DemacLenko", ("IT",)), ("SMI Snowmakers", ("US",)), ("HKD Snowmakers", ("US",))],
                         "consignees": [("Vail Resorts", ("US",)), ("Compagnie des Alpes", ("FR",)), ("Ski resort operations, {city}", ("*",))]},
    "short:harvest_grapes": {"shippers": [("Della Toffola", ("IT", "*")), ("Bucher Vaslin", ("FR", "US")), ("Scharfenberger", ("DE",))],
                             "consignees": [("Winery cooperative, {city}", ("*",))]},
    "short:hotel_restock": {"consignees": [("Resort receiving, {city}", ("*",))]},
    "short:banknotes": {"shippers": [("Bureau of Engraving and Printing", ("KIAD", "KDCA", "KDFW", "KAFW", "US")), ("Crane Currency", ("US",)),
                                     ("De La Rue", ("GB",)), ("Giesecke+Devrient Currency Technology", ("DE",)), ("Banknote printer, {city}", ("*",))]},
    "short:hatching_eggs": {"shippers": [("Aviagen", ("US", "GB")), ("Cobb-Vantress", ("US",)), ("Hy-Line International", ("US",)), ("Hendrix Genetics", ("NL", "*"))],
                            "consignees": [("Tyson Foods hatchery", ("US",)), ("Pilgrim's Pride hatchery", ("US",)), ("Poultry hatchery, {city}", ("*",))]},
    "short:film_kit": {"shippers": [("Panavision", ("US", "GB", "*")), ("ARRI Rental", ("DE", "GB", "US"))],
                       "consignees": [("Film production unit base, {city}", ("*",))]},
    "short:telecom": {"shippers": [("Ericsson", ("SE", "US", "*")), ("Nokia", ("FI", "US", "*")), ("Samsung Networks", ("KR", "US"))],
                      "consignees": [("Verizon", ("US",)), ("AT&T", ("US",)), ("Vodafone", ("GB", "DE", "IT", "ES")), ("Mobile network operator, {city}", ("*",))]},
    "short:maintenance": {"consignees": [("Line maintenance station {city}", ("*",))]},
}


def companies_for(key, side):
    """A theme's own shippers or consignees ("shippers" / "consignees"), or None to use the sector's."""
    return (COMPANIES.get(key) or {}).get(side)


GOODS = {it[0]: (it[4], it[5], it[6], it[7], t["sector"]) for table in (JOB, URGENT, SHORT) for t in table.values() for it in t["items"]}


def goods(contents):
    """(HS code, customs description, packing, density, sector) for a theme item, or None."""
    return GOODS.get(contents)
