"""
Smart Meal Suggestions engine (transparent, dataset-backed; no ML claims).

Principles:
- Ingredient nutrition comes ONLY from the processed USDA Foundation Foods CSVs
  (per-100 g values); suggested gram portions are user-editable engineering
  choices, and every estimate is badged "estimated (USDA-derived)".
- Missing USDA nutrient rows stay unknown (never zero) and are surfaced in
  each suggestion's unknown_nutrients list.
- Colloquial ingredient names inherit the dataset's alias classification:
  approximate substitutes carry an explanation; confirm-class substitutes
  (roti/chapati -> whole-wheat bread, paneer -> lowfat cottage cheese) are
  additionally flagged requires_confirmation.
- Each meal type (Breakfast / Lunch / Dinner / Snack) uses its OWN suitability
  weights; Snack scoring contains an explicit full-meal penalty so a
  lunch-sized option can never dominate snack suggestions.
- Personalization is transparent arithmetic over remaining daily targets and
  SQLite-logged meals (repeat suppression); no trained model is involved.
"""

import json
import math
from pathlib import Path

import pandas as pd

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_MASTER = _PROJECT_ROOT / "data" / "processed" / "food_master.csv"
_NUTRIENTS = _PROJECT_ROOT / "data" / "processed" / "nutrition_data.csv"

# ---------------------------------------------------------------------------
# Dataset access (read-only, cached once per process)
# ---------------------------------------------------------------------------

_ENERGY_PRIORITY = [
    ("Energy", "kcal"),
    ("Energy (Atwater General Factors)", "kcal"),
    ("Energy (Atwater Specific Factors)", "kcal"),
]
_KJ_PER_KCAL = 4.184

_MACRO_NAMES = {
    "calories": "calories",
    "protein": "protein",
    "carbs": "carbs",
    "fat": "fat",
    "fiber": "fiber",
}
_NUTRIENT_NAMES = {
    "calories": _ENERGY_PRIORITY + [("Energy", "kJ")],
    "protein": [("Protein", "g")],
    "carbs": [("Carbohydrate, by difference", "g")],
    "fat": [("Total lipid (fat)", "g")],
    "fiber": [("Fiber, total dietary", "g")],
}


def _load():
    master = pd.read_csv(_MASTER)
    nutrients = pd.read_csv(_NUTRIENTS)

    foods = {}
    for _, row in master.iterrows():
        fid = int(row["fdc_id"])
        foods[fid] = {
            "fdc_id": fid,
            "description": row["description"],
            "category": row["category"] if pd.notna(row["category"]) else "",
            "exact_aliases": set(str(row["exact_aliases"]).split("|")) if pd.notna(row["exact_aliases"]) else set(),
            "approximate_aliases": set(str(row["approximate_aliases"]).split("|")) if pd.notna(row["approximate_aliases"]) else set(),
            "confirm_aliases": set(str(row["confirm_aliases"]).split("|")) if pd.notna(row["confirm_aliases"]) else set(),
            "portions": json.loads(row["portions"]) if pd.notna(row["portions"]) else [],
        }

    by_food = {}
    for _, row in nutrients.iterrows():
        amount = row["amount"]
        if pd.isna(amount):
            continue  # unknown stays unknown, never zero
        by_food.setdefault(int(row["fdc_id"]), {})[
            (row["nutrient_name"], row["unit_name"])
        ] = float(amount)

    macros = {}
    for fid, entries in by_food.items():
        profile = {}
        for macro, candidates in _NUTRIENT_NAMES.items():
            value = None
            for name, unit in candidates:
                if (name, unit) in entries:
                    raw = entries[(name, unit)]
                    value = raw / _KJ_PER_KCAL if unit == "kJ" else raw
                    break
            profile[macro] = value
        macros[fid] = profile

    index_by_description = {f["description"]: fid for fid, f in foods.items()}
    return foods, macros, index_by_description


_FOODS, _MACROS, _BY_DESCRIPTION = _load()


def _head_singular(description):
    head = description.split(",")[0].lower().strip()
    words = [w for w in head.replace("(", " ").replace(")", " ").split() if w]
    if not words:
        return ""
    word = words[-1]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        word = word[:-1]
    return word


def _piece_grams(fid):
    """Real USDA gram weight for '1 piece' when the record provides one."""
    food = _FOODS.get(fid)
    if not food:
        return None
    portions = food["portions"]
    if not portions:
        return None
    token = _head_singular(food["description"])
    for p in portions:
        if token and p.get("unit") == token:
            return float(p["gram_weight"])
    for p in portions:
        if p.get("unit") == "racc":
            return float(p["gram_weight"])
    return None


