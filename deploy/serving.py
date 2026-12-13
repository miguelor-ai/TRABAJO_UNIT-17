"""The one place a request becomes the model's input. Batch, API and app all import it.

Seoul bike-sharing demand: one request = one hour of the city, with the weather forecast for it.
Run, from this folder:

    python serving.py sample_requests.csv answers.csv      # batch: score a whole file

`sample_requests.csv` has one column per field of REQUEST. The answers file has the same rows plus
the answer columns. See README.md for the API and the app.
"""

import json
import math
import sys
import warnings
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn

HERE = Path(__file__).resolve().parent  # works from any working directory
PROJECT = HERE.parent  # the project/ folder

# ============================================================ SETTINGS
TASK = "regression"

# The request: every field the CALLER sends. Only what is known the afternoon before (calendar and
# weather FORECAST). Solar radiation and visibility are not asked: forecasts do not give them and
# the notebook (section 3) showed the model does not need them.
REQUEST = {
    "date": str,  # the day to predict, YYYY-MM-DD
    "hour": int,  # 0-23
    "holiday": bool,  # true if it is a public holiday
    "temp": float,  # forecast temperature, °C
    "humidity": float,  # forecast relative humidity, %
    "wind": float,  # forecast wind speed, m/s
    "rain": float,  # forecast rainfall, mm in that hour
    "snow": float,  # forecast snowfall, cm in that hour
}

# Allowed values for fields with a closed list, so a typo is refused instead of guessed.
ALLOWED = {"hour": list(range(24))}

# Physical limits of the numeric fields: outside them the request is refused, not guessed.
RANGES = {
    "temp": (-40.0, 50.0),
    "humidity": (0.0, 100.0),
    "wind": (0.0, 60.0),
    "rain": (0.0, 200.0),
    "snow": (0.0, 100.0),
}

# Every input of the model is either sent by the caller or computed from the request by
# prepare(): there is no lookup of past demand, so KEYS stays empty.
KEYS = []

ANSWER = "predicted_rentals"  # the forecast, bikes rented in that hour (whole bikes, rounded up)
FLEET = "recommended_fleet"  # forecast with the safety margin: what to put on the street
BASELINE = "b0_reference"  # today's rule (average of the same hour and type of day), for comparison
UNIT = "bikes/hour"
THRESHOLD = None  # regression: not used

API_KEY_ENV = "BIKE_API_KEY"  # the key itself never goes in the code
# ============================================================ end of SETTINGS

SEASON_OF_MONTH = {12: "Winter", 1: "Winter", 2: "Winter", 3: "Spring", 4: "Spring", 5: "Spring",
                   6: "Summer", 7: "Summer", 8: "Summer", 9: "Autumn", 10: "Autumn", 11: "Autumn"}


def _check_settings():
    if TASK not in ("regression", "classification"):
        raise RuntimeError(f"serving.py: TASK must be regression or classification, not {TASK!r}")
    if not set(KEYS) <= set(REQUEST):
        raise RuntimeError(f"serving.py: every KEY must also be a REQUEST field: {KEYS}")


_check_settings()

MODEL = joblib.load(PROJECT / "model.joblib")  # loading runs code: only load files you made
CARD = json.loads((HERE / "model_card.json").read_text())
INPUTS = CARD["inputs"]  # the columns the pipeline expects, in its own order
B0_PROFILE = pd.read_parquet(HERE / "b0_profile.parquet")  # one row per (hour, daytype)
LOOKUP = None  # nothing to look up: the caller sends every input
MARGIN = float(CARD["fleet_margin"]["factor"])  # P80 of real/forecast, chosen in notebook section 3
FLOOR = float(CARD["fleet_margin"]["floor"])  # smallest forecast the margin is applied to

