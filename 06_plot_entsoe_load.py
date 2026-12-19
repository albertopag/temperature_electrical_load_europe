# -*- coding: utf-8 -*-
"""
06 — Grafico load con massimi annuali per paese (Unificato 06 + 06b).

Legge i parquet salvati da 04_req_entsoe_load.py:
    entsoe_load/load_{country}_*.parquet

Supporta:
  - Unita' configurabile in GW o MW tramite config.yaml
  - Zoom annuale opzionale tramite x_range / y_range per paese
  - Esportazione massimi in CSV (maxima_country.csv) e opzionalmente in Excel (load_maxima.xlsx)
  - Parametri visivi, font, colori e timezones da config.yaml
  - Export PNG 300 DPI orario e picco giornaliero per pubblicazioni (anno 2025)
  - Mappa Folium Europa: classificazione picco estivo vs invernale
"""

import os
import json
import argparse
import calendar
import urllib.request
from glob import glob
from pathlib import Path
import yaml

import numpy as np
import pandas as pd
from scipy.stats import linregress
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import matplotlib.colors as mcolors
import matplotlib.patches as mpatches
import matplotlib.patheffects as pe
from matplotlib.collections import PatchCollection
from folium.features import DivIcon
import folium
from branca.colormap import LinearColormap

from bokeh.plotting import figure, save, output_file
from bokeh.layouts import row, column
from bokeh.models import (ColumnDataSource, Span, HoverTool, Div, Range1d,
                          PanTool, WheelZoomTool, BoxZoomTool, ResetTool, SaveTool,
                          DataTable, TableColumn, DateFormatter, NumberFormatter,
                          ColorBar, BasicTicker)
from bokeh.transform import linear_cmap

from plot_common import apply_figure_style, get_table_stylesheet

# ------------------------------ config ----------------------------------
with open("config.yaml", "r", encoding="utf-8") as f:
    cfg = yaml.safe_load(f)

# Proxy setup if enabled
proxy_cfg = cfg.get("proxy", {})
if proxy_cfg.get("enabled", False):
    for proto in ("http", "https"):
        val = proxy_cfg.get(proto)
        if val:
            os.environ[f"{proto}_proxy"] = val
            os.environ[f"{proto.upper()}_PROXY"] = val

COUNTRIES      = cfg["countries"]["default"]
LOAD_DIR       = Path(cfg["paths"]["entsoe_load"])
LOAD_GLOB      = "load_{country}_*.parquet"

# Cartella principale: output_load se definita in config.yaml, altrimenti output_reports
BASE_OUT_DIR   = Path(cfg["paths"].get("output_load", cfg["paths"].get("output_reports", "entsoe_load_out")))
HTML_DIR       = BASE_OUT_DIR / "html"
PNG_H_DIR      = BASE_OUT_DIR / "png_hourly_2025"
PNG_D_DIR      = BASE_OUT_DIR / "png_daily_2025"
RATIO_PNG_DIR  = BASE_OUT_DIR / "png_ratio_trends"
MAPS_DIR       = BASE_OUT_DIR / "maps"
TABLES_DIR     = BASE_OUT_DIR / "tables"

TZ_MODE        = "local"
RESAMPLE_LINE  = cfg["load_plot"].get("resample", "h")
PEAK_ON_NATIVE = cfg["load_plot"].get("peak_on_native", True)
UNIT           = cfg["load_plot"].get("unit", "GW").upper()  # "GW" oppure "MW"
SCALE_DIVISOR  = 1000.0 if UNIT == "GW" else 1.0
PLOT_INDIVIDUAL= cfg.get("load_plot", {}).get("plot_individual", True)

X_RANGE        = cfg["load_plot"].get("x_range", {})
Y_RANGE        = cfg["load_plot"].get("y_range", {})
TZ             = cfg["countries"]["timezones"]
NOMI           = cfg["countries"].get("names", {})
GEOJSON_URL    = cfg.get("correlation", {}).get("geojson_url", "https://raw.githubusercontent.com/leakyMirror/map-of-europe/master/GeoJSON/europe.geojson")
GEOJSON_FILE   = MAPS_DIR / cfg.get("correlation", {}).get("geojson_file", "europe.geojson")
PERIODS        = cfg.get("correlation", {}).get("periods", {"2015-2019": [2015, 2019], "2021-2026": [2021, 2026]})
P_KEYS         = list(PERIODS.keys())
P1_LABEL       = P_KEYS[0] if len(P_KEYS) > 0 else "2015-2019"
P2_LABEL       = P_KEYS[1] if len(P_KEYS) > 1 else P1_LABEL
P1_SPAN        = PERIODS.get(P1_LABEL, [2015, 2019])
P2_SPAN        = PERIODS.get(P2_LABEL, [2021, 2026])

# ------------------------------ visuals ---------------------------------
TABLE_ROW_H = cfg.get("visuals", {}).get("dimensions", {}).get("table_row_height", 30)
FS_CAPTION  = cfg.get("visuals", {}).get("fonts", {}).get("caption", "15px")

CENTROID_OVERRIDES = {
    "HR": (45.5, 16.3),
    "GR": (39.3, 21.9),
    "CO": (42.15, 9.1),
}


def split_corsica_from_france(geo_data):
    """
    Separa i poligoni della Corsica dalla feature della Francia (FR)
    creando una feature GeoJSON dedicata con ISO2='CO'.
    """
    fr_feat = None
    for feat in geo_data.get("features", []):
        props = feat.get("properties", {})
        iso2 = props.get("ISO2") or props.get("ISO_A2") or feat.get("id")
        if iso2 == "FR":
            fr_feat = feat
            break

    if fr_feat is None or fr_feat.get("geometry", {}).get("type") != "MultiPolygon":
        return geo_data

    mainland_polys = []
    corsica_polys = []
    for poly in fr_feat["geometry"]["coordinates"]:
        pts = np.array(poly[0])
        min_lon, min_lat = pts[:, 0].min(), pts[:, 1].min()
        max_lon, max_lat = pts[:, 0].max(), pts[:, 1].max()
        if 8.4 <= min_lon and max_lon <= 9.7 and 41.2 <= min_lat and max_lat <= 43.2:
            corsica_polys.append(poly)
        else:
            mainland_polys.append(poly)

    if not corsica_polys:
        return geo_data

    fr_feat["geometry"]["coordinates"] = mainland_polys
    co_feat = {
        "type": "Feature",
        "properties": {"ISO2": "CO", "ISO3": "COR", "NAME": "Corsica", "FIPS": "CO"},
        "geometry": {"type": "MultiPolygon", "coordinates": corsica_polys}
    }
    geo_data["features"].append(co_feat)
    return geo_data

def get_feature_centroid(feature):
    """Calcola il centroide (lat, lon) del poligono principale della feature GeoJSON."""
    geom = feature.get("geometry", {})
    gtype = geom.get("type")
    coords = geom.get("coordinates", [])

    polys = []
    if gtype == "Polygon" and coords:
        polys = [coords[0]]
    elif gtype == "MultiPolygon" and coords:
        polys = [p[0] for p in coords if p]

    if not polys:
        return None

    best_area = -1.0
    best_centroid = None
    for poly in polys:
        pts = np.array(poly)
        if len(pts) < 3:
            continue
        x = pts[:, 0]  # lon
        y = pts[:, 1]  # lat
        cross = x[:-1] * y[1:] - x[1:] * y[:-1]
        a_signed = 0.5 * np.sum(cross)
        area = np.abs(a_signed)
        if area > best_area:
            best_area = area
            cx = np.sum((x[:-1] + x[1:]) * cross) / (6.0 * a_signed) if area > 1e-9 else np.mean(x)
            cy = np.sum((y[:-1] + y[1:]) * cross) / (6.0 * a_signed) if area > 1e-9 else np.mean(y)
            best_centroid = (float(cy), float(cx))
    return best_centroid



