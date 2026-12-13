# Deployment of the Seoul bike-demand forecast

Parte B del entregable 3 (la parte A es `../project-evaluation.ipynb`). Autor: Miguel Ochoa.

## 0. Summary

- **Quién:** la jefa de planificación de operaciones del sistema de bicicletas de Seúl, y los conductores de las cuadrillas.
- **Ruta:** un **job batch** diario a las 5:30 (la lista del día siguiente) y una **app** Streamlit para consultar horas sueltas; la API REST queda disponible para otros sistemas.
- **Coste:** ≈ 0 €/mes con las cuotas gratuitas de la nube (batch de 2 min al día, app abierta ~2 h al día); ≈ 47 €/mes si la app estuviera siempre encendida.
- **Límite principal:** el modelo **no supera** a la regla actual en el test (WAPE 32,7 % frente a 31,9 %) y infraestimó un 29 % en otoño. El servicio muestra siempre la regla B0 al lado: es una ayuda en paralelo, no un sustituto.

## 1. Who uses it, when, and through which route

| | |
|---|---|
| Stakeholder | Jefa de planificación de operaciones (brief §3.1); las cuadrillas leen su plan |
| Decision the prediction feeds | Cuántas bicicletas desplegar y en qué horas concentrar reposición y mantenimiento al día siguiente |
| When the prediction is needed | Cada tarde para fijar el plan, y durante el día cuando cambia la previsión del tiempo |
| Route(s) | **Batch** (principal) + **app** (consultas) + API (otros sistemas) |
| Why this route | La decisión se toma en un horario fijo, y el batch es la ruta más barata y auditable: cada ejecución deja un archivo. La app cubre las consultas intermedias de personas, sin código. La API existe para integrar el dashboard del brief y comparte código con las otras dos rutas |

No se eligió **tiempo real/streaming**: no hay decisión que cambie minuto a minuto, y la previsión del tiempo se actualiza unas pocas veces al día.

## 2. The serving contract

| Model input | Source at prediction time | Why it is known then |
|---|---|---|
| `hour`, `dow`, `daytype`, `hour_daytype` | computed in `prepare()` from `date`, `hour`, `holiday` | el calendario se conoce siempre |
| `seasons` | computed from the month of `date` | ídem (Dec-Feb invierno, etc.) |
| `temp`, `humidity`, `wind`, `rain`, `snow` | caller (previsión meteorológica) | la previsión de la tarde anterior las incluye |

No hay tabla de lookup (`KEYS` vacío): el modelo no usa retardos de demanda. **Fuga en servicio:** en el entregable 2 el clima era *observado*; en producción es previsión con error (con ruido de ±2 °C el WAPE sube de 0,327 a 0,339). La radiación solar y la visibilidad **se eliminaron** del modelo en la parte A (§3) porque las previsiones no las ofrecen y su pérdida costó solo 0,003 de WAPE.

```
request   date      str    YYYY-MM-DD
          hour      int    0-23
          holiday   bool   true/false
          temp      float  °C            (-40..50)
          humidity  float  %             (0..100)
          wind      float  m/s           (0..60)
          rain      float  mm en la hora (0..200)
          snow      float  cm en la hora (0..100)
answer    predicted_rentals  int  bicicletas/hora previstas, redondeadas hacia arriba, nunca negativas
          recommended_fleet  int  previsión × 1,397 (P80 de real/prevista en validación): flota con margen
          b0_reference       int  regla actual: media histórica de esa hora y tipo de día
```

## 3. Files and how to run them

| File | What it is |
|---|---|
| `../model.joblib` | el Random Forest guardado por `project-evaluation.ipynb` §6 (reentrenado con el año completo) |
| `model_card.json` | nombre, entradas, puntuaciones, margen de flota y versiones de las librerías |
| `b0_profile.parquet` | perfil B0 (hora × tipo de día), para mostrar la regla actual |
| `serving.py` | el contrato, la función `predict()` que usan las tres rutas y el job batch |
| `api.py` | API REST (FastAPI), con clave en `X-API-Key` |
| `app.py` | página Streamlit |
| `sample_requests.csv`, `sample_expected.csv` | 15 peticiones y la respuesta del notebook |
| `check_proof.py` | reproduce las pruebas de la sección 4 |

Desde esta carpeta, en un clon nuevo con el entorno del curso:

```bash
python serving.py sample_requests.csv answers.csv     # batch
export BIKE_API_KEY=una-cadena-larga-aleatoria         # PowerShell: $env:BIKE_API_KEY="..."
uvicorn api:app --reload                               # API: http://127.0.0.1:8000/docs
streamlit run app.py                                   # app
python check_proof.py                                  # pruebas
```

## 4. Proof that it works

Salida real de `python check_proof.py` (no necesita servidor: la API se llama en el propio proceso con `TestClient`).

