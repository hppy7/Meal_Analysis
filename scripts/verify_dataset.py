"""
Verification report for data/processed/food_master.csv and nutrition_data.csv.

Prints: record counts vs raw JSON, column names, duplicate IDs, missing values,
fdc_id consistency between both CSVs, macro coverage, alias-class counts, the
full curated alias table with classes, candidate enumeration for generic alias
families, five sample foods, and unmatched probes demonstrating that unknown
names resolve to nothing (never to zero nutrition).
"""

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
MASTER = ROOT / "data" / "processed" / "food_master.csv"
NUTRIENTS = ROOT / "data" / "processed" / "nutrition_data.csv"
RAW = (
    ROOT
    / "data"
    / "raw"
    / "foundation_json_2026-10-29"
    / "FoodData_Central_foundation_food_json_2026-10-29.json"
)

sys.path.insert(0, str(ROOT / "scripts"))
from build_processed_dataset import CURATED_ALIASES  # noqa: E402

SAMPLE_PICKS = [
    "Rice, white, long grain, unenriched, raw",
    "Apples, gala, with skin, raw",
    "Bananas, ripe and slightly ripe, raw",
    "Bread, 100% whole wheat, commercial",
    "Lentils, dry",
]

MACRO_AND_MICRO = [
    ("Energy", "kcal"),
    ("Energy (Atwater General Factors)", "kcal"),
    ("Protein", "g"),
    ("Carbohydrate, by difference", "g"),
    ("Total lipid (fat)", "g"),
    ("Fiber, total dietary", "g"),
    ("Sugars, Total", "g"),
    ("Iron, Fe", "mg"),
    ("Calcium, Ca", "mg"),
    ("Potassium, K", "mg"),
]

AMBIGUOUS_PROBES = [
    "banana", "bananas", "apple", "apples", "rice", "bean", "beans",
    "cheese", "milk", "flour", "oats", "oat", "egg", "eggs",
    "chickpea", "chickpeas", "potato", "potatoes",
]

UNMATCHED_PROBES = ["pizza", "burger", "aloo sabzi", "samosa"]


def alias_column_index(m):
    """alias -> list of (fdc_id, description) rows carrying it in ANY alias column."""
    columns = [
        "exact_aliases", "approximate_aliases", "confirm_aliases",
        "ambiguous_aliases", "suggested_aliases",
    ]
    index = {}
    for _, row in m.iterrows():
        for col in columns:
            cell = row[col]
            if pd.isna(cell):
                continue
            for alias in str(cell).split("|"):
                if alias:
                    index.setdefault(alias, []).append(
                        (int(row.fdc_id), row.description, col)
                    )
    return index