def clean_load_series(s, country=""):
    """
    Rileva e corregge automaticamente valori anomali e spike isolati di telemetria:
      1. Rimuove valori non fisici (carico <= 0).
      2. Riconosce spike isolati (1-2 timestep) che saltano e ricadono bruscamente (>25%).
      3. Rileva anomalie statistiche locali rispetto alla rolling median (Hampel filter).
      4. Sostituisce i punti corrotti tramite interpolazione temporale continua.
    """
    if s is None or s.empty:
        return s

    s = s[s > 0].copy()

    prev_s = s.shift(1)
    next_s = s.shift(-1)
    # Spike isolato su singolo timestamp (brusco salto e ritorno immediato)
    isolated_spike = (s > 1.25 * prev_s) & (s > 1.25 * next_s) & (prev_s > 0) & (next_s > 0)

    # Spike su 2 timestamp consecutivi
    prev2_s = s.shift(2)
    next2_s = s.shift(-2)
    pair_spike = (s > 1.25 * prev_s) & (next_s > 1.25 * next2_s) & (s > 1.20 * next2_s)

    # Rolling median a 25 periodi centrata (~24h per dati orari, ~6h per 15-min)
    roll_med = s.rolling(25, center=True, min_periods=5).median()
    roll_mad = (s - roll_med).abs().rolling(25, center=True, min_periods=5).median()
    stat_anomaly = (s > roll_med * 1.30) & ((s - roll_med) > 4 * roll_mad.clip(lower=0.2))

    outliers = isolated_spike | pair_spike | stat_anomaly
    if outliers.any():
        n_out = int(outliers.sum())
        max_val = float(s[outliers].max())
        print(f"[{country}] Rilevati e corretti {n_out} spike/anomalie di telemetria (picco anomalo filtrato: {max_val:.2f} {UNIT}).")
        s.loc[outliers] = float("nan")
        s = s.interpolate(method="time").bfill().ffill()

    return s


def read_load(country):
    """
    Carica la serie temporale, scala all'unita' (GW o MW) e converte
    esplicitamente al fuso orario locale effettivo del paese.
    """
    hits = sorted(glob(str(LOAD_DIR / LOAD_GLOB.format(country=country))))
    if not hits:
        return None
    df = pd.read_parquet(hits[-1])
    s = df["Actual Load"] if "Actual Load" in df.columns else df.iloc[:, 0]
    s = pd.to_numeric(s, errors="coerce").dropna()
    s.index = pd.to_datetime(s.index)

    tz_country = TZ.get(country, "Europe/Brussels")
    if s.index.tz is None:
        # I dati grezzi ENTSO-E sono espressi in tempo UTC
        s.index = s.index.tz_localize("UTC")
    if TZ_MODE == "utc":
        s.index = s.index.tz_convert("UTC")
    else:
        s.index = s.index.tz_convert(tz_country)
    s.index = s.index.tz_localize(None)
    if s.index.has_duplicates:
        s = s.groupby(s.index).mean()
    s = s / SCALE_DIVISOR
    s = clean_load_series(s.sort_index().rename("load"), country=country)
    return s


def extract_validated_peak(group):
    """
    Estrae il valore e timestamp di picco validato per una serie/sottoinsieme temporale.
    Effettua una verifica di continuita': se il valore massimo assoluto e' isolato
    (non supportato dalla media dei timesteps adiacenti), controlla il candidato successivo.
    """
    if group is None or group.empty:
        return None, None

    group = group.sort_index()
    sorted_grp = group.sort_values(ascending=False)
    best_ts = sorted_grp.index[0]
    best_val = sorted_grp.iloc[0]

    for candidate_ts, candidate_val in sorted_grp.items():
        loc = group.index.get_loc(candidate_ts)
        if not isinstance(loc, int):
            loc = loc.start if isinstance(loc, slice) else int(loc[0])
        nbr_vals = []
        if loc > 0:
            nbr_vals.append(group.iloc[loc - 1])
        if loc < len(group) - 1:
            nbr_vals.append(group.iloc[loc + 1])

        if nbr_vals:
            avg_nbr = sum(nbr_vals) / len(nbr_vals)
            if candidate_val > 1.30 * avg_nbr and (candidate_val - avg_nbr) > 1.0:
                continue  # picco isolato non supportato, prova il successivo

        best_ts = candidate_ts
        best_val = candidate_val
        break

    return best_ts, best_val


def yearly_maxima(s):
    """Calcola i massimi annuali validati: timestamp, valore, anno, ora."""
    records = []
    for yr, group in s.groupby(s.index.year):
        best_ts, best_val = extract_validated_peak(group)
        if best_ts is None:
            continue

        records.append({
            "when": best_ts,
            "load": best_val,
            "year": yr,
            "hour": best_ts.hour
        })
    return pd.DataFrame(records)


def compute_winter_summer_ratios(s_native, country):
    """
    Calcola per ciascun anno il picco invernale (mesi 12, 1, 2, 3) e il picco estivo (mesi 6, 7, 8, 9).
    Utilizza direttamente i picchi validati estratti tramite la logica di continuita' di yearly_maxima.
    Restituisce i massimi stagionali validati e il relativo rapporto Winter/Summer.
    """
    if s_native is None or s_native.empty:
        return []

    s_hourly = s_native.resample("h").mean().dropna()

    records = []
    for yr, grp in s_native.groupby(s_native.index.year):
        w_sub = grp[grp.index.month.isin([1, 2])]
        s_sub = grp[grp.index.month.isin([7, 8])]

        # Richiede almeno 500 campioni per stagione per considerare l'anno rappresentativo
        if len(w_sub) < 500 or len(s_sub) < 500:
            continue

        _, w_peak = extract_validated_peak(w_sub)
        _, s_peak = extract_validated_peak(s_sub)

        if w_peak is None or s_peak is None:
            continue

        ratio_peak = float(w_peak / s_peak) if s_peak > 0 else np.nan

        grp_h = s_hourly[s_hourly.index.year == yr]
        yearly_energy = round(float(grp_h.sum()), 2) if not grp_h.empty else np.nan
        yearly_mean_load = round(float(grp_h.mean()), 2) if not grp_h.empty else np.nan

        records.append({
            "country": country,
            "year": int(yr),
            "winter_max": round(float(w_peak), 2),
            "winter_peak": round(float(w_peak), 2),
            "winter_q9995": round(float(w_peak), 2),
            "summer_max": round(float(s_peak), 2),
            "summer_peak": round(float(s_peak), 2),
            "summer_q9995": round(float(s_peak), 2),
            "ratio_max": round(ratio_peak, 4),
            "ratio_peak": round(ratio_peak, 4),
            "ratio_q9995": round(ratio_peak, 4),
            "yearly_energy": yearly_energy,
            "yearly_mean_load": yearly_mean_load,
        })
    return records


