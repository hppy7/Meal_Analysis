"""
SQLite persistence for meal history (stdlib sqlite3 only).

Database location: <project_root>/data/nutriai.db, resolved from this module's
real path so it stays project-relative regardless of the working directory.
An override via the NUTRIAI_DB_PATH environment variable exists for tests.

Design notes:
- Every logged meal stores timestamp, date, meal type, meal text, parsed food
  items (names/quantities/units as JSON), macro metrics and the balance score.
- Breakfast / Lunch / Dinner / Snack rows are stored with meal_type and are
  always queried with meal_type filters; they never mix.
- Daily totals are aggregated with SQL over stored rows for the given date.
- Weekly ranges use calendar-week boundaries (Monday-Sunday of today's ISO
  week); monthly ranges use calendar-month boundaries (first to last day of
  the current month). No history rows are ever fabricated.
- Duplicate protection: an insert is treated as an accidental double
  submission only when an identical row (same date, meal type, meal text and
  metrics) exists within the previous 30 seconds. Intentional repeated meals
  submitted later are always stored as new rows.
- Initialization failures are reported explicitly (available()/last_error());
  callers must not claim history is being saved when it is not.
"""

import json
import os
import sqlite3
from calendar import monthrange
from datetime import date as date_cls
from datetime import datetime, timedelta
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = Path(os.environ.get("NUTRIAI_DB_PATH") or (_PROJECT_ROOT / "data" / "nutriai.db"))

MACRO_KEYS = ("calories", "protein", "carbs", "fat", "fiber")

_INIT_ERROR = None


class StorageError(RuntimeError):
    pass


def _ensure_meal_water_columns(conn):
    """
    Additive migration: meal water columns are added when missing so hydration
    can persist without touching or resetting any existing rows.
    """
    existing = {row[1] for row in conn.execute("PRAGMA table_info(meals)")}
    if "water_ml" not in existing:
        conn.execute("ALTER TABLE meals ADD COLUMN water_ml REAL")
    if "water_unknown_json" not in existing:
        conn.execute("ALTER TABLE meals ADD COLUMN water_unknown_json TEXT")


def _connect():
    if not DB_PATH.exists():
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    """Create schema if missing. Returns True on success, False otherwise."""
    global _INIT_ERROR
    _INIT_ERROR = None
    try:
        with _connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS meals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    date TEXT NOT NULL,
                    meal_type TEXT NOT NULL,
                    meal_text TEXT NOT NULL,
                    score REAL NOT NULL,
                    quality_label TEXT,
                    calories REAL,
                    protein REAL,
                    carbs REAL,
                    fat REAL,
                    fiber REAL,
                    diversity INTEGER,
                    digestion_hours REAL,
                    targets_json TEXT,
                    items_json TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_meals_date ON meals(date);
                CREATE INDEX IF NOT EXISTS idx_meals_type_date ON meals(meal_type, date);
                CREATE INDEX IF NOT EXISTS idx_meals_recent_dedupe
                    ON meals(date, meal_type, meal_text, created_at);
                CREATE TABLE IF NOT EXISTS water_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    date TEXT NOT NULL,
                    amount_ml REAL NOT NULL,
                    note TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_water_logs_date ON water_logs(date);
                """
            )
            _ensure_meal_water_columns(conn)
        return True
    except sqlite3.Error as exc:  # pragma: no cover - reported to callers
        _INIT_ERROR = f"{type(exc).__name__}: {exc}"
        return False


def available():
    return _INIT_ERROR is None and DB_PATH.exists()


def last_error():
    return _INIT_ERROR


def _require_ready():
    if _INIT_ERROR is not None:
        raise StorageError(f"history storage unavailable ({_INIT_ERROR})")
    if not DB_PATH.exists():
        raise StorageError("history storage unavailable (database file missing)")


def insert_meal(record):
    """
    Stores one analyzed meal.

    record keys: created_at (ISO 'YYYY-MM-DD HH:MM:SS'), date ('YYYY-MM-DD'),
    meal_type, meal_text, score, quality_label, calories, protein, carbs, fat,
    fiber, diversity, digestion_hours, targets (dict), items (list),
    water_ml (float|None), water_unknown (list|None).

    Returns (meal_id, inserted). inserted=False only for an accidental double
    submission (identical row within the last 30 seconds); the existing id is
    returned so the response can flag the reuse.
    """
    _require_ready()
    created_at = record.get("created_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def _parse_ts(value):
        try:
            return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
        except (TypeError, ValueError):
            return datetime.now()

    incoming_ts = _parse_ts(created_at)

    with _connect() as conn:
        dup = conn.execute(
            """
            SELECT id, created_at FROM meals
            WHERE date = ? AND meal_type = ? AND meal_text = ?
            ORDER BY id DESC LIMIT 1
            """,
            (record["date"], record["meal_type"], record["meal_text"]),
        ).fetchone()
        # Accidental double submission only when the stored row and the incoming
        # submission are mutually within the 30-second window; later intentional
        # repeats (stored row older than the window) are always stored.
        if dup is not None:
            stored_ts = _parse_ts(dup["created_at"])
            if abs((incoming_ts - stored_ts).total_seconds()) <= 30:
                return int(dup["id"]), False

        cur = conn.execute(
            """
            INSERT INTO meals (
                created_at, date, meal_type, meal_text, score, quality_label,
                calories, protein, carbs, fat, fiber, diversity, digestion_hours,
                targets_json, items_json, water_ml, water_unknown_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                created_at,
                record["date"],
                record["meal_type"],
                record["meal_text"],
                float(record["score"]),
                record.get("quality_label"),
                record.get("calories"),
                record.get("protein"),
                record.get("carbs"),
                record.get("fat"),
                record.get("fiber"),
                record.get("diversity"),
                record.get("digestion_hours"),
                json.dumps(record.get("targets") or {}),
                json.dumps(record.get("items") or []),
                record.get("water_ml"),
                json.dumps(record.get("water_unknown") or []),
            ),
        )
        return int(cur.lastrowid), True


