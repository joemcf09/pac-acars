"""Where a themed mission can go, and for a few, where it can start.

A circus tours cities, not Utqiaġvik; Grand Prix freight goes to a Grand Prix; refugee shelter goes where there are
camps, not to Zurich; a satellite flies to a launch site. The job board (va._cargo_job) and urgent requests
(va.urgent_fits) pick only destinations that pass their theme's rule. Airports not in PAC's data are simply never
chosen. Rules read the airport's ICAO, country, latitude and size from data/airports.json.
"""
import datetime as dt
import time

# Major metropolitan airports: world tours, trade shows, blockbuster exhibitions, auction houses, big-city hospitals.
METRO = {
    "KJFK", "KEWR", "KLGA", "KLAX", "KORD", "KATL", "KDFW", "KIAH", "KMIA", "KSFO", "KSEA", "KBOS", "KIAD", "KDCA", "KPHL", "KPHX",
    "KDEN", "KMSP", "KDTW", "KLAS", "KSAN", "KMCO", "KCLT", "KBWI", "KSTL", "KMCI", "KIND", "KCVG", "KPIT", "KTPA", "KAUS", "KBNA",
    "KPDX", "KSLC", "KMSY", "KCLE", "KCMH", "KRDU", "KSAT", "PHNL", "PANC",
    "CYYZ", "CYUL", "CYVR", "CYYC", "CYEG", "CYOW", "MMMX", "MMGL", "MMMY", "MPTO", "SKBO", "SPJC", "SCEL", "SAEZ", "SBGR", "SBGL",
    "SBBR", "SEQM", "MUHA", "TJSJ",
    "EGLL", "EGKK", "EGSS", "EGCC", "EGPH", "EIDW", "LFPG", "LFPO", "LFML", "LFLL", "EDDF", "EDDM", "EDDB", "EDDH", "EDDL", "EDDK",
    "EDDS", "EHAM", "EBBR", "ELLX", "LSZH", "LSGG", "LOWW", "LKPR", "EPWA", "LHBP", "LIMC", "LIML", "LIRF", "LIPZ", "LEMD", "LEBL",
    "LPPT", "LGAV", "LTFM", "LTAC", "EKCH", "ESSA", "ENGM", "EFHK", "UUEE", "UKBB", "LROP", "LBSF",
    "OMDB", "OMDW", "OMAA", "OTHH", "OERK", "OEJN", "OBBI", "OKKK", "OJAI", "LLBG", "HECA", "DNMM", "HKJK", "FAOR", "FACT", "GMMN",
    "VHHH", "ZBAA", "ZBAD", "ZSPD", "ZSSS", "ZGGG", "ZGSZ", "RCTP", "RKSI", "RJTT", "RJAA", "RJBB", "RJGG", "WSSS", "WMKK", "VTBS",
    "WIII", "RPLL", "VVNB", "VVTS", "VIDP", "VABB", "VOBL", "VOMM", "OPKC", "VGHS", "YSSY", "YMML", "YBBN", "YPPH", "YPAD", "NZAA",
}
# Capitals: embassies and central banks.
CAPITALS = {
    "KIAD", "KDCA", "CYOW", "MMMX", "MPTO", "SKBO", "SPJC", "SCEL", "SAEZ", "SBBR", "SEQM", "SLLP", "MUHA", "MKJP", "MDSD", "TJSJ",
    "EGLL", "EIDW", "LFPG", "EDDB", "EHAM", "EBBR", "ELLX", "LSZB", "LOWW", "LKPR", "EPWA", "LHBP", "LIRF", "LEMD", "LPPT", "LGAV",
    "LTAC", "EKCH", "ESSA", "ENGM", "EFHK", "EETN", "EVRA", "EYVI", "LROP", "LBSF", "LYBE", "LDZA", "LJLJ", "LZIB", "UUEE", "UKBB",
    "OMAA", "OTHH", "OERK", "OBBI", "OKKK", "OJAI", "OOMS", "LLBG", "HECA", "DNAA", "HKJK", "HAAB", "FAOR", "GMMN", "DTTA", "DAAG",
    "GOBD", "DGAA", "FKYS", "FZAA", "FTTJ", "HTDA", "HUEN", "FMMI", "ZBAA", "RKSI", "RJTT", "RCTP", "VHHH", "WSSS", "WMKK", "VTBS",
    "WIII", "RPLL", "VVNB", "VIDP", "VGHS", "OPIS", "VNKT", "VCBI", "YSCB", "NZWN", "UBBB", "UAAA", "UZTT",
}
FASHION = {"KJFK", "KEWR", "KLAX", "EGLL", "LFPG", "LIMC", "LIML", "RJTT", "RJAA", "ZSPD", "RKSI", "OMDB", "YSSY", "EKCH", "EDDB", "SBGR"}
AUCTION = {"KJFK", "KEWR", "EGLL", "VHHH", "LSGG", "LFPG", "WSSS", "ZSPD", "KORD", "KLAX", "LFLL"}
# Grand Prix and other major race circuits' airports (missiongen.RACE_CALENDAR plus IndyCar and NASCAR country).
# Formula 1's circuits (missiongen.RACE_CALENDAR): "Grand Prix freight" goes only there.
GRAND_PRIX = {"YMML", "ZSPD", "RJGG", "OBBI", "OEJN", "KMIA", "LEBL", "CYUL", "LOWW", "EGSS", "LHBP", "EBLG", "EHAM", "LIMC", "UBBB",
              "WSSS", "KAUS", "MMMX", "SBGR", "KLAS", "OTHH", "OMAA"}
