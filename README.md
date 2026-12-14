# Meal_Analysis 
# 🥗 AI-Based Smart Meal and Nutrition Analyzer

<p align="center">
  <strong>Eat Smart. Track Nutrition. Build Healthier Habits.</strong>
</p>

<p align="center">
  A web-based nutrition analysis application that helps users understand their meals, monitor daily nutritional intake, identify nutritional gaps, and discover smarter meal choices.
</p>

---

## 📌 About the Project

The **AI-Based Smart Meal and Nutrition Analyzer** is a health-tech web application developed using Python and Flask. It allows users to enter their meals in natural language and receive nutritional information, meal quality scores, personalized recommendations, and hydration insights.

The system uses food nutrition data from the **USDA FoodData Central Foundation Foods dataset** to estimate nutritional values and provide meal suggestions.

The main objective is to make nutrition tracking easier, more understandable, and more accessible through an interactive dashboard.

## ✨ Key Features

- **🍽️ Smart Meal Analysis:** Enter food items and quantities using natural language.
- **📊 Nutrition Tracking:** Monitor calories, protein, carbohydrates, fats, and fibre.
- **⭐ Meal Balance Score:** Evaluate meal quality using a scoring system.
- **🎯 Personalized Nutrition Targets:** Calculate nutritional targets using user profile information.
- **💡 Smart Meal Suggestions:** Discover breakfast, lunch, dinner, and snack ideas based on nutritional gaps.
- **📈 Nutrition Comparison:** Compare actual nutritional intake with personalized targets through interactive charts.
- **💧 Hydration Tracker:** Track estimated water from food separately from manually logged drinking water.
- **📅 Meal History:** Store and review daily, weekly, and monthly meal records.
- **🤖 AI Nutrition Assistant:** Interact with a nutrition assistant for food and nutrition-related guidance.
- **🔍 Food Nutrition Database:** Retrieve nutritional information from processed USDA food data.

## 🖥️ Dashboard

The application provides an interactive dashboard with:

- Daily calorie progress
- Protein, carbohydrates, fats, and fibre tracking
- Actual vs. ideal nutrition charts
- Meal-wise analysis
- Nutritional gap detection
- Hydration monitoring
- Smart meal recommendations

## 🛠️ Technology Stack

| Category | Technologies |
|---|---|
| Programming Language | Python |
| Backend | Flask |
| Frontend | HTML, CSS, JavaScript |
| UI Styling | Tailwind CSS |
| Charts | Chart.js |
| Database | SQLite |
| Nutrition Dataset | USDA FoodData Central |
| Data Processing | Pandas |
| Development Environment | Kiro IDE, VS Code |

## 🏗️ Project Structure

```text
Meal_Analysis/
│
├── app.py
│
├── data/
│   ├── processed/
│   │   ├── food_master.csv
│   │   ├── nutrition_data.csv
│   │   └── README.txt
│   │
│   └── raw/
│
├── ml_engine/
│   ├── analytics_engine.py
│   ├── chatbot_engine.py
│   ├── hydration_engine.py
│   ├── nlp_parser.py
│   ├── quality_model.py
│   ├── recommender.py
│   ├── storage.py
│   └── suggestions_engine.py
│
├── scripts/
│   ├── build_processed_dataset.py
│   └── verify_dataset.py
│
├── templates/
│   └── index.html
│
├── .gitignore
└── README.md
```

## ⚙️ Installation and Setup

### 1. Clone the Repository

```bash
git clone https://github.com/hppy7/Meal_Analysis.git
```

### 2. Navigate to the Project Directory

```bash
cd Meal_Analysis
```

### 3. Create a Virtual Environment

```bash
python -m venv venv
```

Activate it:

**Windows:**
```bash
venv\Scripts\activate
```

**Linux / macOS:**
```bash
source venv/bin/activate
```

### 4. Install Dependencies

```bash
pip install -r requirements.txt
```

### 5. Run the Application

```bash
python app.py
```

### 6. Open in Browser

```text
http://127.0.0.1:5000
```

## 📊 Nutrition Data Source

This project uses the **USDA FoodData Central Foundation Foods** dataset.

The dataset provides nutritional information for different food items, including:

- Energy
- Protein
- Carbohydrates
- Total fat
- Dietary fibre
- Water
- Other available nutrients

**Important:** Nutritional values depend on the matched food record and its preparation state. Missing nutrient values are not automatically treated as zero. Some food matches are approximate and are labelled accordingly.

Dataset source: [USDA FoodData Central](https://fdc.nal.usda.gov/)

## 🔄 Application Workflow

```text
        User Profile
             |
             ▼
       Enter Meal Details
             |
             ▼
       NLP Food Parsing
             |
             ▼
      Food Identification
             |
             ▼
      Nutrition Mapping
             |
             ▼
    Nutritional Calculation
             |
             ▼
      Meal Balance Score
             |
             ▼
     Nutritional Gap Analysis
             |
             ▼
    Smart Meal Recommendations
             |
             ▼
      Interactive Dashboard
```

## 🚀 Future Enhancements

- Advanced machine learning-based meal classification and prediction.
- Improved natural language processing for complex meal descriptions.
- Expanded Indian food database covering regional dishes.
- User registration and secure authentication.
- More personalized nutritional recommendations.
- Improved food matching and preparation-state detection.
- Mobile-friendly application experience.

## 🎯 Project Objective

The objective of this project is to develop an intelligent and user-friendly nutrition analysis system that helps people make informed food choices, understand their nutritional intake, and develop healthier eating habits.

## 👨‍💻 Development Team

**Project:** AI-Based Smart Meal and Nutrition Analyzer

**Team Members:**
- Amaan Khan
- Vidushi Kansal
- Sundhir Singh
- Kajal Kumari

**Project Guide:** Dr. Vishal Trivedi

**Institution:** Graphic Era Deemed to be University, Dehradun, Uttarakhand.

---

<p align="center">
  <strong>🥗 Eat Better • Track Smarter • Live Healthier</strong>
</p>

<p align="center">
  If you find this project interesting, consider giving it a ⭐ on GitHub!
</p>
