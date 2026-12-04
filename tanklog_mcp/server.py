"""TankLog MCP: aquarium water math as a read-only MCP server (Python MCP SDK 2.x).

    pip install -r requirements.txt && python server.py      # http://127.0.0.1:8000/mcp
    python server.py --stdio                                 # for Claude Desktop, Cursor and other local clients
The Dre Dev MCP host imports this package next to the other apps' servers and mounts build_app() at /tanklog.

Pure arithmetic on the user's numbers: nothing is stored, nothing is logged with the inputs, nothing is sent anywhere.
"""
import os
import sys
from typing import Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from . import core as c
from .links import AppLinks, WEBSITE_URL, app_links

MAX_VOLUME = 1e6  # litres or gallons: far above any aquarium or pond, low enough that no call can strain the server
MAX_VALUE = 1e5  # a reading in ppm, °dH or µS: TDS of seawater is ~35 000
MAX_DIM = 10000  # cm or in
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


def _ro(title: str) -> ToolAnnotations:
    """READ_ONLY with the tool's title: directories (Claude's) read annotations.title."""
    return READ_ONLY.model_copy(update={"title": title})
DISCLAIMER = ("Calculations are estimates for guidance. Products and test kits vary: follow the label, dose in steps "
              "and test before adding more. You are responsible for your livestock.")
VolumeUnit = Literal["L", "US gal", "UK gal"]

server = MCPServer(
    name="tanklog",
    title="TankLog: Aquarium Water Calculator",
    version="0.1.0",
    website_url=WEBSITE_URL,
    instructions=(
        "Aquarium and reef tank water math from published sources: tank volume in litres and gallons, the toxic free "
        "ammonia (NH3) share of a total ammonia test at a given pH and temperature, salinity in ppt to specific "
        "gravity and back with the salt for new saltwater, water change size for nitrate, GH, KH or TDS, and grams "
        "of fertilizer salts (KNO3, KH2PO4, K2SO4, MgSO4, gypsum) or KH/GH buffers (baking soda, calcium carbonate, "
        "Epsom salt) for a target rise. Ask the user for the tank's water volume and their test readings when they "
        "are missing rather than guessing; for salinity ask whether the instrument reads on the 25/25 °C "
        "(refractometer) or 60/60 °F (hydrometer) scale if it matters. Results are estimates: tell the user to dose "
        "in steps, follow the product label and test again before adding more."
    ),
)


def _r(x: float, d: int = 2) -> float:
    return round(x, d)


# --- Volume ------------------------------------------------------------------------------------------------------
class TankVolume(BaseModel):
    litres: float
    us_gallons: float
    uk_gallons: float
    water_litres: float = Field(description="After decor, rocks and filter (displacement_percent)")
    water_us_gallons: float
    water_uk_gallons: float
    method: str
    more: AppLinks