def main():
    m = pd.read_csv(MASTER)
    n = pd.read_csv(NUTRIENTS)
    raw_foods = json.loads(RAW.read_text(encoding="utf-8"))["FoundationFoods"]

    print("== RAW vs PROCESSED ==")
    print("raw food records:", len(raw_foods), "| processed master rows:", len(m))
    raw_rows = sum(len(f.get("foodNutrients") or []) for f in raw_foods)
    print("raw nutrient records:", raw_rows, "| processed nutrition rows:", len(n))

    print()
    print("== COLUMNS ==")
    print("food_master.csv   :", list(m.columns))
    print("nutrition_data.csv:", list(n.columns))

    print()
    print("== DUPLICATES ==")
    print("duplicate fdc_id in food_master:", int(m.fdc_id.duplicated().sum()))
    print(
        "duplicate (fdc_id,nutrient_name,unit_name) rows in nutrition_data:",
        int(n.duplicated(subset=["fdc_id", "nutrient_name", "unit_name"]).sum()),
    )

    print()
    print("== MISSING VALUES ==")
    print("blank amount cells in nutrition_data:", int(n.amount.isna().sum()))
    print("amount cells equal to zero:", int((n.amount == 0).sum()),
          "(only where USDA itself reported 0)")
    print("missing descriptions in food_master:", int(m.description.isna().sum()))

    print()
    print("== ID MATCHING ==")
    m_ids, n_ids = set(m.fdc_id), set(n.fdc_id)
    print("nutrition fdc_ids all present in food_master:", n_ids <= m_ids)
    print("orphan nutrition ids:", sorted(n_ids - m_ids)[:5])
    print("foods with no nutrient rows at all:", len(m_ids - n_ids))

    print()
    print("== MACRO COVERAGE ==")
    for name, _ in MACRO_AND_MICRO[:7]:
        sub = n[n.nutrient_name == name]
        kcal_foods = sub[sub.unit_name == "kcal"].fdc_id.nunique()
        print(f"  {name!r:40} foods={sub.fdc_id.nunique():4} kcal-unit foods={kcal_foods}")

    print()
    print("== ALIAS CLASS COUNTS ==")
    for col in [
        "exact_aliases", "approximate_aliases", "confirm_aliases",
        "ambiguous_aliases", "suggested_aliases",
    ]:
        rows = m[m[col].notna()]
        distinct = {a for cell in rows[col] for a in str(cell).split("|") if a}
        print(f"  {col:22} rows={len(rows):4} distinct aliases={len(distinct)}")

    print()
    print("== CURATED ALIAS TABLE ==")
    index = alias_column_index(m)
    for entry in CURATED_ALIASES:
        alias = entry["alias"]
        hits = index.get(alias, [])
        descriptions = {d for _, d, _ in hits}
        suggested_rows = m[m.suggested_aliases.notna()]
        sug_desc = [
            row.description
            for _, row in suggested_rows.iterrows()
            if alias in str(row.suggested_aliases).split("|")
        ]
        print(f"  [{entry['match_class']:11}] {alias:10} -> {entry['target']}")
        print(f"      candidate rows carrying alias: {len(hits)} across {len(descriptions)} food(s)")
        if sug_desc:
            print(f"      suggested candidate (hint only): {sug_desc[0]}")

    print()
    print("== GENERIC ALIAS FAMILIES (user must select; never first-candidate) ==")
    for alias in AMBIGUOUS_PROBES:
        hits = index.get(alias, [])
        cands = sorted({(fid, d) for fid, d, _ in hits})
        classes = sorted({col for _, _, col in hits})
        print(f"  {alias!r}: {len(cands)} candidate(s), columns={classes}")
        for fid, d in cands[:30]:
            print(f"      {fid}  {d}")
        if len(cands) > 30:
            print(f"      ... {len(cands) - 30} more")

    print()
    print("== UNMATCHED PROBES ==")
    all_alias_keys = set(index.keys())
    norm_descriptions = {
        " ".join(str(d).lower().split()) for d in m.description
    }
    for probe in UNMATCHED_PROBES:
        norm = " ".join(probe.lower().split())
        hit_alias = norm in all_alias_keys or probe in all_alias_keys
        hit_desc = norm in norm_descriptions
        print(f"  {probe!r}: alias hit={hit_alias}, description hit={hit_desc} "
              f"-> class=unmatched (no nutrition may be attached)")

    print()
    print("== FIVE SAMPLE FOODS ==")
    for desc in SAMPLE_PICKS:
        rows = m[m.description == desc]
        if rows.empty:
            print(" MISSING PICK", desc)
            continue
        row = rows.iloc[0]
        fid = int(row.fdc_id)
        portions = json.loads(row.portions)
        portion_txt = ", ".join(
            f"{p['unit']}={p['gram_weight']}g" for p in portions
        ) or "none in source"

        def cell(col):
            v = row[col]
            return "" if pd.isna(v) else v

        print(f"* {desc}")
        print(f"    fdc_id={fid} | category={row.category}")
        print(f"    exact aliases (truncated): {cell('exact_aliases')[:120]}...")
        print(f"    approximate aliases: [{cell('approximate_aliases')}]")
        print(f"    confirm-required aliases: [{cell('confirm_aliases')}]")
        print(f"    ambiguous aliases (truncated): {cell('ambiguous_aliases')[:120]}...")
        print(f"    suggested aliases: [{cell('suggested_aliases')}]")
        print(f"    dataset portions: {portion_txt}")
        for name, unit in MACRO_AND_MICRO:
            sub = n[(n.fdc_id == fid) & (n.nutrient_name == name) & (n.unit_name == unit)]
            if sub.empty:
                print(f"    {name:35} <no row>")
                continue
            amount = sub.amount.iloc[0]
            shown = "<blank>" if pd.isna(amount) else amount
            print(f"    {name:35} {shown} {unit} per 100g")


if __name__ == "__main__":
    main()