def compute_energy_load_evolution(df_ratios):
    """
    Computes the period-averaged yearly energy and mean load for each country
    across periods P1 and P2, including their ratios (P2/P1) and percentage changes.
    """
    records = []
    for country, grp in df_ratios.groupby("country"):
        grp_valid = grp.dropna(subset=["yearly_energy", "yearly_mean_load"])
        if grp_valid.empty:
            continue

        p1_grp = grp_valid[(grp_valid["year"] >= P1_SPAN[0]) & (grp_valid["year"] <= P1_SPAN[1])]
        p2_grp = grp_valid[(grp_valid["year"] >= P2_SPAN[0]) & (grp_valid["year"] <= P2_SPAN[1])]

        if p1_grp.empty or p2_grp.empty:
            continue

        e_p1 = float(p1_grp["yearly_energy"].mean())
        e_p2 = float(p2_grp["yearly_energy"].mean())
        e_ratio = float(e_p2 / e_p1) if e_p1 > 0 else np.nan
        e_pct = float(((e_p2 - e_p1) / e_p1) * 100.0) if e_p1 > 0 else np.nan

        l_p1 = float(p1_grp["yearly_mean_load"].mean())
        l_p2 = float(p2_grp["yearly_mean_load"].mean())
        l_ratio = float(l_p2 / l_p1) if l_p1 > 0 else np.nan
        l_pct = float(((l_p2 - l_p1) / l_p1) * 100.0) if l_p1 > 0 else np.nan

        records.append({
            "country": country,
            "name": NOMI.get(country, country),
            f"energy_mean_{P1_LABEL}": round(e_p1, 2),
            f"energy_mean_{P2_LABEL}": round(e_p2, 2),
            "energy_ratio_p2_p1": round(e_ratio, 4),
            "energy_pct_change": round(e_pct, 2),
            f"mean_load_{P1_LABEL}": round(l_p1, 2),
            f"mean_load_{P2_LABEL}": round(l_p2, 2),
            "mean_load_ratio_p2_p1": round(l_ratio, 4),
            "mean_load_pct_change": round(l_pct, 2),
            f"n_years_{P1_LABEL}": len(p1_grp),
            f"n_years_{P2_LABEL}": len(p2_grp),
        })

    df_evo = pd.DataFrame(records)
    return df_evo.sort_values("energy_pct_change", ascending=False) if not df_evo.empty else df_evo


def compute_ratio_trends(df_ratios):
    """Calcola la tendenza temporale lineare del rapporto Winter/Summer peak per ogni paese."""
    trend_records = []
    ratio_col = "ratio_peak" if "ratio_peak" in df_ratios.columns else "ratio_q9995"
    w_col = "winter_peak" if "winter_peak" in df_ratios.columns else "winter_max"
    s_col = "summer_peak" if "summer_peak" in df_ratios.columns else "summer_max"
    for country, grp in df_ratios.groupby("country"):
        grp = grp.sort_values("year").dropna(subset=[ratio_col])
        if len(grp) < 3:
            continue
        res = linregress(grp["year"], grp[ratio_col])

        # Medie per periodo strutturale da config.yaml (es. 2015-2019 vs 2021-2026) per attenuare anomalie meteo
        p1_grp = grp[(grp["year"] >= P1_SPAN[0]) & (grp["year"] <= P1_SPAN[1])]
        p2_grp = grp[(grp["year"] >= P2_SPAN[0]) & (grp["year"] <= P2_SPAN[1])]

        p1 = p1_grp[ratio_col]
        p2 = p2_grp[ratio_col]

        ratio_p1 = float(p1.mean()) if not p1.empty else float(grp.iloc[:2][ratio_col].mean())
        ratio_p2 = float(p2.mean()) if not p2.empty else float(grp.iloc[-2:][ratio_col].mean())
        pct_change = ((ratio_p2 - ratio_p1) / ratio_p1) * 100.0 if ratio_p1 > 0 else 0.0

        # Calcolo in parallelo dei picchi medi invernali ed estivi nei due periodi
        w_p1 = float(p1_grp[w_col].mean()) if not p1_grp.empty else float(grp.iloc[:2][w_col].mean())
        w_p2 = float(p2_grp[w_col].mean()) if not p2_grp.empty else float(grp.iloc[-2:][w_col].mean())
        w_pct = ((w_p2 - w_p1) / w_p1) * 100.0 if w_p1 > 0 else 0.0

        s_p1 = float(p1_grp[s_col].mean()) if not p1_grp.empty else float(grp.iloc[:2][s_col].mean())
        s_p2 = float(p2_grp[s_col].mean()) if not p2_grp.empty else float(grp.iloc[-2:][s_col].mean())
        s_pct = ((s_p2 - s_p1) / s_p1) * 100.0 if s_p1 > 0 else 0.0

        trend_records.append({
            "country": country,
            "name": NOMI.get(country, country),
            "slope_per_year": round(float(res.slope), 4),
            "intercept": round(float(res.intercept), 4),
            "r2": round(float(res.rvalue**2), 3),
            "p_value": round(float(res.pvalue), 4),
            "ratio_p1": round(ratio_p1, 3),
            "ratio_p2": round(ratio_p2, 3),
            "base_ratio": round(ratio_p1, 3),
            "recent_ratio": round(ratio_p2, 3),
            "pct_change": round(float(pct_change), 2),
            "winter_p1": round(w_p1, 2),
            "winter_p2": round(w_p2, 2),
            "winter_pct_change": round(float(w_pct), 2),
            "winter_ratio_p2_p1": round(float(w_p2 / w_p1), 3) if w_p1 > 0 else 1.0,
            "summer_p1": round(s_p1, 2),
            "summer_p2": round(s_p2, 2),
            "summer_pct_change": round(float(s_pct), 2),
            "summer_ratio_p2_p1": round(float(s_p2 / s_p1), 3) if s_p1 > 0 else 1.0,
            "n_years": len(grp)
        })
    df_trends = pd.DataFrame(trend_records)
    return df_trends.sort_values("slope_per_year", ascending=True) if not df_trends.empty else df_trends


def build_daily_peak_heatmap(country, native, plot_chart=True):
    """Costruisce la matrice mese/ora dei picchi giornalieri e opzionalmente il relativo grafico heatmap."""
    if native is None or native.empty:
        return None

    # 0. Filtra i dati sugli anni della seconda finestra configurata (es. 2021-2026)
    native = native[(native.index.year >= P2_SPAN[0]) & (native.index.year <= P2_SPAN[1])]
    if native.empty:
        return None

    # 1. Individua per ciascun giorno l'istante esatto del massimo carico
    daily_peak_ts = native.groupby(native.index.date).idxmax()
    peak_times = pd.to_datetime(daily_peak_ts.values)
    df_peaks = pd.DataFrame({
        "month": peak_times.month,
        "hour": peak_times.hour,
    })

    # 2. Pivot: conteggio occorrenze per combinazione (mese, ora)
    pivot = df_peaks.groupby(["month", "hour"]).size().unstack(fill_value=0)
    pivot = pivot.reindex(index=range(1, 13), columns=range(24), fill_value=0)

    # 3. Esportazione CSV della matrice mese x ora
    matrix_csv = TABLES_DIR / f"peak_hours_matrix_{country}.csv"
    pivot_export = pivot.copy()
    pivot_export.index = [calendar.month_name[m] for m in pivot_export.index]
    pivot_export.columns = [f"{h:02d}h" for h in pivot_export.columns]
    pivot_export.to_csv(matrix_csv)
    print(f"Scritto {matrix_csv}")

    if not plot_chart:
        return pivot

    # 4. Preparazione ColumnDataSource per Bokeh
    months = [calendar.month_abbr[m] for m in range(1, 13)]
    hours = [f"{h:02d}h" for h in range(24)]

    # Palette progressiva: Blu -> Ciano -> Verde -> Giallo -> Arancio -> Rosso (senza passare dal bianco)
    BLUE_TO_RED = [
        "#1d3557",  # Blu scuro (occorrenza = 1)
        "#2a6f97",  # Blu medio
        "#028090",  # Ciano petrolio
        "#00a896",  # Verde acqua
        "#43aa8b",  # Verde
        "#90be6d",  # Verde chiaro
        "#f9c74f",  # Giallo
        "#f8961e",  # Arancione chiaro
        "#f3722c",  # Arancione
        "#e63946",  # Rosso corallo
        "#b7094c",  # Rosso profondo
    ]

    MIN_OCCURRENCE = 5
    max_count = int(pivot.values.max())
    # low=5: qualsiasi valore < 5 assume low_color bianco/trasparente
    cmap = linear_cmap("count", BLUE_TO_RED, low=MIN_OCCURRENCE, high=max(max_count, MIN_OCCURRENCE),
                       low_color="#ffffff", nan_color="#ffffff")

    data = {
        "month": [], "hour": [], "count": [],
        "display_val": [], "alpha": [], "tooltip_val": [], "text_color": [],
    }
    for m in range(1, 13):
        m_label = calendar.month_abbr[m]
        for h in range(24):
            c = int(pivot.loc[m, h])
            data["month"].append(m_label)
            data["hour"].append(f"{h:02d}h")
            data["count"].append(c)
            if c >= MIN_OCCURRENCE:
                data["display_val"].append(str(c))
                data["alpha"].append(0.92)
                data["tooltip_val"].append(f"{c} days")
                rel = (c - MIN_OCCURRENCE) / max(max_count - MIN_OCCURRENCE, 1)
                data["text_color"].append("#111111" if 0.35 <= rel <= 0.70 else "#ffffff")
            else:
                data["display_val"].append("")
                data["alpha"].append(0.0)
                data["tooltip_val"].append(f"{c} days (< {MIN_OCCURRENCE})")
                data["text_color"].append("#ffffff")

    src = ColumnDataSource(data)

    p = figure(title=f"{NOMI.get(country, country)} — Daily Peak Load Frequency ({P2_LABEL}, Month vs Hour, {TZ_MODE})",
               x_range=hours, y_range=list(reversed(months)),
               x_axis_location="above", width=950, height=450,
               tools="hover,save,reset")

    p.rect(x="hour", y="month", width=1, height=1, source=src,
           fill_color=cmap, fill_alpha="alpha", line_color="#e5e5e5", line_width=1)

    p.text(x="hour", y="month", text="display_val", source=src,
           text_align="center", text_baseline="middle",
           text_font_size="9pt", text_color="text_color")

    p.hover.tooltips = [("Month", "@month"), ("Hour", "@hour"), ("Peak Occurrences", "@tooltip_val")]
    p.grid.grid_line_color = None
    apply_figure_style(p, cfg)

    color_bar = ColorBar(color_mapper=cmap["transform"], ticker=BasicTicker(desired_num_ticks=6),
                         title=f"Days (≥{MIN_OCCURRENCE})", width=14, location=(0, 0))
    p.add_layout(color_bar, "right")

    out_html = HTML_DIR / f"load_daily_peak_heatmap_{country}.html"
    output_file(out_html, title=f"{country} — Month vs Peak Hour")
    save(p)
    print(f"Scritto {out_html}")
    return pivot