@server.tool(title="Aquarium volume from dimensions", annotations=_ro("Aquarium volume from dimensions"))
def calculate_aquarium_volume(
    shape: Literal["rectangular", "cylinder"] = Field("rectangular", description="Box tank or round (cylinder) tank"),
    length: float | None = Field(None, gt=0, le=MAX_DIM, allow_inf_nan=False, description="Inside length (box)"),
    width: float | None = Field(None, gt=0, le=MAX_DIM, allow_inf_nan=False, description="Inside front-to-back width"),
    diameter: float | None = Field(None, gt=0, le=MAX_DIM, allow_inf_nan=False, description="Inside diameter (cylinder)"),
    water_height: float = Field(gt=0, le=MAX_DIM, allow_inf_nan=False,
                                description="Height of the water, not of the glass"),
    unit: Literal["cm", "in"] = Field("cm", description="Unit of the dimensions"),
    displacement_percent: float = Field(0, ge=0, le=90, allow_inf_nan=False,
                                        description="Share taken by substrate, rocks, wood and the filter, % "
                                                    "(10–20 % is common in a scaped tank)"),
) -> TankVolume:
    """Aquarium water volume in litres, US gallons and imperial gallons from inside dimensions: a rectangular tank
    (length × width × water height) or a cylinder (π × (diameter ÷ 2)² × height), in centimetres or inches,
    1 L = 1000 cm³, 1 US gal = 3.785411784 L (NIST), 1 UK gal = 4.54609 L. Optionally minus the share that decor,
    substrate and the filter displace, for the real water volume to dose by."""
    k = c.CM_PER_INCH if unit == "in" else 1.0
    if shape == "cylinder":
        if diameter is None:
            raise ToolError("A cylinder needs diameter.")
        litres = c.cylinder_litres(diameter * k, water_height * k)
        how = "π × (diameter ÷ 2)² × water height ÷ 1000"
    else:
        if length is None or width is None:
            raise ToolError("A rectangular tank needs length and width.")
        litres = c.box_litres(length * k, width * k, water_height * k)
        how = "length × width × water height ÷ 1000"
    real = c.real_litres(litres, displacement_percent)
    return TankVolume(
        litres=_r(litres, 2), us_gallons=_r(litres / c.LITRES_PER_US_GALLON, 2),
        uk_gallons=_r(litres / c.LITRES_PER_UK_GALLON, 2),
        water_litres=_r(real, 2), water_us_gallons=_r(real / c.LITRES_PER_US_GALLON, 2),
        water_uk_gallons=_r(real / c.LITRES_PER_UK_GALLON, 2),
        method=f"Litres = {how} (cm); 1 US gal = 3.785411784 L, 1 UK gal = 4.54609 L. Measure inside the glass.",
        more=app_links("volume"),
    )


# --- Free ammonia ------------------------------------------------------------------------------------------------
class FreeAmmonia(BaseModel):
    total_ammonia: float = Field(description="As entered (NH3 + NH4+), in the test kit's unit")
    free_nh3: float = Field(description="Toxic un-ionized ammonia, same unit as total_ammonia")
    ammonium_nh4: float = Field(description="The ionized, far less toxic part, same unit")
    free_percent: float = Field(description="Share of the total present as NH3, %")
    pka: float
    temperature_c: float
    ph: float
    method: str
    note: str
    more: AppLinks


@server.tool(title="Free (toxic) ammonia from a total ammonia test", annotations=_ro("Free (toxic) ammonia from a total ammonia test"))
def calculate_free_ammonia(
    total_ammonia: float = Field(ge=0, le=1000, allow_inf_nan=False,
                                 description="Total ammonia reading from the test kit (NH3/NH4+), usually ppm (mg/L)"),
    ph: float = Field(ge=4, le=11, allow_inf_nan=False),
    temperature: float = Field(allow_inf_nan=False, ge=-100, le=200, description="Water temperature"),
    temperature_unit: Literal["C", "F"] = "C",
) -> FreeAmmonia:
    """Free (un-ionized, toxic) ammonia NH3 from a total ammonia test kit reading, pH and water temperature, for fish
    tanks, ponds and shrimp tanks. Test kits report total ammonia (NH3 + NH4+); the toxic NH3 share rises about
    tenfold per pH unit and with warmth. Equilibrium of Emerson et al. (1975), as used by the US EPA ammonia criteria:
    pKa = 0.09018 + 2729.92 / T (kelvin), NH3 fraction = 1 / (10^(pKa − pH) + 1), valid 0–50 °C (32–122 °F)."""
    t = c.f_to_c(temperature) if temperature_unit == "F" else temperature
    if not c.AMMONIA_MIN_C <= t <= c.AMMONIA_MAX_C:
        raise ToolError("The Emerson equation is fitted for 0–50 °C (32–122 °F); the temperature is outside it.")
    f = c.free_ammonia_fraction(ph, t)
    free = total_ammonia * f
    return FreeAmmonia(
        total_ammonia=total_ammonia, free_nh3=_r(free, 4), ammonium_nh4=_r(total_ammonia - free, 4),
        free_percent=_r(f * 100, 3), pka=_r(c.ammonia_pka(t), 4), temperature_c=_r(t, 2), ph=ph,
        method="Emerson et al. (1975), J. Fish. Res. Board Can. 32: 2379–2383; US EPA 1999 ammonia criteria "
               "(EPA-822-R-99-014). pKa = 0.09018 + 2729.92 / (°C + 273.15).",
        note="Free NH3 is the strongly toxic part. Any detectable ammonia in a cycled tank is a reason to act: "
             "find the cause and change water. This tool gives the share, not a safe limit for a species.",
        more=app_links("free_ammonia"),
    )


