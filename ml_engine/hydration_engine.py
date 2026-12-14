"""
Dynamic hydration engine: estimates food water from USDA Foundation Foods.

- Water values come ONLY from nutrition_data.csv rows ('Water', 'g', per 100 g).
  Foods without a Water row contribute UNKNOWN water, never zero.
- Item resolution uses the dataset alias classification columns
  (exact -> approximate -> confirm). Ambiguous generic names resolve to nothing,
  so no candidate is silently selected; such items are reported as unknown.
- Grams come from parsed gram quantities or from a real USDA portion gram
  weight (piece units). Without a verified weight the water stays unknown.
- All outputs are labelled estimates derived from USDA per-100 g values;
  approximate/confirm substitute caveats are surfaced with each resolution.
"""

import json
import re
from pathlib import Path

import pandas as pd

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_MASTER = _PROJECT_ROOT / "data" / "processed" / "food_master.csv"
_NUTRIENTS = _PROJECT_ROOT / "data" / "processed" / "nutrition_data.csv"


def _normalize(text):
    text = (text or "").lower().strip()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _head_singular(description):
    head = description.split(",")[0].lower().strip()
    words = [w for w in head.replace("(", " ").replace(")", " ").split() if w]
    if not words:
        return ""
    word = words[-1]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        word = word[:-1]
    return word


def _load():
    master = pd.read_csv(_MASTER)
    nutrients = pd.read_csv(_NUTRIENTS)

    foods = {}
    for _, row in master.iterrows():
        fid = int(row["fdc_id"])
        foods[fid] = {
            "description": row["description"],
            "exact": set(str(row["exact_aliases"]).split("|")) if pd.notna(row["exact_aliases"]) else set(),
            "approx": set(str(row["approximate_aliases"]).split("|")) if pd.notna(row["approximate_aliases"]) else set(),
            "confirm": set(str(row["confirm_aliases"]).split("|")) if pd.notna(row["confirm_aliases"]) else set(),
            "ambiguous": set(str(row["ambiguous_aliases"]).split("|")) if pd.notna(row["ambiguous_aliases"]) else set(),
            "suggested": set(str(row["suggested_aliases"]).split("|")) if pd.notna(row["suggested_aliases"]) else set(),
            "portions": json.loads(row["portions"]) if pd.notna(row["portions"]) else [],
        }

    water = {}
    mask = (nutrients["nutrient_name"] == "Water") & (nutrients["unit_name"] == "g")
    for _, row in nutrients[mask].iterrows():
        if pd.isna(row["amount"]):
            continue  # unknown stays unknown
        water[int(row["fdc_id"])] = float(row["amount"])

    # Alias -> (fdc_id, match_class). Curated classes take precedence; for
    # ambiguous families (rice, apple, milk, egg, banana, ...) only the dataset's
    # single suggested candidate is indexed, and it is always labelled as a
    # suggestion pending user selection - no multi-candidate silent pick.
    alias_index = {}
    for fid, food in foods.items():
        for alias in food["exact"]:
            alias_index.setdefault(alias, (fid, "exact"))
        for alias in food["approx"]:
            alias_index.setdefault(alias, (fid, "approximate"))
        for alias in food["confirm"]:
            alias_index.setdefault(alias, (fid, "confirm"))
        for alias in food["suggested"]:
            alias_index.setdefault(alias, (fid, "suggested"))

    return foods, water, alias_index


_FOODS, _WATER, _ALIAS_INDEX = _load()


def _resolve(food_text):
    """Longest dataset alias key contained in the item text (class-aware)."""
    norm = _normalize(food_text)
    best = None
    for alias, target in _ALIAS_INDEX.items():
        if alias and (alias == norm or (" " + alias + " ") in (" " + norm + " ")
                      or norm.startswith(alias + " ") or norm.endswith(" " + alias)):
            if best is None or len(alias) > len(best[0]):
                best = (alias, target)
    return best


def _piece_grams(fid):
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


def water_for_items(items):
    """
    Computes meal food-water (ml) from parsed analyzer items.

    items: list of {food, quantity, unit} (quantity may be None).
    Returns {
      food_water_ml: float|None (None when nothing resolvable),
      resolved: [{food, matched_alias, fdc_id, description, match_class,
                  grams, water_ml, note}],
      unknown_items: [{food, reason}]
    }
    """
    resolved = []
    unknown = []
    total = 0.0
    any_known = False

    for item in items or []:
        food_text = item.get("food") or ""
        quantity = item.get("quantity")
        unit = (item.get("unit") or "").lower()

        match = _resolve(food_text)
        if match is None:
            unknown.append({"food": food_text, "reason": "no verified dataset food match"})
            continue
        alias, (fid, match_class) = match
        food = _FOODS[fid]

        grams = None
        if unit in ("g", "grams", "gram", "kg"):
            try:
                grams = float(quantity or 0) * (1000.0 if unit == "kg" else 1.0)
            except (TypeError, ValueError):
                grams = None
        elif unit in ("pcs", "pieces", "piece"):
            piece = _piece_grams(fid)
            if piece is not None:
                try:
                    grams = piece * float(quantity or 0)
                except (TypeError, ValueError):
                    grams = None
        if not grams or grams <= 0:
            unknown.append({
                "food": food_text,
                "reason": "no verified gram/piece weight for this item",
                "matched": food["description"],
            })
            continue

        value = _WATER.get(fid)
        if value is None:
            unknown.append({
                "food": food_text,
                "reason": "USDA record has no Water nutrient value",
                "matched": food["description"],
            })
            continue

        water_ml = round(value * grams / 100.0, 1)
        total += water_ml
        any_known = True
        note = None
        if match_class == "approximate":
            note = "approximate substitute record; water value is USDA-derived for the substitute food"
        elif match_class == "confirm":
            note = "confirmation-required substitute record; water value is USDA-derived for the substitute food"
        elif match_class == "suggested":
            note = "suggested candidate of an ambiguous food family; USDA water used for this record pending your explicit food selection"
        resolved.append({
            "food": food_text,
            "matched_alias": alias,
            "fdc_id": fid,
            "description": food["description"],
            "match_class": match_class,
            "grams": round(grams, 1),
            "water_ml": water_ml,
            "note": note,
        })

    return {
        "food_water_ml": round(total, 1) if any_known else None,
        "resolved": resolved,
        "unknown_items": unknown,
    }
