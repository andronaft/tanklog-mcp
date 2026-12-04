"""Aquarium water math: a Python port of the TankLog app's calculators (lib/calc/dosing.dart and lib/calc/units.dart,
Dart → Python). Every constant and formula is the app's, cited in its docs/SOURCES.md:

- free ammonia: Emerson et al. (1975), as used by the US EPA (1999): pKa = 0.09018 + 2729.92 / T(K);
- salinity and specific gravity: UNESCO 1981 one-atmosphere equation of state of seawater (EOS-80);
- water changes: mass balance c' = c × (1 − f) + new × f;
- dosing: CIAAW standard atomic weights, 1 °dH = 10 mg/L CaO = 17.848 mg/L as CaCO₃ (DIN 38409-6);
- tank volume: inside dimensions, 1 L = 1000 cm³.

Pure functions, no I/O.
"""
import math

# --- Units (lib/calc/units.dart) ---------------------------------------------------------------------------------
LITRES_PER_US_GALLON = 3.785411784  # NIST Handbook 44
LITRES_PER_UK_GALLON = 4.54609
PPM_PER_DEGREE = 17.848  # 1 °dH = 10 mg/L CaO = 17.848 mg/L as CaCO₃
CM_PER_INCH = 2.54
LITRES_PER = {"L": 1.0, "US gal": LITRES_PER_US_GALLON, "UK gal": LITRES_PER_UK_GALLON}
GRAMS_PER_LB = 453.59237


def f_to_c(f: float) -> float:
    return (f - 32) * 5 / 9


# --- Atomic weights, CIAAW abridged (lib/calc/dosing.dart, AtomicWeight) -----------------------------------------
H, C, N, O, NA, MG, P, S, K, CA = 1.008, 12.011, 14.007, 15.999, 22.990, 24.305, 30.974, 32.06, 39.098, 40.078
_NO3 = N + 3 * O
_PO4 = P + 4 * O
_SO4 = S + 4 * O
_H2O = 2 * H + O

# Dry fertilizer salts: (formula, molar mass, {nutrient: g of it per mole}, the nutrient it is dosed for).
COMPOUNDS = {
    "kno3": ("KNO₃", K + _NO3, {"no3": _NO3, "k": K, "n": N}, "no3"),
    "kh2po4": ("KH₂PO₄", K + 2 * H + _PO4, {"po4": _PO4, "k": K, "p": P}, "po4"),
    "k2so4": ("K₂SO₄", 2 * K + _SO4, {"k": 2 * K}, "k"),
    "mgso4": ("MgSO₄·7H₂O", MG + _SO4 + 7 * _H2O, {"mg": MG}, "mg"),
    "caso4": ("CaSO₄·2H₂O", CA + _SO4 + 2 * _H2O, {"ca": CA}, "ca"),
}


def fraction(compound: str, nutrient: str) -> float:
    _, molar, parts, _ = COMPOUNDS[compound]
    return parts.get(nutrient, 0) / molar


def grams_for_ppm(ppm: float, litres: float, frac: float) -> float:
    """mg = ppm × L ÷ fraction (Dosing.gramsForPpm)."""
    return 0.0 if frac <= 0 else ppm * litres / frac / 1000


def ppm_for_grams(grams: float, litres: float, frac: float) -> float:
    return 0.0 if litres <= 0 else grams * 1000 * frac / litres


# KH/GH salts (HardnessSalt): (formula, molar mass, moles per mole of CaO-equivalent, raises KH, raises GH).
HARDNESS_SALTS = {
    "baking_soda": ("NaHCO₃", NA + H + C + 3 * O, 2, True, False),
    "caco3": ("CaCO₃", CA + C + 3 * O, 1, True, True),
    "epsom": ("MgSO₄·7H₂O", MG + S + 11 * O + 14 * H, 1, False, True),
}
MMOL_PER_DEGREE = 10 / (CA + O)  # mmol/L of CaO in 1 °dH
BAKING_SODA_TSP_G = 4.6  # USDA FoodData Central, SR Legacy 18372


def mg_per_litre_per_degree(salt: str) -> float:
    _, molar, moles, _, _ = HARDNESS_SALTS[salt]
    return MMOL_PER_DEGREE * moles * molar


def hardness_grams(salt: str, degrees: float, litres: float) -> float:
    return 0.0 if degrees <= 0 or litres <= 0 else degrees * litres * mg_per_litre_per_degree(salt) / 1000


# --- Free ammonia (Ammonia) --------------------------------------------------------------------------------------
AMMONIA_MIN_C, AMMONIA_MAX_C = 0.0, 50.0


def ammonia_pka(temp_c: float) -> float:
    return 0.09018 + 2729.92 / (temp_c + 273.15)


