"""
Builds the processed nutrition CSVs from the raw USDA Foundation Foods JSON.

Outputs:
    data/processed/food_master.csv    - one row per food with five-class alias
                                        classification (exact / approximate /
                                        confirm-required / ambiguous / suggested)
    data/processed/nutrition_data.csv - long-format nutrient rows (fdc_id,
                                        nutrient_name, unit_name, amount);
                                        missing amounts stay BLANK, never zero.
                                        Rewritten only when content changes.

The raw USDA JSON is only ever READ, never modified.
USDA descriptions, nutrient values, units and portion gram weights are
preserved verbatim; nothing is invented or zero-filled.
"""

import csv
import io
import json
import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_JSON = (
    PROJECT_ROOT
    / "data"
    / "raw"
    / "foundation_json_2026-10-29"
    / "FoodData_Central_foundation_food_json_2026-10-29.json"
)
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
FOOD_MASTER_OUT = PROCESSED_DIR / "food_master.csv"
NUTRITION_DATA_OUT = PROCESSED_DIR / "nutrition_data.csv"

# ---------------------------------------------------------------------------
# Curated alias registry (name translations only; USDA values never change).
#
# classes:
#   approximate - colloquial name served by ONE specific dataset food;
#                 calculates with a mandatory approximation warning.
#   confirm     - optional approximate substitute; nutrition is withheld until
#                 the user explicitly confirms the substitution.
#   ambiguous   - generic name with multiple candidate foods; the alias is
#                 attached to every candidate row and a single SUGGESTED
#                 candidate is marked. Suggestions are UI hints only and are
#                 NEVER auto-selected.
# ---------------------------------------------------------------------------
CURATED_ALIASES = [
    # ---- confirmation-required approximate substitutes ----
    {
        "alias": "roti", "target": "Bread, 100% whole wheat, commercial",
        "match_class": "confirm",
        "reason": "Homemade roti is NOT identical to commercial whole-wheat bread; optional substitute only. The record has no USDA portion weight, so piece counts can never resolve to grams. Requires explicit user confirmation before nutrition is calculated.",
    },
    {
        "alias": "chapati", "target": "Bread, 100% whole wheat, commercial",
        "match_class": "confirm",
        "reason": "Same substitute as 'roti'; requires explicit user confirmation before nutrition is calculated.",
    },
    {
        "alias": "paneer", "target": "Cheese, cottage, lowfat, 2% milkfat",
        "match_class": "confirm",
        "reason": "Paneer differs from lowfat commercial cottage cheese; optional substitute requiring explicit user confirmation.",
    },
    # ---- approximate (warn, then calculate) ----
    {
        "alias": "dal", "target": "Lentils, dry", "match_class": "approximate",
        "reason": "'dal' is typically a cooked dish; matched record is DRY lentils on a per-100g raw basis. Values are not adjusted for cooking.",
    },
    {
        "alias": "daal", "target": "Lentils, dry", "match_class": "approximate",
        "reason": "Same as 'dal': cooked dish mapped to dry lentils; approximation warning required.",
    },
    {
        "alias": "chana", "target": "Chickpeas, (garbanzo beans, bengal gram), dry",
        "match_class": "approximate",
        "reason": "'chana' usually means cooked chickpeas; matched record is dry chickpeas. Approximation warning required.",
    },
    {
        "alias": "oatmeal", "target": "Oats, whole grain, rolled, old fashioned",
        "match_class": "approximate",
        "reason": "Cooked oatmeal differs from the dry rolled-oat record (per-100g dry basis); approximation warning required.",
    },
    {
        "alias": "aloo", "target": "Potatoes, gold, without skin, raw",
        "match_class": "approximate",
        "reason": "'aloo' in meals usually refers to a cooked potato dish; matched record is raw gold potato. Approximation warning required.",
    },
    # ---- ambiguous curated generics (user must select a candidate) ----
    {
        "alias": "banana", "target": "Bananas, ripe and slightly ripe, raw",
        "match_class": "ambiguous",
        "reason": "Generic 'banana' matches both the ripe and overripe records; user must select. Suggested candidate: the ripe record.",
    },
    {
        "alias": "bananas", "target": "Bananas, ripe and slightly ripe, raw",
        "match_class": "ambiguous",
        "reason": "Same candidate family as 'banana'; user must select.",
    },
    {
        "alias": "chickpea", "target": "Chickpeas, (garbanzo beans, bengal gram), dry",
        "match_class": "ambiguous",
        "reason": "Generic name across dry/canned/puffed/flour records; user must select. Suggested candidate: dry.",
    },
    {
        "alias": "chickpeas", "target": "Chickpeas, (garbanzo beans, bengal gram), dry",
        "match_class": "ambiguous",
        "reason": "Same candidate family; user must select.",
    },
    {
        "alias": "oats", "target": "Oats, whole grain, rolled, old fashioned",
        "match_class": "ambiguous",
        "reason": "Form unspecified (rolled/steel-cut/puffed); user must select. Suggested candidate: rolled, old fashioned.",
    },
    {
        "alias": "oat", "target": "Oats, whole grain, rolled, old fashioned",
        "match_class": "ambiguous",
        "reason": "Matches oat foods and oat milk; user must select. Suggested candidate: rolled oats.",
    },
    {
        "alias": "rice", "target": "Rice, white, long grain, unenriched, raw",
        "match_class": "ambiguous",
        "reason": "Variety/state unspecified across rice records; user must select. Suggested candidate: white long grain, raw.",
    },
    {
        "alias": "apple", "target": "Apples, gala, with skin, raw",
        "match_class": "ambiguous",
        "reason": "Variety unspecified among raw apple records (plus apple juice); user must select. Suggested candidate: gala, raw.",
    },
    {
        "alias": "apples", "target": "Apples, gala, with skin, raw",
        "match_class": "ambiguous",
        "reason": "Same candidate family as 'apple'; user must select.",
    },
    {
        "alias": "milk", "target": "Milk, whole, 3.25% milkfat, with added vitamin D",
        "match_class": "ambiguous",
        "reason": "Fat level unspecified (1%/2%/nonfat/whole); user must select. Suggested candidate: whole milk.",
    },
    {
        "alias": "egg", "target": "Egg, whole, raw, frozen, pasteurized",
        "match_class": "ambiguous",
        "reason": "Form unspecified (whole/white/yolk records); user must select. Suggested candidate: whole egg record.",
    },
    {
        "alias": "eggs", "target": "Egg, whole, raw, frozen, pasteurized",
        "match_class": "ambiguous",
        "reason": "Same candidate family as 'egg'; user must select.",
    },
    {
        "alias": "potato", "target": "Potatoes, gold, without skin, raw",
        "match_class": "ambiguous",
        "reason": "Variety unspecified across potato records; user must select. Suggested candidate: gold, raw.",
    },
    {
        "alias": "potatoes", "target": "Potatoes, gold, without skin, raw",
        "match_class": "ambiguous",
        "reason": "Same candidate family as 'potato'; user must select.",
    },
]