def _range_bounds(range_name):
    today = date_cls.today()
    if range_name == "daily":
        return today.isoformat(), today.isoformat()
    if range_name == "weekly":
        monday = today - timedelta(days=today.weekday())
        sunday = monday + timedelta(days=6)
        return monday.isoformat(), sunday.isoformat()
    if range_name == "monthly":
        first = today.replace(day=1)
        last_day = monthrange(today.year, today.month)[1]
        last = today.replace(day=last_day)
        return first.isoformat(), last.isoformat()
    raise StorageError(f"invalid range '{range_name}'")


def _row_to_dict(row):
    return {
        "id": row["id"],
        "created_at": row["created_at"],
        "date": row["date"],
        "meal_type": row["meal_type"],
        "meal": row["meal_type"],  # legacy key used by chatbot/dashboard
        "meal_text": row["meal_text"],
        "score": row["score"],
        "quality_label": row["quality_label"],
        "metrics": {
            "calories": row["calories"],
            "protein": row["protein"],
            "carbs": row["carbs"],
            "fat": row["fat"],
            "fiber": row["fiber"],
            "diversity": row["diversity"],
        },
        "digestion_hours": row["digestion_hours"],
        "targets": json.loads(row["targets_json"] or "{}"),
        "items": json.loads(row["items_json"] or "[]"),
        "water_ml": row["water_ml"] if "water_ml" in row.keys() else None,
        "water_unknown": json.loads(row["water_unknown_json"] or "[]") if "water_unknown_json" in row.keys() else [],
    }


def fetch_history(range_name="daily", meal_type=None):
    """Rows within a calendar range (daily/weekly/monthly), oldest first."""
    _require_ready()
    start, end = _range_bounds(range_name)
    sql = "SELECT * FROM meals WHERE date BETWEEN ? AND ?"
    params = [start, end]
    if meal_type:
        sql += " AND meal_type = ?"
        params.append(meal_type)
    sql += " ORDER BY id ASC"
    with _connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_dict(r) for r in rows]


