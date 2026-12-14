from flask import Flask, request, jsonify, render_template
from datetime import date, datetime

from ml_engine.nlp_parser import parse_meal_text
from ml_engine.quality_model import MealQualityModel
from ml_engine.recommender import generate_recommendations
from ml_engine.analytics_engine import calculate_personalized_targets, calculate_digestion_time, generate_dynamic_nudge
from ml_engine.chatbot_engine import process_chat_query
from ml_engine import storage
from ml_engine import hydration_engine

app = Flask(__name__)
ml_pipeline = MealQualityModel()

# Existing dashboard hydration target, formalized as one documented constant.
HYDRATION_TARGET_ML = 3000.0

# Persistent history lives in SQLite (data/nutriai.db). Initialization status is
# tracked explicitly so responses can honestly report whether history was saved.
_STORAGE_READY = storage.init_db()

# Fallbacks used only when SQLite is unavailable; they keep the analysis API
# functional and are clearly labelled as non-persistent in responses.
fallback_history = []
fallback_metrics = {}

VALID_MEAL_TYPES = {"Breakfast", "Lunch", "Dinner", "Snack"}
VALID_GENDERS = {"Male", "Female"}

# Numeric bounds used to validate user profile input
AGE_BOUNDS = (2, 120)
HEIGHT_BOUNDS = (50, 300)   # centimetres
WEIGHT_BOUNDS = (10, 500)   # kilograms


def _get_json_body():
    """
    Safely extracts the JSON body from the request.
    Returns (data, error_response). Only one of the two is not None.
    """
    if not request.is_json:
        return None, (jsonify({
            "status": "error",
            "message": "Request must contain a valid JSON body with Content-Type: application/json."
        }), 400)

    data = request.get_json(silent=True)
    if data is None or not isinstance(data, dict):
        return None, (jsonify({
            "status": "error",
            "message": "Request body must be a valid JSON object."
        }), 400)

    return data, None


def _parse_number(value, field, cast, bounds, errors):
    """
    Safely converts a value to int/float within given bounds.
    Returns the converted value, or None after appending an error message.
    Never raises: malformed or missing input is reported as a validation error.
    """
    low, high = bounds
    if value is None:
        errors.append(f"Missing required field '{field}'.")
        return None

    try:
        converted = cast(value)
    except (TypeError, ValueError):
        errors.append(f"'{field}' must be a valid number, got: {repr(value)}.")
        return None

    if isinstance(value, bool) or converted != converted:  # bool guard / NaN guard
        errors.append(f"'{field}' must be a valid number, got: {repr(value)}.")
        return None

    if converted < low or converted > high:
        errors.append(f"'{field}' must be between {low} and {high}.")
        return None

    return converted


def _validate_analysis_request(data):
    """
    Validates the /api/analyze-meal payload.
    Returns (payload, error_response). Only one of the two is not None.
    The returned payload keeps the exact field names used by the existing pipeline.
    """
    errors = []

    meal_text = data.get("meal_text")
    if not isinstance(meal_text, str) or not meal_text.strip():
        errors.append("'meal_text' is required and must be a non-empty string.")

    meal_type_raw = data.get("meal_type", "Lunch")
    if not isinstance(meal_type_raw, str) or not meal_type_raw.strip():
        errors.append("'meal_type' must be a non-empty string.")
        meal_type = "Lunch"
    else:
        meal_type = meal_type_raw.strip().title()
        if meal_type not in VALID_MEAL_TYPES:
            errors.append(f"'meal_type' must be one of: {', '.join(sorted(VALID_MEAL_TYPES))}.")

    gender_raw = data.get("gender", "Male")
    if not isinstance(gender_raw, str) or not gender_raw.strip():
        errors.append("'gender' must be a non-empty string.")
        gender = "Male"
    else:
        gender = gender_raw.strip().title()
        if gender not in VALID_GENDERS:
            errors.append(f"'gender' must be one of: {', '.join(sorted(VALID_GENDERS))}.")

    age = _parse_number(data.get("age"), "age", int, AGE_BOUNDS, errors)
    height = _parse_number(data.get("height"), "height", float, HEIGHT_BOUNDS, errors)
    weight = _parse_number(data.get("weight"), "weight", float, WEIGHT_BOUNDS, errors)

    if errors:
        return None, (jsonify({
            "status": "error",
            "message": "Invalid meal analysis request.",
            "errors": errors
        }), 400)

    return {
        "meal_text": meal_text,
        "meal_type": meal_type,
        "weight": weight,
        "height": height,
        "age": age,
        "gender": gender
    }, None


