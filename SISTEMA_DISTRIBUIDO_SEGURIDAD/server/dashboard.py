"""
Panel Web Ligero Integrado para el Servidor Coordinador (AIR_QUALITY_DISTRIBUTED).
Usa únicamente la biblioteca estándar de Python (http.server) + PyTorch/Pandas ya instalados.
Funciona 100% offline (sin CDNs externos), ideal para despliegue en Raspberry Pi y redes LAN.

Endpoints:
- GET  /             -> Interfaz web interactiva (Monitoreo en vivo + Predictor de Calidad del Aire)
- GET  /api/status   -> Estado en tiempo real de rondas, clientes, seguridad y métricas MAE/RMSE
- GET  /api/presets  -> Casos reales no vistos del conjunto de prueba (global_test.csv)
- POST /api/predict  -> Predicción en tiempo real de CO(GT) con el modelo federado global
"""

import os
import json
import logging
import threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from typing import Dict, Any, List, Optional
import pandas as pd

from client.data_loader import FEATURE_COLUMNS, TARGET_COLUMN

logger = logging.getLogger("WebDashboard")

# Metadatos descriptivos de los 12 sensores para la interfaz del consumidor
FEATURE_META = [
    {"key": "PT08.S1(CO)",   "label": "Sensor Óxido de Estaño CO (PT08.S1)", "min": -2.0, "max": 4.2, "step": 0.05},
    {"key": "C6H6(GT)",      "label": "Benceno C6H6 (GT)",                   "min": -1.5, "max": 5.0, "step": 0.05},
    {"key": "PT08.S2(NMHC)", "label": "Sensor Titania NMHC (PT08.S2)",       "min": -2.2, "max": 4.5, "step": 0.05},
    {"key": "NOx(GT)",       "label": "Óxidos de Nitrógeno NOx (GT)",        "min": -1.2, "max": 5.0, "step": 0.05},
    {"key": "PT08.S3(NOx)",  "label": "Sensor Óxido Tungsteno NOx (PT08.S3)","min": -2.2, "max": 3.5, "step": 0.05},
    {"key": "NO2(GT)",       "label": "Dióxido de Nitrógeno NO2 (GT)",       "min": -2.2, "max": 4.5, "step": 0.05},
    {"key": "PT08.S4(NO2)",  "label": "Sensor Óxido Tungsteno NO2 (PT08.S4)","min": -3.3, "max": 3.5, "step": 0.05},
    {"key": "PT08.S5(O3)",   "label": "Sensor Óxido Indio Ozono (PT08.S5)",  "min": -2.0, "max": 4.0, "step": 0.05},
    {"key": "T",             "label": "Temperatura Ambiental (T)",           "min": -2.8, "max": 2.5, "step": 0.05},
    {"key": "RH",            "label": "Humedad Relativa (RH)",               "min": -2.2, "max": 2.3, "step": 0.05},
    {"key": "AH",            "label": "Humedad Absoluta (AH)",               "min": -2.8, "max": 2.6, "step": 0.05},
    {"key": "NMHC(GT)",      "label": "Hidrocarburos No Metánicos (NMHC)",   "min": -1.0, "max": 2.0, "step": 0.05},
]

# Parámetros de referencia del dataset UCI Air Quality para estimación orientativa en mg/m3
CO_REF_MEAN_MG_M3 = 2.15
CO_REF_STD_MG_M3 = 1.45


