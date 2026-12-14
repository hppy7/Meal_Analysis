def calculate_personalized_targets(weight_kg, height_cm, age, gender, meal_type="Lunch"):
    """
    Computes user BMR (Mifflin-St Jeor), TDEE, and exact per-meal targets.
    """
    if gender.lower() == "male":
        bmr = (10 * weight_kg) + (6.25 * height_cm) - (5 * age) + 5
    else:
        bmr = (10 * weight_kg) + (6.25 * height_cm) - (5 * age) - 161
        
    tdee = bmr * 1.375  # Moderate activity baseline
    
    meal_ratios = {"Breakfast": 0.25, "Lunch": 0.35, "Dinner": 0.30, "Snack": 0.10}
    ratio = meal_ratios.get(meal_type, 0.30)
    
    target_calories = tdee * ratio
    target_protein = (weight_kg * 1.0) * ratio  # ~1g/kg daily distributed
    target_fiber = 30 * ratio                  # 30g daily baseline
    
    height_m = height_cm / 100.0
    bmi = round(weight_kg / (height_m ** 2), 1)
    
    return {
        "bmr": round(bmr, 0),
        "tdee": round(tdee, 0),
        "bmi": bmi,
        "target_calories": round(target_calories, 0),
        "target_protein": round(target_protein, 1),
        "target_fiber": round(target_fiber, 1),
        # Daily equivalents of the same personalized baselines (no new assumptions):
        # calories from TDEE, protein from the same ~1g/kg daily rule, fibre from the same 30g daily baseline.
        # Carb/fat daily targets are intentionally NOT derived here; they stay absent rather than invented.
        "target_calories_daily": round(tdee, 0),
        "target_protein_daily": round(weight_kg * 1.0, 1),
        "target_fiber_daily": 30.0
    }

def calculate_digestion_time(metrics):
    """
    Estimates gastric emptying duration (hours) based on macro density.
    """
    base_hours = 1.5
    p_delay = metrics.get('protein', 0) * 0.05
    f_delay = metrics.get('fat', 0) * 0.08
    fib_delay = metrics.get('fiber', 0) * 0.10
    return min(round(base_hours + p_delay + f_delay + fib_delay, 1), 6.0)

def generate_dynamic_nudge(metrics, targets, meal_type):
    """
    Generates dynamic motivational banners based on personalized target shortfalls.
    """
    prot_deficit = targets['target_protein'] - metrics.get('protein', 0)
    
    if prot_deficit > 5:
        return {
            "title": "⚡ Protein Boost Required!",
            "message": f"Your {meal_type} was {round(prot_deficit,1)}g below your target ({targets['target_protein']}g). Consider paneer, sprouts, or eggs.",
            "tag": "Protein"
        }
    elif metrics.get('fiber', 0) < targets['target_fiber']:
        return {
            "title": "🥗 Fiber Alert!",
            "message": "Add an apple or fresh green salad to optimize digestive health.",
            "tag": "Fiber"
        }
    else:
        return {
            "title": "🌟 Peak Balance!",
            "message": f"Outstanding {meal_type}! Your meal hit your personalized targets seamlessly.",
            "tag": "Optimal"
        }