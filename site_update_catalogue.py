"""The published PAC site changelog shipped before web editing."""

UPDATES = [{'id': '20261217-cockpit-tablet',
  'date': 'December 17, 2026',
  'kind': 'New feature',
  'title': 'Your dispatch release on a cockpit tablet',
  'body': 'Make a personal tablet key on your profile (Profile › Cockpit tablet) and a cockpit tablet '
          'or EFB can load your release as data: weights and fuel, every unit, shipments, transfers and '
          'the NOTOC, the same figures as the printed paperwork. The key reads your own flights only. '
          'The NOTOC now lists every special load (it used to stop at 12 rows and could miss food or '
          'iced seafood), and leaves out units that are general freight only.',
  'view': 'profile',
  'label': 'Open my profile'},
 {'id': '20261203-load-plan-phone',
  'date': 'December 3, 2026',
  'kind': 'New feature',
  'title': 'Your load plan on your phone, and in PAC ACARS',
  'body': "Copying your cargo into an aircraft's own loader (like the LevelUp 737 BCF) no longer means "
          'jumping in and out of the sim. On My bids, Load plan for your phone opens every unit '
          'position by position, main deck front to back then the lower holds, each with its weight, '
          'sized for a phone, with a QR code to scan. PAC ACARS 1.4.1 adds the same Load plan panel '
          'inside the app. Thanks PDG17 for the idea.',
  'view': 'bids',
  'label': 'My bids'},
 {'id': '20261202-md11f-weights',
  'date': 'December 2, 2026',
  'kind': 'Improvement',
  'title': 'MD-11F: loads that fit under its zero fuel limit',
  'body': "PAC's MD-11F missions now load up to 197,500 lb instead of 202,700. PAC's MD-11F now follows "
          'the FAA type certificate for the 625,500 lb version (max landing 481,500, max zero fuel '
          '451,300). The Rotate MD-11F weighs 253,333 lb empty, so anything heavier went over the limit '
          'and SimBrief quietly trimmed the payload. Your load sheet and OFP now match. The MD-11F is '
          'listed for X-Plane as well as MSFS.',
  'view': 'fleet',
  'label': 'Fleet'},
 {'id': '20261202-interline-page',
  'date': 'December 2, 2026',
  'kind': 'New feature',
  'title': 'Operations › Interline: see where the freight goes',
  'body': "A new page under Operations shows PAC's side of the Interline network. Waiting for PAC "
          'pilots lists freight partner airlines left in our warehouses, with the PAC flight that takes '
          "it on; press it and the freight is ticked on the load sheet for you. Your freight's onward "
          'journey follows what PAC flights left at partner gateways, and who flew it on, through to '
          'delivered. The network shows which airline takes freight on from where.',
  'view': 'interline',
  'label': 'Open Interline'},
 {'id': '20261207-b738-pmdg-zfw',
  'date': 'December 7, 2026',
  'kind': 'Improvement',
  'title': '737-800BCF: max zero fuel weight follows the PMDG aircraft',
  'body': "The 737-800BCF's max zero fuel weight is now 131,375 lb, the PMDG aircraft's figure and the "
          'one SimBrief uses, so the load sheet and the OFP agree. Max take-off (174,200 lb), max '
          'landing (146,300 lb) and the 44,000 lb cargo cap are unchanged. PAC ACARS 1.4.5 checks the '
          'aircraft in the sim against the load sheet before pushback.'},
 {'id': '20261201-b738-boeing-weights',
  'date': 'December 1, 2026',
  'kind': 'Improvement',
  'title': '737-800BCF: one official set of numbers',
  'body': "PAC's 737-800BCF now follows Boeing's airport planning document for its limits (174,200 lb "
          'max takeoff, 146,300 lb max landing, 138,300 lb max zero fuel) and flies to 44,000 lb of '
          "cargo, which is what the PMDG aircraft's loader actually takes (tested in the sim: 34,960 lb "
          'main deck, 4,156 lb forward hold, 5,189 lb aft hold). Load sheets keep each compartment '
          'within those figures, so every plan can be loaded. The official PAC 737-800BCF SimBrief '
          "profile uses the same numbers, and plans use it unless you've set your own airframe. Its "
          'share link is in Downloads.'},
 {'id': '20261201-interline-network',
  'date': 'December 1, 2026',
  'kind': 'Feature',
  'title': 'Interline freight beyond Alaska',
  'body': 'Interline members now publish where they fly on the Interline Bridge. Fly a PAC flight into '
          'one of their gateways (Miami for Florida Air Express, Anchorage for Arctic Air, and more as '
          'members join) and your load carries a little freight they fly the rest of the way, listed on '
          'your load sheet and flight report. It works the other way too: freight members leave at PAC '
          "stations for airports PAC flies to now waits in PAC's warehouses as transfer cargo, so you "
          'can tick it on your load sheet and finish the journey.'},
 {'id': '20261130-simbrief-setup',
  'date': 'November 30, 2026',
  'kind': 'Feature',
  'title': 'My SimBrief setup, and no more quietly trimmed cargo',
  'body': "SimBrief trims your freight to your airframe's Max Cargo Weight without telling you, and "
          'airframes built from a passenger template stop well short (a 737-800 template at 39,985 lb). '
          'Every plan you import is now checked: if SimBrief left cargo behind while the aircraft still '
          'had room, the mission page says so and gives the exact Max Cargo Weight to set. Your '
          'airframes and those checks now live on your profile, under My SimBrief setup.'},
 {'id': '20261130-landing-headline',
  'date': 'November 30, 2026',
  'kind': 'Feature',
  'title': 'Lead with G instead of FPM',
  'body': "Vertical speed isn't the only way to judge a landing: G-force says how hard the aircraft "
          "actually hit, and it's what airlines use for hard-landing checks. In Settings you can now "
          'choose your landing headline: vertical speed (fpm) or G-force. Your choice leads on your '
          'flight debriefs, landing cards, logbook and in PAC ACARS 1.4, with its own verdict (under '
          '1.3 G smooth, 1.3–1.6 firm, 1.6–2.0 hard, 2.0+ very hard). The other number is always shown '
          "too, and grades don't change. Discord arrival posts now show both. Thanks to thunder175 for "
          'the idea.'},
 {'id': '20261130-acars-140',
  'date': 'November 30, 2026',
  'kind': 'Feature',
  'title': 'PAC ACARS 1.4: the Flight deck layout',
  'body': 'PAC ACARS 1.4 puts everything on one screen: live data on the left, the map in the middle '
          'and ACARS messages on the right, with no empty space and no scrolling on a wide window. '
          "There's also a progress bar with top of descent and ETA, live fuel against your OFP "
          "(including the fuel you'll land with), an envelope panel with PAC's estimate of the max "
          'altitude for your current weight, and a vertical profile under the map. After landing, the '
          'debrief shows pitch, bank and speed at the moment of contact. Update from inside PAC ACARS '
          'when it offers 1.4.0.',
  'view': 'downloads',
  'label': 'Open Downloads'},
 {'id': '20261129-own-airframe-weight',
  'date': 'November 29, 2026',
  'kind': 'Improvement',
  'title': 'Loads and cruise levels that fit your own aircraft',
  'body': 'SimBrief airframes differ by thousands of pounds: the PMDG 737-800BCF weighs about 4,500 lb '
          "more empty than SimBrief's generic 737-800. Once you've filed 3 flights on a type with an "
          'OFP, the load sheet weighs the aircraft the way your own SimBrief airframe does, so a full '
          'load no longer puts you over the max zero fuel weight. The suggested cruise level now also '
          'accounts for weight: a heavy aircraft is offered a lower first level (a 737-800 near max '
          'take-off weight gets about FL330, not FL370), with step climbs later. Tip: save your '
          "add-on's SimBrief airframe under Downloads › SimBrief airframes, and the SimBrief button "
          'will use it. Thanks to Rayman for the detailed report.',
  'view': 'downloads',
  'label': 'Open Downloads'},
 {'id': '20261129-acars-130',
  'date': 'November 29, 2026',
  'kind': 'Feature',
  'title': 'PAC ACARS 1.3: sharper landings, themes and a wide layout',
  'body': 'PAC ACARS 1.3 reads MSFS on every simulator frame instead of one value at a time, so '
          'touchdown G, bounces and the moment of contact are measured far more precisely. It reads the '
          "Fenix A320's own light and brake switches and no longer warns about PMDG or iFly lights it "
          "can't see. On X-Plane, a replay is no longer recorded and G is averaged over a quarter "
          "second, so a one-frame spike doesn't read as a hard landing. Settings now has an Appearance "
          'section with Light, Night cockpit (amber on black) and Follow Windows themes, and a Wide '
          'layout that puts dispatch and messages beside the map. Update from inside PAC ACARS when it '
          'offers 1.3.0.',
  'view': 'downloads',
  'label': 'Open Downloads'},
 {'id': '20261129-handed-to-pra',
  'date': 'November 29, 2026',
  'kind': 'Feature',
  'title': 'See your PRA freight reach its village',
  'body': "When you fly into one of PRA's gateways (Anchorage, Athens, Port Moresby, Boise or "
          'Keflavík), your flight report now has a Freight you brought in for PRA section. It lists '
          "each piece you carried for PRA's strips and where it is now: waiting at the gateway for a "
          'PRA pilot, on its way, or delivered, with the PRA flight that took it and the day it '
          'arrived.',
  'view': 'logbook',
  'label': 'Open your logbook'},
 {'id': '20261129-transfer-on-top',
  'date': 'November 29, 2026',
  'kind': 'Improvement',
  'title': 'Transfer cargo goes on top of your load',
  'body': "Freight you pick up from a station's warehouse on the load sheet now rides on top of the "
          "flight's own cargo, as long as the aircraft can lift both. Before, it took the place of the "
          "flight's own cargo. The limit is the most your aircraft can carry on that leg: its max "
          'payload, max zero fuel weight, and take-off and landing weights with the fuel planned. Past '
          "that, the flight's own cargo is trimmed. If you already have an OFP, generate it again so "
          'SimBrief plans the extra weight. Thanks to captaincrazy for the idea.'},
 {'id': '20261129-direct-first',
  'date': 'November 29, 2026',
  'kind': 'Improvement',
  'title': 'Find their freight puts direct flights first',
  'body': "Find their freight now lists flights straight to the freight's destination first, then "
          'flights that hand it to a truck, then flights that need another PAC flight onward. A red tag '
          "warns when a routing can't make the deadline, and an amber one when the truck or onward leg "
          'leaves little room.',
  'view': 'stations',
  'label': 'Open Warehouses and lanes'},
 {'id': '20261129-bring-home',
  'date': 'November 29, 2026',
  'kind': 'Feature',
  'title': 'Bring it home ferry jobs',
  'body': 'When a PAC aircraft is parked somewhere no PAC flights for its type leave from, after a '
          'charter for example, the job board now posts a Bring it home ferry to the nearest station '
          'that has them. It pays a $250 ferry bonus and stays on the board each day until someone '
          'flies it.',
  'view': 'missions',
  'label': 'Open the job board'},
 {'id': '20261129-pra-gateways',
  'date': 'November 29, 2026',
  'kind': 'Feature',
  'title': 'PRA takes PAC freight on from five airports',
  'body': 'Pagani Remote Aviation now picks up PAC freight at Athens, Port Moresby, Boise and Keflavík '
          "as well as Anchorage. Flights into those airports carry a few pieces for PRA's strips and "
          'islands: Greek island pharmacies and water plants, Papua New Guinea clinics and coffee '
          "growers, Idaho ranger stations and outfitters, and Iceland's fish plants and harbours. Once "
          'your flight is accepted, the pieces go to the Interline Bridge, and PRA pilots fly them the '
          'rest of the way. Iceland is also a new PRA region.'},
 {'id': '20261129-leave-units',
  'date': 'November 29, 2026',
  'kind': 'Feature',
  'title': 'Leave units behind on the load sheet',
  'body': "Over a weight limit? On the load sheet's Cargo manifest tab, tick Leave on any unit to leave "
          'it at the station. The weights, limits and balance update straight away, the rest of the '
          'load is balanced again, and what you left waits in the warehouse as freight for another '
          'flight once you file. Untick it to load it again. Transfer cargo still has its own boxes, '
          'and at least one unit has to fly. Thanks to Rayman for the idea.'},
 {'id': '20261129-payload-mzfw',
  'date': 'November 29, 2026',
  'kind': 'Fix',
  'title': 'Full loads no longer go over the zero fuel weight',
  'body': 'A big consignment could fill an aircraft to its published max payload and still put it over '
          'its max zero fuel weight, because PAC aircraft in SimBrief weigh more empty than the '
          'published figures assume. The load sheet now loads only what fits under the limit and says '
          'why; the rest waits at the station. The load sheet also now says where to rearrange units: '
          'request the flight, then open the load planner from My bids and drag units or press '
          'Auto-load.'},
 {'id': '20261128-account-freight',
  'date': 'November 28, 2026',
  'kind': 'Improvement',
  'title': 'Find their freight shows the right flights',
  'body': 'On Warehouses and lanes, Find their freight on a slipping account now shows only the flights '
          "that can carry that shipper's freight, not every departure from the station. Each one is "
          "tagged with the shipment it carries, where it's going and when it's due, and when you open "
          'the flight the freight is already ticked on the load sheet (untick it to leave it). If no '
          'flight on the board can take it, the page says so. Your flight debrief also has a new '
          'Accounts section: every shipper you flew for, delivered on time or late, their score before '
          'and after, their tier, and how many on-time deliveries they need for the next tier.'},
 {'id': '20261128-booking-step',
  'date': 'November 28, 2026',
  'kind': 'Feature',
  'title': 'New Mission & aircraft step',
  'body': 'Planning a flight now starts with one screen instead of the Briefing and Aircraft tabs. You '
          'get the mission and its one rule that matters (deadline, special handling, conflict zone), '
          'every type with its range, so you can see which ones reach the destination with the load, '
          "the tail parked at your station, a load bar, and when you'd land or need to leave by. A map "
          "shades the chosen type's range from the departure airport. The Load sheet and SimBrief steps "
          'are unchanged.',
  'view': 'missions',
  'label': 'Plan a flight'},
 {'id': '20261128-landing-g-limits',
  'date': 'November 28, 2026',
  'kind': 'Change',
  'title': 'Fairer hard-landing limits',
  'body': 'A firm but normal landing no longer grounds your aircraft. The G limit for a hard-landing '
          'inspection goes from 2.0 to 2.5 G, and structural damage from 2.6 to 3.0 G, closer to real '
          "airline limits. The sim's G reading is spikier than a real aircraft's. The descent-rate "
          'limits stay at -600 fpm (inspection) and -1000 fpm (structural). Type checkrides and the '
          'PIREP review flag now allow up to 2.0 G.',
  'view': 'handbook',
  'label': 'Read the handbook'},
 {'id': '20261126-job-variety',
  'date': 'November 26, 2026',
  'kind': 'Improvement',
  'title': 'Many more kinds of work on the job board',
  'body': 'The job board now draws on more than 80 cargo stories, up from 26: hub overflow and rail '
          "strikes, launch-day consoles and a bestseller's first print run, fine wine, truffles and "
          'hypercars, sled dogs, dolphins and penguins, transplant flights and field hospitals, drought '
          'and winter relief, and tours for orchestras, circuses, esports finals and trade shows.',
  'view': 'missions',
  'label': 'Browse the job board'},
 {'id': '20261126-short-hop-stories',
  'date': 'November 26, 2026',
  'kind': 'Improvement',
  'title': 'More variety on short-haul heavies',
  'body': 'Short-haul heavy jobs now draw on about 30 stories instead of four: sort-center overflow, '
          'roads closed by snow, a concert rig overnight, banknotes for the central bank, a museum '
          'exhibition on tour and more. Seasonal ones appear in their season, like Christmas trees and '
          'market stock now, Lunar New Year blossoms and salmon season later, and each comes with its '
          'own handling notes.',
  'view': 'missions',
  'label': "See today's jobs"},
 {'id': '20261115-radio-cheatsheet',
  'date': 'November 15, 2026',
  'kind': 'New feature',
  'title': 'Radio cheat sheet, built for your flight',
  'body': 'New to talking to ATC on VATSIM? Open your dispatch release and grab the 🗒️ Radio cheat '
          'sheet — a full gate-to-gate guide (clearance, push, taxi, takeoff, handoffs, approach, '
          'landing) with exactly what to say and what you’ll hear back, prefilled with your callsign, '
          'airports and wind-favoured runways. Anything ATC assigns stays as a [bracket] to fill in. '
          'Print it or save as PDF. Also at /radio.',
  'view': 'acars',
  'label': 'Open ACARS'},
 {'id': '20261114-unicom-live',
  'date': 'November 14, 2026',
  'kind': 'Improvement',
  'title': 'Unicom calls: smarter and on the ACARS page',
  'body': 'The Unicom call generator now fills your runway automatically from the wind, says the '
          'airport’s spoken name in Voice mode (“Memphis traffic”), and — while PAC ACARS is running — '
          'highlights the exact call for your current phase of flight — and on IVAO it fills in your '
          'next waypoint and ETA on the enroute calls. There’s also a 📻 Unicom calls button right on '
          'the ACARS page now, not just the dispatch release.',
  'view': 'acars',
  'label': 'Open ACARS'},
 {'id': '20261114-unicom-gen',
  'date': 'November 14, 2026',
  'kind': 'New feature',
  'title': 'Unicom calls built from your flight',
  'body': 'No controller online? Open your dispatch release and hit “📻 Unicom calls” — it builds every '
          'call for you, prefilled with your callsign, airports, runways and cruise. Pick VATSIM or '
          'IVAO and Text or Voice, then copy each call straight into the sim. Also at /unicom/flight.',
  'view': 'downloads',
  'label': 'Open Downloads'},
 {'id': '20261113-unicom',
  'date': 'November 13, 2026',
  'kind': 'New feature',
  'title': 'Unicom cheat sheet (no ATC online)',
  'body': "Flying on VATSIM or IVAO with no controller on? There's a new printable cheat sheet for "
          'Unicom 122.800: what to do and exactly what to say, phase by phase, with copy-paste text '
          'calls. Find it under Learn → Downloads & cheat sheets, or open /unicom.',
  'view': 'downloads',
  'label': 'Open Downloads'},
 {'id': '20261113-status',
  'date': 'November 13, 2026',
  'kind': 'New feature',
  'title': '/status in Discord',
  'body': 'Type /status anywhere in the PAC Discord to see your day at a glance: where you are, where '
          "you're sleeping tonight, your booked flight or trip leg, your wallet and what's left for "
          'your next rank. Only you see the reply. Link your account first with /link (the code is in '
          'Settings).'},
 {'id': '20261113-monthly',
  'date': 'November 13, 2026',
  'kind': 'New feature',
  'title': 'Your monthly PAC report',
  'body': "On the 1st of every month you'll get an email about your month with PAC: flights, hours, "
          'cargo moved, best landing, average score and earnings, plus how the whole airline did. The '
          'first one arrives December 1. Every email has a one-click link to turn them off.'},
 {'id': '20261113-hoppie',
  'date': 'November 13, 2026',
  'kind': 'New feature',
  'title': 'Loadsheet to the cockpit (Hoppie ACARS)',
  'body': "PAC Load Control (PACLD) can now send your final loadsheet straight to your aircraft's "
          'ACARS: weights, CG, limits and trim, as a real load controller would. Use 📡 Send loadsheet '
          'to cockpit on the dispatch release, tick Auto-send to have it arrive when you start PAC '
          'ACARS, or send REQ LOADSHEET to PACLD from the cockpit. With Auto-send on, PAC Ops (PACOPS) '
          'also confirms your OUT/OFF times with an ETA after takeoff and your ON/IN times at the gate. '
          "Log on to Hoppie in the aircraft with your own code and the flight's callsign.",
  'view': 'acars',
  'label': 'Open ACARS'},
 {'id': '20261113-new-edition',
  'date': 'November 13, 2026',
  'kind': 'Improvement',
  'title': 'Request a new loadsheet edition',
  'body': 'Changed something after signing the dispatch release? Request new edition reopens it, '
          'recalculates the figures and lets you sign again. It works at the gate even with PAC ACARS '
          'running, and locks from pushback, like the real thing.'},
 {'id': '20261113-a300-cg',
  'date': 'November 13, 2026',
  'kind': 'Improvement',
  'title': 'A300-600F balance matches the aircraft',
  'body': "The A300's load sheet CG is now calibrated against the iniBuilds EFB at light and heavy "
          'loads (within about 0.1% MAC), and the load sheet checks it against the real 15–34% MAC '
          'limits.'},
 {'id': '20261113-crew-rest',
  'date': 'November 13, 2026',
  'kind': 'New feature',
  'title': 'Crew rest and hotels',
  'body': 'Away from your home base? On a trip, PAC pays your hotel. At KCVG headquarters there are 6 '
          'free crew rest rooms, first come, first served. Anywhere else by choice: night 1 is free, '
          'nights 2 to 4 are paid from your wallet at the local rate, then charges stop. Your Dashboard '
          "shows where you're staying tonight.",
  'view': 'dashboard',
  'label': 'Open Dashboard'},
 {'id': '20261113-badge-signin',
  'date': 'November 13, 2026',
  'kind': 'New feature',
  'title': 'Badge sign-in',
  'body': 'Skip the password: issue your crew badge to your computer (Profile → Sign in with this '
          "badge), then drag your badge onto the reader to sign in. Beep, green light, you're in. You "
          'can also have the site ask for your badge every time you visit.',
  'view': 'profile',
  'label': 'Open my profile'},
 {'id': '20261112-crew-badges',
  'date': 'November 12, 2026',
  'kind': 'New feature',
  'title': 'Crew badges for everyone, redesigned',
  'body': "Every pilot's crew page now shows their crew badge, and the badge has a realistic new look: "
          'fine-line security pattern, microprint, a holographic photo with a verification seal, a '
          'chip, signature and issue stamp. Your badge number now follows your home base, and Download '
          'badge saves the front and back.',
  'view': 'profile',
  'label': 'See my badge'},
 {'id': '20261113-daynight',
  'date': 'November 13, 2026',
  'kind': 'New feature',
  'title': 'Day and night on the live map',
  'body': 'The live map and globe have a ☀︎ Day / night button showing where the sun is up right now, '
          'with dawn and dusk twilight bands, updated every minute.',
  'view': 'live',
  'label': 'Open the live map'},
 {'id': '20261113-od-swap',
  'date': 'November 13, 2026',
  'kind': 'Improvement',
  'title': 'From / To search with a swap button',
  'body': 'The scheduled network now has separate From and To boxes, and ⇄ reverses the direction in '
          'one click.',
  'view': 'missions',
  'label': 'Find a flight'},
 {'id': '20261113-cargo-late',
  'date': 'November 13, 2026',
  'kind': 'Improvement',
  'title': 'Cargo is late only if it misses its own deadline',
  'body': "Each shipment is now judged against its own promised delivery time, not the flight's block "
          'time. Shipments wrongly marked late before have been corrected, and the shipper complaints '
          'they caused were withdrawn.'},
 {'id': '20261113-hubs',
  'date': 'November 13, 2026',
  'kind': 'New feature',
  'title': 'PAC can open new hubs',
  'body': 'Management can now open new PAC hubs where pilots fly most. A new hub gets missions, trips, '
          'cargo orders and a warehouse, and you can choose it as your home base.'},
 {'id': '20261113-discord-flights',
  'date': 'November 13, 2026',
  'kind': 'Improvement',
  'title': 'Cleaner flight posts in Discord',
  'body': 'Each flight posts once when you take off and once when you land in #flight-log, never '
          'twice.'},
 {'id': '20261113-network-nav',
  'date': 'November 13, 2026',
  'kind': 'Improvement',
  'title': 'Easier way back from the network pages',
  'body': 'The Cargo network and tracking pages now have a ← Back to PAC button and menu links, and '
          'network buttons inside the site keep the left menu. Thanks, Alex!'},
 {'id': '20261104-acars-11',
  'date': 'November 4, 2026',
  'kind': 'New feature',
  'title': 'PAC ACARS 1.1',
  'body': 'A moving map, a landing debrief after every touchdown, landing practice (circuits and '
          'touch-and-goes, never filed), stable approach checks at 1,000 and 500 ft, SOP reminders, '
          'fuel checks against your SimBrief plan and your PAC flight in your Discord status. Install '
          '1.1 from Downloads once: from then on PAC ACARS updates itself.',
  'view': 'downloads',
  'label': 'Get PAC ACARS 1.1'},
 {'id': '20261104-academy',
  'date': 'November 4, 2026',
  'kind': 'New feature',
  'title': 'PAC Academy',
  'body': "Free, interactive 737-800 training: PAC's standard startup flow (based on Boeing's normal "
          'procedures) and 22 lessons on every panel of the cockpit, with real screenshots. Open to '
          'everyone, members or not, under Resources → PAC Academy.',
  'view': '/academy/',
  'label': 'Open PAC Academy'},
 {'id': '20261103-group-flight',
  'date': 'November 3, 2026',
  'kind': 'New feature',
  'title': 'An optional weekly group flight',
  'body': "Each week there's one suggested route under Crew room → Group flight. It's entirely "
          "optional: fly it at the set time (Saturdays at 23:00 UTC) if you'd like company, or on your "
          'own any time that weekend, offline or online, with or without voice chat. It goes out from '
          'Cincinnati one week and back home the next, and everyone who flies it shows on the page.'},
 {'id': '20261103-globe',
  'date': 'November 3, 2026',
  'kind': 'New feature',
  'title': 'The live map as a globe',
  'body': 'Operations → Live map now has a Flat map / Globe switch. Spin the globe to follow PAC '
          'flights and the parked fleet, with long routes drawn as they really curve. The station '
          'buttons and filters work on both, and your choice is remembered on this computer.'},
 {'id': '20261103-sports',
  'date': 'November 3, 2026',
  'kind': 'New feature',
  'title': 'Sports and events missions',
  'body': "A new Sports and events category on the mission board. Fly a hometown pro team's equipment "
          'to its games abroad (football, basketball, hockey and baseball, each in its real season), '
          "European clubs' summer tours, stock cars to Mexico City, motorcycle grand prix flyaways, "
          'bobsleds for the winter World Cup, show-jumping horses and stadium concert tours. Each comes '
          'with its own handling notes.',
  'view': 'missions',
  'label': 'Find a sports mission'},
 {'id': '20261103-missions',
  'date': 'November 3, 2026',
  'kind': 'New feature',
  'title': 'Six urgent requests and new kinds of work',
  'body': 'Up to six urgent requests at a time, with new kinds: ship engine parts, grid repairs after a '
          'blackout, antivenom, rescue team equipment, servers for a failed data center, race team '
          "spares and team equipment for tomorrow's game. The mission board adds durian and mango "
          'seasons, sashimi tuna, Alaskan king crab, fashion weeks, the 11.11 shopping festival, '
          'smartphone launches, ship spares, data-center builds, Indian Ocean cyclone relief, rhino '
          'reintroductions, honeybees and new hot-and-high challenge airports in Africa.',
  'view': 'missions',
  'label': 'See the mission board'},
 {'id': '20261103-divisions',
  'date': 'November 3, 2026',
  'kind': 'New feature',
  'title': 'Fleet divisions',
  'body': 'The fleet is now organized in four divisions: PAC Feeder (the 737s), PAC Mainline (A300, '
          '757, 767), PAC Heavy (MD-11, 777F, 747-400F and 747-8F) and PAC Heritage (727s, 737-200 and '
          '747-200). They show on the Fleet page, on every flight, in your logbook and in My stats, and '
          'the mission board can show one division at a time. Your rank and ratings still decide what '
          'you fly.',
  'view': 'fleet',
  'label': 'Meet the divisions'},
 {'id': '20261103-roster',
  'date': 'November 3, 2026',
  'kind': 'New feature',
  'title': 'Public roster and flight log',
  'body': 'Crew room now has a Roster and flight log page that anyone can see: every active pilot '
          "(first name and initial only), rank, hours and the airline's latest accepted flights. It's "
          'part of getting PAC listed with VATSIM and IVAO.',
  'view': 'roster',
  'label': 'Open the roster'},
 {'id': '20261102-partner-photos',
  'date': 'November 2, 2026',
  'kind': 'New feature',
  'title': 'Partner flights look the part',
  'body': 'Fly for FedEx, UPS, Atlas, Cathay, Emirates or Qatar and your landing and takeoff cards now '
          "show a real photo of that airline's aircraft, with its logo and Flown for on the card. "
          "Partner flights also use the partner's real registrations in SimBrief, on your paperwork and "
          'in your logbook.',
  'view': 'logbook',
  'label': 'Logbook'},
 {'id': '20261103-faster',
  'date': 'November 3, 2026',
  'kind': 'Improvement',
  'title': 'A faster website',
  'body': "Pages for signed-in pilots load several times faster, and your browser now keeps the site's "
          'files instead of checking each one on every visit. A website update or restart also no '
          "longer drops a flight you're tracking: PAC ACARS picks it straight back up.",
  'view': 'dashboard',
  'label': 'Back to your dashboard'},
 {'id': '20261103-downloads',
  'date': 'November 3, 2026',
  'kind': 'Improvement',
  'title': 'Find your livery faster',
  'body': 'Downloads now filters liveries by simulator and aircraft, and remembers your choice. Links '
          'in descriptions are clickable.',
  'view': 'downloads',
  'label': 'Open Downloads'},
 {'id': '20261103-handbook',
  'date': 'November 3, 2026',
  'kind': 'Improvement',
  'title': 'Handbook brought up to date',
  'body': 'The pilot handbook now covers the four-tab flight planning page and Generate OFP, the full '
          'scoring table, checkride and direct-entry rules, divisions and partner flights. A printable '
          'PDF (v1.3) is in Downloads.',
  'view': 'handbook',
  'label': 'Read the handbook'},
 {'id': '20261028-training',
  'date': 'October 28, 2026',
  'kind': 'New feature',
  'title': 'Your checkride. Your choice of airport.',
  'body': 'Company-funded checkrides now offer dedicated training at supported airports or an available '
          'fleet aircraft with free positioning travel. Same standards, free retakes, no paid ferry '
          'needed. Dedicated sessions leave the operational fleet and your normal station untouched.',
  'view': 'career/qualifications',
  'label': 'Start a checkride'},
 {'id': '20261027-dashboard-crew',
  'date': 'October 27, 2026',
  'kind': 'New feature',
  'title': 'Your next crew flight, on the dashboard',
  'body': 'See the next three crew flights with UTC and local departure times, open places and your '
          'participation status. View or join a flight and download a calendar entry. Calendar '
          'downloads are snapshots; check the board for later changes.',
  'view': 'dashboard',
  'label': 'See upcoming crew flights'},
 {'id': '20261027-plan-with-crew',
  'date': 'October 27, 2026',
  'kind': 'Improvement',
  'title': 'Take a mission straight to Fly Together',
  'body': 'Choose Plan with crew in mission details to pre-fill the route and selected aircraft type. '
          'Add your departure time and simulator setup before posting. A crew post does not reserve an '
          'aircraft.',
  'view': 'missions',
  'label': 'Choose a mission'},
 {'id': '20261027-reservations',
  'date': 'October 27, 2026',
  'kind': 'Improvement',
  'title': 'See who has an aircraft reserved',
  'body': 'Aircraft views now show the pilot, flight and planned route when booking details are '
          'available. Live ACARS reporting distinguishes flying from ground operations. Availability is '
          'checked again when you book.',
  'view': 'fleet',
  'label': 'Check the fleet'},
 {'id': '20261027-fly-together',
  'date': 'October 27, 2026',
  'kind': 'New feature',
  'title': 'Find someone to fly with',
  'body': 'Post a shared-cockpit or group flight under Crew room → Fly together. Include your '
          'simulator, add-on and an optional Discord username. Join or leave a flight, manage your crew '
          'and close finished plans. Past departures leave the upcoming list automatically. Bookings, '
          'qualifications and flight credit remain separate.',
  'view': 'crewplans',
  'label': 'Open Fly together'},
 {'id': '20261027-parked-fleet',
  'date': 'October 27, 2026',
  'kind': 'New feature',
  'title': 'Find your next aircraft on the map',
  'body': 'Toggle the parked fleet on the Live map to see aircraft grouped at their recorded airport. '
          'Filter by type, qualifications or availability, then find departures, arrange pilot travel '
          'or request an aircraft-delivery quote before confirming payment.',
  'view': 'live',
  'label': 'Explore the fleet map'},
 {'id': '20261026-flight-debrief',
  'date': 'October 26, 2026',
  'kind': 'Improvement',
  'title': 'Understand your flight, not just your score',
  'body': 'Your PIREP now explains recorded deductions, highlights what went well and summarizes '
          'shipment timing. Section shortcuts make landing, takeoff and replay details easier to reach. '
          'Scores and pay are unchanged; unverified cargo condition and customer handover are clearly '
          'identified.',
  'view': 'logbook',
  'label': 'Review your flights'},
 {'id': '20261025-short-heavy',
  'date': 'October 25, 2026',
  'kind': 'New feature',
  'title': 'Heavy freighters. Short sectors.',
  'body': 'Find 100–300 NM heavy cargo jobs using the Short-haul heavies filter on Today’s Ops or the '
          'Job board. Four rotating cargo scenarios, estimated block time and 80 handling points '
          'included in the reward. Routes favor stations with an available heavy at generation time; '
          'availability can change.',
  'view': 'missions',
  'label': 'Find short-haul heavy jobs'},
 {'id': '20261022-preparation',
  'kind': 'New feature',
  'title': 'Your flight preparation, in one place',
  'body': 'My bids now shows your assigned aircraft, recorded pilot location, release signature and '
          'ACARS tracking connection, with actions for each step.',
  'view': 'bids',
  'label': 'Open My bids'},
 {'id': '20261022-cargo',
  'kind': 'Improvement',
  'title': 'Know the cargo before you book',
  'body': 'Mission details bring the cargo brief and any arrival deadline together. Booking expiry is '
          'shown separately from delivery time.',
  'view': 'missions',
  'label': 'Browse missions'},
 {'id': '20261022-patches',
  'kind': 'New feature',
  'title': 'Choose your featured patches',
  'body': 'Feature up to three owned shop patches on your profile and crew badge, and arrange their '
          'order. All your purchases stay in your collection.',
  'view': 'shop',
  'label': 'Open the shop'}]