NUTRITION_LOOKUP = {
    "roti": {"calories": 120, "protein": 3.0, "carbs": 24, "fat": 0.5, "fiber": 2.0},
    "rice": {"calories": 130, "protein": 2.4, "carbs": 28, "fat": 0.3, "fiber": 0.4},
    "dal": {"calories": 100, "protein": 6.0, "carbs": 15, "fat": 1.5, "fiber": 3.0},
    "aloo sabzi": {"calories": 150, "protein": 2.0, "carbs": 20, "fat": 6.0, "fiber": 2.0},
    "paneer": {"calories": 265, "protein": 18.0, "carbs": 1.2, "fat": 20.0, "fiber": 0.0},
    "egg": {"calories": 78, "protein": 6.3, "carbs": 0.6, "fat": 5.3, "fiber": 0.0},
    "apple": {"calories": 95, "protein": 0.5, "carbs": 25, "fat": 0.3, "fiber": 4.4}
}

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/api/analyze-meal', methods=['POST'])
def analyze():
    global fallback_metrics

    data, error_response = _get_json_body()
    if error_response:
        return error_response

    payload, error_response = _validate_analysis_request(data)
    if error_response:
        return error_response

    meal_text = payload["meal_text"]
    meal_type = payload["meal_type"]
    weight = payload["weight"]
    height = payload["height"]
    age = payload["age"]
    gender = payload["gender"]

    targets = calculate_personalized_targets(weight, height, age, gender, meal_type)
    items = parse_meal_text(meal_text)
    metrics = {"calories": 0, "protein": 0, "carbs": 0, "fat": 0, "fiber": 0, "diversity": len(items)}
    
    for item in items:
        food_key = next((k for k in NUTRITION_LOOKUP if k in item['food']), None)
        if food_key:
            mult = item['quantity'] if item['unit'] == 'pcs' else item['quantity'] / 100.0
            for k in NUTRITION_LOOKUP[food_key]:
                metrics[k] += round(NUTRITION_LOOKUP[food_key][k] * mult, 1)

    quality_label, star_rating = ml_pipeline.predict_quality(metrics)
    recs = generate_recommendations(metrics)
    digestion_time = calculate_digestion_time(metrics)
    nudge = generate_dynamic_nudge(metrics, targets, meal_type)

    # Food-water estimate from USDA Water nutrient values (unknowns surfaced).
    water = hydration_engine.water_for_items(items)

    today = date.today().isoformat()
    fallback_metrics = metrics

    record = {
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "date": today,
        "meal_type": meal_type,
        "meal_text": meal_text,
        "score": star_rating,
        "quality_label": quality_label,
        "calories": metrics.get("calories"),
        "protein": metrics.get("protein"),
        "carbs": metrics.get("carbs"),
        "fat": metrics.get("fat"),
        "fiber": metrics.get("fiber"),
        "diversity": metrics.get("diversity"),
        "digestion_hours": digestion_time,
        "targets": targets,
        "items": items,
        "water_ml": water.get("food_water_ml"),
        "water_unknown": water.get("unknown_items"),
    }

    persisted_meal_id = None
    if _STORAGE_READY:
        try:
            persisted_meal_id, inserted = storage.insert_meal(record)
            persistence_status = "saved" if inserted else (
                "duplicate submission ignored (existing record reused, no double count)"
            )
            daily_totals = storage.daily_totals(today)
            history_payload = storage.today_history()
        except storage.StorageError as exc:
            persistence_status = f"unavailable: {exc}"
            daily_totals = None
            history_payload = None
    else:
        persistence_status = (
            "unavailable: " + (storage.last_error() or "database initialization failed")
        )
        daily_totals = None
        history_payload = None

    if daily_totals is None:
        # Non-persistent fallback keeps the dashboard working for this request only.
        fallback_history.append({
            "meal": meal_type,
            "score": star_rating,
            "date": today,
            "metrics": metrics
        })
        daily_totals = {
            "calories": 0, "protein": 0, "carbs": 0, "fat": 0, "fiber": 0, "meals": 0
        }
        for entry in fallback_history:
            if entry.get("date") != today:
                continue
            for key in ("calories", "protein", "carbs", "fat", "fiber"):
                daily_totals[key] += entry["metrics"].get(key, 0)
            daily_totals["meals"] += 1
        for key in ("calories", "protein", "carbs", "fat", "fiber"):
            daily_totals[key] = round(daily_totals[key], 1)
        history_payload = list(fallback_history)

    return jsonify({
        "status": "success",
        "parsed_items": items,
        "metrics": metrics,
        "targets": targets,
        "daily_totals": daily_totals,
        "daily_targets": {
            "calories": targets.get("target_calories_daily"),
            "protein": targets.get("target_protein_daily"),
            "fiber": targets.get("target_fiber_daily")
        },
        "rating": star_rating,
        "quality_label": quality_label,
        "recommendations": recs,
        "digestion_time_hours": digestion_time,
        "nudge": nudge,
        "history": history_payload,
        "persisted_meal_id": persisted_meal_id,
        "history_persistence": persistence_status,
        "water": {
            "label": "Estimated (USDA-derived)",
            "meal_food_ml": water.get("food_water_ml"),
            "unknown_items": water.get("unknown_items"),
            "resolved_items": water.get("resolved"),
        },
        "hydration": _hydration_payload(persisted_meal_id is not None and _STORAGE_READY)
    })