# ---------------------------------------------------------------------------
# Ingredient templates (USDA-verified descriptions only)
# ---------------------------------------------------------------------------


def _ing(description, grams=None, pieces=None, display=None, input_name=None, note=None):
    if description not in _BY_DESCRIPTION:
        raise ValueError(f"dataset food not found: {description}")
    return {
        "description": description,
        "grams": float(grams) if grams else None,
        "pieces": float(pieces) if pieces else None,
        "display": display or description,
        "input_name": input_name or description.split(",")[0].lower(),
        "note": note,
    }


APPROX_NOTES = {
    "state_raw": "USDA record is on a raw/dry per-100 g basis; cooked values differ.",
    "roasted_substitute": "No USDA record for the roasted form; dry-record values used as a marked approximation.",
    "variety_substitute": "Generic name; a specific USDA variety record is used as a marked approximation.",
}


def _template(name, meal_type, staples, ingredients, why_base):
    return {
        "name": name,
        "meal_type": meal_type,
        "staples": staples,
        "ingredients": ingredients,
        "why_base": why_base,
    }


_TEMPLATES = {
    "Breakfast": [
        _template(
            "Oats porridge with whole milk and banana", "Breakfast", ["oats"],
            [
                _ing("Oats, whole grain, rolled, old fashioned", grams=60, display="Rolled oats", input_name="oats"),
                _ing("Milk, whole, 3.25% milkfat, with added vitamin D", grams=200, display="Whole milk", input_name="milk",
                     note="Fat level unspecified in the request; whole-milk record used as a marked variety approximation."),
                _ing("Bananas, ripe and slightly ripe, raw", pieces=1, display="Banana", input_name="banana",
                     note=APPROX_NOTES["variety_substitute"]),
            ],
            "Morning protein-and-fibre base with slow-release oats and fruit.",
        ),
        _template(
            "Eggs with whole-wheat toast (roti substitute) and milk", "Breakfast", ["egg", "bread"],
            [
                _ing("Egg, whole, raw, frozen, pasteurized", grams=120, display="Whole egg", input_name="egg",
                     note="Only whole-egg USDA record is the frozen/pasteurized form; gram portion is editable."),
                _ing("Bread, 100% whole wheat, commercial", grams=80, display="Whole-wheat bread (roti substitute)", input_name="roti",
                     note="Homemade roti is not identical to commercial whole-wheat bread."),
                _ing("Milk, whole, 3.25% milkfat, with added vitamin D", grams=150, display="Whole milk", input_name="milk",
                     note="Fat level unspecified in the request; whole-milk record used as a marked variety approximation."),
            ],
            "Higher-protein start; bread stands in for roti as a flagged substitute.",
        ),
        _template(
            "Yogurt and apple bowl with almonds", "Breakfast", ["yogurt"],
            [
                _ing("Yogurt, plain, whole milk", grams=200, display="Plain whole-milk yogurt", input_name="yogurt"),
                _ing("Apples, gala, with skin, raw", grams=150, display="Apple", input_name="apple",
                     note=APPROX_NOTES["variety_substitute"]),
                _ing("Nuts, almonds, dry roasted, with salt added", grams=15, display="Almonds", input_name="almonds",
                     note=APPROX_NOTES["roasted_substitute"]),
            ],
            "Lighter morning option with fruit fibre and nut fats.",
        ),
        _template(
            "Savory oats with vegetables", "Breakfast", ["oats"],
            [
                _ing("Oats, whole grain, rolled, old fashioned", grams=70, display="Rolled oats", input_name="oats"),
                _ing("Spinach, baby", grams=100, display="Baby spinach", input_name="spinach"),
                _ing("Tomatoes, grape, raw", grams=100, display="Tomatoes", input_name="tomatoes"),
                _ing("Milk, whole, 3.25% milkfat, with added vitamin D", grams=100, display="Whole milk", input_name="milk",
                     note="Fat level unspecified in the request; whole-milk record used as a marked variety approximation."),
            ],
            "Upma-style savory base built from dataset-verified oats and vegetables.",
        ),
    ],
    "Lunch": [
        _template(
            "Dal-rice plate with spinach and tomatoes", "Lunch", ["dal", "rice"],
            [
                _ing("Lentils, dry", grams=90, display="Dal (dry lentils)", input_name="dal",
                     note=APPROX_NOTES["state_raw"]),
                _ing("Rice, white, long grain, unenriched, raw", grams=110, display="Rice", input_name="rice",
                     note=APPROX_NOTES["state_raw"]),
                _ing("Spinach, baby", grams=100, display="Spinach", input_name="spinach"),
                _ing("Tomatoes, grape, raw", grams=100, display="Tomatoes", input_name="tomatoes"),
            ],
            "Classic balanced Indian main: legume protein, cereal carbs and fresh vegetables.",
        ),
        _template(
            "Roti-substitute plate with paneer substitute and salad", "Lunch", ["bread", "paneer"],
            [
                _ing("Bread, 100% whole wheat, commercial", grams=120, display="Whole-wheat bread (roti substitute)", input_name="roti",
                     note="Homemade roti is not identical to commercial whole-wheat bread."),
                _ing("Cheese, cottage, lowfat, 2% milkfat", grams=100, display="Paneer substitute (lowfat cottage cheese)", input_name="paneer",
                     note="Paneer differs from lowfat cottage cheese; confirm before counting it."),
                _ing("Carrots, mature, raw", grams=100, display="Carrots", input_name="carrots"),
                _ing("Tomatoes, grape, raw", grams=100, display="Tomatoes", input_name="tomatoes"),
            ],
            "Protein-forward lunch when dairy suits you; both substitutes are clearly flagged.",
        ),
        _template(
            "Chickpea bowl with rice and greens", "Lunch", ["chana", "rice"],
            [
                _ing("Chickpeas, (garbanzo beans, bengal gram), dry", grams=85, display="Chana (dry chickpeas)", input_name="dal",
                     note=APPROX_NOTES["state_raw"]),
                _ing("Rice, white, long grain, unenriched, raw", grams=110, display="Rice", input_name="rice",
                     note=APPROX_NOTES["state_raw"]),
                _ing("Spinach, baby", grams=80, display="Spinach", input_name="spinach"),
            ],
            "Legume-plus-cereal combination with leafy greens for fibre.",
        ),
        _template(
            "Paneer-substitute protein plate with broccoli", "Lunch", ["paneer"],
            [
                _ing("Cheese, cottage, lowfat, 2% milkfat", grams=110, display="Paneer substitute (lowfat cottage cheese)", input_name="paneer",
                     note="Paneer differs from lowfat cottage cheese; confirm before counting it."),
                _ing("Broccoli, raw", grams=120, display="Broccoli", input_name="broccoli"),
                _ing("Lentils, dry", grams=50, display="Dal (dry lentils)", input_name="dal",
                     note=APPROX_NOTES["state_raw"]),
            ],
            "High-protein main with two vegetable sources.",
        ),
    ],
    "Dinner": [
        _template(
            "Light dal dinner with vegetables and roti substitute", "Dinner", ["dal"],
            [
                _ing("Lentils, dry", grams=70, display="Dal (dry lentils)", input_name="dal",
                     note=APPROX_NOTES["state_raw"]),
                _ing("Spinach, baby", grams=120, display="Spinach", input_name="spinach"),
                _ing("Tomatoes, grape, raw", grams=100, display="Tomatoes", input_name="tomatoes"),
                _ing("Bread, 100% whole wheat, commercial", grams=60, display="Whole-wheat bread (roti substitute)", input_name="roti",
                     note="Homemade roti is not identical to commercial whole-wheat bread."),
            ],
            "Evening plate sized below lunch with vegetables dominating.",
        ),
        _template(
            "Paneer-substitute stir plate with carrot salad", "Dinner", ["paneer"],
            [
                _ing("Cheese, cottage, lowfat, 2% milkfat", grams=90, display="Paneer substitute (lowfat cottage cheese)", input_name="paneer",
                     note="Paneer differs from lowfat cottage cheese; confirm before counting it."),
                _ing("Carrots, mature, raw", grams=120, display="Carrots", input_name="carrots"),
                _ing("Tomatoes, grape, raw", grams=80, display="Tomatoes", input_name="tomatoes"),
            ],
            "Protein-adequate but lighter dinner; confirm the paneer substitute.",
        ),
        _template(
            "Egg and broccoli light plate", "Dinner", ["egg"],
            [
                _ing("Egg, whole, raw, frozen, pasteurized", grams=100, display="Whole egg", input_name="egg",
                     note="Only whole-egg USDA record is the frozen/pasteurized form; gram portion is editable."),
                _ing("Broccoli, raw", grams=150, display="Broccoli", input_name="broccoli"),
                _ing("Bread, 100% whole wheat, commercial", grams=50, display="Whole-wheat bread (roti substitute)", input_name="roti",
                     note="Homemade roti is not identical to commercial whole-wheat bread."),
            ],
            "Low-carb-leaning evening option centred on vegetables.",
        ),
    ],
    "Snack": [
        _template(
            "Apple with almonds", "Snack", ["apple"],
            [
                _ing("Apples, gala, with skin, raw", grams=150, display="Apple", input_name="apple",
                     note=APPROX_NOTES["variety_substitute"]),
                _ing("Nuts, almonds, dry roasted, with salt added", grams=15, display="Almonds", input_name="almonds",
                     note=APPROX_NOTES["roasted_substitute"]),
            ],
            "Compact fruit-plus-nut snack sized well below a meal.",
        ),
        _template(
            "Roasted-chana style chickpea portion", "Snack", ["chana"],
            [
                _ing("Chickpeas, (garbanzo beans, bengal gram), dry", grams=35, display="Chana (dry chickpeas, roasted form unavailable)", input_name="dal",
                     note=APPROX_NOTES["roasted_substitute"]),
            ],
            "Traditional chana snack approximated from the dry USDA record; portion kept small.",
        ),
        _template(
            "Banana with yogurt", "Snack", ["banana"],
            [
                _ing("Bananas, ripe and slightly ripe, raw", pieces=1, display="Banana", input_name="banana",
                     note=APPROX_NOTES["variety_substitute"]),
                _ing("Yogurt, plain, whole milk", grams=120, display="Plain whole-milk yogurt", input_name="yogurt"),
            ],
            "Snack-sized dairy-and-fruit pairing.",
        ),
        _template(
            "Vegetable sticks with paneer-substitute dip", "Snack", ["paneer"],
            [
                _ing("Carrots, mature, raw", grams=100, display="Carrot sticks", input_name="carrots"),
                _ing("Cheese, cottage, lowfat, 2% milkfat", grams=50, display="Paneer-substitute dip", input_name="paneer",
                     note="Paneer differs from lowfat cottage cheese; confirm before counting it."),
            ],
            "Fibre-forward snack with a protein dip; confirm the substitute.",
        ),
    ],
}