# --- Salinity ----------------------------------------------------------------------------------------------------
SCALES = {"25/25C": 25.0, "20/20C": 20.0, "60/60F": c.f_to_c(60)}
Scale = Literal["25/25C", "20/20C", "60/60F"]


class SalinityReading(BaseModel):
    salinity_ppt: float
    specific_gravity: float = Field(description="On the chosen scale")
    specific_gravity_all_scales: dict[str, float] = Field(description="25/25 °C, 20/20 °C and 60/60 °F")
    density_25c_kg_m3: float
    dissolved_salts_g_per_litre: float = Field(description="Of finished seawater at 25 °C")


class SalinityResult(BaseModel):
    salinity: SalinityReading
    current: SalinityReading | None = None
    volume: float | None = None
    volume_unit: str
    salt_for_new_water_g: float | None = Field(None, description="Dissolved salts for this volume of new saltwater")
    salt_for_new_water_lb: float | None = None
    salt_to_add_g: float | None = Field(None, description="To raise the tank from current to target")
    fresh_water_to_replace: float | None = Field(
        None, description="Tank water to swap for fresh (RO) water to lower salinity, in volume_unit")
    method: str
    note: str
    more: AppLinks


def _reading(ppt: float, t: float) -> SalinityReading:
    return SalinityReading(
        salinity_ppt=_r(ppt, 2), specific_gravity=round(c.sg_from_salinity(ppt, t), 4),
        specific_gravity_all_scales={k: round(c.sg_from_salinity(ppt, v), 4) for k, v in SCALES.items()},
        density_25c_kg_m3=_r(c.seawater_density(ppt, 25), 2),
        dissolved_salts_g_per_litre=_r(c.salt_grams(ppt, 1), 2),
    )


def _ppt(value: float, unit: str, t: float, what: str) -> float:
    if unit == "ppt":
        if not 0 <= value <= 50:
            raise ToolError(f"{what} in ppt must be 0–50.")
        return value
    if not 1.0 <= value <= 1.04:
        raise ToolError(f"{what} as specific gravity must be 1.000–1.040 (e.g. 1.025); for ppt set salinity_unit.")
    return c.salinity_from_sg(value, t)


