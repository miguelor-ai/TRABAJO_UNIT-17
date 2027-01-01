Algunas recomendaciones y mejoras.

Añadir modelos baselines más fuertes: lag 24 h y lag 168 h, perfil histórico por estación, media móvil semanal y un modelo calendarizado. La regla semanal ya alcanza WAPE 29,4 % frente al 32,7 % del RF.
Evaluar con una o varias temporadas futuras: el test cubre solo octubre-noviembre y falla por extrapolar frío/otoño. Usar rolling-origin evaluation por mes y, idealmente, varios años.
Usar métricas orientadas a operación: WAPE por franja, cobertura ≥80 %, sesgo, cuantiles de error y coste asimétrico. En punta laborable el modelo tiene 40,6 % de WAPE frente al 30,1 % de B0.
Mejorar el margen de flota: el P80 relativo propuesto cubre solo 44–51 % de las horas, no el 80 %. Conviene usar intervalos conformales por hora/día o cuantile/gradient boosting calibrado.
Incorporar retardos seguros: siempre que no generen fuga temporal, usar demanda 24 h y 168 h antes. Además, distinguir servicio parado de demanda cero.
Emular meteorología real en validación: cuantificar explícitamente el error de previsión de temperatura, lluvia y humedad. El actual ±2 °C/±10 % eleva el WAPE a 33,9 %.
Mover el modelo a código importable: sacar add_features y el pipeline de los notebooks a módulos Python, fijar versiones y versiones de modelos con requirements.lock, CI y pruebas.
Eliminar una inconsistencia técnica: serving.py puede lanzar KeyError si falta una columna en el job batch; el API sí rechaza campos ausentes. Normalizar todos los errores a 422/ValueError.
Corregir documentación contradictoria: app.py afirma que la flota cubre aproximadamente 8 de cada 10 horas, pero la evaluación mide alrededor del 44–51 %. Debe mostrar la cobertura real y evitar tratar el margen como garantía.
Añadir monitoreo antes de desplegar: WAPE móvil, infraestimación, cobertura por franja, desvío de clima y detección de datos fuera de distribución. Mantener B0 como fallback automático.
