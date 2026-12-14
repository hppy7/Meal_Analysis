def generate_recommendations(metrics):
    """
    Generates contextual dietary suggestions based on macro deficits.
    """
    recs = []
    protein = metrics.get('protein', 0)
    fiber = metrics.get('fiber', 0)
    fat = metrics.get('fat', 0)
    
    if protein < 15:
        recs.append("Add 50g paneer, 2 boiled eggs, or sprouts to increase protein density.")
    if fiber < 4:
        recs.append("Include a fresh salad or an apple to improve fiber intake and digestion speed.")
    if fat > 20:
        recs.append("Reduce added oil/ghee to keep overall meal calories within your personal baseline.")
        
    if not recs:
        recs.append("Great job! Your meal has a balanced macronutrient composition.")
        
    return recs