@app.route('/api/chat', methods=['POST'])
def chat():
    data, error_response = _get_json_body()
    if error_response:
        return error_response

    user_msg = data.get("message")
    if not isinstance(user_msg, str) or not user_msg.strip():
        return jsonify({
            "status": "error",
            "message": "'message' is required and must be a non-empty string."
        }), 400

    bot_response = process_chat_query(
        user_msg,
        _chat_history_source(),
        fallback_metrics
    )
    return jsonify({"response": bot_response})


def _chat_history_source():
    if _STORAGE_READY:
        try:
            return storage.today_history()
        except storage.StorageError:
            pass
    return list(fallback_history)


VALID_RANGES = {"daily", "weekly", "monthly"}


@app.route('/api/history', methods=['GET'])
def history_endpoint():
    if not _STORAGE_READY:
        return jsonify({
            "status": "error",
            "message": "History storage unavailable: " + (storage.last_error() or "database initialization failed")
        }), 503

    range_name = request.args.get("range", "daily")
    if range_name not in VALID_RANGES:
        return jsonify({
            "status": "error",
            "message": "'range' must be one of: daily, weekly, monthly."
        }), 400

    meal_type = request.args.get("meal_type")
    if meal_type:
        meal_type = meal_type.strip().title()
        if meal_type not in VALID_MEAL_TYPES:
            return jsonify({
                "status": "error",
                "message": "'meal_type' must be one of: Breakfast, Lunch, Dinner, Snack."
            }), 400

    try:
        rows = storage.fetch_history(range_name, meal_type)
    except storage.StorageError as exc:
        return jsonify({"status": "error", "message": f"History storage unavailable: {exc}"}), 503

    return jsonify({
        "status": "success",
        "range": range_name,
        "meal_type": meal_type,
        "count": len(rows),
        "history": rows
    })