```text
15 answers written to answers.csv by seoul-bike-demand-rf
== 1. Same answers as the notebook, for the 15 rows of sample_requests.csv
batch == notebook: True
api   == notebook: True

== 2. Refusals
401  no key                             -> missing or wrong X-API-Key header
401  wrong key                          -> missing or wrong X-API-Key header
422  unknown value (hour 24)            -> Value error, unknown hour 24
422  wrong type (temp 'hot')            -> Input should be a valid number, unable to parse string as a number
422  missing field (no rain)            -> Field required
422  bad date (31 February)             -> date must be YYYY-MM-DD: ['2018-02-31']
422  impossible value (humidity 140)    -> humidity outside 0.0..100.0: [140.0]

== 3. Health check needs no key: {'status': 'ok', 'model': 'seoul-bike-demand-rf', 'task': 'regression'}
```

1. **Mismas respuestas que el notebook.** El job batch y la API devuelven, para las 15 filas de `sample_requests.csv`, exactamente las predicciones y la flota recomendada de `project-evaluation.ipynb` §6 (`sample_expected.csv`). Esa misma comprobación está dentro del notebook (`serving.predict` frente al modelo).
2. **Rechazos.** Sin clave y con clave errónea la API responde **401**; un valor desconocido (hora 24), un tipo erróneo (`temp: "hot"`), un campo ausente, una fecha imposible y una humedad del 140 % responden **422** con un mensaje que dice qué corregir. En el batch, la misma validación detiene el job con `refused: …` y no escribe ningún archivo. `/health` no pide clave.
3. **La app.** `app.png`: una petición real (14/12/2026, 8:00, 15 °C, sin lluvia) con la previsión, la flota con margen, la regla B0 y el perfil del día.

![La app con una petición](app.png)

## 5. Security and data protection

| Risk | What could happen in this project | What the deployment does about it |
|---|---|---|
| Bad input | Una hora 25, una fecha imposible o una humedad de 140 % dan una previsión absurda | `serving._validate` y el esquema de la API rechazan con 422 y un mensaje legible; no se adivina nada |
| Unauthorised callers | Cualquiera usa o satura el servicio | `X-API-Key` obligatorio (comparación en tiempo constante); sin clave configurada, la API responde 503 (falla cerrada); `/health` no expone datos |
| A secret in the code | Subir la clave a GitHub | La clave solo vive en la variable de entorno `BIKE_API_KEY`; en la nube, en el gestor de secretos de la plataforma |
| A huge request | Un lote enorme bloquea el servidor | `MAX_BATCH = 500` filas por llamada; la app solo procesa una petición |
| A tampered model file | `joblib` ejecuta código al cargar un archivo manipulado | Solo se carga `model.joblib` generado por el notebook, versionado en el repositorio; en producción, imagen firmada y comprobación del hash |
| Version drift | Otra versión de scikit-learn cambia las respuestas | `model_card.json` guarda las versiones y `serving.py` avisa si no coinciden; `check_proof.py` compara con el notebook |
| Personal data | — | **No hay datos personales**: totales por hora de toda la ciudad, sin usuarios, rutas ni estaciones. Las peticiones solo llevan calendario y clima; el servicio no guarda ni registra su contenido |

**Regulación.** Al no haber datos personales, el RGPD no se activa en este servicio; si en el futuro se incorporan viajes o usuarios (estaciones, tarjetas), habría que hacer una evaluación de impacto y mantener los datos en la UE. El dataset es CC BY 4.0 (UCI), con atribución a los autores (sección 9). Quién puede llamar: solo quien tenga la clave (equipo de planificación y el dashboard). Los registros del servidor no deben incluir cabeceras ni cuerpos de petición.

## 6. Cloud and cost

Estimación a partir de las tarifas públicas y las cuotas gratuitas de cada proveedor; **no** he ejecutado las calculadoras con una cuenta, así que las cifras son aproximadas y las tarifas de regiones europeas (UE, p. ej. `europe-west1`, `eu-west-1`, `westeurope`) deben confirmarse en la calculadora oficial antes de contratar. Tarifas lista usadas: Cloud Run 0,000018 $/vCPU-s y 0,000002 $/GiB-s (cuota gratuita: 240.000 vCPU-s y 450.000 GiB-s al mes); AWS Lambda 0,0000166667 $/GB-s y 0,20 $ por millón de peticiones (cuota: 400.000 GB-s y 1 M de peticiones); Azure Container Apps con cuota de 180.000 vCPU-s, 360.000 GiB-s y 2 M de peticiones, cuyas tarifas no pude confirmar. Cambio supuesto: 1 $ ≈ 0,90 €.

| Route | Provider and service | Assumptions | € per month |
|---|---|---|---|
| Batch | Google Cloud Run Job (+ Cloud Scheduler) | 1 ejecución/día a las 5:30, 2 min, 1 vCPU, 2 GiB: 3.600 vCPU-s y 7.200 GiB-s al mes | **≈ 0** (0,07 $ sin cuota gratuita) |
| Batch | AWS Lambda con imagen de contenedor (+ EventBridge) | Mismos 2 min, 2 GB: 7.200 GB-s al mes | **≈ 0** (0,12 $ sin cuota) |
| API | Cloud Run service (escala a 0) | 500 llamadas/día, 0,2 s cada una, 1 vCPU, 1 GiB | **≈ 0** (< 0,1 $) |
| API | AWS Lambda + API Gateway | 15.000 llamadas/mes, 0,2 s, 1 GB | **≈ 0** (dentro de la cuota) |
| App | Cloud Run service con la app encendida 2 h al día | 60 h/mes = 216.000 vCPU-s y 432.000 GiB-s con 1 vCPU y 2 GiB | **≈ 0** (dentro de la cuota) |
| App | Cloud Run, siempre encendida | 720 h/mes: 2,6 M vCPU-s y 5,2 M GiB-s, menos la cuota | **≈ 47** (≈ 52 $) |
| App | Azure Container Apps (consumo) | 2 h/día: supera la cuota en ~36.000 vCPU-s y ~72.000 GiB-s | **< 2** (si sus tarifas son del orden de las de Cloud Run) |