RACING = {"YMML", "ZSPD", "RJGG", "RJBB", "OBBI", "OEJN", "KMIA", "LEBL", "CYUL", "LOWW", "EGSS", "EGLL", "LHBP", "EBLG", "EHAM",
          "LIMC", "UBBB", "WSSS", "KAUS", "MMMX", "SBGR", "KLAS", "OTHH", "OMAA", "KIND", "KCLT", "WMKK"}
# Cycling's stage races start in Europe, plus the Tour Down Under, the UAE Tour and Colombia's races.
CYCLING_COUNTRIES = {"FR", "IT", "ES", "BE", "NL", "CH", "AT", "DE", "GB", "DK", "PL", "SI", "PT", "AU", "AE", "CO", "NO"}
RODEO = {"KDEN", "KDFW", "KIAH", "KSAT", "KAUS", "KOKC", "KTUL", "KABQ", "KPHX", "KTUS", "KLAS", "KBOI", "KSLC", "KCYS", "KRAP",
         "KBIL", "KABI", "KAMA", "KLBB", "KELP", "KFAT", "KRNO", "KGJT", "CYYC", "CYEG", "CYXE", "SBGR", "SBRP", "YBBN", "YBTL", "YMML"}
MINING = {"YPPD", "YPKG", "YNWN", "YPPH", "YPKA", "YBMA", "YBRK", "SCFA", "SCCF", "SPQU", "SLLP", "CYZF", "CYMM", "CYXE",
          "CYQT", "PAFA", "PAKN", "FAOR", "FALW", "FLND", "FZQA", "ZMUB", "SBCF", "SBMA", "SBBE", "BGSF", "UHMM", "UOOO", "KELY", "KEKO"}
LAUNCH = {"SOCA", "KMLB", "KCOF", "KTTS", "KVBG", "KSMX", "NZNR", "RJFG", "VOMM", "UAOO", "ZPPP", "KMCO"}
OBSERVATORY = {"PHTO", "PHKO", "SCFA", "SCSE", "KTUS", "GCLA", "GCXO", "GCTS", "FACT", "YSDU"}
AEROSPACE = {"KPAE", "KBFI", "KCHS", "KICT", "KMOB", "KDAL", "LFBO", "EDHI", "EDDH", "LEZL", "LEGT", "EGNR", "ZBTJ", "CYMX", "CYUL",
             "SBSJ", "LIBG", "LIRN", "KSAV", "KTUL", "CYYZ", "KMKE"}
FABS = {"RCTP", "RCMQ", "RCKH", "KPHX", "KAUS", "KCMH", "KALB", "KBOI", "KPDX", "EDDC", "LFLS", "EHEH", "RKSI", "RJFT", "WSSS",
        "WMKP", "VOBL", "VAAH", "LIMC", "EIDW", "KSYR"}
# Gateways to the polar research stations: Antarctic programmes' staging airports and the High Arctic.
POLAR = {"NZCH", "SCCI", "SAWH", "YMHB", "FACT", "ENSB", "BGSF", "BGTL", "PAFA", "PABR", "CYRB", "CYFB", "ENTC"}
# Sled-dog racing: Alaska, the Yukon and Northwest Territories, Nunavut, Greenland and the Nordic north.
SLED = {"PANC", "PAFA", "PAOM", "PABE", "PAOT", "CYXY", "CYZF", "CYFB", "CYEV", "BGSF", "BGGH", "ENAT", "ENTC", "ENEV", "EFRO",
        "EFKT", "EFIV", "ESNQ", "ESPA", "ESNZ"}
