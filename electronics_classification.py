"""Handling evidence for new simulated electronics consignments."""

from functools import lru_cache
import random
import re


VERSION = "2027.1.1"

# The generated variants share their existing commercial commodity, package
# proportions, and density. These labels specify what PAC put in that package.
VARIANTS = {
    "wired_accessories": ("Wired cables, chargers and adapters without batteries", "none"),
    "mains_displays": ("Mains-powered televisions and monitors without batteries", "none"),
    "wired_peripherals": ("Wired peripherals without batteries", "none"),
    "mains_appliances": ("Mains-powered appliances without batteries", "none"),
    "desktop_computers": ("Desktop computers, batteries removed", "none"),
    "bare_components": ("Bare components and unpopulated boards without batteries", "none"),
    "semiconductors": ("Semiconductor devices without batteries", "none"),
    "handsets": ("Handsets with battery details pending", "unknown"),
    "portable_computers": ("Laptops and tablets with battery details pending", "unknown"),
    "gaming_devices": ("Gaming devices and controllers with battery details pending", "unknown"),
    "cameras": ("Optical and camera equipment with battery details pending", "unknown"),
    "precision_instruments": ("Precision electronic instruments with battery details pending", "unknown"),
    "installed_battery_review": ("Battery-equipped devices requiring classification", "contained_unverified"),
    "packed_battery_review": ("Equipment with separate batteries requiring classification", "packed_unverified"),
    "standalone_battery_review": ("Standalone batteries requiring classification", "standalone_unverified"),
    "standalone_declared": ("Declared standalone lithium-ion batteries", "standalone_declared"),
    "rack_equipment": ("Rack equipment with backup batteries removed", "none"),
    "wired_networking": ("Wired network equipment without batteries", "none"),
    "assorted_devices": ("Electronics requiring battery configuration evidence", "unknown"),
}

# Keep the family selection in commodity_catalog and the original item labels
# used by volume and settlement. This assortment applies only to generated
# cargo for a broad route description with no specific device specified.
ASSORTMENT = ("mains_displays", "wired_accessories", "wired_peripherals", "handsets", "portable_computers")
DESCRIPTIONS = (
    ("packed_battery_review", r"\b(?:packed with equipment|batter(?:y|ies) packed with|charging cases?)\b"),
    ("installed_battery_review", r"\b(?:battery[- ](?:powered|operated)|contained in equipment|installed batter(?:y|ies)|with batter(?:y|ies)|batteries included|rechargeable|wireless)\b"),
    ("standalone_battery_review", r"\b(?:battery packs?|replacement batter(?:y|ies)|spare batter(?:y|ies)|lithium[- ](?:ion|metal) batter(?:y|ies)|power banks?)\b"),
    ("handsets", r"\b(?:smartphones?|handsets?|mobile phones?|satellite phones?|radios)\b"),
    ("portable_computers", r"\b(?:laptops?|tablets?|notebook computers?)\b"),
    ("gaming_devices", r"\b(?:game consoles?|gaming controllers?|gaming devices?)\b"),
    ("cameras", r"\b(?:cameras?|optical equipment)\b"),
    ("precision_instruments", r"\b(?:electronic instruments?|precision instruments?)\b"),
    ("mains_displays", r"\b(?:televisions?|monitors?|display panels?)\b"),
    ("wired_accessories", r"\b(?:wired cables?|cables?|mains chargers?|chargers?|adapters?)\b"),
    ("wired_peripherals", r"\b(?:wired peripherals?|computer peripherals?|keyboards?|wired mice)\b"),
    ("mains_appliances", r"\b(?:mains[- ]powered appliances?|consumer appliances?)\b"),
    ("desktop_computers", r"\b(?:desktop computers?|desktop pcs?)\b"),
    ("bare_components", r"\b(?:electronic components?|electronics components?|printed circuit boards?|unpopulated boards?)\b"),
    ("wired_networking", r"\b(?:network switches?|wired network equipment|networking equipment)\b"),
)
DESCRIPTION_PATTERNS = tuple((variant, re.compile(pattern, re.IGNORECASE)) for variant, pattern in DESCRIPTIONS)
SECURITY_SERVICE = re.compile(
    r"\b(?:escorted electronics|security-sealed electronics|electronics under (?:a )?security escort)\b", re.IGNORECASE)

