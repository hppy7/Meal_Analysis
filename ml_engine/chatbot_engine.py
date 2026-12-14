def process_chat_query(user_message, user_history, latest_metrics):
    """
    Processes user questions regarding ratings, logs, and nutrition.
    """
    msg = user_message.lower()
    
    if "why" in msg and ("rating" in msg or "star" in msg or "score" in msg):
        if not latest_metrics:
            return "Please log a meal first so I can explain your rating breakdown!"
        
        protein = latest_metrics.get('protein', 0)
        fiber = latest_metrics.get('fiber', 0)
        
        explanation = "Your score breakdown: "
        if protein < 15:
            explanation += f"Protein ({protein}g) was lower than recommended. "
        if fiber < 4:
            explanation += f"Dietary fiber ({fiber}g) was also lower than ideal. "
        if protein >= 15 and fiber >= 4:
            explanation += "Great job! The meal contained high protein and sufficient fiber."
            
        return explanation

    elif "what did i eat" in msg or "history" in msg or "log" in msg:
        if not user_history:
            return "You haven't logged any meals yet."
        
        summary = "Here are your logged meals:\n"
        for idx, entry in enumerate(user_history, 1):
            summary += f"{idx}. {entry['meal']}: ⭐ {entry['score']}/5.0\n"
        return summary

    elif "water" in msg or "digestion" in msg:
        return "Drinking too much water during meals can dilute gastric juices. Try drinking water 30 minutes before or after your meal."

    else:
        return "I am your AI Assistant! Ask me: 'Why did my meal get this rating?', 'What did I eat today?', or ask about digestion tips."