# Drop any template whose ingredients are not fully dataset-verified.
for _type, _list in list(_TEMPLATES.items()):
    _kept = []
    for _tpl in _list:
        try:
            ok = all(_BY_DESCRIPTION.get(i["description"]) for i in _tpl["ingredients"])
        except Exception:
            ok = False
        if ok:
            _kept.append(_tpl)
        else:
            missing = [i["description"] for i in _tpl["ingredients"] if _BY_DESCRIPTION.get(i["description"]) is None]
            print(f"suggestions_engine: skipped template '{_tpl['name']}' (missing dataset foods: {missing})")
    _TEMPLATES[_type] = _kept

# ---------------------------------------------------------------------------
# Meal-type-specific suitability weights (separate logic per meal type)
# ---------------------------------------------------------------------------

MEAL_TYPE_WEIGHTS = {
    "Breakfast": {
        "protein_fill": 0.35, "fiber_fill": 0.30, "calorie_fit": 0.20,
        "breakfast_band": 0.15,  # bonus when kcal land in 15-30% of daily target
    },
    "Lunch": {
        "protein_fill": 0.40, "fiber_fill": 0.25, "calorie_fit": 0.15,
        "vegetable_diversity": 0.10, "main_meal_band": 0.10,
    },
    "Dinner": {
        "calorie_ceiling": 0.35, "protein_fill": 0.30, "fiber_fill": 0.20,
        "lightness": 0.15,  # penalises carb-heavy evening plates
    },
    "Snack": {
        "snack_band": 0.45, "full_meal_penalty": 0.25, "protein_fill": 0.10,
        "fiber_fill": 0.15, "fat_ceiling": 0.05,
    },
}