# A model input that is neither requested nor computed here would fail only at prediction time
DERIVED = {"dow", "daytype", "hour_daytype", "seasons"}
if not set(INPUTS) <= (set(REQUEST) | DERIVED):
    raise RuntimeError(
        "serving.py: these model inputs come neither from the request nor from prepare(): "
        f"{sorted(set(INPUTS) - set(REQUEST) - DERIVED)}"
    )

if sklearn.__version__ != CARD["versions"]["scikit-learn"]:
    warnings.warn(
        f"model saved with scikit-learn {CARD['versions']['scikit-learn']}, loaded with "
        f"{sklearn.__version__}: check its predictions before trusting them",
        stacklevel=1,
    )


def choices(field):
    """The values a field may take, or None if any value of its type is fine."""
    return ALLOWED.get(field)


def _validate(rows: pd.DataFrame) -> pd.DataFrame:
    """Refuse a bad request with a message that says what to fix (the API turns it into a 422)."""
    missing = rows.columns[rows.isna().any()].tolist()
    if missing:
        raise ValueError(f"missing value in: {missing}")
    for field, values in ALLOWED.items():
        bad = ~rows[field].isin(values)
        if bad.any():
            raise ValueError(f"unknown {field}: {sorted(rows.loc[bad, field].unique().tolist())}")
    for field, (low, high) in RANGES.items():
        bad = ~rows[field].between(low, high)
        if bad.any():
            raise ValueError(f"{field} outside {low}..{high}: {sorted(rows.loc[bad, field].unique().tolist())}")
    if not rows["holiday"].isin([True, False]).all():
        raise ValueError("holiday must be true or false")
    dates = pd.to_datetime(rows["date"], format="%Y-%m-%d", errors="coerce")
    if dates.isna().any():
        raise ValueError(f"date must be YYYY-MM-DD: {rows.loc[dates.isna(), 'date'].tolist()}")
    return rows.assign(date=dates)


def _calendar(rows: pd.DataFrame) -> pd.DataFrame:
    """The calendar variables, computed EXACTLY as in project-evaluation.ipynb (calendar_features)."""
    out = rows.copy()
    dow = out["date"].dt.day_of_week
    out["dow"] = dow
    out["daytype"] = np.where(out["holiday"].astype(bool), "festivo", np.where(dow >= 5, "finde", "laborable"))
    out["hour_daytype"] = out["hour"].astype(int).astype(str) + "_" + out["daytype"]
    out["seasons"] = out["date"].dt.month.map(SEASON_OF_MONTH)
    return out


def prepare(requests: pd.DataFrame) -> pd.DataFrame:
    """Requests in, the model's input columns out. The only place the two meet."""
    rows = _validate(requests[list(REQUEST)].copy())
    return _calendar(rows)[INPUTS]


def present(predicted):
    """The model's output in the stakeholder's terms: whole bikes, never negative."""
    return [max(0, math.ceil(p)) for p in predicted]


def predict(requests: pd.DataFrame) -> pd.DataFrame:
    """`requests` has one column per REQUEST field. Returns them with the answers."""
    rows = _calendar(_validate(requests[list(REQUEST)].copy()))
    raw = MODEL.predict(rows[INPUTS])
    out = requests[list(REQUEST)].copy().reset_index(drop=True)
    out[ANSWER] = present(raw)
    out[FLEET] = [max(0, math.ceil(max(p, FLOOR) * MARGIN)) for p in raw]
    b0 = rows[["hour", "daytype"]].reset_index(drop=True).merge(B0_PROFILE, on=["hour", "daytype"], how="left")
    out[BASELINE] = b0["b0"].round(0).astype(int).to_numpy()
    return out


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: python serving.py requests.csv answers.csv")
    text_fields = {name: str for name, kind in REQUEST.items() if kind is str}
    try:
        answers = predict(pd.read_csv(sys.argv[1], dtype=text_fields))
    except ValueError as problem:
        sys.exit(f"refused: {problem}")
    answers.to_csv(sys.argv[2], index=False)
    print(f"{len(answers)} answers written to {sys.argv[2]} by {CARD['name']}")