def classify_air_quality(z_score: float) -> Dict[str, Any]:
    """Clasifica el nivel de calidad del aire según el valor predicho de CO(GT)."""
    est_mg = max(0.1, round(CO_REF_MEAN_MG_M3 + z_score * CO_REF_STD_MG_M3, 2))
    if z_score < -0.35:
        return {
            "category": "Buena",
            "color": "#22c55e",
            "estimated_mg_m3": est_mg,
            "advice": "Aire limpio. Condiciones óptimas para actividades al aire libre."
        }
    elif z_score < 0.65:
        return {
            "category": "Moderada",
            "color": "#eab308",
            "estimated_mg_m3": est_mg,
            "advice": "Calidad aceptable. Personas muy sensibles deben moderar esfuerzo prolongado."
        }
    elif z_score < 1.8:
        return {
            "category": "Mala",
            "color": "#f97316",
            "estimated_mg_m3": est_mg,
            "advice": "Concentración elevada de CO. Se recomienda reducir exposición en zonas de tráfico."
        }
    else:
        return {
            "category": "Peligrosa",
            "color": "#ef4444",
            "estimated_mg_m3": est_mg,
            "advice": "Alerta de alta contaminación. Evitar exposición prolongada al aire libre."
        }


def load_test_presets(test_csv_path: str = "server/global_test.csv") -> List[Dict[str, Any]]:
    """Extrae casos reales y representativos desde server/global_test.csv para pruebas interactivas."""
    if not os.path.exists(test_csv_path):
        return []

    try:
        df = pd.read_csv(test_csv_path)
        if df.empty:
            return []

        df["Datetime_dt"] = pd.to_datetime(df["Datetime"], errors="coerce")
        df["Month"] = df["Datetime_dt"].dt.month

        presets = []

        def row_to_preset(preset_id: str, name: str, desc: str, row: pd.Series) -> Dict[str, Any]:
            return {
                "id": preset_id,
                "name": name,
                "description": desc,
                "datetime": str(row.get("Datetime", "")),
                "actual_co_z": round(float(row[TARGET_COLUMN]), 4),
                "features": {col: round(float(row[col]), 4) for col in FEATURE_COLUMNS}
            }

        # 1. Caso de aire muy limpio (percentil 10)
        sorted_df = df.sort_values(TARGET_COLUMN).reset_index(drop=True)
        n = len(sorted_df)
        presets.append(row_to_preset(
            "clean", "Aire Limpio (Real)",
            "Lectura real de baja concentración de CO en conjunto de prueba",
            sorted_df.iloc[max(0, int(n * 0.08))]
        ))
        # 2. Caso moderado (mediana)
        presets.append(row_to_preset(
            "moderate", "Tráfico Moderado (Real)",
            "Lectura real cercana a la mediana anual",
            sorted_df.iloc[int(n * 0.55)]
        ))
        # 3. Caso alta contaminación (percentil 95)
        presets.append(row_to_preset(
            "high", "Hora Pico / Alta Contaminación (Real)",
            "Lectura real de alta concentración de monóxido de carbono",
            sorted_df.iloc[min(n - 1, int(n * 0.96))]
        ))

        # 4. Un ejemplo real por estación climática
        seasons = [
            ("spring", "Primavera (Real)", [3, 4, 5]),
            ("summer", "Verano (Real)", [6, 7, 8]),
            ("autumn", "Otoño (Real)", [9, 10, 11]),
            ("winter", "Invierno (Real)", [12, 1, 2]),
        ]
        for sid, sname, months in seasons:
            sdf = df[df["Month"].isin(months)]
            if not sdf.empty:
                mid_row = sdf.iloc[len(sdf) // 2]
                presets.append(row_to_preset(
                    sid, sname,
                    f"Muestra real no vista de {sname.split(' ')[0]}",
                    mid_row
                ))

        return presets
    except Exception as e:
        logger.warning(f"No se pudieron cargar presets de prueba: {e}")
        return []


DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Calidad del Aire Federado - Panel Interactivo</title>
  <style>
    :root {
      --bg: #0f172a;
      --card: #1e293b;
      --card-alt: #243247;
      --border: #334155;
      --text: #f8fafc;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --green: #22c55e;
      --yellow: #eab308;
      --orange: #f97316;
      --red: #ef4444;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }
    header {
      background: linear-gradient(135deg, #0f172a 0%, #1e3a5f 100%);
      border-bottom: 1px solid var(--border);
      padding: 18px 24px;
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
    }
    header h1 { margin: 0; font-size: 1.35rem; letter-spacing: 0.2px; }
    header p { margin: 3px 0 0; color: var(--muted); font-size: 0.9rem; }
    .badges { display: flex; flex-wrap: wrap; gap: 8px; }
    .badge {
      padding: 5px 11px;
      border-radius: 999px;
      font-size: 0.8rem;
      font-weight: 600;
      background: rgba(56, 189, 248, 0.15);
      border: 1px solid rgba(56, 189, 248, 0.35);
      color: var(--accent);
    }
    .badge.ok { background: rgba(34, 197, 94, 0.15); border-color: rgba(34, 197, 94, 0.4); color: var(--green); }
    .badge.warn { background: rgba(234, 179, 8, 0.15); border-color: rgba(234, 179, 8, 0.4); color: var(--yellow); }

    main { max-width: 1280px; margin: 0 auto; padding: 20px; display: grid; gap: 18px; }

    .kpi-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(185px, 1fr));
      gap: 14px;
    }
    .card {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 16px 18px;
    }
    .kpi-label { font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.6px; color: var(--muted); }
    .kpi-value { font-size: 1.7rem; font-weight: 700; margin-top: 4px; }
    .kpi-sub { font-size: 0.8rem; color: var(--muted); margin-top: 2px; }

    .progress-bar {
      width: 100%; height: 8px; background: #0f172a; border-radius: 999px; overflow: hidden; margin-top: 8px;
    }
    .progress-fill {
      height: 100%; background: linear-gradient(90deg, var(--accent), var(--green)); width: 0%; transition: width 0.4s ease;
    }

    .two-col { display: grid; grid-template-columns: 1.2fr 1fr; gap: 18px; }
    @media (max-width: 920px) { .two-col { grid-template-columns: 1fr; } }

    h2 { margin: 0 0 12px; font-size: 1.08rem; display: flex; align-items: center; justify-content: space-between; }

    .clients-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 12px;
    }
    .client-box {
      background: var(--card-alt);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 12px 14px;
    }
    .client-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
    .client-name { font-weight: 700; font-size: 0.95rem; }
    .dot {
      display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 6px;
      background: var(--muted);
    }
    .dot.active { background: var(--green); box-shadow: 0 0 8px var(--green); }
    .dot.training { background: var(--accent); box-shadow: 0 0 8px var(--accent); }
    .dot.timeout { background: var(--red); }
    .client-meta { margin-top: 8px; font-size: 0.82rem; color: var(--muted); display: grid; gap: 3px; }

    .chart-wrap { width: 100%; background: #0f172a; border-radius: 10px; padding: 10px; border: 1px solid var(--border); }
    svg.chart { width: 100%; height: 220px; display: block; }
    .legend { display: flex; gap: 16px; font-size: 0.82rem; color: var(--muted); margin-top: 8px; }
    .legend span::before { content: ""; display: inline-block; width: 12px; height: 3px; margin-right: 6px; vertical-align: middle; }
    .legend .l-mae::before { background: var(--accent); }
    .legend .l-rmse::before { background: var(--orange); }

    table { width: 100%; border-collapse: collapse; font-size: 0.86rem; margin-top: 12px; }
    th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--border); }
    th { color: var(--muted); font-weight: 600; font-size: 0.78rem; text-transform: uppercase; }

    /* Predictor Interactivo */
    .presets { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 14px; }
    button {
      cursor: pointer;
      border: 1px solid var(--border);
      background: var(--card-alt);
      color: var(--text);
      padding: 7px 12px;
      border-radius: 8px;
      font-size: 0.83rem;
      font-weight: 600;
      transition: all 0.15s ease;
    }
    button:hover { border-color: var(--accent); color: var(--accent); }
    button.primary {
      background: var(--accent);
      color: #0f172a;
      border-color: var(--accent);
      padding: 10px 18px;
      font-size: 0.92rem;
    }
    button.primary:hover { filter: brightness(1.08); color: #0f172a; }

    .sliders-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
      gap: 10px 14px;
    }
    .slider-item {
      background: #0f172a;
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 8px 10px;
    }
    .slider-top { display: flex; justify-content: space-between; font-size: 0.79rem; margin-bottom: 4px; }
    .slider-top span:first-child { color: var(--muted); }
    .slider-top span:last-child { font-weight: 700; color: var(--accent); font-family: monospace; }
    input[type=range] { width: 100%; accent-color: var(--accent); }

    .result-box {
      margin-top: 16px;
      background: #0f172a;
      border: 2px solid var(--border);
      border-radius: 12px;
      padding: 16px 18px;
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 14px;
    }
    .result-pill {
      padding: 6px 14px;
      border-radius: 999px;
      font-weight: 800;
      font-size: 1rem;
      color: #0f172a;
    }
    .events-list {
      max-height: 430px;
      overflow-y: auto;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 0.8rem;
      line-height: 1.55;
      background: #0f172a;
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 10px 12px;
    }
    .event-row { padding: 4px 0; border-bottom: 1px dashed rgba(148, 163, 184, 0.15); color: #cbd5e1; word-break: break-word; }
    .event-row.fail { color: #fca5a5; }
    .muted { color: var(--muted); font-size: 0.82rem; }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Sistema Federado de Calidad del Aire</h1>
      <p>Panel interactivo en tiempo real &bull; Servidor Coordinador + 4 Nodos por Estación Climática</p>
    </div>
    <div class="badges">
      <span id="badge-state" class="badge">Conectando...</span>
      <span id="badge-sec" class="badge ok">Cifrado: --</span>
      <span id="badge-fmt" class="badge">Formato: --</span>
    </div>
  </header>

  <main>
    <!-- KPIs principales -->
    <section class="kpi-grid">
      <div class="card">
        <div class="kpi-label">Ronda Federada</div>
        <div id="kpi-round" class="kpi-value">0 / 0</div>
        <div class="progress-bar"><div id="round-progress" class="progress-fill"></div></div>
      </div>
      <div class="card">
        <div class="kpi-label">Test MAE Global</div>
        <div id="kpi-mae" class="kpi-value">--</div>
        <div id="kpi-mae-sub" class="kpi-sub">Error absoluto medio</div>
      </div>
      <div class="card">
        <div class="kpi-label">Test RMSE Global</div>
        <div id="kpi-rmse" class="kpi-value">--</div>
        <div id="kpi-rmse-sub" class="kpi-sub">Raíz del error cuadrático</div>
      </div>
      <div class="card">
        <div class="kpi-label">Versión del Modelo</div>
        <div id="kpi-version" class="kpi-value">v0</div>
        <div id="kpi-faults" class="kpi-sub">Fallos detectados: 0</div>
      </div>
    </section>

    <!-- Estado de los 4 nodos cliente -->
    <section class="card">
      <h2>
        <span>Nodos Federados (Raspberry Pi / Contenedores)</span>
        <span id="clients-summary" class="muted">Actualización automática cada 1.5s</span>
      </h2>
      <div id="clients-grid" class="clients-grid"></div>
    </section>

    <!-- Gráfica + Historial / Eventos -->
    <section class="two-col">
      <div class="card">
        <h2>Convergencia del Modelo Global (FedAvg)</h2>
        <div class="chart-wrap">
          <svg id="metrics-chart" class="chart" viewBox="0 0 560 220" preserveAspectRatio="none"></svg>
        </div>
        <div class="legend">
          <span class="l-mae">Test MAE</span>
          <span class="l-rmse">Test RMSE</span>
        </div>
        <table>
          <thead>
            <tr><th>Ronda</th><th>MAE</th><th>RMSE</th><th>Clientes</th><th>Duración</th></tr>
          </thead>
          <tbody id="history-body"></tbody>
        </table>
      </div>

      <div class="card">
        <h2>Bitácora de Seguridad y Tolerancia a Fallos</h2>
        <p class="muted" style="margin-top:0;">
          Eventos registrados por el servidor (recepción cifrada, idempotencia, checkpoints y desconexiones).
        </p>
        <div id="events-list" class="events-list">Esperando eventos...</div>
      </div>
    </section>

    <!-- Predictor interactivo para el consumidor -->
    <section class="card">
      <h2>
        <span>Predictor Interactivo de Calidad del Aire (CO)</span>
        <span class="muted">Usa el modelo global federado en vivo</span>
      </h2>
      <p class="muted" style="margin-top:0;">
        Selecciona un caso real del conjunto de prueba no visto o ajusta manualmente los sensores (valores estandarizados Z-score) para predecir la concentración de monóxido de carbono <strong>CO(GT)</strong>:
      </p>

      <div id="presets-bar" class="presets"></div>

      <div id="sliders-grid" class="sliders-grid"></div>

      <div style="margin-top:14px; display:flex; align-items:center; gap:12px; flex-wrap:wrap;">
        <button class="primary" onclick="runPrediction()">Predecir Calidad del Aire</button>
        <span id="preset-info" class="muted">Modo manual</span>
      </div>

      <div id="result-box" class="result-box">
        <div>
          <div class="kpi-label">Predicción del Modelo Federado</div>
          <div style="font-size:1.35rem; font-weight:700; margin-top:4px;">
            <span id="pred-mg">--</span> <span style="font-size:0.9rem; color:var(--muted);">mg/m³ (estimado)</span>
            &nbsp;&bull;&nbsp;
            <span id="pred-z" style="font-size:1rem; color:var(--accent);">Z: --</span>
          </div>
          <div id="pred-compare" class="kpi-sub"></div>
          <div id="pred-advice" class="kpi-sub" style="margin-top:4px; color:#e2e8f0;">
            Pulsa un caso de prueba o "Predecir Calidad del Aire" para consultar el modelo.
          </div>
        </div>
        <div id="pred-pill" class="result-pill" style="background:var(--border); color:#f8fafc;">Sin evaluar</div>
      </div>
    </section>
  </main>

  <script>
    const FEATURE_META = __FEATURE_META_JSON__;
    let currentActualZ = null;
    let currentPresetLabel = "Modo manual";
    let loadedPresets = [];

    function initSliders() {
      const grid = document.getElementById("sliders-grid");
      grid.innerHTML = "";
      FEATURE_META.forEach(f => {
        const div = document.createElement("div");
        div.className = "slider-item";
        div.innerHTML = `
          <div class="slider-top">
            <span>${f.label}</span>
            <span id="val-${f.key}">0.00</span>
          </div>
          <input type="range" id="in-${f.key}" min="${f.min}" max="${f.max}" step="${f.step}" value="0" />
        `;
        grid.appendChild(div);
        const inp = div.querySelector("input");
        inp.addEventListener("input", () => {
          document.getElementById("val-" + f.key).textContent = parseFloat(inp.value).toFixed(2);
          currentActualZ = null;
          currentPresetLabel = "Valores ajustados manualmente";
          document.getElementById("preset-info").textContent = currentPresetLabel;
        });
      });
    }

    async function loadPresets() {
      try {
        const res = await fetch("/api/presets");
        const data = await res.json();
        loadedPresets = data.presets || [];
        const bar = document.getElementById("presets-bar");
        bar.innerHTML = "";
        loadedPresets.forEach((p, idx) => {
          const btn = document.createElement("button");
          btn.textContent = p.name;
          btn.title = p.description;
          btn.onclick = () => applyPreset(idx);
          bar.appendChild(btn);
        });
        if (loadedPresets.length > 0) {
          applyPreset(0);
        }
      } catch (e) {
        console.error("Error cargando presets:", e);
      }
    }

    function applyPreset(idx) {
      const p = loadedPresets[idx];
      if (!p) return;
      FEATURE_META.forEach(f => {
        const val = p.features[f.key] ?? 0;
        const inp = document.getElementById("in-" + f.key);
        if (inp) {
          inp.value = val;
          document.getElementById("val-" + f.key).textContent = Number(val).toFixed(2);
        }
      });
      currentActualZ = p.actual_co_z;
      currentPresetLabel = `${p.name} (${p.datetime})`;
      document.getElementById("preset-info").textContent = currentPresetLabel;
      runPrediction();
    }

    async function runPrediction() {
      const features = {};
      FEATURE_META.forEach(f => {
        const inp = document.getElementById("in-" + f.key);
        features[f.key] = parseFloat(inp ? inp.value : 0);
      });
      try {
        const res = await fetch("/api/predict", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ features, actual_co_z: currentActualZ })
        });
        const data = await res.json();
        if (data.error) {
          alert(data.error);
          return;
        }
        document.getElementById("pred-mg").textContent = data.estimated_mg_m3.toFixed(2);
        document.getElementById("pred-z").textContent = "Z: " + data.predicted_z.toFixed(4);
        document.getElementById("pred-advice").textContent = data.advice;
        const pill = document.getElementById("pred-pill");
        pill.textContent = data.category;
        pill.style.background = data.color;
        pill.style.color = "#0f172a";
        document.getElementById("result-box").style.borderColor = data.color;

        const cmp = document.getElementById("pred-compare");
        if (data.actual_co_z !== null && data.actual_co_z !== undefined) {
          cmp.textContent = `Valor real en test: Z=${data.actual_co_z.toFixed(4)} | Error absoluto: ${data.abs_error.toFixed(4)} | Modelo v${data.model_version}`;
        } else {
          cmp.textContent = `Evaluado con Modelo Global v${data.model_version} (Ronda ${data.round})`;
        }
      } catch (e) {
        console.error("Error en predicción:", e);
      }
    }

    function renderChart(history) {
      const svg = document.getElementById("metrics-chart");
      if (!history || history.length === 0) {
        svg.innerHTML = `<text x="280" y="110" fill="#94a3b8" text-anchor="middle" font-size="13">Esperando evaluación inicial...</text>`;
        return;
      }
      const W = 560, H = 220, padL = 42, padR = 16, padT = 16, padB = 28;
      const plotW = W - padL - padR;
      const plotH = H - padT - padB;

      const vals = history.flatMap(h => [h.mae, h.rmse]);
      const maxY = Math.max(1.2, ...vals) * 1.08;
      const minY = 0;
      const maxX = Math.max(1, history.length - 1);

      const xOf = i => padL + (i / maxX) * plotW;
      const yOf = v => padT + plotH - ((v - minY) / (maxY - minY)) * plotH;

      let out = "";
      for (let g = 0; g <= 4; g++) {
        const v = (maxY / 4) * g;
        const y = yOf(v);
        out += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="#1e293b" stroke-width="1"/>`;
        out += `<text x="${padL - 6}" y="${y + 4}" fill="#94a3b8" font-size="10" text-anchor="end">${v.toFixed(2)}</text>`;
      }

      const maePts = history.map((h, i) => `${xOf(i)},${yOf(h.mae)}`).join(" ");
      const rmsePts = history.map((h, i) => `${xOf(i)},${yOf(h.rmse)}`).join(" ");

      out += `<polyline fill="none" stroke="#f97316" stroke-width="2.5" points="${rmsePts}"/>`;
      out += `<polyline fill="none" stroke="#38bdf8" stroke-width="2.5" points="${maePts}"/>`;

      history.forEach((h, i) => {
        const cx = xOf(i);
        out += `<circle cx="${cx}" cy="${yOf(h.rmse)}" r="4" fill="#f97316"/>`;
        out += `<circle cx="${cx}" cy="${yOf(h.mae)}" r="4" fill="#38bdf8"/>`;
        out += `<text x="${cx}" y="${H - 8}" fill="#94a3b8" font-size="10" text-anchor="middle">R${h.round}</text>`;
      });
      svg.innerHTML = out;
    }

    async function refreshStatus() {
      try {
        const res = await fetch("/api/status");
        const st = await res.json();

        const stateEl = document.getElementById("badge-state");
        if (st.state === "completed") {
          stateEl.textContent = "Entrenamiento Completado";
          stateEl.className = "badge ok";
        } else if (st.state === "running") {
          stateEl.textContent = `Entrenando Ronda ${st.current_round}/${st.total_rounds}`;
          stateEl.className = "badge warn";
        } else {
          stateEl.textContent = "Iniciando Servidor";
          stateEl.className = "badge";
        }

        document.getElementById("badge-sec").textContent = st.use_encryption ? "Fernet AES-128 + HMAC: ACTIVO" : "Cifrado: DESACTIVADO";
        document.getElementById("badge-sec").className = st.use_encryption ? "badge ok" : "badge warn";
        document.getElementById("badge-fmt").textContent = "Formato: " + (st.preferred_format || "json").toUpperCase();

        document.getElementById("kpi-round").textContent = `${st.current_round} / ${st.total_rounds}`;
        const pct = st.total_rounds > 0 ? Math.min(100, (st.current_round / st.total_rounds) * 100) : 0;
        document.getElementById("round-progress").style.width = pct + "%";

        const last = st.history && st.history.length ? st.history[st.history.length - 1] : null;
        document.getElementById("kpi-mae").textContent = last ? last.mae.toFixed(4) : "--";
        document.getElementById("kpi-rmse").textContent = last ? last.rmse.toFixed(4) : "--";
        document.getElementById("kpi-version").textContent = "v" + st.model_version;
        document.getElementById("kpi-faults").textContent =
          `Fallos: ${st.fault_metrics.failure_events_detected || 0} | Duplicados: ${st.fault_metrics.duplicate_messages_discarded || 0}`;

        // Clientes
        const cGrid = document.getElementById("clients-grid");
        cGrid.innerHTML = "";
        (st.clients || []).forEach(c => {
          let dotClass = "";
          if (c.status === "completado" || c.status === "actualizado") dotClass = "active";
          else if (c.status === "entrenando") dotClass = "training";
          else if (c.status === "timeout") dotClass = "timeout";

          const div = document.createElement("div");
          div.className = "client-box";
          div.innerHTML = `
            <div class="client-head">
              <span class="client-name"><span class="dot ${dotClass}"></span>${c.client_id}</span>
              <span class="badge" style="font-size:0.72rem; padding:2px 8px;">${c.status}</span>
            </div>
            <div class="client-meta">
              <div><strong>Estación:</strong> ${c.season}</div>
              <div><strong>IP:</strong> ${c.ip || "--"} | <strong>Últ. ronda:</strong> ${c.last_round}</div>
              <div><strong>Muestras:</strong> ${c.last_samples || "--"} | <strong>Loss:</strong> ${c.last_loss !== null ? c.last_loss.toFixed(4) : "--"}</div>
            </div>
          `;
          cGrid.appendChild(div);
        });

        // Gráfica y tabla
        renderChart(st.history || []);
        const tbody = document.getElementById("history-body");
        tbody.innerHTML = "";
        (st.history || []).forEach(h => {
          const tr = document.createElement("tr");
          tr.innerHTML = `
            <td>Ronda ${h.round}</td>
            <td>${h.mae.toFixed(4)}</td>
            <td>${h.rmse.toFixed(4)}</td>
            <td>${h.participating_clients || 0}/${st.min_clients}</td>
            <td>${h.duration_sec !== undefined ? h.duration_sec.toFixed(2) + "s" : "--"}</td>
          `;
          tbody.appendChild(tr);
        });

        // Eventos recientes (formateando hora en zona horaria local del navegador)
        const evEl = document.getElementById("events-list");
        if (st.recent_events && st.recent_events.length) {
          evEl.innerHTML = st.recent_events.map(ev => {
            const cls = ev.level === "fail" ? "event-row fail" : "event-row";
            const localTime = ev.ts ? new Date(ev.ts * 1000).toLocaleTimeString([], { hour12: false }) : ev.time;
            return `<div class="${cls}">[${localTime}] <strong>${ev.type}</strong>: ${ev.message}</div>`;
          }).join("");
        }
      } catch (e) {
        console.error("Error consultando /api/status:", e);
      }
    }

    initSliders();
    loadPresets();
    refreshStatus();
    setInterval(refreshStatus, 1500);
  </script>
</body>
</html>
"""


class DashboardServer:
    """Servidor HTTP ligero en hilo separado que expone el panel web interactivo."""

    def __init__(self, federated_server: Any, host: str = "0.0.0.0", port: int = 8080):
        self.federated_server = federated_server
        self.host = host
        self.port = port
        self.httpd: Optional[ThreadingHTTPServer] = None
        self.thread: Optional[threading.Thread] = None
        self.presets = load_test_presets(federated_server.evaluator.test_path)
        self.rendered_html = DASHBOARD_HTML.replace(
            "__FEATURE_META_JSON__",
            json.dumps(FEATURE_META, ensure_ascii=False)
        ).encode("utf-8")

    def _build_handler(self):
        dashboard = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                # Silenciar logs HTTP verbosos en cada polling
                return

            def _send_json(self, payload: Dict[str, Any], code: int = 200):
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/" or self.path.startswith("/?"):
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(dashboard.rendered_html)))
                    self.end_headers()
                    self.wfile.write(dashboard.rendered_html)
                elif self.path == "/api/status":
                    self._send_json(dashboard.federated_server.get_dashboard_status())
                elif self.path == "/api/presets":
                    self._send_json({"presets": dashboard.presets})
                else:
                    self._send_json({"error": "Ruta no encontrada"}, code=404)

            def do_POST(self):
                if self.path == "/api/predict":
                    try:
                        length = int(self.headers.get("Content-Length", "0"))
                        raw = self.rfile.read(length)
                        body = json.loads(raw.decode("utf-8"))
                        features = body.get("features", {})
                        actual_co_z = body.get("actual_co_z")

                        pred_z, model_version, current_round = dashboard.federated_server.predict_air_quality(features)
                        aq = classify_air_quality(pred_z)

                        resp = {
                            "predicted_z": round(pred_z, 4),
                            "estimated_mg_m3": aq["estimated_mg_m3"],
                            "category": aq["category"],
                            "color": aq["color"],
                            "advice": aq["advice"],
                            "model_version": model_version,
                            "round": current_round,
                            "actual_co_z": actual_co_z,
                            "abs_error": round(abs(pred_z - float(actual_co_z)), 4) if actual_co_z is not None else None
                        }
                        self._send_json(resp)
                    except Exception as e:
                        self._send_json({"error": f"Error en predicción: {e}"}, code=400)
                else:
                    self._send_json({"error": "Ruta no encontrada"}, code=404)

        return Handler

    def start(self):
        if self.port <= 0:
            return
        self.httpd = ThreadingHTTPServer((self.host, self.port), self._build_handler())
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="WebDashboardThread", daemon=True)
        self.thread.start()
        logger.info(f"Panel Web interactivo disponible en http://{self.host}:{self.port} (local: http://localhost:{self.port})")

    def stop(self):
        if self.httpd:
            try:
                self.httpd.shutdown()
                self.httpd.server_close()
            except Exception:
                pass
            self.httpd = None
