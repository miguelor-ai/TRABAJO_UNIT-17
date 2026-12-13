"""Proof that the three routes agree with the notebook and that bad requests are refused.

    python check_proof.py

It needs no running server (the API is called in-process with FastAPI's TestClient). The key
used here is a throwaway one set just for this script, not a real secret.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ["BIKE_API_KEY"] = "test-key-only-for-check-proof"

import pandas as pd
from fastapi.testclient import TestClient

import api
import serving

KEY = {"X-API-Key": os.environ["BIKE_API_KEY"]}
requests_df = pd.read_csv(HERE / "sample_requests.csv", dtype={"date": str})
expected = pd.read_csv(HERE / "sample_expected.csv")
GOOD = requests_df.iloc[0].to_dict()
GOOD = {k: (v.item() if hasattr(v, "item") else v) for k, v in GOOD.items()}

print("== 1. Same answers as the notebook, for the", len(requests_df), "rows of sample_requests.csv")
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "answers.csv"
    subprocess.run([sys.executable, str(HERE / "serving.py"), str(HERE / "sample_requests.csv"), str(out)], check=True)
    batch = pd.read_csv(out)
cols = ["predicted_rentals", "recommended_fleet"]
print("batch == notebook:", batch[cols].equals(expected[cols]))

client = TestClient(api.app)
resp = client.post("/predict/batch", headers=KEY, json=requests_df.to_dict(orient="records"))
api_df = pd.DataFrame(resp.json())
print("api   == notebook:", resp.status_code == 200 and api_df[cols].equals(expected[cols]))

print("\n== 2. Refusals")
wrong = {
    "no key": (None, GOOD),
    "wrong key": ({"X-API-Key": "nope"}, GOOD),
    "unknown value (hour 24)": (KEY, {**GOOD, "hour": 24}),
    "wrong type (temp 'hot')": (KEY, {**GOOD, "temp": "hot"}),
    "missing field (no rain)": (KEY, {k: v for k, v in GOOD.items() if k != "rain"}),
    "bad date (31 February)": (KEY, {**GOOD, "date": "2018-02-31"}),
    "impossible value (humidity 140)": (KEY, {**GOOD, "humidity": 140.0}),
}
for name, (headers, body) in wrong.items():
    r = client.post("/predict", headers=headers or {}, json=body)
    detail = r.json().get("detail")
    msg = detail if isinstance(detail, str) else (detail[0].get("msg") if detail else "")
    print(f"{r.status_code}  {name:34s} -> {msg}")

print("\n== 3. Health check needs no key:", client.get("/health").json())