ITEM_VARIANTS = {
    "Consumer electronics": "assorted_devices",
    "Laptops": "portable_computers",
    "Consumer electronics restock": "mains_displays",
    "Laptops": "portable_computers",
    "Game consoles in retail cartons": "gaming_devices",
    "Controllers and launch titles": "gaming_devices",
    "Team IT and timing systems": "assorted_devices",
    "Video and analytics gear": "cameras",
    "Stage set, video wall panels and backline": "assorted_devices",
    "Camera packages and lenses in flight cases": "cameras",
    "Broadcast cameras and lenses in flight cases": "cameras",
    "Outside-broadcast racks and vision mixers": "rack_equipment",
    "Gaming rigs and monitors": "desktop_computers",
    "LED screens and stage set": "mains_displays",
    "Screens, lighting and AV kit": "assorted_devices",
    "Charging equipment and owners' luggage sets": "assorted_devices",
    "Warehouse robots in crates": "installed_battery_review",
    "Charging racks and controllers": "wired_accessories",
    "Search cameras and acoustic detectors": "cameras",
    "Replacement servers in racks": "rack_equipment",
    "Servers and storage arrays": "rack_equipment",
    "Storage arrays": "rack_equipment",
    "Telecommunications equipment": "wired_networking",
    "Network switches and cabling": "wired_networking",
    "Antennas and radio units": "assorted_devices",
    "Satellite phones and radios": "handsets",
    "Electronic components": "bare_components",
    "Semiconductor products": "semiconductors",
    "Semiconductor wafers": "semiconductors",
    "Semiconductor manufacturing equipment": "precision_instruments",
    "Semiconductor production equipment": "precision_instruments",
    "Lithography tool modules in shock-isolated crates": "precision_instruments",
    "Fab tool spares and vacuum pumps": "bare_components",
    "Power banks": "standalone_battery_review",
    "Batteries requiring classification": "standalone_battery_review",
    "Lithium ion batteries": "standalone_declared",
    "Grid battery modules (UN3480)": "standalone_declared",
}

# Preserve existing warehouse sizing envelopes for the formerly dedicated
# electronics with a fixed, identical label and physical profile.
SIZED_SEPARATELY = frozenset({
    "Consumer electronics", "Consumer electronics restock", "Game consoles in retail cartons",
    "Controllers and launch titles", "Outside-broadcast racks and vision mixers", "Gaming rigs and monitors",
    "LED screens and stage set", "Replacement servers in racks", "Servers and storage arrays", "Storage arrays",
    "Fab tool spares and vacuum pumps",
})


@lru_cache(maxsize=2048)
def described_variant(description):
    variant = next((variant for variant, pattern in DESCRIPTION_PATTERNS if pattern.search(description)), None)
    remainder = re.sub(r"\b(?:without batteries|batteries removed|battery[- ]free)\b", "", description, flags=re.IGNORECASE)
    if variant and VARIANTS[variant][1] == "none" and re.search(r"\b(?:batter(?:y|ies)|cordless)\b", remainder, re.IGNORECASE):
        return "installed_battery_review"
    return variant


def generated(contents, description, seed, codes, dg, *, authored=False):
    """Resolve a selected new simulation item. Stored AWB text never enters here."""
    variant = ITEM_VARIANTS.get(contents)
    if variant is None:
        return None, codes
    hint = None if authored else described_variant(description)
    if dg == "rli0":
        variant = "standalone_declared"
    elif variant == "assorted_devices" and contents == "Consumer electronics":
        if hint:
            variant = hint
        elif not re.search(r"\b(?:unknown|unverified|mixed|battery|batteries)\b", description, re.IGNORECASE):
            variant = random.Random(f"{seed}|electronics").choice(ASSORTMENT)
    elif hint in ("installed_battery_review", "packed_battery_review", "standalone_battery_review") and contents != "Power banks":
        variant = hint
    product, battery = VARIANTS[variant]
    if contents == "Consumer electronics" and SECURITY_SERVICE.search(description) and "VAL" not in codes:
        codes = [code for code in codes if code != "GEN"] + ["VAL"]
    if battery not in ("none", "standalone_declared") and not dg and "DGR" not in codes:
        codes = [code for code in codes if code != "GEN"] + ["DGR"]
    return dict(version=VERSION, variant=variant, battery=battery, security="controlled" if "VAL" in codes else "standard",
                product=product, source="authored_catalogue" if authored else "generated_catalogue"), codes