@server.tool(title="Salinity ppt ↔ specific gravity, and salt to mix", annotations=_ro("Salinity ppt ↔ specific gravity, and salt to mix"))
def convert_salinity_and_mix_salt(
    salinity: float = Field(ge=0, le=50, allow_inf_nan=False,
                            description="Salinity to convert, or the target: ppt (35) or specific gravity (1.025)"),
    salinity_unit: Literal["ppt", "sg"] = Field("sg", description="ppt (= g/kg, ≈ PSU) or specific gravity"),
    scale: Scale = Field("25/25C", description="Specific gravity scale: 25/25C for most hobby refractometers, "
                                               "60/60F for classic hydrometers"),
    current_salinity: float | None = Field(None, ge=0, le=50, allow_inf_nan=False,
                                           description="The tank's reading now, same unit: to raise or lower it"),
    volume: float | None = Field(None, gt=0, le=MAX_VOLUME, allow_inf_nan=False,
                                 description="New water to mix, or the tank's water when current_salinity is given"),
    volume_unit: VolumeUnit = "L",
) -> SalinityResult:
    """Convert reef and marine aquarium salinity between ppt (parts per thousand, PSU) and specific gravity on the
    25/25 °C refractometer scale, 20/20 °C or the 60/60 °F hydrometer scale, with seawater density, from the UNESCO
    1981 one-atmosphere equation of state of seawater (EOS-80, Millero & Poisson 1981): SG = ρ(S, t) ÷ ρ(0, t);
    35 ppt = 1.0264 at 25 °C. With a volume it gives the grams of salt for new saltwater (g = S × ρ ÷ 1000 × L), and
    with a current reading the salt to add to raise salinity or the litres or gallons of fresh water to swap in to
    lower it (replaced share = 1 − target ÷ current)."""
    t = SCALES[scale]
    target = _ppt(salinity, salinity_unit, t, "salinity")
    now = None if current_salinity is None else _ppt(current_salinity, salinity_unit, t, "current_salinity")
    k = c.LITRES_PER[volume_unit]
    litres = None if volume is None else volume * k
    res = SalinityResult(
        salinity=_reading(target, t), current=None if now is None else _reading(now, t),
        volume=volume, volume_unit=volume_unit,
        method="UNESCO (1981) / Millero & Poisson (1981) EOS-80 one-atmosphere density; SG t/t = ρ(S, t) ÷ ρ(0, t). "
               "Salt amounts are dissolved salts at 25 °C; raising = difference in dissolved salts, lowering = "
               "replace a share 1 − target ÷ current with fresh water.",
        note="Weight of the dissolved salts. Boxed mixes also hold water and need a little more: one maker lists "
             "38.2 g per liter for 35 ppt. Check the package and confirm with a refractometer.",
        more=app_links("salinity"),
    )
    if litres is not None:
        if now is None:
            g = c.salt_grams(target, litres)
            res.salt_for_new_water_g = _r(g, 1)
            res.salt_for_new_water_lb = _r(g / c.GRAMS_PER_LB, 2)
        elif target > now:
            res.salt_to_add_g = _r(c.salt_to_raise(now, target, litres), 1)
        else:
            res.salt_to_add_g = 0.0
            res.fresh_water_to_replace = _r(c.fresh_to_lower(now, target, litres) / k, 2)
    return res


# --- Water change ------------------------------------------------------------------------------------------------
class WaterChangePlan(BaseModel):
    current: float
    new_water: float
    target: float | None
    one_change_percent: float | None = Field(None, description="Single change that reaches the target exactly")
    two_changes_percent_each: float | None = Field(None, description="Each of two equal back-to-back changes")
    suggested_percent: int | None = Field(None, description="Smallest 5 % step from 10 to 50 % toward a lower target")
    after_suggested: float | None = None
    change_percent: float | None
    after_one_change: float | None = None
    changes_needed: int | None = Field(None, description="Changes of change_percent to reach the target")
    sequence: list[float] = Field(description="Value after each of those changes (at most 20 shown)")
    water_to_change: float | None = Field(None, description="Volume per change at change_percent, or for the one "
                                                            "change, in volume_unit")
    volume_unit: str
    warnings: list[str]
    method: str
    more: AppLinks


def _mirror(fn, current, new, target):
    """The app's down-only formulas, mirrored for raising a value (e.g. GH with harder new water)."""
    return fn(current, new, target) if current >= target else fn(-current, -new, -target)


