"""Dashboard Streamlit — consomme uniquement l'API FastAPI (variable API_URL).

Lancement local : ``streamlit run frontend/app.py``
Ce fichier ne contient que de l'interface ; la logique testable est dans
``frontend/logic.py`` (d'où son exclusion de la couverture de code).
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import folium
import pandas as pd
import plotly.express as px
import streamlit as st
from folium.plugins import MarkerCluster
from streamlit_folium import st_folium

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from frontend.logic import (  # noqa: E402
    COLORS,
    LEVEL_LABELS,
    ApiError,
    battery_color,
    battery_level,
    build_query_params,
    fetch_json,
    history_params,
    vehicle_popup_html,
)

API_URL = os.environ.get("API_URL", "http://localhost:8000").rstrip("/")
MAX_MAP_POINTS = 2000
PARIS = (48.8566, 2.3522)

st.set_page_config(page_title="Urban Mobility – Paris", page_icon="🛴", layout="wide")


@st.cache_data(ttl=60, show_spinner=False)
def api_get(path: str, params: tuple = ()):
    return fetch_json(f"{API_URL}{path}", dict(params))


def get(path: str, params: dict | None = None):
    try:
        return api_get(path, tuple(sorted((params or {}).items())))
    except ApiError as exc:
        st.error(str(exc))
        return None


# ------------------------------------------------------------------ sidebar
st.sidebar.title("Filtres")
critical_only = st.sidebar.checkbox("Uniquement batterie < 20 %")
battery_range = st.sidebar.slider("Batterie (%)", 0, 100, (0, 100), disabled=critical_only)
min_range_km = st.sidebar.number_input("Autonomie minimale (km)", min_value=0.0, value=0.0, step=1.0)
availability_label = st.sidebar.radio("Disponibilité", ["Tous", "Disponibles", "Indisponibles"])
availability = {"Tous": None, "Disponibles": True, "Indisponibles": False}[availability_label]

all_vehicles = get("/vehicles", {"limit": 20000}) or []
types = sorted({v["vehicle_type"] for v in all_vehicles if v.get("vehicle_type")})
vehicle_type = st.sidebar.selectbox("Type de véhicule", ["Tous", *types])

today = datetime.now(timezone.utc).date()
period = st.sidebar.date_input("Période (historique)", (today - timedelta(days=1), today), max_value=today)

if st.sidebar.button("🔄 Rafraîchir", width="stretch"):
    st.cache_data.clear()
    st.rerun()
st.sidebar.caption("Les données sont mises en cache 60 s ; l'ETL tourne toutes les 10 min.")

filters = {
    "battery_range": battery_range,
    "min_range_km": min_range_km,
    "available": availability,
    "vehicle_type": vehicle_type,
    "critical_only": critical_only,
}
params = build_query_params(filters)

# ------------------------------------------------------------------- header
st.title("🛴 Real-Time Urban Mobility – Paris")
last = get("/ingestion/last")
if last and last.get("finished_at"):
    ts = pd.Timestamp(last["finished_at"]).tz_convert("Europe/Paris")
    st.caption(f"Dernière ingestion : **{ts:%d/%m/%Y %H:%M:%S}** (heure de Paris) — "
               f"{last.get('vehicle_count', '?')} véhicules")
else:
    st.caption("Dernière ingestion : aucune pour le moment")

weather = get("/weather/current")
if weather:
    st.caption(f"Météo : {weather.get('temperature_c')} °C · humidité {weather.get('humidity_pct')} % · "
               f"précipitations {weather.get('precipitation_mm')} mm · vent {weather.get('wind_kmh')} km/h")

# --------------------------------------------------------------------- KPIs
kpis = get("/kpis", params) or {}
cols = st.columns(7)
labels = [
    ("Véhicules", "total", ""),
    ("Disponibles*", "available", ""),
    ("Batterie moy.", "avg_battery_pct", " %"),
    ("Critiques (<20 %)", "critical", ""),
    ("Désactivés", "disabled", ""),
    ("Réservés", "reserved", ""),
    ("Autonomie moy.", "avg_range_km", " km"),
]
for col, (label, key, unit) in zip(cols, labels):
    value = kpis.get(key)
    col.metric(label, "–" if value is None else f"{value}{unit}")
st.caption("*Disponibilité estimée : véhicule ni désactivé ni réservé. Ce n'est pas une garantie commerciale.")

vehicles = get("/vehicles", {**params, "limit": 20000}) or []
df = pd.DataFrame(vehicles)
if not df.empty:
    df["battery_level"] = df["battery_pct"].map(battery_level)
    df["niveau"] = df["battery_level"].map(LEVEL_LABELS)

# ------------------------------------------------------------------- charts
color_map = {LEVEL_LABELS[k]: v for k, v in COLORS.items()}
c1, c2 = st.columns(2)
with c1:
    st.subheader("Répartition des niveaux de batterie")
    if df.empty:
        st.info("Aucun véhicule pour ces filtres.")
    else:
        fig = px.histogram(df, x="battery_pct", color="niveau", nbins=20,
                           color_discrete_map=color_map, labels={"battery_pct": "Batterie (%)"})
        st.plotly_chart(fig, width="stretch")
with c2:
    st.subheader("Distribution des autonomies")
    if df.empty or df["range_km"].isna().all():
        st.info("Pas de données d'autonomie.")
    else:
        fig = px.histogram(df, x="range_km", nbins=20, labels={"range_km": "Autonomie (km)"})
        st.plotly_chart(fig, width="stretch")

history = get("/history/fleet", history_params(period)) or {}
hist = pd.DataFrame(history.get("points", []))
c3, c4, c5 = st.columns(3)
with c3:
    st.subheader("Évolution de la batterie moyenne")
    if hist.empty:
        st.info("Pas encore d'historique sur la période.")
    else:
        st.plotly_chart(px.line(hist, x="snapshot_ts", y="avg_battery",
                                labels={"snapshot_ts": "", "avg_battery": "Batterie moyenne (%)"}),
                        width="stretch")
with c4:
    st.subheader("Évolution des véhicules critiques")
    if hist.empty:
        st.info("Pas encore d'historique sur la période.")
    else:
        fig = px.line(hist, x="snapshot_ts", y="critical",
                      labels={"snapshot_ts": "", "critical": "Véhicules < 20 %"})
        fig.update_traces(line_color=COLORS["critical"])
        st.plotly_chart(fig, width="stretch")
with c5:
    st.subheader("Répartition des statuts")
    status = get("/stats/status")
    if status:
        pie = pd.DataFrame({"statut": ["Disponible", "Désactivé", "Réservé"],
                            "nombre": [status["available"], status["disabled"], status["reserved"]]})
        st.plotly_chart(px.pie(pie, names="statut", values="nombre"), width="stretch")

# ---------------------------------------------------------------------- map
st.subheader("Carte des véhicules")
if df.empty:
    st.info("Aucun véhicule à afficher.")
else:
    shown = df.head(MAX_MAP_POINTS)
    if len(df) > MAX_MAP_POINTS:
        st.caption(f"Affichage limité aux {MAX_MAP_POINTS} premiers véhicules sur {len(df)}.")
    fmap = folium.Map(location=PARIS, zoom_start=12, tiles="OpenStreetMap")
    cluster = MarkerCluster().add_to(fmap)
    for vehicle in shown.to_dict("records"):
        folium.CircleMarker(
            location=(vehicle["lat"], vehicle["lon"]),
            radius=6,
            color=battery_color(vehicle.get("battery_pct")),
            fill=True,
            fill_opacity=0.85,
            popup=folium.Popup(vehicle_popup_html(vehicle), max_width=260),
        ).add_to(cluster)
    st_folium(fmap, height=550, use_container_width=True, returned_objects=[])

    with st.expander("Tableau des véhicules"):
        st.dataframe(df.drop(columns=["niveau"]), width="stretch", hide_index=True)