def build_html(country, plot_chart=True):
    native = read_load(country)
    if native is None or native.empty:
        print(f"[{country}] nessun file load in {LOAD_DIR}, salto.")
        return None

    # Matrice e heatmap picchi giornalieri
    build_daily_peak_heatmap(country, native, plot_chart=plot_chart)

    maxima = yearly_maxima(native if PEAK_ON_NATIVE else native)
    line_s = native.resample(RESAMPLE_LINE).mean() if RESAMPLE_LINE else native

    if not plot_chart:
        return maxima, native

    src = ColumnDataSource(dict(t=line_s.index, load=line_s.values))

    xpan, xwheel = PanTool(dimensions="width"), WheelZoomTool(dimensions="width")
    box = BoxZoomTool()
    hover = HoverTool(tooltips=[("Timestamp", "@t{%F %H:%M}"), (f"Load ({UNIT})", f"@load{{0,0.0}} {UNIT}")],
                      formatters={"@t": "datetime"}, mode="vline")
    p = figure(x_axis_type="datetime", width=900, height=400,
               tools=[xpan, xwheel, box, ResetTool(), SaveTool(), hover],
               title=f"{NOMI.get(country, country)} — Electricity Load [{UNIT}] ({TZ_MODE})")
    line_color = cfg.get("visuals", {}).get("colors", {}).get("primary_line", "#2166ac")
    line = p.line("t", "load", source=src, line_width=1, color=line_color)
    hover.renderers = [line]
    p.toolbar.active_drag = xpan
    p.toolbar.active_scroll = xwheel
    p.yaxis.axis_label = f"Load ({UNIT})"
    p.xaxis.axis_label = "Time"
    apply_figure_style(p, cfg)

    # Zoom opzionale per paese
    xr = X_RANGE.get(country)
    if xr:
        x0 = pd.Timestamp(xr[0]).to_pydatetime()
        x1 = pd.Timestamp(xr[1]).to_pydatetime()
        p.x_range = Range1d(start=x0, end=x1)
    yr = Y_RANGE.get(country)
    if yr:
        p.y_range = Range1d(start=yr[0], end=yr[1])

    # Linee verticali sui massimi
    peak_span_color = cfg.get("visuals", {}).get("colors", {}).get("peak_span", "#b2182b")
    for _, r in maxima.iterrows():
        p.add_layout(Span(location=r["when"].value / 1e6, dimension="height",
                          line_color=peak_span_color, line_dash="dashed", line_width=1))

    msrc = ColumnDataSource(maxima)
    cols = [
        TableColumn(field="year", title="Year"),
        TableColumn(field="when", title="Date",
                    formatter=DateFormatter(format="%Y-%m-%d %H:%M")),
        TableColumn(field="hour", title="Hour"),
        TableColumn(field="load", title=f"Peak ({UNIT})",
                    formatter=NumberFormatter(format="0,0.0")),
    ]
    tbl = DataTable(source=msrc, columns=cols, width=380, height=400,
                    index_position=None, row_height=TABLE_ROW_H,
                    stylesheets=[get_table_stylesheet(cfg)])

    head = Div(text=f"<b>{NOMI.get(country, country)}</b> — Annual peak load. "
                    f"Hour = {'local' if TZ_MODE=='local' else 'UTC'} wall-clock hour of peak.",
               styles={"font-size": FS_CAPTION})
    out_html = HTML_DIR / f"load_maxima_{country}.html"
    output_file(out_html, title=f"{country} — Load & Peaks")
    save(column(head, row(p, tbl)))
    print(f"Scritto {out_html}  ({len(maxima)} anni, picco max {maxima['load'].max():.1f} {UNIT})")
    return maxima, native


def export_publication_png(country, s_native, year=2025):
    """
    Genera due PNG puliti e compatti a 300 DPI per la pubblicazione (griglia 2x3):
      1. Profilo orario con zoom 2025
      2. Profilo del picco giornaliero (daily peak) con zoom 2025
    """
    if s_native is None or s_native.empty:
        return

    mask_2025 = (s_native.index.year == year)
    s_2025 = s_native[mask_2025]
    if s_2025.empty:
        return

    c_name = NOMI.get(country, country)

    # --- 1. Hourly Zoom 2025 ---
    fig, ax = plt.subplots(figsize=(4.8, 3.2), dpi=300)
    ax.plot(s_2025.index, s_2025.values, color="#1f78b4", linewidth=0.75)
    max_idx = s_2025.idxmax()
    max_val = s_2025.max()
    ax.scatter([max_idx], [max_val], color="#e31a1c", s=18, zorder=5)
    ax.set_title(f"{c_name} — {year} Load", fontsize=10, fontweight="bold", pad=6)
    ax.set_ylabel(f"Load ({UNIT})", fontsize=8)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b"))
    ax.tick_params(labelsize=7.5)
    ax.grid(True, linestyle="--", alpha=0.45, linewidth=0.6)
    ax.text(0.97, 0.93, f"Peak: {max_val:.1f} {UNIT}", transform=ax.transAxes,
            fontsize=7.5, ha="right", va="top",
            bbox=dict(boxstyle="round,pad=0.25", fc="white", alpha=0.85, ec="#cccccc"))
    fig.tight_layout()
    out_png_h = PNG_H_DIR / f"{country}_load_{year}_hourly.png"
    fig.savefig(out_png_h)
    plt.close(fig)

    # --- 2. Daily Peak Zoom 2025 ---
    s_daily_peak = s_2025.resample("D").max()
    fig, ax = plt.subplots(figsize=(4.8, 3.2), dpi=300)
    ax.plot(s_daily_peak.index, s_daily_peak.values, color="#2b8cbe", linewidth=1.1)
    d_max_idx = s_daily_peak.idxmax()
    d_max_val = s_daily_peak.max()
    ax.scatter([d_max_idx], [d_max_val], color="#e31a1c", s=18, zorder=5)
    ax.set_title(f"{c_name} — {year} Daily Peak Load", fontsize=10, fontweight="bold", pad=6)
    ax.set_ylabel(f"Peak ({UNIT})", fontsize=8)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b"))
    ax.tick_params(labelsize=7.5)
    ax.grid(True, linestyle="--", alpha=0.45, linewidth=0.6)
    ax.text(0.97, 0.93, f"Max: {d_max_val:.1f} {UNIT}", transform=ax.transAxes,
            fontsize=7.5, ha="right", va="top",
            bbox=dict(boxstyle="round,pad=0.25", fc="white", alpha=0.85, ec="#cccccc"))
    fig.tight_layout()
    out_png_d = PNG_D_DIR / f"{country}_load_{year}_daily_peak.png"
    fig.savefig(out_png_d)
    plt.close(fig)


