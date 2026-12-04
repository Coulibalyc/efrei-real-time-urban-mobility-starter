"""Dashboard métier Streamlit — consomme uniquement l'API FastAPI.

Lancement local :  streamlit run frontend/app.py
"""
from __future__ import annotations

import folium
import pandas as pd
import plotly.express as px
import streamlit as st
from streamlit_folium import st_folium

from frontend.api_client import (BATTERY_COLORS, BATTERY_LABELS, APIError, battery_color,
                                 build_params, get, popup_html)

st.set_page_config(page_title="Urban Mobility Paris", page_icon="🛴", layout="wide")
st.title("🛴 Real-Time Urban Mobility Intelligence — Paris")

# ---------------------------------------------------------------- filtres
with st.sidebar:
    st.header("Filtres")
    critical_only = st.toggle("Uniquement batterie < 20 %", value=False)
    battery = st.slider("Batterie (%)", 0, 100, (0, 100), disabled=critical_only)
    min_range = st.slider("Autonomie minimale (km)", 0, 80, 0)
    availability = st.radio("Disponibilité", ["tous", "disponibles", "indisponibles"])
    try:
        types = ["tous"] + get("/api/vehicle-types")
    except APIError:
        types = ["tous"]
    vehicle_type = st.selectbox("Type de véhicule", types)
    hours = st.select_slider("Période de l'historique", [1, 3, 6, 12, 24, 72, 168], 24,
                             format_func=lambda h: f"{h} h")
    max_points = st.number_input("Points max. sur la carte", 100, 20000, 3000, step=500)
    st.divider()
    auto = st.toggle("Actualisation automatique (60 s)", value=False)
    if st.button("🔄 Actualiser maintenant"):
        st.rerun()

low, high = (0, 20) if critical_only else battery
params = build_params(low, high, min_range, None, availability, vehicle_type)


@st.fragment(run_every=60 if auto else None)
def render() -> None:
    try:
        kpis = get("/api/kpis", params)
        vehicles = get("/api/vehicles", {**params, "limit": int(max_points)})["items"]
        battery_dist = get("/api/stats/battery-distribution", params)
        range_dist = get("/api/stats/range-distribution", params)
        status = get("/api/stats/status", params)
        history = get("/api/history", {"hours": hours})
    except APIError as exc:
        st.error(f"API indisponible : {exc}")
        return

    st.caption(f"Dernière ingestion : **{kpis.get('last_ingestion') or 'aucune'}** "
               "— disponibilité estimée = ni désactivé ni réservé (règle simplifiée).")

    # ------------------------------------------------------------ KPI
    cols = st.columns(8)
    labels = [("Véhicules", "total"), ("Disponibles", "available"),
              ("Batterie moy. (%)", "avg_battery"), ("Critiques < 20 %", "critical"),
              ("Désactivés", "disabled"), ("Réservés", "reserved"),
              ("Autonomie moy. (km)", "avg_range_km")]
    for col, (label, key) in zip(cols, labels):
        value = kpis.get(key)
        col.metric(label, "n/d" if value is None else value)
    try:
        weather = get("/api/weather")
        cols[7].metric("Météo Paris", f"{weather.get('temperature_c')} °C",
                       f"{weather.get('precipitation_mm')} mm pluie", delta_color="off")
    except APIError:
        cols[7].metric("Météo Paris", "n/d")

    # ------------------------------------------------------------ carte
    st.subheader(f"Carte des véhicules ({len(vehicles)} affichés)")
    fmap = folium.Map(location=[48.8566, 2.3522], zoom_start=12, tiles="OpenStreetMap")  # tuiles OSM : sans clé API
    for v in vehicles:
        folium.CircleMarker(
            [v["lat"], v["lon"]], radius=4, weight=0, fill=True, fill_opacity=0.8,
            fill_color=battery_color(v.get("battery_level")),
            popup=folium.Popup(popup_html(v), max_width=260),
        ).add_to(fmap)
    st_folium(fmap, height=480, use_container_width=True, returned_objects=[])
    st.caption(" · ".join(f"<span style='color:{BATTERY_COLORS[k]}'>●</span> {v}"
                          for k, v in BATTERY_LABELS.items()), unsafe_allow_html=True)

    # ------------------------------------------------------------ graphiques
    c1, c2, c3 = st.columns(3)
    c1.plotly_chart(px.bar(pd.DataFrame(battery_dist), x="bucket", y="count",
                           title="Répartition des niveaux de batterie (%)"),
                    width="stretch")
    c2.plotly_chart(px.bar(pd.DataFrame(range_dist), x="bucket", y="count",
                           title="Distribution des autonomies (km)"),
                    width="stretch")
    c3.plotly_chart(px.pie(pd.DataFrame(status), names="status", values="count",
                           title="Répartition des statuts"), width="stretch")

    hist = pd.DataFrame(history)
    h1, h2 = st.columns(2)
    if hist.empty:
        h1.info("Pas encore d'historique : attendez quelques collectes.")
    else:
        hist["snapshot_ts"] = pd.to_datetime(hist["snapshot_ts"])
        h1.plotly_chart(px.line(hist, x="snapshot_ts", y="avg_battery", markers=True,
                                title="Évolution de la batterie moyenne (%)"),
                        width="stretch")
        h2.plotly_chart(px.line(hist, x="snapshot_ts", y="critical", markers=True,
                                title="Évolution du nombre de véhicules critiques"),
                        width="stretch")

    # ------------------------------------------------------------ tableau
    with st.expander("Liste des véhicules filtrés"):
        st.dataframe(pd.DataFrame(vehicles), width="stretch", hide_index=True)


render()