# Where the humanitarian work is: camps, outbreaks, droughts, storms and hard winters (by country).
REFUGEE = {"TD", "UG", "KE", "ET", "SS", "SD", "CD", "JO", "LB", "TR", "IQ", "BD", "PK", "CO", "PL", "MD", "RW", "TZ", "NE",
           "CM", "DJ", "SO", "YE", "AF", "BF", "ML", "CF", "MM", "AM"}
CHOLERA = {"HT", "YE", "SD", "SS", "ET", "SO", "CD", "MZ", "MW", "ZM", "ZW", "NG", "CM", "NE", "AF", "PK", "BD", "SY", "LB", "KE",
           "TZ", "UG", "MM", "NP", "TD"}
DROUGHT = {"ET", "SO", "KE", "DJ", "ER", "SD", "NE", "ML", "BF", "TD", "MR", "MG", "ZW", "ZM", "MW", "MZ", "AO", "NA", "AF", "PK",
           "SY", "IQ", "YE", "BO", "HN", "GT", "SN", "BW"}
STORM = {"HT", "DO", "CU", "JM", "BS", "PR", "PH", "BD", "MM", "VN", "MZ", "MG", "HN", "NI", "GT", "BZ", "FJ", "VU", "TO", "WS",
         "LK", "IN", "AG", "DM", "LC", "VC", "GD", "KN", "TC", "VG", "KY", "SB", "PG"}
WINTER = {"AF", "UA", "SY", "LB", "JO", "IQ", "TR", "PK", "MN", "KG", "TJ", "GE", "AM", "MD", "NP", "IR", "AZ"}
# Airports that are remote outposts, not towns (challenge strips, tiny islands): no zoo, hospital wing or circus there.
REMOTE = {"SCIP", "SEGS", "NTGJ", "ENSB", "PABR", "BGTL", "LXGB", "AYMH", "FHSH", "FHAW", "NFTF", "NSTU", "NWWW", "YPXM",
          "FJDG", "SCGZ", "SAWH", "BIAR", "BGSF", "CYRB", "CYFB", "PAOM"}
# Countries a refugee camp, cholera outbreak or school rebuilding program can plausibly be in: not the richest economies.
WEALTHY = {"US", "CA", "GB", "IE", "FR", "DE", "NL", "BE", "LU", "CH", "AT", "IT", "ES", "PT", "DK", "SE", "NO", "FI", "IS", "AU",
           "NZ", "JP", "KR", "SG", "HK", "TW", "AE", "QA", "KW", "BH", "SA", "IL", "MC", "LI"}

# Where some freight comes from: roses and tulips aren't flown out of Dubai.
FROM_COUNTRIES = {
    "Flowers": {"NL", "KE", "CO", "EC", "ET", "UG", "TZ", "ZA", "IL"},
    "Wine": {"FR", "IT", "ES", "PT", "DE", "AT", "CH", "US", "AU", "NZ", "CL", "AR", "ZA", "GB"},
    "Cheese": {"FR", "IT", "CH", "NL", "ES", "DE", "GB", "IE", "DK", "AT", "US", "CA", "NZ"},
    "Truffles": {"IT", "FR", "ES", "HR", "AU", "SI"},
    "Chocolate": {"BE", "CH", "FR", "DE", "IT", "NL", "GB", "AT", "US"},
    "Supercar": {"IT", "DE", "GB", "SE", "FR", "AT"},
}


def _ok_country(a, allowed):
    return (a.get("country") or "") in allowed