def export_tables(maxima_by_country):
    """Esporta le tabelle riassuntive in CSV e opzionalmente in Excel."""
    if not maxima_by_country:
        return
    cols = {}
    for country, mx in maxima_by_country.items():
        s = mx.apply(lambda r: f"{r['when'].strftime('%d/%m - %Hh')} / {r['load']:.1f} {UNIT}", axis=1)
        s.index = mx["year"]
        cols[country] = s
    table_df = pd.DataFrame(cols).sort_index()
    table_df.to_csv(TABLES_DIR / "maxima_country.csv")
    print(f"Scritto {TABLES_DIR / 'maxima_country.csv'}")

    if cfg["load_plot"].get("export_excel", False):
        xlsx_path = TABLES_DIR / "load_maxima.xlsx"
        with pd.ExcelWriter(xlsx_path, engine="openpyxl") as xw:
            for country, mx in maxima_by_country.items():
                col = mx.apply(lambda r: f"{r['when'].strftime('%d/%m %Hh')} - {r['load']:.1f} {UNIT}", axis=1)
                pd.DataFrame({"Annual Peak": col}).to_excel(xw, sheet_name=country, index=False)
        print(f"Scritto {xlsx_path}")


def export_seasonal_peak_map_png(seasonal_info, geo_data):
    """
    Genera un PNG statico a 300 DPI della mappa europea di picco stagionale
    utilizzando direttamente Matplotlib sui poligoni GeoJSON.
    """
    color_map = {
        "Winter": "#1f78b4",  # Deep Blue
        "Summer": "#e31a1c",  # Deep Red
        "Transition": "#33a02c"
    }

    fig, ax = plt.subplots(figsize=(8.5, 7.5), dpi=300)
    ax.set_facecolor("#e8f0f6")  # Colore del mare

    patches_by_color = {color_map["Winter"]: [], color_map["Summer"]: [], "#d9d9d9": []}

    for feature in geo_data.get("features", []):
        props = feature.get("properties", {})
        iso2 = props.get("ISO2") or props.get("ISO_A2") or feature.get("id")
        info = seasonal_info.get(iso2)
        fill_color = color_map.get(info["season"], "#d9d9d9") if info else "#d9d9d9"
        if fill_color not in patches_by_color:
            patches_by_color[fill_color] = []

        geom = feature.get("geometry", {})
        gtype = geom.get("type")
        coords = geom.get("coordinates", [])
        polys = [coords] if gtype == "Polygon" else (coords if gtype == "MultiPolygon" else [])

        for poly in polys:
            if poly:
                patches_by_color[fill_color].append(mpatches.Polygon(poly[0], closed=True))

    for col, patch_list in patches_by_color.items():
        if patch_list:
            pc = PatchCollection(patch_list, facecolor=col, edgecolor="#ffffff", linewidth=0.5, zorder=2)
            ax.add_collection(pc)

    ax.set_xlim(-12, 35)
    ax.set_ylim(35, 71)
    ax.set_aspect(1.5)
    ax.axis("off")

    legend_handles = [
        mpatches.Patch(facecolor=color_map["Winter"], edgecolor="none", label="Winter Peaking"),
        mpatches.Patch(facecolor=color_map["Summer"], edgecolor="none", label="Summer Peaking"),
        mpatches.Patch(facecolor="#d9d9d9", edgecolor="none", label="No data / Excluded"),
    ]
    ax.legend(handles=legend_handles, loc="upper left", frameon=True, framealpha=0.92, fontsize=8.5, title="Seasonal Peak Load")

    png_out = MAPS_DIR / "seasonal_peak_map.png"
    fig.savefig(png_out, bbox_inches="tight", dpi=300)
    plt.close(fig)
    print(f"Scritta mappa PNG {png_out}")


def get_geojson_data():
    """Scarica (se necessario) e restituisce la feature collection GeoJSON con la Corsica separata."""
    geojson_path = GEOJSON_FILE
    if not geojson_path.exists():
        if Path("europe.geojson").exists():
            geojson_path = Path("europe.geojson")
        else:
            print(f"Download confini europei da {GEOJSON_URL}...")
            try:
                req = urllib.request.Request(GEOJSON_URL, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req) as resp, open(GEOJSON_FILE, "wb") as f:
                    f.write(resp.read())
                geojson_path = GEOJSON_FILE
            except Exception as e:
                print(f"Errore download GeoJSON per mappa: {e}")
                return None

    try:
        with open(geojson_path, "r", encoding="utf-8") as f:
            geo_data = json.load(f)
        return split_corsica_from_france(geo_data)
    except Exception as e:
        print(f"Errore caricamento GeoJSON: {e}")
        return None


def build_seasonal_peak_map(seasonal_info):
    """
    Genera una mappa Folium dell'Europa con classificazione Picco Estivo vs Invernale.
    Invernale: Mesi 11, 12, 1, 2, 3 (Blu #1f78b4)
    Estivo: Mesi 6, 7, 8 (Rosso/Arancio #e31a1c)
    """
    if not seasonal_info:
        return

    geo_data = get_geojson_data()
    if geo_data is None:
        return

    m = folium.Map(
        location=[53.0, 15.0],
        zoom_start=4,
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
        attr="Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ"
    )

    color_map = {
        "Winter": "#1f78b4",  # Deep Blue
        "Summer": "#e31a1c",  # Deep Coral/Red
        "Transition": "#33a02c"
    }

    for feature in geo_data.get("features", []):
        props = feature.get("properties", {})
        iso2 = props.get("ISO2") or props.get("ISO_A2") or feature.get("id")
        c_name = props.get("NAME", iso2 or "Unknown")
        if iso2 in seasonal_info:
            info = seasonal_info[iso2]
            props["tooltip_text"] = (
                f"<b>{info['name']} ({iso2})</b><br>"
                f"Peak Regime: <b>{info['season']} Peaking</b><br>"
                f"Peak Load: <b>{info['peak_val']:.1f} {UNIT}</b><br>"
                f"Timestamp: {info['peak_time']}<br>"
                f"Summer/Winter Ratio: {info['ratio']:.2f}"
            )
        else:
            props["tooltip_text"] = f"<b>{c_name}</b><br>No data available"

    def style_fn(feature):
        props = feature.get("properties", {})
        iso2 = props.get("ISO2") or props.get("ISO_A2") or feature.get("id")
        info = seasonal_info.get(iso2)
        if info:
            fill = color_map.get(info["season"], "#b8b8b8")
            return {
                "fillColor": fill,
                "color": "#ffffff",
                "weight": 1.2,
                "fillOpacity": 0.85,
            }
        return {
            "fillColor": "#cfcfcf",
            "color": "#ffffff",
            "weight": 0.8,
            "fillOpacity": 0.45,
        }

    gjson = folium.GeoJson(
        geo_data,
        name="Seasonal Peak Load",
        style_function=style_fn,
        tooltip=folium.GeoJsonTooltip(
            fields=["tooltip_text"],
            aliases=[""],
            labels=False,
            localize=False,
            sticky=True
        )
    ).add_to(m)

    legend_html = f"""
    <div style="
        position: fixed;
        top: 25px;
        right: 25px;
        z-index: 9999;
        background-color: rgba(255, 255, 255, 0.92);
        padding: 10px 16px;
        border-radius: 6px;
        box-shadow: 0 1px 6px rgba(0,0,0,0.3);
        font-size: 13px;
        line-height: 20px;">
        <b>Seasonal Peak Load</b><br>
        <i style="background: {color_map['Winter']}; width: 14px; height: 14px; display: inline-block; margin-right: 6px; vertical-align: middle;"></i> Winter Peaking<br>
        <i style="background: {color_map['Summer']}; width: 14px; height: 14px; display: inline-block; margin-right: 6px; vertical-align: middle;"></i> Summer Peaking<br>
    </div>
    """
    m.get_root().html.add_child(folium.Element(legend_html))

    map_out = MAPS_DIR / "seasonal_peak_map.html"
    m.save(str(map_out))
    print(f"Scritta mappa stagionale {map_out}")
    export_seasonal_peak_map_png(seasonal_info, geo_data)