@app.route('/api/history/summary', methods=['GET'])
def history_summary_endpoint():
    if not _STORAGE_READY:
        return jsonify({
            "status": "error",
            "message": "History storage unavailable: " + (storage.last_error() or "database initialization failed")
        }), 503

    range_name = request.args.get("range", "daily")
    if range_name not in VALID_RANGES:
        return jsonify({
            "status": "error",
            "message": "'range' must be one of: daily, weekly, monthly."
        }), 400

    try:
        summary = storage.summary(range_name)
    except storage.StorageError as exc:
        return jsonify({"status": "error", "message": f"History storage unavailable: {exc}"}), 503

    return jsonify({"status": "success", "summary": summary})

@app.route('/api/suggestions', methods=['GET'])
def suggestions_endpoint():
    meal_type = request.args.get("meal_type", "Breakfast")
    if not isinstance(meal_type, str) or not meal_type.strip():
        return jsonify({"status": "error", "message": "'meal_type' must be a non-empty string."}), 400
    meal_type = meal_type.strip().title()
    if meal_type not in VALID_MEAL_TYPES:
        return jsonify({
            "status": "error",
            "message": "'meal_type' must be one of: Breakfast, Lunch, Dinner, Snack."
        }), 400

    # Personalized targets: prefer the profile snapshot stored with the latest
    # analyzed meal; otherwise accept validated query parameters; otherwise use
    # the app's documented default profile, always labelled with its source.
    from ml_engine.analytics_engine import calculate_personalized_targets
    from ml_engine import suggestions_engine

    # Validate any provided profile query parameters up front (400 on bad input),
    # independent of whether a stored profile snapshot ends up being used.
    errors = []
    query_profile_values = {}
    for key, cast, bounds in (
        ("weight", float, WEIGHT_BOUNDS),
        ("height", float, HEIGHT_BOUNDS),
        ("age", int, AGE_BOUNDS),
    ):
        raw = request.args.get(key)
        if raw is None:
            continue
        parsed = _parse_number(raw, key, cast, bounds, errors)
        query_profile_values[key] = parsed
    gender_raw = request.args.get("gender")
    if gender_raw is not None:
        if not isinstance(gender_raw, str) or not gender_raw.strip() or gender_raw.strip().title() not in VALID_GENDERS:
            errors.append("'gender' must be one of: Female, Male.")
    if errors:
        return jsonify({"status": "error", "message": "Invalid suggestion request.", "errors": errors}), 400

    profile_source = "stored"
    targets = None
    recent_texts = []
    daily_totals = {}

    if _STORAGE_READY:
        try:
            rows = storage.fetch_history("weekly")
            if rows:
                latest = rows[-1]
                targets = latest.get("targets") or None
                today_iso = date.today().isoformat()
                recent_texts = [r.get("meal_text", "") for r in rows if r.get("date") == today_iso and r.get("meal_text")]
                daily_totals = storage.daily_totals(today_iso)
        except storage.StorageError:
            targets = None

    if not targets:
        if query_profile_values:
            profile_source = "query"
            weight = query_profile_values.get("weight", 70.0)
            height = query_profile_values.get("height", 175.0)
            age = query_profile_values.get("age", 22)
            gender = (gender_raw.strip().title() if isinstance(gender_raw, str) and gender_raw.strip() else "Male")
        else:
            profile_source = "default"
            weight, height, age = 70.0, 175.0, 22
            gender = "Male"
        targets = calculate_personalized_targets(weight, height, age, gender, meal_type)

    consumption_source = "sqlite" if _STORAGE_READY else "unavailable"
    remaining = {
        "calories": round(max(0.0, float(targets.get("target_calories_daily") or 0) - float(daily_totals.get("calories") or 0)), 1),
        "protein": round(max(0.0, float(targets.get("target_protein_daily") or 0) - float(daily_totals.get("protein") or 0)), 1),
        "fiber": round(max(0.0, float(targets.get("target_fiber_daily") or 0) - float(daily_totals.get("fiber") or 0)), 1),
    }

    seed = request.args.get("seed")
    rotation_seed = int(seed) if seed and seed.isdigit() else 0
    suggestions = suggestions_engine.get_suggestions(
        meal_type, targets, daily_totals, recent_texts, rotation_seed=rotation_seed
    )

    return jsonify({
        "status": "success",
        "meal_type": meal_type,
        "personalization": {
            "profile_source": profile_source,
            "consumption_source": consumption_source,
            "consumed_today": daily_totals,
            "remaining": remaining
        },
        "suggestions": suggestions
    })