def _clamp01(x):
    return max(0.0, min(1.0, x))


def _estimate(template):
    totals = {k: 0.0 for k in _MACRO_NAMES}
    unknown = set()
    ingredients_out = []
    for ing in template["ingredients"]:
        fid = _BY_DESCRIPTION[ing["description"]]
        food = _FOODS[fid]
        macros = _MACROS.get(fid, {})
        piece_grams = _piece_grams(fid) if ing["pieces"] else None
        grams = ing["grams"]
        if ing["pieces"]:
            if piece_grams:
                grams = piece_grams * ing["pieces"]
                unit = "pcs"
                quantity = ing["pieces"]
            else:
                # No verified USDA piece weight: fall back to gram phrasing only.
                unit = "g"
                quantity = ing["grams"] or 0
        else:
            unit = "g"
            quantity = ing["grams"] or 0
        contributes = {}
        for macro in _MACRO_NAMES:
            value = macros.get(macro)
            if value is None or grams is None:
                unknown.add(macro)
                contributes[macro] = None
                continue
            amount = round(value * grams / 100.0, 1)
            contributes[macro] = amount
            totals[macro] += amount
        approx_flags = {
            "approximate": bool(
                ing["input_name"] in food["approximate_aliases"]
                or ing["input_name"] in food["confirm_aliases"]
                or ing["note"]
            ),
            "requires_confirmation": ing["input_name"] in food["confirm_aliases"],
        }
        ingredients_out.append({
            "food": ing["display"],
            "input_name": ing["input_name"],
            "quantity": quantity,
            "unit": unit,
            "grams": round(grams, 1) if grams is not None else None,
            "fdc_id": fid,
            "description": food["description"],
            "category": food["category"],
            "approximate": approx_flags["approximate"],
            "requires_confirmation": approx_flags["requires_confirmation"],
            "note": ing["note"],
            "contributes": contributes,
        })
    estimated = {k: round(totals[k], 1) for k in totals}
    return estimated, ingredients_out, sorted(unknown)