# Tokens that are artifacts of naive singularization - never valid alias keys.
_ARTIFACT_TOKENS = {"tomatoe", "potatoe", "cooky", "brussel", "blackeye"}

# Head/modifier tokens that are not food names (adjectives, brand-style words,
# grade markers). They never become single-word alias keys on their own.
_NON_NAME_TOKENS = {
    "restaurant", "brown", "baked", "classic", "original", "cottage", "alaska",
    "grade", "large", "white", "yellow", "red", "green", "gold", "black",
    "blue", "sweet", "soft", "organic", "plain", "added", "fortified",
    "whole", "grain", "rolled", "old", "fashioned", "steel", "cut",
}


def normalize_text(value):
    value = value.lower().strip()
    value = re.sub(r"[^a-z0-9\s]", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def singularize(word):
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def description_head_tokens(description):
    head = description.split(",")[0]
    return [t for t in normalize_text(head).split() if t]


def plural_stem(word):
    """Inverse-ish helper: for 'potato' also matches 'potatoes'."""
    return {word, word + "s", word + "es"}


def specific_alias_keys(description):
    """Alias keys derived from the food's own full/head name forms."""
    keys = set()
    norm = normalize_text(description)
    if norm:
        keys.add(norm)
    head_tokens = description_head_tokens(description)
    if head_tokens:
        head = " ".join(head_tokens)
        keys.add(head)
        keys.add(" ".join(singularize(t) for t in head_tokens))
    keys.discard("")
    return keys


def generic_alias_keys(description):
    """Single-word noun tokens taken from the description's head segment."""
    keys = set()
    for token in description_head_tokens(description):
        if len(token) < 3:
            continue
        if token in _ARTIFACT_TOKENS or token in _NON_NAME_TOKENS:
            continue
        keys.add(token)
        keys.add(singularize(token))
    keys -= _ARTIFACT_TOKENS
    keys.discard("")
    return keys


def description_contains_word(description, word):
    tokens = normalize_text(description).split()
    stems = plural_stem(singularize(word))
    return any(t in stems or singularize(t) in stems for t in tokens)


def collect_portions(food):
    portions = []
    for p in food.get("foodPortions") or []:
        gram = p.get("gramWeight")
        unit = ((p.get("measureUnit") or {}).get("name")) or ""
        if gram is None or not unit:
            continue
        portions.append(
            {
                "unit": normalize_text(unit),
                "modifier": (p.get("modifier") or "").strip(),
                "gram_weight": float(gram),
            }
        )
    portions.sort(key=lambda x: (x["unit"], x["gram_weight"]))
    return portions


def serialize_csv(header, rows):
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=header, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def write_if_changed(path, content):
    """Write only when byte content differs, so unchanged files stay untouched."""
    payload = content.encode("utf-8")
    if path.exists() and path.read_bytes() == payload:
        return False
    path.write_bytes(payload)
    return True


def main():
    if not RAW_JSON.exists():
        print(f"Raw dataset not found at {RAW_JSON}", file=sys.stderr)
        sys.exit(1)

    with RAW_JSON.open(encoding="utf-8") as fh:
        foods = json.load(fh)["FoundationFoods"]

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

    # ---- dedupe food IDs ----
    seen = set()
    duplicates = []
    unique_foods = []
    for food in foods:
        fid = food.get("fdcId")
        if fid in seen:
            duplicates.append(fid)
            continue
        seen.add(fid)
        unique_foods.append(food)
    foods = unique_foods
    if duplicates:
        print(f"Skipped {len(duplicates)} duplicate fdcId records: {sorted(set(duplicates))}")

    by_description = {}
    for food in foods:
        by_description.setdefault(food.get("description"), []).append(food)

    def resolve_target(entry):
        hits = by_description.get(entry["target"], [])
        if len(hits) != 1:
            print(
                f"WARNING: curated alias '{entry['alias']}' -> '{entry['target']}' matched {len(hits)} foods",
                file=sys.stderr,
            )
            return None
        return hits[0]["fdcId"]

    approximate_by_fid = {}
    confirm_by_fid = {}
    suggested_by_fid = {}
    ambiguous_curated = []  # (alias, suggested_fid)

    for entry in CURATED_ALIASES:
        fid = resolve_target(entry)
        if fid is None:
            continue
        cls = entry["match_class"]
        if cls == "approximate":
            approximate_by_fid.setdefault(fid, set()).update(
                {entry["alias"], singularize(entry["alias"])}
            )
        elif cls == "confirm":
            confirm_by_fid.setdefault(fid, set()).update(
                {entry["alias"], singularize(entry["alias"])}
            )
        elif cls == "ambiguous":
            ambiguous_curated.append((entry["alias"], fid))
            suggested_by_fid.setdefault(fid, set()).add(entry["alias"])

    # ---- pools for global uniqueness audit ----
    specific_pool = {}   # alias -> set(fdc_id)
    generic_pool = {}    # alias -> set(fdc_id)
    food_meta = {}       # fdc_id -> meta

    for food in foods:
        fid = food["fdcId"]
        description = food.get("description") or ""
        category = ((food.get("foodCategory") or {}).get("description")) or ""
        ndb = food.get("ndbNumber") or ""

        spec = specific_alias_keys(description)
        gen = generic_alias_keys(description)
        for key in spec:
            specific_pool.setdefault(key, set()).add(fid)
        for key in gen:
            generic_pool.setdefault(key, set()).add(fid)
        food_meta[fid] = {
            "fdc_id": fid,
            "ndb_number": ndb,
            "description": description,
            "category": category,
            "specific": spec,
            "generic": gen,
            "portions": json.dumps(collect_portions(food)),
        }

    # ---- assign classes ----
    for fid, meta in food_meta.items():
        meta["exact_aliases"] = ""
        meta["approximate_aliases"] = ""
        meta["confirm_aliases"] = ""
        meta["ambiguous_aliases"] = ""
        meta["suggested_aliases"] = ""

        exact_keys = set()
        amb_keys = set()

        for key in meta["specific"]:
            if len(specific_pool[key]) == 1:
                exact_keys.add(key)
            else:
                amb_keys.add(key)  # specific phrase shared by 2+ foods

        for key in meta["generic"]:
            owners = generic_pool[key]
            if len(owners) == 1:
                exact_keys.add(key)  # unique single-word food name: no selection needed
            elif len(owners) > 1:
                amb_keys.add(key)

        # curated ambiguous aliases: attach to every candidate food whose own
        # description contains the name as a word (never first-candidate wins).
        for alias, _suggested_fid in ambiguous_curated:
            for fid2, meta2 in food_meta.items():
                if description_contains_word(meta2["description"], alias):
                    food_meta[fid2]["_amb_curated"] = food_meta[fid2].get("_amb_curated", set())
                    food_meta[fid2]["_amb_curated"].add(alias)
                    food_meta[fid2]["_amb_curated"].add(singularize(alias))

        joined_exact = exact_keys
        joined_amb = amb_keys | meta.get("_amb_curated", set())

        approx = approximate_by_fid.get(fid)
        confirm = confirm_by_fid.get(fid)
        suggested = suggested_by_fid.get(fid)

        if joined_exact:
            meta["exact_aliases"] = "|".join(sorted(joined_exact))
        if approx:
            meta["approximate_aliases"] = "|".join(sorted(a for a in approx if a))
        if confirm:
            meta["confirm_aliases"] = "|".join(sorted(a for a in confirm if a))
        if joined_amb:
            meta["ambiguous_aliases"] = "|".join(sorted(joined_amb))
        if suggested:
            meta["suggested_aliases"] = "|".join(sorted(suggested))

    master_fields = [
        "fdc_id", "ndb_number", "description", "category",
        "exact_aliases", "approximate_aliases", "confirm_aliases",
        "ambiguous_aliases", "suggested_aliases", "portions",
    ]
    master_rows = [
        {field: food_meta[fid][field] for field in master_fields}
        for fid in sorted(food_meta)
    ]

    # ---- nutrient rows (unchanged values; blanks stay blank) ----
    nutrient_rows = []
    stats = {"with_amount": 0, "blank_amount": 0, "malformed": 0}
    for food in foods:
        fid = food["fdcId"]
        for entry in food.get("foodNutrients") or []:
            nutrient = entry.get("nutrient") or {}
            amount = entry.get("amount")
            name = nutrient.get("name")
            unit = nutrient.get("unitName")
            if name is None or unit is None:
                stats["malformed"] += 1
                continue
            nutrient_rows.append(
                {
                    "fdc_id": fid,
                    "nutrient_name": name,
                    "unit_name": unit,
                    "amount": "" if amount is None else float(amount),
                }
            )
            if amount is None:
                stats["blank_amount"] += 1
            else:
                stats["with_amount"] += 1

    master_changed = write_if_changed(
        FOOD_MASTER_OUT, serialize_csv(master_fields, master_rows)
    )
    nutrient_fields = ["fdc_id", "nutrient_name", "unit_name", "amount"]
    nutrient_changed = write_if_changed(
        NUTRITION_DATA_OUT, serialize_csv(nutrient_fields, nutrient_rows)
    )

    n_exact = sum(1 for m in food_meta.values() if m["exact_aliases"])
    n_approx = len(approximate_by_fid)
    n_confirm = len(confirm_by_fid)
    n_amb_rows = sum(1 for m in food_meta.values() if m["ambiguous_aliases"])
    n_sugg_rows = len(suggested_by_fid)
    amb_alias_count = len({a for m in food_meta.values() for a in m["ambiguous_aliases"].split("|") if a})

    print(f"foods written: {len(master_rows)} -> {FOOD_MASTER_OUT} (file changed: {master_changed})")
    print(
        f"nutrient rows: {len(nutrient_rows)} "
        f"(with amount: {stats['with_amount']}, blank kept: {stats['blank_amount']}, malformed dropped: {stats['malformed']}) "
        f"-> {NUTRITION_DATA_OUT} (file rewritten: {nutrient_changed})"
    )
    print(
        "alias classification: "
        f"foods with exact aliases={n_exact}, approximate target foods={n_approx}, "
        f"confirm-required target foods={n_confirm}, foods carrying ambiguous aliases={n_amb_rows}, "
        f"distinct ambiguous aliases={amb_alias_count}, foods carrying suggestions={n_sugg_rows}"
    )


if __name__ == "__main__":
    main()