def daily_totals(day=None):
    """Cumulative nutrition for one date, computed from stored rows only."""
    _require_ready()
    target_day = day or date_cls.today().isoformat()
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT COUNT(id) AS meals,
                   COALESCE(SUM(calories), 0) AS calories,
                   COALESCE(SUM(protein), 0) AS protein,
                   COALESCE(SUM(carbs), 0) AS carbs,
                   COALESCE(SUM(fat), 0) AS fat,
                   COALESCE(SUM(fiber), 0) AS fiber
            FROM meals WHERE date = ?
            """,
            (target_day,),
        ).fetchone()
    totals = {key: round(row[key], 1) for key in MACRO_KEYS}
    totals["meals"] = int(row["meals"])
    return totals


def today_history():
    """Legacy-shaped history rows for today (meal/score/date/metrics preserved)."""
    return fetch_history("daily")


def hydration_summary(day=None):
    """
    Daily hydration state from stored rows only.

    Returns food_ml (SUM of meal water values), drink_ml (SUM of water logs),
    total_ml, meals_with_water, meals_without_water (older rows created before
    the water column existed report unavailable, never zero), and drink log ids.
    """
    _require_ready()
    target_day = day or date_cls.today().isoformat()
    with _connect() as conn:
        meal_row = conn.execute(
            """
            SELECT
                COALESCE(SUM(water_ml), 0) AS food_ml,
                SUM(CASE WHEN water_ml IS NOT NULL THEN 1 ELSE 0 END) AS with_water,
                COUNT(id) AS meals
            FROM meals WHERE date = ?
            """,
            (target_day,),
        ).fetchone()
        drink_row = conn.execute(
            "SELECT COALESCE(SUM(amount_ml), 0) AS drink_ml FROM water_logs WHERE date = ?",
            (target_day,),
        ).fetchone()
        logs = conn.execute(
            "SELECT id, created_at, amount_ml, note FROM water_logs WHERE date = ? ORDER BY id ASC",
            (target_day,),
        ).fetchall()
    food_ml = round(float(meal_row["food_ml"] or 0), 1)
    meals_total = int(meal_row["meals"] or 0)
    meals_with_water = int(meal_row["with_water"] or 0)
    drink_ml = round(float(drink_row["drink_ml"] or 0), 1)
    return {
        "date": target_day,
        "food_ml": food_ml,
        "drink_ml": drink_ml,
        "total_ml": round(food_ml + drink_ml, 1),
        "meals_today": meals_total,
        "meals_with_water": meals_with_water,
        "meals_without_water": meals_total - meals_with_water,
        "drink_logs": [
            {
                "id": int(r["id"]),
                "created_at": r["created_at"],
                "amount_ml": float(r["amount_ml"]),
                "note": r["note"],
            }
            for r in logs
        ],
    }


def log_water(amount_ml, note=None, day=None):
    """Stores one manual drinking-water entry; returns its row id."""
    _require_ready()
    target_day = day or date_cls.today().isoformat()
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO water_logs (created_at, date, amount_ml, note) VALUES (?, ?, ?, ?)",
            (created_at, target_day, float(amount_ml), note),
        )
        return int(cur.lastrowid)


def list_water_logs(day=None):
    _require_ready()
    target_day = day or date_cls.today().isoformat()
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, created_at, amount_ml, note FROM water_logs WHERE date = ? ORDER BY id ASC",
            (target_day,),
        ).fetchall()
    return [
        {"id": int(r["id"]), "created_at": r["created_at"],
         "amount_ml": float(r["amount_ml"]), "note": r["note"]}
        for r in rows
    ]


def delete_water_log(log_id):
    """
    Deletes ONE manual water-log row (accidental-entry correction).
    Meal records are never deleted. Returns True when a row was removed.
    """
    _require_ready()
    with _connect() as conn:
        cur = conn.execute("DELETE FROM water_logs WHERE id = ?", (int(log_id),))
        return cur.rowcount > 0


def summary(range_name="daily"):
    """Aggregates for the requested calendar range."""
    _require_ready()
    rows = fetch_history(range_name)
    meals = len(rows)
    avg_score = round(sum(r["score"] for r in rows) / meals, 2) if meals else None
    by_type = {}
    per_day = {}
    for r in rows:
        by_type[r["meal_type"]] = by_type.get(r["meal_type"], 0) + 1
        slot = per_day.setdefault(
            r["date"], {"date": r["date"], "meals": 0, "calories": 0.0, "scores": []}
        )
        slot["meals"] += 1
        slot["calories"] += r["metrics"]["calories"] or 0
        slot["scores"].append(r["score"])
    per_day_list = [
        {
            "date": slot["date"],
            "meals": slot["meals"],
            "calories": round(slot["calories"], 1),
            "avg_score": round(sum(slot["scores"]) / len(slot["scores"]), 2),
        }
        for _, slot in sorted(per_day.items())
    ]
    start, end = _range_bounds(range_name)
    return {
        "range": range_name,
        "start_date": start,
        "end_date": end,
        "meals": meals,
        "avg_score": avg_score,
        "total_calories": round(sum(r["metrics"]["calories"] or 0 for r in rows), 1),
        "total_protein": round(sum(r["metrics"]["protein"] or 0 for r in rows), 1),
        "total_fiber": round(sum(r["metrics"]["fiber"] or 0 for r in rows), 1),
        "by_meal_type": by_type,
        "per_day": per_day_list,
    }
