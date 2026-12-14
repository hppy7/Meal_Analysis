import re

def parse_meal_text(text):
    """
    Simple regex-based food and quantity parser.
    """
    text = text.lower()
    items = []
    
    # Matches patterns like '2 roti', '100g rice', '30g dal'
    pattern = r'(\d+\.?\d*)\s*(g|grams|pcs|pieces)?\s+([a-zA-Z\s]+)'
    matches = re.findall(pattern, text)
    
    for qty, unit, food in matches:
        unit = unit if unit else 'pcs'
        items.append({
            "food": food.strip(),
            "quantity": float(qty),
            "unit": unit
        })
        
    if not items:
        # Fallback basic splitter if pattern matching fails
        raw_foods = text.split(',')
        for rf in raw_foods:
            items.append({"food": rf.strip(), "quantity": 100.0, "unit": "g"})
            
    return items