def free_ammonia_fraction(ph: float, temp_c: float) -> float:
    return 1 / (10 ** (ammonia_pka(temp_c) - ph) + 1)


# --- Seawater, EOS-80 (Seawater) ---------------------------------------------------------------------------------
REF_TEMP_C = 25.0  # hobby refractometers' 25/25 °C scale


def pure_water_density(t: float) -> float:
    return (999.842594 + 6.793952e-2 * t - 9.095290e-3 * t * t + 1.001685e-4 * t ** 3 - 1.120083e-6 * t ** 4
            + 6.536332e-9 * t ** 5)


def seawater_density(s: float, t: float) -> float:
    a = 8.24493e-1 - 4.0899e-3 * t + 7.6438e-5 * t * t - 8.2467e-7 * t ** 3 + 5.3875e-9 * t ** 4
    b = -5.72466e-3 + 1.0227e-4 * t - 1.6546e-6 * t * t
    c = 4.8314e-4
    return pure_water_density(t) + a * s + b * s * math.sqrt(s) + c * s * s


def sg_from_salinity(s: float, t: float = REF_TEMP_C) -> float:
    return seawater_density(s, t) / pure_water_density(t)


def salinity_from_sg(sg: float, t: float = REF_TEMP_C) -> float:
    """Bisection on sg_from_salinity over 0–50 ppt, 60 steps, as the app does."""
    lo, hi = 0.0, 50.0
    if sg <= sg_from_salinity(lo, t):
        return 0.0
    if sg >= sg_from_salinity(hi, t):
        return hi
    for _ in range(60):
        mid = (lo + hi) / 2
        if sg_from_salinity(mid, t) < sg:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def salt_grams(s: float, litres: float, t: float = REF_TEMP_C) -> float:
    """Dissolved salts: g = S × ρ(S, t) / 1000 × L."""
    return s * seawater_density(s, t) / 1000 * litres


def salt_to_raise(frm: float, to: float, litres: float) -> float:
    return 0.0 if to <= frm else salt_grams(to, litres) - salt_grams(frm, litres)


def fresh_to_lower(frm: float, to: float, litres: float) -> float:
    return 0.0 if frm <= 0 or to >= frm else litres * (1 - to / frm)


# --- Water change (WaterChange) ----------------------------------------------------------------------------------
def after_change(current: float, new: float, f: float) -> float:
    return current * (1 - f) + new * f


def fraction_for(current: float, new: float, target: float) -> float | None:
    """One change to bring current down to target; None when the new water is at or above the target."""
    if current <= target:
        return 0.0
    if new >= target:
        return None
    return (current - target) / (current - new)


def two_changes_for(current: float, new: float, target: float) -> float | None:
    if current <= target:
        return 0.0
    if new >= target:
        return None
    return 1 - math.sqrt((target - new) / (current - new))


def suggestion(current: float, new: float, target: float, max_percent: int = 50) -> tuple[int, float] | None:
    """The smallest 5 % step (at least 10 %, at most 50 %) that reaches the target, as on the app's dashboard."""
    if current <= target:
        return None
    f = fraction_for(current, new, target)
    if f is None and new > 0:
        return None
    percent = max_percent if f is None else math.ceil(((f * 100) - 1e-9) / 5) * 5
    p = min(max(percent, 10), max_percent)
    return p, after_change(current, new, p / 100)


def changes_to_reach(current: float, new: float, target: float, f: float) -> int | None:
    """n = ln((target − new) / (current − new)) / ln(1 − f), rounded up; None when the tank can never get there."""
    if f <= 0 or f > 1:
        return None
    if abs(current - target) < 1e-9:
        return 0
    down = current > target
    if (new >= target) if down else (new <= target):
        return None
    if f == 1:
        return 1
    n = math.log((target - new) / (current - new)) / math.log(1 - f)
    return max(1, math.ceil(n - 1e-9))


def tap_share(tap: float, ro: float, target: float) -> float | None:
    """Share of tap water in a tap + RO mix: p = (target − RO) / (tap − RO)."""
    if abs(tap - ro) < 1e-9:
        return 1.0 if abs(target - tap) < 1e-9 else None
    p = (target - ro) / (tap - ro)
    if p < -1e-9 or p > 1 + 1e-9:
        return None
    return min(max(p, 0.0), 1.0)


# --- Volume (Volume) ---------------------------------------------------------------------------------------------
def box_litres(length_cm: float, width_cm: float, height_cm: float) -> float:
    return length_cm * width_cm * height_cm / 1000


def cylinder_litres(diameter_cm: float, height_cm: float) -> float:
    return math.pi * (diameter_cm / 2) ** 2 * height_cm / 1000


def real_litres(litres: float, minus_percent: float) -> float:
    return litres * (1 - min(max(minus_percent, 0), 90) / 100)