def export_winter_summer_ratio_trend_charts(df_trends, df_ratios):
    """
    Genera:
      1. Grafico a barre orizzontali statico a 300 DPI con tutti i paesi ordinati per trend.
      2. Grafico interattivo Bokeh con l'evoluzione annuale del rapporto per ciascun paese.
    """
    if df_trends is None or df_trends.empty:
        return

    # --- 1. Matplotlib Bar Chart (PNG 300 DPI) ---
    fig, ax = plt.subplots(figsize=(10, max(6, len(df_trends) * 0.32)), dpi=300)
    y_pos = np.arange(len(df_trends))
    slopes = df_trends["slope_per_year"].values
    bar_colors = ["#e31a1c" if s < 0 else "#1f78b4" for s in slopes]

    ax.barh(y_pos, slopes, color=bar_colors, alpha=0.88, edgecolor="#555555", linewidth=0.5)
    labels = [f"{r['name']} ({r['country']}) [{P1_LABEL}: {r['ratio_p1']:.2f} -> {P2_LABEL}: {r['ratio_p2']:.2f}]"
              for _, r in df_trends.iterrows()]

    # --- 1b. Grafici individuali Matplotlib per paese (PNG) ---
    trends_dict = {r["country"]: r for _, r in df_trends.iterrows()}
    ratio_col = "ratio_peak" if "ratio_peak" in df_ratios.columns else "ratio_q9995"
    for country, grp in df_ratios.groupby("country"):
        grp = grp.sort_values("year").dropna(subset=[ratio_col])
        if len(grp) < 3 or country not in trends_dict:
            continue
        tr = trends_dict[country]
        c_name = tr["name"]

        fig_c, ax_c = plt.subplots(figsize=(5.6, 3.8), dpi=300)
        years = grp["year"].to_numpy()
        ratios = grp[ratio_col].to_numpy()

        # Punti annuali
        ax_c.plot(years, ratios, marker="o", markersize=5, color="#2b8cbe",
                  linewidth=1.2, label=r"Annual $W_{\rm peak} / S_{\rm peak}$", zorder=3)

        # Retta OLS
        fit_y = tr["intercept"] + tr["slope_per_year"] * years
        slope_col = "#e31a1c" if tr["slope_per_year"] < 0 else "#1f78b4"
        ax_c.plot(years, fit_y, color=slope_col, linestyle="--", linewidth=1.5,
                  label=f"OLS: {tr['slope_per_year']:+.3f}/yr (R²={tr['r2']:.2f})", zorder=2)

        # Medie di periodo configurate (es. 2015-2019 vs 2021-2026)
        ax_c.hlines(tr["ratio_p1"], P1_SPAN[0], P1_SPAN[1], colors="#2ca02c", linestyles="-",
                    linewidth=2.2, label=f"{P1_LABEL} avg: {tr['ratio_p1']:.2f}", zorder=4)
        ax_c.hlines(tr["ratio_p2"], P2_SPAN[0], P2_SPAN[1], colors="#756bb1", linestyles="-",
                    linewidth=2.2, label=f"{P2_LABEL} avg: {tr['ratio_p2']:.2f}", zorder=4)

        # Linea di parita' (1.0 = parita' picco inverno / estate)
        ax_c.axhline(1.0, color="#666666", linestyle=":", linewidth=0.9, alpha=0.8, label="Parity (W = S)")

        ax_c.set_title(f"{c_name} ({country}) — Winter/Summer Peak Ratio", fontsize=9.5, fontweight="bold", pad=8)
        ax_c.set_xlabel("Year", fontsize=8)
        ax_c.set_ylabel("Ratio (Winter / Summer Peak)", fontsize=8)
        ax_c.set_xticks(range(int(years.min()), int(years.max()) + 1, 2))
        ax_c.tick_params(labelsize=7.5)
        ax_c.grid(True, linestyle="--", alpha=0.45, linewidth=0.5)

        # Box informativo con shift percentuale
        direction = "Toward Summer" if tr["pct_change"] < 0 else "Toward Winter"
        info_txt = f"Period Δ: {tr['pct_change']:+.1f}%\n({direction})"
        ax_c.text(0.04, 0.06, info_txt, transform=ax_c.transAxes, fontsize=7.5,
                  bbox=dict(boxstyle="round,pad=0.3", fc="#f7f7f7", ec="#cccccc", alpha=0.9))

        ax_c.legend(loc="upper right", fontsize=7.0, framealpha=0.9)
        fig_c.tight_layout()

        out_country_png = RATIO_PNG_DIR / f"{country}_winter_summer_ratio_trend.png"
        fig_c.savefig(out_country_png, dpi=300)
        plt.close(fig_c)

    print(f"Scritti grafici individuali ratio trend in {RATIO_PNG_DIR}/")
    ax.set_yticks(y_pos)
    ax.set_yticklabels(labels, fontsize=8)
    ax.axvline(0, color="#333333", linestyle="--", linewidth=0.8, alpha=0.7)
    ax.set_xlabel("Annual Winter/Summer Peak Ratio Trend (Δ/year)", fontsize=9, fontweight="bold")
    ax.set_title("Peak Regime Evolution: Toward Summer (< 0, Red) vs Toward Winter (> 0, Blue)",
                 fontsize=10, fontweight="bold", pad=10)
    ax.grid(True, linestyle=":", alpha=0.6, axis="x")
    fig.tight_layout()

    out_png = BASE_OUT_DIR / "winter_summer_ratio_trend_ranking.png"
    fig.savefig(out_png, dpi=300)
    plt.close(fig)
    print(f"Scritto {out_png}")

    # --- 2. Interactive Bokeh Timeseries of Ratios ---
    p = figure(title="Winter / Summer Peak Ratio Evolution (Validated Annual Peaks)",
               x_axis_label="Year", y_axis_label="Winter / Summer Ratio",
               width=1000, height=520, tools="pan,wheel_zoom,box_zoom,reset,save")

    palette = [
        "#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd", "#8c564b",
        "#e377c2", "#7f7f7f", "#bcbd22", "#17becf", "#33a02c", "#fb9a99"
    ]

    ratio_col = "ratio_peak" if "ratio_peak" in df_ratios.columns else "ratio_q9995"
    for idx, (country, grp) in enumerate(df_ratios.groupby("country")):
        grp = grp.sort_values("year")
        if len(grp) < 2:
            continue
        src = ColumnDataSource(dict(year=grp["year"], ratio=grp[ratio_col]))
        c_color = palette[idx % len(palette)]
        c_label = NOMI.get(country, country)
        line = p.line("year", "ratio", source=src, line_width=2, color=c_color, legend_label=c_label)
        p.scatter("year", "ratio", source=src, size=5, color=c_color, legend_label=c_label)

    p.legend.location = "top_left"
    p.legend.click_policy = "hide"
    p.legend.label_text_font_size = "9pt"
    apply_figure_style(p, cfg)
    hover = HoverTool(tooltips=[("Year", "@year"), ("W/S Ratio", "@ratio{0.00}")])
    p.add_tools(hover)

    out_html = HTML_DIR / "winter_summer_ratio_evolution.html"
    output_file(out_html, title="Winter / Summer Ratio Evolution")
    save(p)
    print(f"Scritto {out_html}")