**Comparación.** A este volumen los tres proveedores caben en sus cuotas gratuitas; lo que decide es el modo de uso de la app: encendida solo cuando se consulta, es gratuita; siempre encendida, cuesta unos 47 €. Elegiría **Google Cloud Run** para las tres rutas, porque un solo servicio (contenedor con escala a cero) cubre batch, API y app, con una región de la UE. Streamlit Community Cloud (gratuito) es una alternativa para la app, aunque la plataforma es pública y habría que proteger el acceso. No se ha desplegado en ninguna nube.

**Coste frente al valor.** El servicio cuesta céntimos al mes, pero hoy el valor es nulo o negativo: el modelo no mejora a B0. El coste solo se justificará si, con más datos, mejora al menos un 20 % (H4).

## 7. The architecture, updated

```mermaid
flowchart LR
    A[Fuente<br/>UCI CSV: real<br/>previsión KMA: planificada] --> B[Ingesta y limpieza<br/>notebook: real]
    B --> C[Modelo de datos<br/>parquet: planificado]
    C --> D[model.joblib + model_card.json<br/>project-evaluation.ipynb: real]
    D --> E[serving.predict<br/>serving.py: real]
    E --> F1[Job batch 5:30<br/>real, sin programar]
    E --> F2[API REST api.py<br/>real]
    E --> F3[App Streamlit app.py<br/>real]
    F1 --> G((Jefa de planificación<br/>decisión diaria))
    F3 --> G
    F2 -.-> H[Dashboard del brief<br/>planificado]
    H -.-> G
    I[Monitorización y reentrenado<br/>lección 11: planificado] -.-> D
```

Real: notebook, modelo, `serving.py`, API, app. Planificado: la previsión meteorológica de la KMA (hoy se usa clima observado), el modelo de datos en parquet, el programador diario del batch, el dashboard del brief y la monitorización.

## 8. Limits and what the stakeholder should know

- **Estaciones no vistas.** El modelo aprendió de un solo año. En otoño, sin haberlo visto, infraestimó un 29 %; el modelo desplegado se reentrenó con el año completo, pero no hay segundo año para comprobarlo. Una primavera o un verano distintos pueden repetir el problema.
- **Horas punta y lluvia.** En laborables de 7-9 h y 17-19 h el WAPE es 40,6 % frente al 30,1 % de B0; con lluvia, sobreestima. No debe usarse solo para dimensionar las puntas.
- **Madrugada y mañana.** La flota recomendada cubrió solo el 28-30 % de las horas de esas franjas en test (objetivo 80 %): el margen no basta; hay que garantizar un mínimo de cobertura (brief §4.2).
- **Clima previsto, no observado.** Las cifras de error se midieron con clima observado.
- **Si el servicio cae:** se sigue con B0, que la jefa ya usa y que `b0_profile.parquet` reproduce sin el modelo; ninguna decisión depende solo del servicio.
- **Para la lección 11, vigilar:** el sesgo (previsto/real) por mes y estación, el WAPE en punta y en madrugada, el desvío entre clima previsto y observado, y la cobertura de la flota (≥ 80 %). Reentrenar cuando se disponga de un segundo año.

## 9. References

Google. (n.d.). *Cloud Run pricing*. https://cloud.google.com/run/pricing

Amazon Web Services. (n.d.). *AWS Lambda pricing*. https://aws.amazon.com/lambda/pricing/

Microsoft. (n.d.). *Azure Container Apps pricing*. https://azure.microsoft.com/pricing/details/container-apps/

Sathishkumar, V. E., Park, J., & Cho, Y. (2020a). Using data mining techniques for bike sharing demand prediction in metropolitan city. *Computer Communications, 153*, 353-366. https://doi.org/10.1016/j.comcom.2020.02.007

Sathishkumar, V. E., Park, J., & Cho, Y. (2020b). *Seoul Bike Sharing Demand* [Data set]. UCI Machine Learning Repository. https://doi.org/10.24432/C5F62R

Pedregosa, F., Varoquaux, G., Gramfort, A., Michel, V., Thirion, B., Grisel, O., Blondel, M., Prettenhofer, P., Weiss, R., Dubourg, V., Vanderplas, J., Passos, A., Cournapeau, D., Brucher, M., Perrot, M., & Duchesnay, É. (2011). Scikit-learn: Machine learning in Python. *Journal of Machine Learning Research, 12*, 2825-2830.