@server.tool(title="Water change size for nitrate, GH, KH or TDS", annotations=_ro("Water change size for nitrate, GH, KH or TDS"))
def plan_aquarium_water_change(
    current: float = Field(ge=0, le=MAX_VALUE, allow_inf_nan=False,
                           description="Tank's reading now: nitrate or ammonia ppm, GH/KH, TDS, phosphate…"),
    new_water: float = Field(0, ge=0, le=MAX_VALUE, allow_inf_nan=False,
                             description="Same parameter in the new (tap, RO or mixed) water"),
    target: float | None = Field(None, ge=0, le=MAX_VALUE, allow_inf_nan=False, description="Value to reach"),
    change_percent: float | None = Field(None, gt=0, le=100, allow_inf_nan=False,
                                         description="Size of each water change, % of the tank"),
    tank_volume: float | None = Field(None, gt=0, le=MAX_VOLUME, allow_inf_nan=False),
    volume_unit: VolumeUnit = "L",
) -> WaterChangePlan:
    """How big a water change brings aquarium nitrate, ammonia, phosphate, GH, KH or TDS to a target, and how many
    changes of a given size it takes, by mass balance: after replacing a fraction f, value = old × (1 − f) +
    new water × f; one change to the target f = (old − target) ÷ (old − new); two equal changes
    (1 − f)² = (target − new) ÷ (old − new); n changes n = ln((target − new) ÷ (old − new)) ÷ ln(1 − f), rounded up.
    Also the smallest 5 % step from 10 to 50 % that reaches a lower target, as TankLog suggests. Ignores fish waste
    and plant uptake between changes."""
    if target is None and change_percent is None:
        raise ToolError("Give target, change_percent, or both.")
    warnings: list[str] = []
    one = two = None
    sug = None
    n = None
    seq: list[float] = []
    if target is not None:
        if abs(current - target) >= 1e-9:
            down = current > target
            if (new_water >= target) if down else (new_water <= target):
                warnings.append(f"The new water is at {new_water:g}: changes bring the tank toward it, never past it. "
                                "Use different new water, e.g. a tap/RO mix.")
            else:
                one = _mirror(c.fraction_for, current, new_water, target)
                two = _mirror(c.two_changes_for, current, new_water, target)
            if down:
                sug = c.suggestion(current, new_water, target)
        if one is not None and one > 0.5:
            warnings.append("More than half the water in one go: large changes stress fish. Split it over days.")
    if change_percent is not None:
        f = change_percent / 100
        if target is not None:
            n = c.changes_to_reach(current, new_water, target, f)
        v = current
        for _ in range(min(n if n is not None else 1, 20)):
            v = c.after_change(v, new_water, f)
            seq.append(_r(v, 3))
    litres_per = None
    if tank_volume is not None:
        f = change_percent / 100 if change_percent is not None else one
        litres_per = None if f is None else _r(tank_volume * f, 2)
    return WaterChangePlan(
        current=current, new_water=new_water, target=target,
        one_change_percent=None if one is None else _r(one * 100, 1),
        two_changes_percent_each=None if two is None else _r(two * 100, 1),
        suggested_percent=sug[0] if sug else None, after_suggested=_r(sug[1], 3) if sug else None,
        change_percent=change_percent,
        after_one_change=None if change_percent is None else _r(c.after_change(current, new_water,
                                                                              change_percent / 100), 3),
        changes_needed=n, sequence=seq, water_to_change=litres_per, volume_unit=volume_unit,
        warnings=warnings,
        method="Mass balance for a well-mixed tank: new = old × (1 − f) + new water × f. Ignores fish waste and plant "
               "uptake between changes; if tests move slower than this, rocks or substrate add it back.",
        more=app_links("water_change"),
    )


# --- Dosing ------------------------------------------------------------------------------------------------------
Product = Literal["kno3", "kh2po4", "k2so4", "mgso4", "caso4", "label_percent", "baking_soda", "caco3", "epsom"]
HARDNESS_NOTES = {
    "baking_soda": "Baking soda also adds sodium and raises pH. Dissolve it in a cup of tank water and add it slowly, "
                   "best to the new water of a change. Test again before adding more.",
    "caco3": "Calcium carbonate hardly dissolves in plain water: it works slowly as crushed coral, or in a CO₂ reactor. "
             "Powder poured into the tank clouds it and settles. The grams are what you need dissolved.",
    "epsom": "Epsom salt adds magnesium only. For GH from calcium as well, use gypsum (caso4).",
}


class DoseResult(BaseModel):
    product: str
    formula: str
    grams: float
    teaspoons: float | None = Field(None, description="Level teaspoons, only where a reliable weight exists")
    rise: dict[str, float] = Field(description="What the dose adds: ppm (mg/L) per nutrient, or °dKH / °dGH "
                                               "and ppm as CaCO3 for hardness salts")
    volume: float
    volume_unit: str
    method: str
    note: str
    disclaimer: str
    more: AppLinks