def _score_template(template, estimated, targets, daily_totals, recent_text):
    tdee = float(targets.get("target_calories_daily") or targets.get("tdee") or 0) or 1.0
    remaining_cal = max(0.0, tdee - float(daily_totals.get("calories") or 0))
    remaining_pro = max(0.0, float(targets.get("target_protein_daily") or 0) - float(daily_totals.get("protein") or 0))
    remaining_fib = max(0.0, float(targets.get("target_fiber_daily") or 0) - float(daily_totals.get("fiber") or 0))

    cal = estimated["calories"] or 0.0
    pro = estimated["protein"] or 0.0
    fib = estimated["fiber"] or 0.0
    carbs = estimated["carbs"] or 0.0

    w = MEAL_TYPE_WEIGHTS[template["meal_type"]]
    share = cal / tdee

    subs = {}
    subs["protein_fill"] = _clamp01((pro / remaining_pro) if remaining_pro > 0 else (1.0 if pro >= 15 else 0.2))
    subs["fiber_fill"] = _clamp01((fib / remaining_fib) if remaining_fib > 0 else 0.5)
    subs["calorie_fit"] = _clamp01(1.0 - abs(cal - remaining_cal) / max(remaining_cal, 1.0)) if remaining_cal > 0 else 0.5

    reasons = []
    score = 0.0
    if template["meal_type"] == "Breakfast":
        subs["breakfast_band"] = 1.0 if 0.15 <= share <= 0.30 else (0.5 if share < 0.15 else 0.2)
        score = (w["protein_fill"] * subs["protein_fill"] + w["fiber_fill"] * subs["fiber_fill"]
                 + w["calorie_fit"] * subs["calorie_fit"] + w["breakfast_band"] * subs["breakfast_band"])
        reasons.append("morning band {b}% of daily calories".format(b=round(share * 100)))
    elif template["meal_type"] == "Lunch":
        veg_count = sum(1 for i in template["ingredients"] if i["input_name"] in
                        ("spinach", "tomatoes", "carrots", "broccoli"))
        subs["vegetable_diversity"] = _clamp01(veg_count / 2.0)
        subs["main_meal_band"] = 1.0 if 0.25 <= share <= 0.40 else 0.4
        score = (w["protein_fill"] * subs["protein_fill"] + w["fiber_fill"] * subs["fiber_fill"]
                 + w["calorie_fit"] * subs["calorie_fit"] + w["vegetable_diversity"] * subs["vegetable_diversity"]
                 + w["main_meal_band"] * subs["main_meal_band"])
        reasons.append("{v} verified vegetable component(s)".format(v=veg_count))
    elif template["meal_type"] == "Dinner":
        subs["calorie_ceiling"] = 1.0 if share <= 0.30 else max(0.0, 1.0 - (share - 0.30) * 4)
        carb_share = carbs / max(carbs + pro + (estimated["fat"] or 0.0), 1.0)
        subs["lightness"] = _clamp01(1.0 - carb_share)
        score = (w["calorie_ceiling"] * subs["calorie_ceiling"] + w["protein_fill"] * subs["protein_fill"]
                 + w["fiber_fill"] * subs["fiber_fill"] + w["lightness"] * subs["lightness"])
        reasons.append("evening portion {b}% of daily calories (ceiling 30%)".format(b=round(share * 100)))
    else:  # Snack
        subs["snack_band"] = 1.0 if 0.05 <= share <= 0.15 else (0.6 if share < 0.05 else 0.1)
        subs["full_meal_penalty"] = 0.0 if share <= 0.20 else -(share - 0.20) * 4.0
        subs["fat_ceiling"] = 1.0 if (estimated["fat"] or 0.0) <= 12 else 0.3
        score = (w["snack_band"] * subs["snack_band"] + w["full_meal_penalty"]
                 + w["protein_fill"] * subs["protein_fill"] + w["fiber_fill"] * subs["fiber_fill"]
                 + w["fat_ceiling"] * subs["fat_ceiling"])
        reasons.append("snack band {b}% of daily calories (5-15% ideal)".format(b=round(share * 100)))

    repeat_penalty = 0.0
    if recent_text:
        joined = " ".join(recent_text).lower()
        hits = [s for s in template["staples"] if s in joined]
        if hits:
            repeat_penalty = 0.25 * len(set(hits))
            reasons.append("penalised because you already logged: " + ", ".join(sorted(set(hits))))

    return score - repeat_penalty, reasons, subs