def _hydration_payload(include_food_from_last_meal=False):
    """
    Builds the daily hydration payload from persisted rows when storage is
    available; otherwise returns an explicitly non-persistent fallback so the
    card never pretends SQLite data was used.
    """
    if _STORAGE_READY:
        try:
            summary = storage.hydration_summary()
            summary["target_ml"] = HYDRATION_TARGET_ML
            summary["remaining_ml"] = round(max(0.0, HYDRATION_TARGET_ML - summary["total_ml"]), 1)
            summary["food_water_label"] = "Estimated (USDA-derived)"
            summary["food_water_available"] = summary["meals_with_water"] > 0
            summary["source"] = "sqlite"
            return summary
        except storage.StorageError as exc:
            return {
                "food_ml": None, "drink_ml": 0.0, "total_ml": 0.0,
                "target_ml": HYDRATION_TARGET_ML, "remaining_ml": HYDRATION_TARGET_ML,
                "meals_today": 0, "meals_with_water": 0, "meals_without_water": 0,
                "drink_logs": [], "food_water_label": "Estimated (USDA-derived)",
                "food_water_available": False, "source": "unavailable: " + str(exc),
            }
    return {
        "food_ml": None, "drink_ml": 0.0, "total_ml": 0.0,
        "target_ml": HYDRATION_TARGET_ML, "remaining_ml": HYDRATION_TARGET_ML,
        "meals_today": 0, "meals_with_water": 0, "meals_without_water": 0,
        "drink_logs": [], "food_water_label": "Estimated (USDA-derived)",
        "food_water_available": False, "source": "non-persistent",
    }


@app.route('/api/hydration', methods=['GET'])
def hydration_endpoint():
    if not _STORAGE_READY:
        return jsonify({
            "status": "error",
            "message": "Hydration storage unavailable: " + (storage.last_error() or "database initialization failed")
        }), 503
    try:
        payload = _hydration_payload()
    except storage.StorageError as exc:
        return jsonify({"status": "error", "message": f"Hydration storage unavailable: {exc}"}), 503
    return jsonify({"status": "success", "hydration": payload})


@app.route('/api/water-log', methods=['POST'])
def water_log_endpoint():
    if not _STORAGE_READY:
        return jsonify({
            "status": "error",
            "message": "Hydration storage unavailable: " + (storage.last_error() or "database initialization failed")
        }), 503

    data, error_response = _get_json_body()
    if error_response:
        return error_response

    errors = []
    amount = _parse_number(data.get("amount_ml"), "amount_ml", float, (1, 5000), errors)
    note = data.get("note")
    if note is not None and (not isinstance(note, str) or len(note) > 200):
        errors.append("'note' must be a string of at most 200 characters.")
    if errors:
        return jsonify({"status": "error", "message": "Invalid water log request.", "errors": errors}), 400

    try:
        log_id = storage.log_water(amount, note)
    except storage.StorageError as exc:
        return jsonify({"status": "error", "message": f"Hydration storage unavailable: {exc}"}), 503

    return jsonify({
        "status": "success",
        "log_id": log_id,
        "hydration": _hydration_payload()
    })


@app.route('/api/water-log/<int:log_id>', methods=['DELETE'])
def water_log_delete_endpoint(log_id):
    if not _STORAGE_READY:
        return jsonify({
            "status": "error",
            "message": "Hydration storage unavailable: " + (storage.last_error() or "database initialization failed")
        }), 503
    try:
        removed = storage.delete_water_log(log_id)
    except storage.StorageError as exc:
        return jsonify({"status": "error", "message": f"Hydration storage unavailable: {exc}"}), 503
    if not removed:
        return jsonify({"status": "error", "message": f"No water log entry with id {log_id}."}), 404
    return jsonify({"status": "success", "deleted_log_id": log_id, "hydration": _hydration_payload()})


if __name__ == '__main__':
    app.run(debug=True, port=5000)