@server.tool(title="Grams of fertilizer or KH/GH salt for a target", annotations=_ro("Grams of fertilizer or KH/GH salt for a target"))
def dose_aquarium_fertilizer(
    product: Product = Field(description="Dry salt: kno3 (potassium nitrate), kh2po4 (monopotassium phosphate), "
                                         "k2so4 (potassium sulfate), mgso4 (Epsom salt for Mg), caso4 (gypsum), "
                                         "label_percent (any product by its label %), baking_soda (KH), caco3 "
                                         "(KH + GH), epsom (GH)"),
    volume: float = Field(gt=0, le=MAX_VOLUME, allow_inf_nan=False, description="Water to dose: tank or new water"),
    volume_unit: VolumeUnit = "L",
    target_rise: float | None = Field(None, gt=0, le=MAX_VALUE, allow_inf_nan=False,
                                      description="How much to raise: ppm of the nutrient, or degrees (°dKH/°dGH) "
                                                  "for hardness salts unless hardness_unit=ppm"),
    grams: float | None = Field(None, gt=0, le=MAX_VOLUME, allow_inf_nan=False,
                                description="Instead of target_rise: a dose in grams, to see what it adds"),
    nutrient: Literal["no3", "po4", "k", "mg", "ca", "n", "p"] | None = Field(
        None, description="Nutrient target_rise is for; default no3 for KNO3, po4 for KH2PO4, k, mg, ca"),
    label_percent: float | None = Field(None, gt=0, le=100, allow_inf_nan=False,
                                        description="For label_percent: the element % printed on the product"),
    hardness_unit: Literal["dh", "ppm"] = Field("dh", description="For hardness salts: German degrees or ppm CaCO3"),
) -> DoseResult:
    """Grams of a dry aquarium fertilizer (planted tank EI / PPS dosing) or KH/GH buffer salt for a target ppm or
    degree rise, or what a dose in grams adds. Fertilizers: KNO3, KH2PO4, K2SO4, MgSO4·7H2O, CaSO4·2H2O, mass
    fractions from CIAAW atomic weights, mg = ppm × litres ÷ fraction (1 g KNO3 in 100 L adds 6.13 ppm NO3).
    Hardness: per 1 °dH in 1 L, baking soda NaHCO3 29.96 mg (KH), calcium carbonate 17.85 mg (KH and GH), Epsom salt
    43.95 mg (GH), from 1 °dH = 10 mg/L CaO = 17.848 ppm CaCO3 (DIN 38409-6)."""
    if (target_rise is None) == (grams is None):
        raise ToolError("Give either target_rise or grams.")
    litres = volume * c.LITRES_PER[volume_unit]
    if product in c.HARDNESS_SALTS:
        formula, _, _, kh, gh = c.HARDNESS_SALTS[product]
        per = c.mg_per_litre_per_degree(product)
        if grams is None:
            deg = target_rise / c.PPM_PER_DEGREE if hardness_unit == "ppm" else target_rise
            grams = c.hardness_grams(product, deg, litres)
        else:
            deg = grams * 1000 / (litres * per)
        rise = {}
        if kh:
            rise["dkh"] = _r(deg, 3)
        if gh:
            rise["dgh"] = _r(deg, 3)
        rise["ppm_caco3"] = _r(deg * c.PPM_PER_DEGREE, 2)
        tsp = _r(grams / c.BAKING_SODA_TSP_G, 2) if product == "baking_soda" else None
        method = (f"{per:.2f} mg per litre raises hardness by 1 °dH (1 °dH = 10 mg/L CaO = 17.848 ppm CaCO3); molar "
                  "masses from CIAAW atomic weights." + (" 1 level tsp of baking soda = 4.6 g (USDA)." if tsp else ""))
        note = HARDNESS_NOTES[product] + " Raise hardness slowly, over several days, and test after each step."
        return DoseResult(product=product, formula=formula, grams=_r(grams, 4), teaspoons=tsp, rise=rise,
                          volume=volume, volume_unit=volume_unit, method=method, note=note, disclaimer=DISCLAIMER,
                          more=app_links("dose"))
    if product == "label_percent":
        if label_percent is None:
            raise ToolError("label_percent needs the element % printed on the product.")
        key = nutrient or "element"
        fractions = {key: label_percent / 100}
        formula = f"{label_percent:g} % (label)"
    else:
        formula, _, parts, primary = c.COMPOUNDS[product]
        fractions = {n: c.fraction(product, n) for n in parts}
        if nutrient is not None and nutrient not in fractions:
            raise ToolError(f"{formula} supplies {', '.join(fractions)}, not {nutrient}.")
        key = nutrient or primary
    if grams is None:
        grams = c.grams_for_ppm(target_rise, litres, fractions[key])
    rise = {n: _r(c.ppm_for_grams(grams, litres, fr), 3) for n, fr in fractions.items()}
    return DoseResult(
        product=product, formula=formula, grams=_r(grams, 4), rise=rise, volume=volume, volume_unit=volume_unit,
        method="mg = ppm × litres ÷ mass fraction; fractions from CIAAW standard atomic weights "
               "(KNO3: NO3 61.33 %, K 38.67 %; KH2PO4: PO4 69.79 %; K2SO4: K 44.87 %; MgSO4·7H2O: Mg 9.86 %; "
               "CaSO4·2H2O: Ca 23.28 %).",
        note="Weigh on a scale that reads 0.01 g, dissolve before dosing, and test before adding more.",
        disclaimer=DISCLAIMER, more=app_links("dose"),
    )


