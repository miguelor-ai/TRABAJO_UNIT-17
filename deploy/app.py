"""A Streamlit page around serving.py. Run from this folder:  streamlit run app.py

The page calls serving.predict(), the same function as the batch job and the API, so the number
on the screen is the number the notebook gives for the same request.
"""

import datetime
import sys
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

# after the path line, so serving.py is found from any working directory
sys.path.insert(0, str(Path(__file__).resolve().parent))
import serving

st.set_page_config(page_title="Demanda de bicicletas de Seúl")
st.title("¿Cuántas bicicletas hay que tener a punto en esta hora?")
st.caption(
    f"Modelo {serving.CARD['name']} · entrenado con {serving.CARD.get('trained_on', '?')} · "
    "demanda de todo el sistema de Seúl, no de una estación"
)

# Widgets for each field of serving.REQUEST, with defaults that make sense for the operator
DEFAULTS = {"temp": 15.0, "humidity": 55.0, "wind": 1.5, "rain": 0.0, "snow": 0.0}
LABELS = {
    "temp": "Temperatura prevista (°C)",
    "humidity": "Humedad relativa prevista (%)",
    "wind": "Viento previsto (m/s)",
    "rain": "Lluvia prevista (mm en esa hora)",
    "snow": "Nieve prevista (cm en esa hora)",
}

request = {}
left, right = st.columns(2)
with left:
    day = st.date_input("Día", value=datetime.date.today() + datetime.timedelta(days=1))
    request["date"] = day.isoformat()
    request["hour"] = st.selectbox("Hora del día", serving.choices("hour"), index=8, key="hour")
    request["holiday"] = st.toggle("Es festivo", key="holiday")
with right:
    for field in ("temp", "humidity", "wind", "rain", "snow"):
        low, high = serving.RANGES[field]
        request[field] = st.number_input(
            LABELS[field], min_value=low, max_value=high, value=DEFAULTS[field], key=field
        )

try:
    answer = serving.predict(pd.DataFrame([request])).iloc[0]
except ValueError as problem:  # an unknown value: say what to fix instead of crashing
    st.error(f"Petición no válida: {problem}")
    st.stop()

c1, c2, c3 = st.columns(3)
c1.metric("Alquileres previstos (por hora)", f"{answer[serving.ANSWER]} bicis")
c2.metric(
    "Flota recomendada (con margen)",
    f"{answer[serving.FLEET]} bicis",
    help="Previsión × margen P80: cubre la demanda en ~8 de cada 10 horas de validación",
)
c3.metric(
    "Regla actual B0 (por hora)",
    f"{answer[serving.BASELINE]} bicis",
    help="Media histórica de la misma hora y tipo de día",
)

# The same weather for the 24 hours of the day, to see the shape of the day next to the rule today
day_requests = pd.DataFrame([{**request, "hour": h} for h in serving.ALLOWED["hour"]])
curve = serving.predict(day_requests)
fig = go.Figure()
fig.add_trace(go.Scatter(x=curve["hour"], y=curve[serving.ANSWER], mode="lines", name="Modelo"))
fig.add_trace(go.Scatter(x=curve["hour"], y=curve[serving.FLEET], mode="lines", name="Flota recomendada",
                         line=dict(dash="dash")))
fig.add_trace(go.Scatter(x=curve["hour"], y=curve[serving.BASELINE], mode="lines", name="Regla actual (B0)"))
fig.update_layout(
    title="El día entero con el clima introducido (mismo clima las 24 horas)",
    xaxis_title="Hora del día (0-23 h)",
    yaxis_title="Bicicletas por hora",
)
st.plotly_chart(fig, use_container_width=True)

st.info(
    "**Cómo leer estas cifras.** Es una previsión de la demanda de toda la ciudad, calculada con un "
    "solo año de datos. En otoño el modelo se queda corto de media (en la prueba infraestimó un 29 %) "
    "y en las horas punta de laborables (7-9 h y 17-19 h) y con lluvia falla más que la regla actual. "
    "Úsela junto a la regla B0, no en su lugar, hasta contar con más años de datos."
)