def export_trend_metric_map_png(df_trends, geo_data, col_name, vlim, title, cbar_label, out_path, colors=None):
    """Esporta una mappa europea di trend percentuale in PNG a 300 DPI."""
    if colors is None:
        colors = ["#b2182b", "#f4a582", "#f7f7f7", "#92c5de", "#2166ac"]
    cmap = mcolors.LinearSegmentedColormap.from_list("trend_cmap", colors)
    norm = mcolors.Normalize(vmin=-vlim, vmax=vlim)

    trend_dict = {r["country"]: r.to_dict() for _, r in df_trends.iterrows()}

    fig, ax = plt.subplots(figsize=(8.5, 7.5), dpi=300)
    ax.set_facecolor("#e8f0f6")  # Colore del mare

    for feature in geo_data.get("features", []):
        props = feature.get("properties", {})
        iso2 = props.get("ISO2") or props.get("ISO_A2") or feature.get("id")
        info = trend_dict.get(iso2)
        val = info.get(col_name) if info is not None else None

        if val is not None and pd.notna(val):
            fill_col = cmap(norm(float(val)))
        else:
            fill_col = "#cfcfcf"

        geom = feature.get("geometry", {})
        gtype = geom.get("type")
        coords = geom.get("coordinates", [])
        polys = [coords] if gtype == "Polygon" else (coords if gtype == "MultiPolygon" else [])

        for poly in polys:
            if poly and len(poly[0]) >= 3:
                patch = mpatches.Polygon(poly[0], closed=True, facecolor=fill_col,
                                         edgecolor="#ffffff", linewidth=0.6, zorder=2)
                ax.add_patch(patch)

        if val is not None and pd.notna(val):
            pos = CENTROID_OVERRIDES.get(iso2) or get_feature_centroid(feature)
            if pos is not None:
                lat, lon = pos
                ax.text(lon, lat, f"{float(val):+.1f}%", color="#000000",
                        fontsize=7.5, fontweight="bold", ha="center", va="center", zorder=5,
                        path_effects=[pe.withStroke(linewidth=1.8, foreground="#ffffff")])

    ax.set_xlim(-12, 35)
    ax.set_ylim(35, 71)
    ax.set_aspect(1.5)
    ax.axis("off")
    ax.set_title(title, fontsize=11, fontweight="bold", pad=10)

    sm = plt.cm.ScalarMappable(cmap=cmap, norm=norm)
    sm.set_array([])
    cbar = fig.colorbar(sm, ax=ax, orientation="horizontal", fraction=0.046, pad=0.04, shrink=0.55)
    cbar.ax.tick_params(labelsize=8)
    cbar.set_label(cbar_label, fontsize=8.5)

    fig.savefig(out_path, bbox_inches="tight", dpi=300)
    plt.close(fig)
    print(f"Scritta mappa PNG {out_path}")


def build_trend_metric_map(df_trends, geo_data, col_name, p1_col, p2_col, metric_label,
                           title, caption, file_prefix, colors=None, is_ratio=False):
    """Costruisce mappa Folium e PNG con colormap divergente basata sulla variazione percentuale (%Delta)."""
    if colors is None:
        colors = ["#b2182b", "#f4a582", "#f7f7f7", "#92c5de", "#2166ac"]

    series = df_trends[col_name].dropna()
    max_abs = max(abs(series.min()), abs(series.max()), 1.0) if not series.empty else 5.0
    cmap = LinearColormap(
        colors=colors,
        vmin=-max_abs,
        vmax=max_abs,
        caption=caption
    )

    trend_dict = {r["country"]: r.to_dict() for _, r in df_trends.iterrows()}
    for feature in geo_data.get("features", []):
        props = feature.get("properties", {})
        iso2 = props.get("ISO2") or props.get("ISO_A2") or feature.get("id")
        c_name = props.get("NAME", iso2 or "Unknown")
        if iso2 in trend_dict:
            info = trend_dict[iso2]
            val = info.get(col_name)
            if val is not None and pd.notna(val):
                if is_ratio:
                    regime = "Toward Summer" if val < 0 else "Toward Winter"
                    props["tooltip_text"] = (
                        f"<b>{info['name']} ({iso2})</b><br>"
                        f"W/S Ratio Change: <b>{val:+.1f}%</b> ({regime})<br>"
                        f"Trend: <b>{info['slope_per_year']:+.4f} / year</b><br>"
                        f"Recent Ratio: <b>{info['recent_ratio']:.2f}</b> (from {info['base_ratio']:.2f})"
                    )
                else:
                    props["tooltip_text"] = (
                        f"<b>{info['name']} ({iso2})</b><br>"
                        f"{metric_label} Change: <b>{val:+.1f}%</b><br>"
                        f"{P1_LABEL} Mean: <b>{info.get(p1_col, 0):.2f} {UNIT}</b><br>"
                        f"{P2_LABEL} Mean: <b>{info.get(p2_col, 0):.2f} {UNIT}</b>"
                    )
            else:
                props["tooltip_text"] = f"<b>{c_name}</b><br>Insufficient data"
        else:
            props["tooltip_text"] = f"<b>{c_name}</b><br>Insufficient data"

    m = folium.Map(
        location=[53.0, 15.0],
        zoom_start=4,
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
        attr="Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ"
    )

    def style_fn(feature):
        props = feature.get("properties", {})
        iso2 = props.get("ISO2") or props.get("ISO_A2") or feature.get("id")
        info = trend_dict.get(iso2)
        val = info.get(col_name) if info is not None else None
        if val is not None and pd.notna(val):
            return {
                "fillColor": cmap(float(val)),
                "color": "#ffffff",
                "weight": 1.2,
                "fillOpacity": 0.85,
            }
        return {
            "fillColor": "#d9d9d9",
            "color": "#ffffff",
            "weight": 0.8,
            "fillOpacity": 0.45,
        }

    folium.GeoJson(
        geo_data,
        name=metric_label,
        style_function=style_fn,
        tooltip=folium.GeoJsonTooltip(fields=["tooltip_text"], labels=False)
    ).add_to(m)

    for feature in geo_data.get("features", []):
        props = feature.get("properties", {})
        iso2 = props.get("ISO2") or props.get("ISO_A2") or feature.get("id")
        info = trend_dict.get(iso2)
        val = info.get(col_name) if info is not None else None
        if val is not None and pd.notna(val):
            pos = CENTROID_OVERRIDES.get(iso2) or get_feature_centroid(feature)
            if pos is not None:
                folium.Marker(
                    location=[pos[0], pos[1]],
                    icon=DivIcon(
                        icon_size=(54, 20),
                        icon_anchor=(27, 10),
                        html=(
                            f'<div style="font-size: 10pt; font-weight: bold; color: #000000; '
                            f'text-align: center; line-height: 1; pointer-events: none; '
                            f'text-shadow: 1px 1px 2px #ffffff, -1px -1px 2px #ffffff, '
                            f'1px -1px 2px #ffffff, -1px 1px 2px #ffffff;">{float(val):+.1f}%</div>'
                        ),
                    ),
                ).add_to(m)

    cmap.add_to(m)
    legend_css = folium.Element("""
    <style>
        .legend, #legend, .folium-legend {
            position: fixed !important;
            top: 25px !important;
            right: 25px !important;
            left: auto !important;
            bottom: auto !important;
            z-index: 9999 !important;
            background-color: rgba(255, 255, 255, 0.90);
            padding: 8px 14px;
            border-radius: 6px;
        }
    </style>
    """)
    m.get_root().html.add_child(legend_css)

    map_out = MAPS_DIR / f"{file_prefix}.html"
    m.save(str(map_out))
    print(f"Scritta mappa {metric_label} {map_out}")

    png_out = MAPS_DIR / f"{file_prefix}.png"
    export_trend_metric_map_png(df_trends, geo_data, col_name, max_abs, title, caption, png_out, colors=colors)