# Plain-text routes next to /mcp: the OpenAI domain check and a health check for the proxy and uptime monitors.
from starlette.requests import Request
from starlette.responses import PlainTextResponse


@server.custom_route("/.well-known/openai-apps-challenge", methods=["GET"])
async def openai_apps_challenge(request: Request) -> PlainTextResponse:
    token = os.environ.get("OPENAI_APPS_CHALLENGE", "").strip()
    return PlainTextResponse(token, status_code=200 if token else 404)


@server.custom_route("/health", methods=["GET"])
async def health(request: Request) -> PlainTextResponse:
    return PlainTextResponse("ok")


def build_app():
    """PUBLIC_HOST (e.g. mcp.zhukovskyi.space) is the Host the proxy passes; other hosts are refused (DNS rebinding
    protection). Without it only localhost works."""
    from mcp.server.transport_security import TransportSecuritySettings

    port = os.environ.get("PORT", "8000")
    hosts = ["127.0.0.1", f"127.0.0.1:{port}", "localhost", f"localhost:{port}"]
    origins = ["https://chatgpt.com", "https://chat.openai.com", "https://platform.openai.com", "https://claude.ai"]
    origins += [o.strip() for o in os.environ.get("EXTRA_ALLOWED_ORIGINS", "").split(",") if o.strip()]
    public = os.environ.get("PUBLIC_HOST", "").strip()
    if public:
        hosts.append(public)
        origins.append(f"https://{public}")
    security = TransportSecuritySettings(allowed_hosts=hosts, allowed_origins=origins)
    app = server.streamable_http_app(stateless_http=True, json_response=True, transport_security=security,
                                     host=os.environ.get("HOST", "127.0.0.1"),
                                     streamable_http_path=os.environ.get("MCP_PATH", "/mcp"))
    return NoStreamOnGet(app)  # .app is the inner Starlette app; the multi-server host starts its lifespan


class NoStreamOnGet:
    """Stateless JSON server: GET on the MCP path answers 405 at once instead of holding an event stream open."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] == "GET" and scope["path"].rstrip("/").endswith("/mcp"):
            await PlainTextResponse("MCP endpoint: send JSON-RPC with POST.", status_code=405,
                                    headers={"Allow": "POST"})(scope, receive, send)
            return
        await self.app(scope, receive, send)


def main():
    if "--stdio" in sys.argv:
        server.run("stdio")
    else:
        import uvicorn

        uvicorn.run(build_app(), host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8000")),
                    proxy_headers=True, forwarded_allow_ips="127.0.0.1", access_log=True)