def fits(rule, a, now=None):
    """Whether airport a suits a mission with this place rule. No rule: anywhere."""
    if not rule:
        return True
    icao, lat, size = a.get("icao"), a.get("lat") or 0, a.get("size")
    if rule == "metro":
        return icao in METRO
    if rule == "town":                   # a large airport serving a real town or city, not a remote outpost
        if icao in METRO:
            return True
        import missiongen
        return size == "L" and icao not in REMOTE and icao not in missiongen.CHALLENGES
    if rule == "capital":
        return icao in CAPITALS
    if rule == "fashion":
        return icao in FASHION
    if rule == "auction":
        return icao in AUCTION
    if rule == "racing":
        return icao in RACING
    if rule == "grand_prix":
        return icao in GRAND_PRIX
    if rule == "cycling":
        return _ok_country(a, CYCLING_COUNTRIES) and (size == "L" or icao in METRO)
    if rule == "rodeo":
        return icao in RODEO
    if rule == "mining":
        return icao in MINING
    if rule == "launch":
        return icao in LAUNCH
    if rule == "observatory":
        return icao in OBSERVATORY
    if rule == "aerospace":
        return icao in AEROSPACE
    if rule == "fab":
        return icao in FABS
    if rule == "polar":
        return icao in POLAR
    if rule == "north":                  # sled-dog country
        return icao in SLED
    if rule == "aid":
        return not _ok_country(a, WEALTHY)
    if rule in ("refugee", "cholera", "drought", "storm", "winter"):
        return _ok_country(a, {"refugee": REFUGEE, "cholera": CHOLERA, "drought": DROUGHT, "storm": STORM, "winter": WINTER}[rule])
    if rule == "tropics":
        return abs(lat) <= 25
    if rule == "port":
        import va
        return icao in va.URGENT_PORTS
    if rule == "team":
        import missiongen
        return icao in missiongen.TEAM_CITY or icao in missiongen.VENUE_CITY
    if rule == "central_bank":           # a central bank (or Federal Reserve) vault city
        import companies
        return any(icao in w for _, w in companies.CONSIGNEES["valuables"])
    if rule == "auto_plant":             # a car assembly plant
        import companies
        return any(icao in w for _, w in companies.CONSIGNEES["automotive"])
    if rule == "salmon":                 # salmon processors: Alaska and British Columbia
        return icao.startswith("PA") or icao in ("CYVR", "CYYJ", "CYPR", "CYXT", "CYZT", "CYAZ")
    if rule == "fire":
        import va
        mo = dt.datetime.fromtimestamp(now or time.time(), dt.timezone.utc).month
        return icao in va.URGENT_FIRE and (mo in (6, 7, 8, 9, 10) if lat > 0 else mo in (11, 12, 1, 2, 3))
    raise ValueError(f"unknown place rule {rule!r}")


# The job board's themes: (destination rule, origin rule). Themes not listed can go anywhere.
JOB = {
    "Racehorses": ("town", None), "Zoo": ("metro", None), "Penguins": ("metro", None), "Dolphins": ("port", "port"),
    "Dogs": ("north", None), "Rodeo": ("rodeo", None),
    "Motorsport": ("grand_prix", None), "Teamkit": ("team", None), "Concert": ("metro", None), "Film": ("town", None),
    "Olympics": ("metro", None), "Golf": ("town", None), "Tennis": ("town", None), "Cycling": ("cycling", None),
    "Esports": ("metro", None), "Circus": ("metro", None), "Expo": ("metro", None), "Fashion": ("fashion", None),
    "Violins": ("metro", None),
    "Art": ("metro", None), "Museum2": ("metro", None), "Fossils": ("metro", None), "Organ": ("town", None),
    "Bullion": ("metro", None), "Coins": ("capital", None), "Diplomatic": ("capital", None), "Supercar": ("metro", "Supercar"),
    "Classic": ("town", None),
    "Satellite": ("launch", None), "Mining": ("mining", None), "Rail": ("metro", None), "Yacht": ("port", None),
    "Telescope": ("observatory", None), "Semicon": ("fab", None), "Aerospace": ("aerospace", None), "Uniforms": ("town", None),
    "Launch": ("town", None),
    "Harvest": ("town", None), "Seafood": ("town", "port"), "Wine": ("auction", "Wine"), "Chocolate": ("town", "Chocolate"),
    "Flowers": ("town", "Flowers"), "Truffles": ("metro", "Truffles"), "Cheese": ("town", "Cheese"),
    "MRI": ("town", None), "Radiopharma": ("town", None), "Organs": ("town", None),
    "Wildfire": ("fire", None), "Shelter": ("refugee", None), "Water": ("aid", None), "Polar": ("polar", None),
    "FieldHosp": ("aid", None), "Drought": ("drought", None), "Refugees": ("refugee", None), "Schools": ("storm", None),
    "Winterize": ("winter", None), "Cholera": ("cholera", None), "Election": ("aid", None), "Search": ("town", None),
}
# Urgent requests that need a real city (the rest keep va.URGENT_KINDS' own "where").
URGENT_CITY = {"Medical", "Power", "Data", "Rescue"}


def origin_fits(kind, o):
    rule = (JOB.get(kind) or (None, None))[1]
    if not rule:
        return True
    if rule in FROM_COUNTRIES:
        return _ok_country(o, FROM_COUNTRIES[rule])
    return fits(rule, o)


def dest_fits(kind, d, now=None):
    return fits((JOB.get(kind) or (None, None))[0], d, now)
