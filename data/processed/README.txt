AI-BASED SMART MEAL AND NUTRITION ANALYZER - PROCESSED NUTRITION DATASET
=======================================================================

SOURCE
------
Raw USDA Foundation Foods JSON (downloaded from FoodData Central, release
2026-10-29), read-only at:
  data/raw/foundation_json_2026-10-29/FoodData_Central_foundation_food_json_2026-10-29.json
The raw JSON and ZIP are never modified by the build; the processed CSVs below
are regenerated from them by:
  scripts/build_processed_dataset.py

FILES
-----
1) food_master.csv  - one row per food (fdc_id is unique).
   Columns:
     fdc_id              USDA FoodData Central food ID (common key with nutrition_data.csv)
     ndb_number          NDB number from the source record (blank when absent)
     description         USDA food description, exactly as in the source
     category            Food category description from the source
     exact_aliases       Alias keys that resolve to exactly ONE food: the food's
                         full normalized description, its multi-token head phrase
                         (e.g. 'apples gala' / 'apple gala'), and single-word food
                         names that are unique dataset-wide (e.g. 'broccoli').
                         Exact matches use USDA values as-is with no warning.
     approximate_aliases Curated colloquial names served by ONE specific dataset
                         food (dal/daal -> dry lentils, chana -> dry chickpeas,
                         oatmeal -> rolled oats, aloo -> raw gold potato).
                         Matches calculate immediately but MUST carry the
                         documented approximation warning; USDA values unchanged.
     confirm_aliases     Optional approximate substitutes requiring EXPLICIT user
                         confirmation BEFORE nutrition is calculated:
                         roti/chapati -> Bread, 100% whole wheat, commercial;
                         paneer -> Cheese, cottage, lowfat, 2% milkfat.
                         Items hitting these keys stay pending_confirmation
                         (with substitute description and warning) and are
                         excluded from totals until confirmed.
     ambiguous_aliases   Generic food names that match MULTIPLE foods (apple,
                         apples, banana, bananas, rice, bean(s), cheese, milk,
                         flour, oats, egg(s), chickpea(s), potato(es), bread,
                         beef, chicken, brown rice, peanut butter, ...). The
                         alias appears on EVERY candidate food row, so the full
                         candidate list is enumerable from this column. Engines
                         must NEVER silently select the first (or any) candidate;
                         the user must choose the intended food.
     suggested_aliases   For each curated ambiguous name, the single row marked
                         as the suggested candidate (e.g. ripe bananas, gala
                         apple, whole milk, whole egg, dry chickpeas, rolled
                         oats, gold potato, white long-grain raw rice).
                         Suggestions are UI hints only (pre-highlight in the
                         disambiguation prompt) and are NEVER auto-selected.
     portions            JSON array of the source record's household portion data:
                         {"unit": measure-unit name, "modifier": text, "gram_weight": grams}.
                         Gram weights come straight from the USDA foodPortions data.
                         Foods with no portions have an empty array; engines must
                         NOT invent piece weights for them.

2) nutrition_data.csv - long format, one row per (food, nutrient).
   Columns:
     fdc_id          USDA FoodData Central food ID (matches food_master.csv)
     nutrient_name   Nutrient name exactly as in the source (e.g. 'Energy',
                      'Protein', 'Carbohydrate, by difference',
                      'Total lipid (fat)', 'Fiber, total dietary')
     unit_name       Unit exactly as in the source (g, mg, kcal, kJ, ug)
     amount          Value per 100 g of edible portion, as in the source.
                      IMPORTANT: missing nutrient amounts are kept BLANK,
                      never zero-filled.

MACRONUTRIENT MAPPING (source nutrient names used by this app)
-------------------------------------------------------------
  calories : 'Energy' (kcal preferred; Atwater General/Specific kcal and kJ
             variants also exist in the file)
  protein  : 'Protein' (g)
  carbs    : 'Carbohydrate, by difference' (g)
  fat      : 'Total lipid (fat)' (g)
  fibre    : 'Fiber, total dietary' (g)
  sugars   : 'Sugars, Total' (g)

MICRONUTRIENTS
--------------
All nutrients present in the source are retained in nutrition_data.csv,
including minerals (Calcium, Ca; Iron, Fe; Magnesium, Mg; Phosphorus, P;
Potassium, K; Sodium, Na; Zinc, Zn; Copper, Cu; Manganese, Mn), vitamins
(Vitamin C; Thiamin; Riboflavin; Niacin; Vitamin B-6; Folate, total),
fatty-acid breakdowns, sugars and other components (233 distinct nutrient
names). Any nutrient absent for a food simply has no row (or a blank amount),
which means "not reported", NOT zero.

MATCHING CLASSIFICATION (for the future integration step)
---------------------------------------------------------
Every food lookup resolves to exactly one of five outcomes:
  1. EXACT MATCH               - query hits an exact_aliases key (unique full
                                 description, head phrase, or unique single-word
                                 name). USDA values used as-is, no warning.
  2. APPROXIMATE ALIAS         - query hits an approximate_aliases key (dal,
                                 chana, oatmeal, aloo). USDA values of the one
                                 target food are used UNCHANGED, and the response
                                 must carry the documented approximation warning.
  3. CONFIRM-REQUIRED ALIAS    - query hits a confirm_aliases key (roti, chapati,
                                 paneer). The substitute's USDA description and
                                 warning are returned with status
                                 pending_confirmation; nutrition is withheld and
                                 the item is excluded from totals until the user
                                 explicitly confirms the substitution.
  4. AMBIGUOUS ALIAS           - query hits an ambiguous_aliases key shared by
                                 multiple foods (apple, banana, rice, milk,
                                 cheese, flour, bean(s), egg(s), oats, potato
                                 family, ...). The engine returns ALL candidate
                                 foods (fdc_id + description + suggested hint)
                                 and MUST NOT resolve automatically - not even
                                 to the suggested candidate. The user selects the
                                 intended food before any nutrition is computed.
  5. UNMATCHED FOOD            - no alias or description hit. The item must be
                                 reported as unrecognized with unknown nutrition;
                                 it must NEVER be treated as zero nutrition, and
                                 no piece weight may be assumed when the USDA
                                 record lacks foodPortions data.

NOTES
-----
- Values are per 100 g edible portion, as published by USDA.
- No nutrient values are invented, converted except possibly kcal/kJ unit
  conversion, or zero-filled anywhere in this dataset build.
- Duplicate fdcId records are skipped if they ever appear in the source.