def build_ratio_trend_map(df_trends):
    """Costruisce la mappa coropletica (HTML e PNG) del trend del rapporto Winter/Summer."""
    geo_data = get_geojson_data()
    if geo_data is None or df_trends is None or df_trends.empty:
        return

    build_trend_metric_map(
        df_trends=df_trends,
        geo_data=geo_data,
        col_name="pct_change",
        p1_col="ratio_p1",
        p2_col="ratio_p2",
        metric_label="Winter/Summer Ratio Shift",
        title=f"Winter/Summer Peak Ratio Evolution ({P1_LABEL} vs {P2_LABEL})",
        caption=f"W/S Ratio % Change ({P1_LABEL} → {P2_LABEL})",
        file_prefix="winter_summer_ratio_trend_map",
        colors=["#b2182b", "#f4a582", "#f7f7f7", "#92c5de", "#2166ac"],
        is_ratio=True,
    )


def build_seasonal_peak_trend_maps(df_trends):
    """Costruisce le mappe coropletiche (HTML e PNG) per l'evoluzione indipendente dei picchi invernali ed estivi."""
    geo_data = get_geojson_data()
    if geo_data is None or df_trends is None or df_trends.empty:
        return

    build_trend_metric_map(
        df_trends=df_trends,
        geo_data=geo_data,
        col_name="winter_pct_change",
        p1_col="winter_p1",
        p2_col="winter_p2",
        metric_label="Winter Peak Shift",
        title=f"Winter Peak Evolution ({P1_LABEL} vs {P2_LABEL})",
        caption=f"Winter Peak % Change [{UNIT}] ({P1_LABEL} → {P2_LABEL})",
        file_prefix="winter_peak_trend_map",
        colors=["#b2182b", "#f4a582", "#f7f7f7", "#92c5de", "#2166ac"],
        is_ratio=False,
    )

    build_trend_metric_map(
        df_trends=df_trends,
        geo_data=geo_data,
        col_name="summer_pct_change",
        p1_col="summer_p1",
        p2_col="summer_p2",
        metric_label="Summer Peak Shift",
        title=f"Summer Peak Evolution ({P1_LABEL} vs {P2_LABEL})",
        caption=f"Summer Peak % Change [{UNIT}] ({P1_LABEL} → {P2_LABEL})",
        file_prefix="summer_peak_trend_map",
        colors=["#2166ac", "#92c5de", "#f7f7f7", "#f4a582", "#b2182b"],
        is_ratio=False,
    )

def main():
    parser = argparse.ArgumentParser(description="06 — Grafico load con massimi annuali per paese")
    parser.add_argument("--skip-individual", action="store_true",
                        help="Salta la generazione dei grafici per i singoli paesi (HTML e PNG)")
    parser.add_argument("--plot-individual", action="store_true",
                        help="Forza la generazione dei grafici per i singoli paesi")
    args, _ = parser.parse_known_args()

    plot_individual = PLOT_INDIVIDUAL
    if args.skip_individual:
        plot_individual = False
    elif args.plot_individual:
        plot_individual = True

    for d in [BASE_OUT_DIR, HTML_DIR, PNG_H_DIR, PNG_D_DIR, RATIO_PNG_DIR, MAPS_DIR, TABLES_DIR]:
        d.mkdir(parents=True, exist_ok=True)

    maxima_by_country = {}
    seasonal_summary = {}
    all_ratio_records = []

    status_str = "ATTIVA" if plot_individual else "DISATTIVATA (--skip-individual / config)"
    print(f"Generazione grafici per singoli paesi: {status_str}\n")

    for country in COUNTRIES:
        res = build_html(country, plot_chart=plot_individual)
        if res is not None:
            mx, native = res
            maxima_by_country[country] = mx

            if plot_individual:
                export_publication_png(country, native, year=2024)

            # Calcolo picchi stagionali Winter (12, 1, 2, 3) vs Summer (6, 7, 8, 9)
            country_ratios = compute_winter_summer_ratios(native, country)
            all_ratio_records.extend(country_ratios)

            # Identificazione picco estivo vs invernale
            recent = native[native.index.year >= P2_SPAN[0]] if not native.empty else native
            if not recent.empty:
                # Mesi estivi: 6, 7, 8; Mesi invernali: 11, 12, 1, 2, 3
                s_summer = recent[recent.index.month.isin([6, 7, 8])]
                s_winter = recent[recent.index.month.isin([11, 12, 1, 2, 3])]
                max_s = s_summer.max() if not s_summer.empty else 0.0
                max_w = s_winter.max() if not s_winter.empty else 0.0
                overall_peak_ts = recent.idxmax()
                overall_peak_val = recent.max()
                is_summer = max_s > max_w
                season = "Summer" if is_summer else "Winter"
                ratio = (max_s / max_w) if max_w > 0 else 1.0

                seasonal_summary[country] = {
                    "name": NOMI.get(country, country),
                    "season": season,
                    "peak_val": overall_peak_val,
                    "peak_time": overall_peak_ts.strftime("%Y-%m-%d %H:%M"),
                    "max_summer": max_s,
                    "max_winter": max_w,
                    "ratio": ratio
                }

    export_tables(maxima_by_country)

    if seasonal_summary:
        build_seasonal_peak_map(seasonal_summary)

    if all_ratio_records:
        df_ratios = pd.DataFrame(all_ratio_records)
        ratios_csv = TABLES_DIR / "winter_summer_peak_ratios.csv"
        df_ratios.to_csv(ratios_csv, index=False)
        print(f"Scritto {ratios_csv}")

        df_energy_load_evo = compute_energy_load_evolution(df_ratios)
        if not df_energy_load_evo.empty:
            evo_csv = TABLES_DIR / "yearly_energy_load_evolution.csv"
            df_energy_load_evo.to_csv(evo_csv, index=False)
            print(f"Scritto {evo_csv}")

        df_trends = compute_ratio_trends(df_ratios)
        trends_csv = TABLES_DIR / "winter_summer_ratio_trends.csv"
        df_trends.to_csv(trends_csv, index=False)
        print(f"Scritto {trends_csv}")

        export_winter_summer_ratio_trend_charts(df_trends, df_ratios)
        build_ratio_trend_map(df_trends)
        build_seasonal_peak_trend_maps(df_trends)

        df_seas = pd.DataFrame.from_dict(seasonal_summary, orient="index")
        df_seas.index.name = "country"
        df_seas.to_csv(TABLES_DIR / "seasonal_peak_classification.csv")
        print(f"Scritto {TABLES_DIR / 'seasonal_peak_classification.csv'}")

    print("Fatto.")


if __name__ == "__main__":
    main()