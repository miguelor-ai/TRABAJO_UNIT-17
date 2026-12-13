"""A REST API around serving.py. Run from this folder:

    export BIKE_API_KEY=pick-a-long-random-string       # PowerShell: $env:BIKE_API_KEY="..."
    uvicorn api:app --reload

then open http://127.0.0.1:8000/docs. The request model is built from serving.REQUEST, so
there is nothing to fill in here unless you want a different title or batch limit.
"""

import os
import secrets
import sys
from pathlib import Path
from typing import Annotated, Any

import pandas as pd
from fastapi import Body, Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, StrictBool, create_model, model_validator

# after the path line, so serving.py is found from any working directory
sys.path.insert(0, str(Path(__file__).resolve().parent))
import serving

MAX_BATCH = 500  # one call cannot keep the server busy for minutes

app = FastAPI(title=serving.CARD["name"], version=serving.CARD.get("trained_on", ""))


def require_key(x_api_key: str | None = Header(default=None)):
    expected = os.environ.get(serving.API_KEY_ENV)
    if not expected:  # fail closed: no key configured means no service
        raise HTTPException(503, "the server has no API key configured")
    if x_api_key is None or not secrets.compare_digest(x_api_key, expected):
        raise HTTPException(401, "missing or wrong X-API-Key header")


class _Checked(BaseModel):
    model_config = {"extra": "forbid"}  # an unexpected field is an error, not ignored

    @model_validator(mode="after")
    def known_values(self):
        for field in serving.REQUEST:
            allowed = serving.choices(field)
            if allowed is not None and str(getattr(self, field)) not in map(
                str, allowed
            ):
                raise ValueError(f"unknown {field} {getattr(self, field)!r}")
        return self


# bool fields accept true/false only: "yes" or 1 are refused, not guessed
_TYPES = {bool: StrictBool}
Request = create_model(
    "Request",
    __base__=_Checked,
    **{name: (_TYPES.get(kind, kind), ...) for name, kind in serving.REQUEST.items()},
)


@app.get("/health")
def health():
    """No key needed: lets a load balancer check the service is up."""
    return {"status": "ok", "model": serving.CARD["name"], "task": serving.TASK}


@app.post("/predict", dependencies=[Depends(require_key)])
def predict_one(request: Request) -> dict[str, Any]:
    return _predict([request])[0]


@app.post("/predict/batch", dependencies=[Depends(require_key)])
def predict_many(
    requests: Annotated[list[Request], Body(max_length=MAX_BATCH)],
) -> list[dict[str, Any]]:
    return _predict(requests)


def _predict(requests) -> list[dict[str, Any]]:
    try:
        answers = serving.predict(pd.DataFrame([r.model_dump() for r in requests]))
    except ValueError as problem:  # e.g. a key combination with no lookup row
        raise HTTPException(422, str(problem)) from None
    return answers.to_dict(orient="records")
