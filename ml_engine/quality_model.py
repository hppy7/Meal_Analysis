class MealQualityModel:
    """
    Predicts meal quality classification and star rating.
    """
    def predict_quality(self, metrics):
        protein = metrics.get('protein', 0)
        fiber = metrics.get('fiber', 0)
        carbs = metrics.get('carbs', 0)
        fat = metrics.get('fat', 0)
        
        # Rule-assisted score evaluation logic
        score = 3.0
        
        if protein >= 15:
            score += 1.0
        elif protein < 8:
            score -= 0.5
            
        if fiber >= 4:
            score += 0.5
        elif fiber < 2:
            score -= 0.5
            
        if fat > 25:
            score -= 0.5
            
        score = max(1.0, min(5.0, round(score, 1)))
        
        if score >= 4.0:
            label = "Excellent Balance"
        elif score >= 3.0:
            label = "Moderate Quality"
        else:
            label = "Needs Improvement"
            
        return label, score