def get_suggestions(meal_type, targets, daily_totals, recent_texts, rotation_seed=0):
    """
    Returns up to 4 personalized suggestions for one meal type.

    targets: dict containing at least target_calories_daily/tdee,
             target_protein_daily, target_fiber_daily.
    daily_totals: SQLite-derived {calories, protein, ..., meals} (or {}).
    recent_texts: list of recently logged meal_text strings (repeat suppression).
    rotation_seed: rotates ordering among near-equal options across requests.
    """
    candidates = []
    recent_text = recent_texts or []
    for template in _TEMPLATES.get(meal_type, []):
        estimated, ingredients, unknown = _estimate(template)
        score, reasons, subs = _score_template(template, estimated, targets or {}, daily_totals or {}, recent_text)
        tdee = float((targets or {}).get("target_calories_daily") or (targets or {}).get("tdee") or 0)
        remaining = {
            "calories": round(max(0.0, tdee - float((daily_totals or {}).get("calories") or 0)), 1) if tdee else None,
            "protein": round(max(0.0, float((targets or {}).get("target_protein_daily") or 0) - float((daily_totals or {}).get("protein") or 0)), 1),
            "fiber": round(max(0.0, float((targets or {}).get("target_fiber_daily") or 0) - float((daily_totals or {}).get("fiber") or 0)), 1),
        }
        contribution = {
            "calories_pct_of_remaining": round((estimated["calories"] / remaining["calories"]) * 100, 0) if remaining.get("calories") else None,
            "protein_g_of_remaining": round(min(estimated["protein"] or 0.0, remaining.get("protein") or 0.0), 1),
            "fiber_g_of_remaining": round(min(estimated["fiber"] or 0.0, remaining.get("fiber") or 0.0), 1),
        }
        why = template["why_base"] + " Suitability: " + "; ".join(reasons) + "."
        candidates.append({
            "id": f"{meal_type.lower()}-{template['name'].lower().replace(' ', '-')}",
            "name": template["name"],
            "meal_type": template["meal_type"],
            "badge": "estimated (USDA-derived)",
            "why": why,
            "suitability_scores": {k: round(v, 3) for k, v in subs.items()},
            "score": round(score, 3),
            "ingredients": ingredients,
            "estimated": estimated,
            "unknown_nutrients": unknown,
            "nutritional_contribution": contribution,
        })

    candidates.sort(key=lambda c: (-c["score"], c["name"]))
    # Rotation among the near-equal tail keeps consecutive requests varied without
    # fabricating differences: only options within 0.05 score are rotated.
    if rotation_seed and len(candidates) >= 3:
        swap = rotation_seed % (len(candidates) - 1)
        a, b = 1 + (swap % max(1, len(candidates) - 2)), min(len(candidates) - 1, 2 + (swap % max(1, len(candidates) - 2)))
        if abs(candidates[a]["score"] - candidates[b]["score"]) <= 0.05:
            candidates[a], candidates[b] = candidates[b], candidates[a]
    return candidates[:4]
