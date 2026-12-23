# -*- coding: utf-8 -*-
"""
08 — Daily Peak Load vs. Daily Mean Temperature Analytics & Cartography.

Methodology:
  - Load  : entsoe_load/load_{country}_*.parquet
            Aggregated to weekday daily maximum (Daily Peak Load in GW).
  - Temp  : output_weather_hourly/country_hourly.parquet (mean_weighted)
            Aggregated to daily mean (Daily Mean Temperature in °C) in national wall-clock time.

Features:
  - Single macroscopic curve per country (aggregating all intra-day dynamics to daily peak).
  - Independent 1D hinge regression threshold scan (heating T <= T_bas, cooling T >= T_haut).
  - Full 8-coefficient matrix:
      1-2. Absolute sensitivity (GW/°C) for heating & cooling (GW per degree, not in %)
      3-4. Baseload-normalized sensitivity (% of Baseload / °C)
      5-6. Peak-normalized sensitivity (% of Peak / °C)
      7-8. Per-capita sensitivity (GW/°C / M hab)
  - 8 Cross-Country Comparison Bar Plots (Period 1 vs Period 2) in Bokeh HTML & 300 DPI PNG
  - 16 European Choropleth Maps in Folium HTML & 300 DPI PNG (8 for Period 1, 8 for Period 2)
  - Structural era comparison (e.g. 2015-2019 vs 2021-2026).
  - Interactive Folium choropleths and 300 DPI publication PNG maps with unified scales.
"""

import os
import json
import urllib.request
import csv
from glob import glob
from pathlib import Path
import yaml

import numpy as np
import pandas as pd
import holidays
from scipy.stats import linregress
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import matplotlib.colors as mcolors
import matplotlib.patheffects as pe

from bokeh.plotting import figure, save, output_file
from bokeh.models import (ColumnDataSource, CDSView, CustomJSFilter, RangeSlider,
                          CustomJS, Div, Label, FactorRange)
from bokeh.layouts import column
from bokeh.transform import factor_cmap, dodge

import folium
from folium.features import DivIcon
from branca.colormap import LinearColormap

from plot_common import apply_figure_style, get_widget_stylesheet

# ------------------------------ config ----------------------------------
with open("config.yaml", "r", encoding="utf-8") as f:
    cfg = yaml.safe_load(f)

# ----------------------------- proxy ------------------------------------
proxy_cfg = cfg.get("proxy", {})
if proxy_cfg.get("enabled", False):
    for proto in ("http", "https"):
        val = proxy_cfg.get(proto)
        if val:
            os.environ[f"{proto}_proxy"] = val
            os.environ[f"{proto.upper()}_PROXY"] = val

COUNTRIES   = cfg["countries"]["default"]
PERIODS     = cfg["correlation"].get("periods", {"2015-2019": [2015, 2019], "2021-2026": [2021, 2026]})
LOAD_DIR    = Path(cfg["paths"]["entsoe_load"])
LOAD_GLOB   = "load_{country}_*.parquet"
FMT         = cfg["paths"].get("storage_format", "parquet")
CITIES_DIR  = Path(cfg["paths"].get("cities_dir", "input_cities"))
POP_FILE    = CITIES_DIR / "europe_country_populations_2025.csv"
EXT         = f".{FMT}" if FMT == "parquet" else ".pkl"
TEMP_FILE   = Path(cfg["paths"]["output_weather_hourly"]) / f"country_hourly{EXT}"
TEMP_STAT   = "mean_weighted"   # strictly population-weighted mean
OUT_DIR     = Path(cfg["paths"]["output_reports"])

MIN_PTS     = cfg["correlation"].get("min_points", 15)
DROP_AUGUST = cfg["correlation"].get("drop_august", True)
PRINT_SCAN  = cfg["correlation"].get("print_scan", True)
SHOW_GRADIENTS = cfg["correlation"].get("show_gradients", False)

DEFAULT_TBAS, DEFAULT_THAUT = cfg["correlation"].get(
    "default_thresholds_daily",
    cfg["correlation"].get("default_thresholds", [14.0, 21.0])
)
THRESHOLDS_DAILY  = cfg["correlation"].get("country_thresholds_daily", {})
THRESHOLDS_HOURLY = cfg["correlation"].get("country_thresholds", {})
USE_SCANNED       = cfg["correlation"].get("use_scanned_thresholds", False)
TZ                = cfg["countries"]["timezones"]

SCAN_TBAS   = np.arange(8.0, 19.5, 0.5)
SCAN_THAUT  = np.arange(17.0, 27.5, 0.5)

COLORS      = cfg["visuals"]["colors"]["regimes"]
GRAD_COLORS = cfg["visuals"]["colors"].get("gradients", {"heating": "#000000", "cooling": "#000000"})
fonts       = cfg["visuals"]["fonts"]
FS_TITLE    = fonts["title"]
FS_AXIS_LABEL = fonts["axis_label"]
FS_TICKS    = fonts["ticks"]
FS_LEGEND   = fonts["legend"]
FS_LEGEND_TITLE = fonts["legend_title"]
FS_ONPLOT_LABEL = fonts.get("onplot_label", "13pt")
FS_SUMMARY  = fonts.get("summary", "15px")

GEOJSON_URL = cfg["correlation"].get("geojson_url", "https://raw.githubusercontent.com/leakyMirror/map-of-europe/master/GeoJSON/europe.geojson")
GEOJSON_FILE = OUT_DIR / cfg["correlation"].get("geojson_file", "europe.geojson")


def thresholds_for(country):
    """
    Returns thresholds per country prioritizing:
      1. country_thresholds_daily in config.yaml
      2. country_thresholds (hourly) in config.yaml
      3. default_thresholds_daily / default_thresholds
    """
    if country in THRESHOLDS_DAILY:
        th = THRESHOLDS_DAILY[country]
        return float(th[0]), float(th[1]), True
    if country in THRESHOLDS_HOURLY:
        th = THRESHOLDS_HOURLY[country]
        return float(th[0]), float(th[1]), False
    return float(DEFAULT_TBAS), float(DEFAULT_THAUT), False


_COUNTRY_POPULATIONS = None


def load_country_population(country):
    """Returns national population in millions from europe_country_populations_2025.csv."""
    global _COUNTRY_POPULATIONS
    if _COUNTRY_POPULATIONS is None:
        _COUNTRY_POPULATIONS = {}
        pop_path = POP_FILE if POP_FILE.exists() else Path("europe_country_populations_2025.csv")
        if pop_path.exists():
            try:
                with open(pop_path, newline="", encoding="utf-8") as f:
                    reader = csv.DictReader(f)
                    for r in reader:
                        cc = r.get("country_code", "").strip()
                        inh = r.get("inhabitants", "").strip()
                        if cc and inh:
                            _COUNTRY_POPULATIONS[cc] = float(inh) / 1_000_000
            except Exception as e:
                print(f"Error reading population from {pop_path}: {e}")
        else:
            print(f"Population file {pop_path} not found.")
    return _COUNTRY_POPULATIONS.get(country)


# ------------------------------ data ingestion --------------------------
def load_load_daily_max(country):
    """Loads load series, converts MW to GW, localizes timezone and calculates daily maximum."""
    try:
        hits = sorted(glob(str(LOAD_DIR / LOAD_GLOB.format(country=country))))
        if not hits:
            return None
        df = pd.read_parquet(hits[-1])
        s = df["Actual Load"] if "Actual Load" in df.columns else df.iloc[:, 0]
        s = pd.to_numeric(s, errors="coerce") / 1000            # MW -> GW
        tz_country = TZ.get(country, "Europe/Brussels")
        if s.index.tz is None:
            s.index = s.index.tz_localize(tz_country)
        s = s.tz_convert(tz_country)
        # Daily peak load, daily average load, and hourly load
        s_daily = s.resample("D").max()
        s_base = s.resample("D").mean()
        s_hourly = s.resample("h").mean()
        return pd.DataFrame({"load": s_daily, "baseload": s_base}), s_hourly
    except Exception as e:
        print(f"[{country}] Error loading daily load: {e}")
        return None


def load_temp_daily_mean(country):
    """Loads hourly weighted temp series, localizes to timezone and aggregates to daily mean."""
    if not TEMP_FILE.exists():
        return None
    try:
        temp_all = pd.read_parquet(TEMP_FILE)
        if (country, TEMP_STAT) not in temp_all.columns:
            return None
        s = temp_all[(country, TEMP_STAT)].copy()
        s.index = pd.to_datetime(s.index)
        tz_country = TZ.get(country, "Europe/Brussels")
        s = s.tz_localize("UTC").tz_convert(tz_country)          # naive UTC -> local timezone
        # Daily mean
        s_daily = s.resample("D").mean()
        return s_daily.rename("temp")
    except Exception as e:
        print(f"[{country}] Error loading daily temperatures: {e}")
        return None


# ------------------------------ filtering -------------------------------
def apply_filters_daily(df, country):
    """Applies daily filters: Mon-Fri, excludes public holidays, festive deadband, and optional August."""
    idx = df.index
    local = idx.tz_localize(None) if idx.tz is not None else idx
    yrs = range(int(local.year.min()), int(local.year.max()) + 2)
    try:
        country_holidays = holidays.country_holidays(country, years=yrs)
        hol = pd.to_datetime(list(country_holidays.keys()))
    except (NotImplementedError, KeyError):
        hol = pd.DatetimeIndex([])

    day = local.normalize()
    xmas = ((local.month == 12) & (local.day >= 25)) | ((local.month == 1) & (local.day <= 6))
    mask = (
        (local.weekday < 5)
        & ~day.isin(hol)
        & ~xmas
    )
    if DROP_AUGUST:
        mask &= (local.month != 8)
    return df[mask]


# ------------------------------ regression models -----------------------
def fit_segment(sub):
    """Executes linregress on (temp, load); returns None if points < MIN_PTS."""
    if len(sub) < MIN_PTS:
        return None
    return linregress(sub["temp"], sub["load"])


def scan_regime_thresholds(df, regime="heating"):
    """
    Independent 1D hinge regression scan. Evaluates fit over a fixed domain
    to prevent sample-size variance distortion from systematically picking
    the extreme threshold.
    """
    records = []
    if regime == "heating":
        df_domain = df[df["temp"] <= 22.0]
        if len(df_domain) < MIN_PTS:
            return pd.DataFrame()
        y = df_domain["load"].to_numpy()

        for tb in SCAN_TBAS:
            x = np.maximum(tb - df_domain["temp"].to_numpy(), 0.0)
            n_active = int(np.sum(x > 0))
            if n_active < MIN_PTS or np.ptp(x) == 0:
                continue
            r = linregress(x, y)
            if r.slope <= 0:  # dLoad/d(tb - T) must be positive
                continue
            records.append({
                "threshold": round(float(tb), 1),
                "r2": round(float(r.rvalue**2), 4),
                "slope": round(float(-r.slope), 4),  # dLoad/dT < 0
                "intercept": round(float(r.intercept), 4),
                "n": n_active,
            })
    elif regime == "cooling":
        df_domain = df[df["temp"] >= 14.0]
        if len(df_domain) < MIN_PTS:
            return pd.DataFrame()
        y = df_domain["load"].to_numpy()

        for th in SCAN_THAUT:
            x = np.maximum(df_domain["temp"].to_numpy() - th, 0.0)
            n_active = int(np.sum(x > 0))
            if n_active < MIN_PTS or np.ptp(x) == 0:
                continue
            r = linregress(x, y)
            if r.slope <= 0:  # dLoad/dT must be positive
                continue
            records.append({
                "threshold": round(float(th), 1),
                "r2": round(float(r.rvalue**2), 4),
                "slope": round(float(r.slope), 4),
                "intercept": round(float(r.intercept), 4),
                "n": n_active,
            })

    if not records:
        return pd.DataFrame()
    return pd.DataFrame(records).sort_values("r2", ascending=False)


def scan_thresholds_full(df, country):
    """Independent scan of T_bas and T_haut with equal-weighted macro average score."""
    heat_df = scan_regime_thresholds(df, regime="heating")
    cool_df = scan_regime_thresholds(df, regime="cooling")

    if heat_df.empty and cool_df.empty:
        return pd.DataFrame()

    def_tb, def_th, _ = thresholds_for(country)
    if heat_df.empty:
        heat_df = pd.DataFrame([{"threshold": def_tb, "r2": 0.0, "slope": 0.0, "intercept": 0.0, "n": 0}])
    if cool_df.empty:
        cool_df = pd.DataFrame([{"threshold": def_th, "r2": 0.0, "slope": 0.0, "intercept": 0.0, "n": 0}])

    top_heat = heat_df.head(5).to_dict("records")
    top_cool = cool_df.head(5).to_dict("records")

    out = []
    for h in top_heat:
        for c in top_cool:
            if c["threshold"] <= h["threshold"]:
                continue
            r2_macro = round((h["r2"] + c["r2"]) / 2.0, 4)
            out.append({
                "country": country,
                "t_bas": h["threshold"], "t_haut": c["threshold"],
                "r2_combine": r2_macro,
                "r2_heat": h["r2"], "r2_cool": c["r2"],
                "slope_heat": h["slope"], "slope_cool": c["slope"],
                "n_heat": h["n"], "n_cool": c["n"],
            })

    if not out:
        h0, c0 = top_heat[0], top_cool[0]
        out.append({
            "country": country,
            "t_bas": h0["threshold"], "t_haut": max(c0["threshold"], h0["threshold"] + 1.0),
            "r2_combine": round((h0["r2"] + c0["r2"]) / 2.0, 4),
            "r2_heat": h0["r2"], "r2_cool": c0["r2"],
            "slope_heat": h0["slope"], "slope_cool": c0["slope"],
            "n_heat": h0["n"], "n_cool": c0["n"],
        })

    return pd.DataFrame(out).sort_values("r2_combine", ascending=False)


# ------------------------------ grafico scatter -------------------------
def build_html(df, country, t_bas, t_haut):

    regime = np.where(df["temp"] <= t_bas, "Heating",
             np.where(df["temp"] >= t_haut, "Cooling", "Deadband"))
    source = ColumnDataSource(data=dict(
        x=df["temp"].to_numpy(),
        y=df["load"].to_numpy(),
        year=df.index.year.to_numpy(),
        date=df.index.strftime("%Y-%m-%d").to_numpy(),
        regime=regime,
    ))

    y0, y1 = int(df.index.year.min()), int(df.index.year.max())
    slider = RangeSlider(start=y0, end=y1, value=(y0, y1), step=1, title="Years",
                         stylesheets=[get_widget_stylesheet(cfg, "slider")])
    view_filter = CustomJSFilter(args=dict(slider=slider), code="""
        const idx = [];
        const yr = source.data['year'];
        const lo = slider.value[0], hi = slider.value[1];
        for (let i = 0; i < yr.length; i++) idx.push(yr[i] >= lo && yr[i] <= hi);
        return idx;
    """)
    view = CDSView(filter=view_filter)

    p = figure(
        title=f"{country} — Daily Peak Load vs Daily Mean Temperature",
        x_axis_label="Daily Mean Temperature (°C)", y_axis_label="Daily Peak Load (GW)",
        width=900, height=560, tools="pan,wheel_zoom,box_zoom,reset,save",
    )

    p.scatter("x", "y", source=source, view=view, size=4, alpha=0.45,
              color=factor_cmap("regime", [COLORS["heating"], COLORS["cooling"], COLORS["deadband"]],
                                ["Heating", "Cooling", "Deadband"]),
              legend_field="regime")
    p.legend.title = "Legend"
    p.legend.location = "top_center"
    p.legend.label_text_font_size = FS_LEGEND
    p.legend.title_text_font_size = FS_LEGEND_TITLE
    apply_figure_style(p, cfg)

    lines = []
    for idx_p, (p_name, (y_start, y_end)) in enumerate(PERIODS.items()):
        dash_style = "dashed" if idx_p == 0 else "solid"
        style_label = "dashed" if idx_p == 0 else "continuous"

        p_mask = (df.index.year >= y_start) & (df.index.year <= y_end)
        df_p = df[p_mask]

        heat = df_p[df_p["temp"] <= t_bas]
        cool = df_p[df_p["temp"] >= t_haut]
        r_h = fit_segment(heat)
        r_c = fit_segment(cool)

        if r_h is not None:
            xs_h = np.array([float(heat["temp"].min()), float(t_bas)])
            if SHOW_GRADIENTS:
                p.line(xs_h, r_h.slope * xs_h + r_h.intercept,
                       color=GRAD_COLORS.get("heating", "#000000"), line_width=3, line_dash=dash_style,
                       legend_label=f"Heating {p_name} ({style_label})")
            lines.append(f"Heating {p_name} ({style_label}): {abs(r_h.slope):.2f} GW/°C  "
                         f"R²={r_h.rvalue**2:.3f}  n={len(heat)}  (T≤{t_bas}°C)")
        else:
            lines.append(f"Heating {p_name}: insufficient points (n={len(heat)}, T≤{t_bas}°C)")

        if r_c is not None:
            xs_c = np.array([float(t_haut), float(cool["temp"].max())])
            if SHOW_GRADIENTS:
                p.line(xs_c, r_c.slope * xs_c + r_c.intercept,
                       color=GRAD_COLORS.get("cooling", "#000000"), line_width=3, line_dash=dash_style,
                       legend_label=f"Cooling {p_name} ({style_label})")
            lines.append(f"Cooling {p_name} ({style_label}): {r_c.slope:.2f} GW/°C  "
                         f"R²={r_c.rvalue**2:.3f}  n={len(cool)}  (T≥{t_haut}°C)")
        else:
            lines.append(f"Cooling {p_name}: insufficient points (n={len(cool)}, T≥{t_haut}°C)")

    p.legend.click_policy = "hide"
    slider.js_on_change("value", CustomJS(args=dict(source=source),
                                          code="source.change.emit();"))

    summary = Div(text="<b>Piecewise Regression by Period (daily peaks):</b><br>" +
                       "<br>".join(lines),
                  styles={"font-size": FS_SUMMARY})
    out_html = OUT_DIR / f"temp_vs_conso_{country}_daily_peak.html"
    output_file(out_html, title=f"{country} — Daily Peak Load vs Mean Temp")
    save(column(slider, p, summary))
    print(f"Wrote {out_html}")
    print("   " + " | ".join(lines))


# ------------------------------ cross-country comparisons ---------------
def plot_cross_country_comparison(sens_df, regime="heating", value_type="load"):
    """European comparative chart (Bokeh HTML and Matplotlib PNG) for regime and metric."""
    sub = sens_df.copy()
    p_names = list(PERIODS.keys())
    p1, p2 = p_names[0], p_names[1] if len(p_names) > 1 else p_names[0]

    title_en = "Heating" if regime == "heating" else "Cooling"
    color1 = "#fc9272" if regime == "heating" else "#74a9cf"
    color2 = "#b10026" if regime == "heating" else "#045a8d"

    if value_type == "absolute":
        col_rel = f"slope_{regime}_gw_c"
        unit_label = "GW/°C"
        chart_title = f"European Cross-Country Comparison: Absolute {title_en} Slope (GW/°C, Daily Peak)"
        file_prefix = f"sensitivity_abs_{regime}_comparison_daily"
    elif value_type in ("load", "peak"):
        col_rel = f"rel_peak_{regime}" if f"rel_peak_{regime}" in sub.columns else f"rel_{regime}"
        unit_label = "% of Peak / °C"
        chart_title = f"European Cross-Country Comparison: {title_en} Sensitivity (% of Peak / °C, Daily Peak)"
        file_prefix = f"sensitivity_{regime}_comparison_daily"
    elif value_type == "baseload":
        col_rel = f"rel_base_{regime}"
        unit_label = "% of Baseload / °C"
        chart_title = f"European Cross-Country Comparison: {title_en} Sensitivity (% of Baseload / °C, Daily Peak)"
        file_prefix = f"sensitivity_base_{regime}_comparison_daily"
    else:
        col_rel = f"rel_hab_{regime}"
        unit_label = "GW/°C / M hab"
        chart_title = f"European Cross-Country Comparison: {title_en} Sensitivity per Capita (GW/°C / M hab, Daily Peak)"
        file_prefix = f"sensitivity_hab_{regime}_comparison_daily"

    piv = sub.pivot(index="country", columns="period", values=col_rel).fillna(0)
    sort_col = p2 if p2 in piv.columns else p1
    piv = piv.sort_values(sort_col, ascending=False)

    countries_sorted = list(piv.index)
    data = {"country": countries_sorted}
    for p in [p1, p2]:
        data[p] = piv[p].values if p in piv.columns else np.zeros(len(countries_sorted))

    # 1. Bokeh HTML
    src = ColumnDataSource(data=data)
    p = figure(x_range=FactorRange(factors=countries_sorted), height=480, width=980,
               title=chart_title,
               y_axis_label=f"Sensitivity ({unit_label})", tools="pan,wheel_zoom,box_zoom,reset,save")
    p.vbar(x=dodge("country", -0.15, range=p.x_range), top=p1, width=0.28, source=src,
           color=color1, legend_label=p1)
    if len(p_names) > 1:
        p.vbar(x=dodge("country",  0.15, range=p.x_range), top=p2, width=0.28, source=src,
               color=color2, legend_label=p2)

    p.x_range.range_padding = 0.1
    p.legend.location = "top_right"
    p.legend.title = "Period"
    apply_figure_style(p, cfg)
    out_html = OUT_DIR / f"{file_prefix}.html"
    output_file(out_html, title=f"{title_en} Sensitivity Comparison (Daily)")
    save(p)
    print(f"Wrote {out_html}")

    # 2. Matplotlib PNG (300 DPI)
    fig, ax = plt.subplots(figsize=(14, 6), dpi=300)
    bg_col = cfg["visuals"]["colors"].get("background", "#faf9fb")
    grid_col = cfg["visuals"]["colors"].get("grid", "#dcdce4")
    fig.patch.set_facecolor(bg_col)
    ax.set_facecolor(bg_col)

    x = np.arange(len(countries_sorted))
    bar_width = 0.35 if len(p_names) > 1 else 0.5

    v1 = data[p1]
    ax.bar(x - (bar_width / 2 if len(p_names) > 1 else 0), v1, bar_width, label=p1,
           color=color1, edgecolor="white", linewidth=0.5)
    if len(p_names) > 1:
        v2 = data[p2]
        ax.bar(x + bar_width / 2, v2, bar_width, label=p2,
               color=color2, edgecolor="white", linewidth=0.5)

    ax.set_title(chart_title, fontsize=12, fontweight="bold", pad=12)
    ax.set_ylabel(f"Sensitivity ({unit_label})", fontsize=10.5)
    ax.set_xticks(x)
    ax.set_xticklabels(countries_sorted, fontsize=9)
    ax.grid(axis="y", color=grid_col, linestyle="--", linewidth=0.7, alpha=0.7)
    ax.set_axisbelow(True)
    ax.legend(title="Period", loc="upper right", frameon=True, facecolor="white", edgecolor=grid_col, fontsize=9.5)

    for spine in ["top", "right"]:
        ax.spines[spine].set_visible(False)
    ax.spines["left"].set_color("#888888")
    ax.spines["bottom"].set_color("#888888")

    out_png = OUT_DIR / f"{file_prefix}.png"
    fig.tight_layout()
    fig.savefig(out_png, dpi=300)
    plt.close(fig)
    print(f"Wrote {out_png}")


# ------------------------------ folium cartography ----------------------
def download_geojson():
    """Downloads European GeoJSON boundaries if not already present locally."""
    local_root = Path("europe.geojson")
    if local_root.exists():
        return local_root
    if GEOJSON_FILE.exists():
        return GEOJSON_FILE
    print(f"Downloading European borders from {GEOJSON_URL}...")
    try:
        req = urllib.request.Request(GEOJSON_URL, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req) as resp, open(GEOJSON_FILE, "wb") as f:
            f.write(resp.read())
        print(f"GeoJSON saved to {GEOJSON_FILE}")
        return GEOJSON_FILE
    except Exception as e:
        print(f"Error downloading GeoJSON: {e}")
        return None


CENTROID_OVERRIDES = {
    "HR": (45.5, 16.3),
    "GR": (39.3, 21.9),
    "CO": (42.15, 9.1),
}


def split_corsica_from_france(geo_data):
    """
    Separates Corsica polygons from mainland France (FR),
    generating a dedicated GeoJSON feature with ISO2='CO'.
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
        # Bounding box Corsica: lon 8.4-9.7, lat 41.2-43.2
        if 8.4 <= min_lon and max_lon <= 9.7 and 41.2 <= min_lat and max_lat <= 43.2:
            corsica_polys.append(poly)
        else:
            mainland_polys.append(poly)

    if not corsica_polys:
        return geo_data

    fr_feat["geometry"]["coordinates"] = mainland_polys

    co_feat = {
        "type": "Feature",
        "properties": {
            "ISO2": "CO", "ISO3": "COR", "NAME": "Corsica", "FIPS": "CO"
        },
        "geometry": {"type": "MultiPolygon", "coordinates": corsica_polys}
    }
    geo_data["features"].append(co_feat)
    return geo_data


def get_feature_centroid(feature):
    """Computes the centroid (lat, lon) of the primary polygon of a GeoJSON feature."""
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

def export_map_png(geo_data, val_dict, regime, period, vmin, vmax, colors, out_path, value_type="load"):
    """Exports European choropleth map to 300 DPI PNG via Matplotlib."""
    cmap = mcolors.LinearSegmentedColormap.from_list(f"{regime}_cmap", colors)
    norm = mcolors.Normalize(vmin=vmin, vmax=vmax)
    regime_name = "Heating" if regime == "heating" else "Cooling"

    if value_type == "absolute":
        unit_label = "GW/°C"
        fmt_str = ".2f"
    elif value_type in ("peak", "load"):
        unit_label = "% of Peak / °C"
        fmt_str = ".2f"
    elif value_type == "baseload":
        unit_label = "% of Baseload / °C"
        fmt_str = ".2f"
    else:
        unit_label = "GW/°C / M hab"
        fmt_str = ".3f"
    fig, ax = plt.subplots(figsize=(8.5, 7.5), dpi=300)
    ax.set_facecolor("#e8f0f6")  # Sea background

    for feature in geo_data.get("features", []):
        props = feature.get("properties", {})
        iso2 = props.get("ISO2") or props.get("ISO_A2") or feature.get("id")
        val = val_dict.get(iso2)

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
                ax.text(lon, lat, f"{float(val):{fmt_str}}", color="#000000",
                        fontsize=7.5, fontweight="bold", ha="center", va="center", zorder=5,
                        path_effects=[pe.withStroke(linewidth=1.8, foreground="#ffffff")])

    ax.set_xlim(-12, 35)
    ax.set_ylim(35, 71)
    ax.set_aspect(1.5)
    ax.axis("off")
    ax.set_title(f"{regime_name} Sensitivity — {period} (Daily Peak, {unit_label})", fontsize=11, fontweight="bold", pad=10)

    sm = plt.cm.ScalarMappable(cmap=cmap, norm=norm)
    sm.set_array([])
    cbar = fig.colorbar(sm, ax=ax, orientation="horizontal", fraction=0.046, pad=0.04, shrink=0.55)
    cbar.ax.tick_params(labelsize=8)
    cbar.set_label(f"Sensitivity ({unit_label})", fontsize=8.5)

    fig.savefig(out_path, bbox_inches="tight", dpi=300)
    plt.close(fig)
    print(f"Wrote PNG map {out_path}")


def build_folium_maps(sens_df, value_type="load"):
    """Generates European choropleth maps (2 periods x heating/cooling) in HTML and PNG."""
    gj_path = download_geojson()
    if gj_path is None or not gj_path.exists():
        print("Folium maps skipped: GeoJSON not available.")
        return

    with open(gj_path, "r", encoding="utf-8") as f:
        geo_data = json.load(f)
    geo_data = split_corsica_from_france(geo_data)

    colors_heating = ["#ffffff", "#fdae61", "#f46d43", "#a50026"]
    colors_cooling = ["#ffffff", "#9ecae1", "#4292c6", "#084594"]

    if value_type == "absolute":
        col_fn = lambda r: f"slope_{r}_gw_c"
        unit_label = "GW/°C"
        fmt_str = ".2f"
        prefix_file = "map_abs"
    elif value_type in ("load", "peak"):
        col_fn = lambda r: f"rel_peak_{r}" if f"rel_peak_{r}" in sens_df.columns else f"rel_{r}"
        unit_label = "% of Peak / °C"
        fmt_str = ".2f"
        prefix_file = "map"
    elif value_type == "baseload":
        col_fn = lambda r: f"rel_base_{r}"
        unit_label = "% of Baseload / °C"
        fmt_str = ".2f"
        prefix_file = "map_base"
    else:
        col_fn = lambda r: f"rel_hab_{r}"
        unit_label = "GW/°C / M hab"
        fmt_str = ".3f"
        prefix_file = "map_hab"

    # Global locked limits across periods for direct comparability
    limits = {}
    for regime in ["heating", "cooling"]:
        sub_reg = sens_df[sens_df["period"].isin(PERIODS)]
        s = pd.to_numeric(sub_reg[col_fn(regime)], errors="coerce").dropna()
        if s.empty:
            vmin, vmax = 0.0, 1.0
        else:
            vmin = float(s.min())
            vmax = float(s.max())
            if vmin >= vmax:
                vmax = vmin + (0.5 if value_type in ("absolute", "peak", "load", "baseload") else 0.05)
        limits[regime] = (vmin, vmax)

    for period in PERIODS:
        for regime in ["heating", "cooling"]:
            sub = sens_df[sens_df["period"] == period]
            if sub.empty:
                continue

            col_rel = col_fn(regime)
            regime_name = "Heating" if regime == "heating" else "Cooling"
            vmin, vmax = limits[regime]

            colors = colors_heating if regime == "heating" else colors_cooling
            colormap = LinearColormap(
                colors=colors,
                vmin=vmin,
                vmax=vmax,
                caption=f"{regime_name} Sensitivity {period} (Daily Peak, {unit_label})"
            )

            val_dict = dict(zip(sub["country"], sub[col_rel]))

            m = folium.Map(
                location=[53.0, 15.0],
                zoom_start=4,
                tiles="https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
                attr="Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ"
            )

            def make_style_fn(v_dict, cmap):
                def style_function(feature):
                    props = feature.get("properties", {})
                    iso2 = props.get("ISO2") or props.get("ISO_A2") or feature.get("id")
                    val = v_dict.get(iso2)
                    if val is not None and pd.notna(val):
                        return {
                            "fillColor": cmap(float(val)),
                            "color": "#ffffff",
                            "weight": 1.2,
                            "fillOpacity": 0.85,
                        }
                    return {
                        "fillColor": "#b8b8b8",
                        "color": "#ffffff",
                        "weight": 0.8,
                        "fillOpacity": 0.55,
                    }
                return style_function

            folium.GeoJson(
                geo_data,
                name=f"{regime_name} {period} Daily ({value_type})",
                style_function=make_style_fn(val_dict, colormap),
            ).add_to(m)

            # Numeric DivIcon overlay at polygon centroids
            for feature in geo_data.get("features", []):
                props = feature.get("properties", {})
                iso2 = props.get("ISO2") or props.get("ISO_A2") or feature.get("id")
                val = val_dict.get(iso2)
                if val is not None and pd.notna(val):
                    pos = CENTROID_OVERRIDES.get(iso2) or get_feature_centroid(feature)
                    if pos is not None:
                        folium.Marker(
                            location=[pos[0], pos[1]],
                            icon=DivIcon(
                                icon_size=(50, 20),
                                icon_anchor=(25, 10),
                                html=(
                                    f'<div style="font-size: 10pt; font-weight: bold; color: #000000; '
                                    f'text-align: center; line-height: 1; pointer-events: none; '
                                    f'text-shadow: 1px 1px 2px #ffffff, -1px -1px 2px #ffffff, '
                                    f'1px -1px 2px #ffffff, -1px 1px 2px #ffffff;">{float(val):{fmt_str}}</div>'
                                ),
                            ),
                        ).add_to(m)

            colormap.add_to(m)

            legend_css = folium.Element("""
            <style>
                .legend, #legend, .folium-legend {
                    position: fixed !important;
                    top: 25px !important;
                    right: 25px !important;
                    left: auto !important;
                    bottom: auto !important;
                    z-index: 9999 !important;
                    background-color: rgba(255, 255, 255, 0.88);
                    padding: 8px 14px;
                    border-radius: 6px;
                    box-shadow: 0 1px 6px rgba(0,0,0,0.3);
                }
            </style>
            """)
            m.get_root().html.add_child(legend_css)

            fname = OUT_DIR / f"{prefix_file}_{regime}_{period.replace('-', '_')}_daily.html"
            m.save(str(fname))
            print(f"Wrote map {fname}")

            fname_png = OUT_DIR / f"{prefix_file}_{regime}_{period.replace('-', '_')}_daily.png"
            export_map_png(geo_data, val_dict, regime, period, vmin, vmax, colors, fname_png, value_type=value_type)


def build_comparison_table(sens_df):
    """Creates comparative data table across periods for slopes and normalized sensitivities."""
    p_names = list(PERIODS.keys())
    if len(p_names) < 2:
        return None
    p1, p2 = p_names[0], p_names[1]

    sub_p1 = sens_df[sens_df["period"] == p1].set_index("country")
    sub_p2 = sens_df[sens_df["period"] == p2].set_index("country")
    all_countries = sorted(list(set(sub_p1.index).union(set(sub_p2.index))))

    rows = []
    for c in all_countries:
        r1 = sub_p1.loc[c] if c in sub_p1.index else None
        r2 = sub_p2.loc[c] if c in sub_p2.index else None
        tb = (r1["t_bas"] if r1 is not None else None) or (r2["t_bas"] if r2 is not None else None)
        th = (r1["t_haut"] if r1 is not None else None) or (r2["t_haut"] if r2 is not None else None)

        rows.append({
            "country": c,
            "t_bas": tb,
            "t_haut": th,
            "mean_baseload_gw_period1": r1.get("mean_baseload_gw") if r1 is not None else None,
            "mean_baseload_gw_period2": r2.get("mean_baseload_gw") if r2 is not None else None,
            "mean_daily_peak_load_gw_period1": r1.get("mean_daily_peak_load_gw") if r1 is not None else None,
            "mean_daily_peak_load_gw_period2": r2.get("mean_daily_peak_load_gw") if r2 is not None else None,
            "slope_heating_gw_c_period1": r1.get("slope_heating_gw_c") if r1 is not None else None,
            "slope_heating_gw_c_period2": r2.get("slope_heating_gw_c") if r2 is not None else None,
            "slope_cooling_gw_c_period1": r1.get("slope_cooling_gw_c") if r1 is not None else None,
            "slope_cooling_gw_c_period2": r2.get("slope_cooling_gw_c") if r2 is not None else None,
            "rel_base_heating_period1": r1.get("rel_base_heating") if r1 is not None else None,
            "rel_base_heating_period2": r2.get("rel_base_heating") if r2 is not None else None,
            "rel_base_cooling_period1": r1.get("rel_base_cooling") if r1 is not None else None,
            "rel_base_cooling_period2": r2.get("rel_base_cooling") if r2 is not None else None,
            "rel_peak_heating_period1": r1.get("rel_peak_heating") if r1 is not None else None,
            "rel_peak_heating_period2": r2.get("rel_peak_heating") if r2 is not None else None,
            "rel_peak_cooling_period1": r1.get("rel_peak_cooling") if r1 is not None else None,
            "rel_peak_cooling_period2": r2.get("rel_peak_cooling") if r2 is not None else None,
            "rel_hab_heating_period1": r1.get("rel_hab_heating") if r1 is not None else None,
            "rel_hab_heating_period2": r2.get("rel_hab_heating") if r2 is not None else None,
            "rel_hab_cooling_period1": r1.get("rel_hab_cooling") if r1 is not None else None,
            "rel_hab_cooling_period2": r2.get("rel_hab_cooling") if r2 is not None else None,
        })
    return pd.DataFrame(rows)

# ------------------------------ main ------------------------------------

OUT_DIR.mkdir(parents=True, exist_ok=True)
all_scans = []
best_thresholds = {}
sensitivity_records = []

for country in COUNTRIES:
    try:
        load_res = load_load_daily_max(country)
        if load_res is None:
            print(f"[{country}] no load files in {LOAD_DIR}, skipping.")
            continue
        df_load, s_hourly = load_res
        s_temp = load_temp_daily_mean(country)
        if s_temp is None:
            print(f"[{country}] temperature data missing in {TEMP_FILE}, skipping.")
            continue

        merged = pd.concat([df_load, s_temp], axis=1, sort=True).dropna()
        if merged.empty:
            print(f"[{country}] load/temperature intersection empty, skipping.")
            continue

        df = apply_filters_daily(merged, country)
        if df.empty:
            print(f"[{country}] no data after daily filters, skipping.")
            continue

        pop_m = load_country_population(country)

        th_bas_cfg, th_haut_cfg, is_explicit_daily = thresholds_for(country)
        t_bas, t_haut = th_bas_cfg, th_haut_cfg

        # 1. Threshold scanning & scatter plot
        if PRINT_SCAN:
            scan_res = scan_thresholds_full(df, country)
            if not scan_res.empty:
                all_scans.append(scan_res.head(5))
                scanned_tb = float(scan_res.iloc[0]["t_bas"])
                scanned_th = float(scan_res.iloc[0]["t_haut"])
                best_thresholds[country] = [scanned_tb, scanned_th]
                if USE_SCANNED or not is_explicit_daily:
                    t_bas, t_haut = scanned_tb, scanned_th

        src_label = "configured (daily)" if (is_explicit_daily and not USE_SCANNED) else (
            "scanned" if (PRINT_SCAN and country in best_thresholds) else "default"
        )
        print(f"[{country}] Operational thresholds: t_bas={t_bas}°C, t_haut={t_haut}°C ({src_label})")
        build_html(df, country, t_bas, t_haut)

        # 2. Sensitivity per period (baseload = all-hour mean, peak = working-day mean daily peak)
        for p_name, (y_start, y_end) in PERIODS.items():
            p_mask_hourly = (s_hourly.index.year >= y_start) & (s_hourly.index.year <= y_end)
            p_base_mean = float(s_hourly.loc[p_mask_hourly].mean()) if p_mask_hourly.any() else np.nan
            p_mask_load = (df.index.year >= y_start) & (df.index.year <= y_end)
            p_peak_mean = float(df.loc[p_mask_load, "load"].mean()) if p_mask_load.any() else np.nan
            if pd.isna(p_peak_mean) or p_peak_mean <= 0 or pd.isna(p_base_mean) or p_base_mean <= 0:
                continue

            df_p = df[p_mask_load]
            if len(df_p) < MIN_PTS:
                continue

            heat = df_p[df_p["temp"] <= t_bas]
            cool = df_p[df_p["temp"] >= t_haut]
            r_h = fit_segment(heat)
            r_c = fit_segment(cool)

            slope_h = abs(r_h.slope) if r_h is not None else np.nan
            slope_c = r_c.slope if r_c is not None else np.nan
            rel_h = (slope_h / p_peak_mean * 100.0) if pd.notna(slope_h) else np.nan
            rel_c = (slope_c / p_peak_mean * 100.0) if pd.notna(slope_c) else np.nan
            rel_base_h = (slope_h / p_base_mean * 100.0) if pd.notna(slope_h) else np.nan
            rel_base_c = (slope_c / p_base_mean * 100.0) if pd.notna(slope_c) else np.nan
            rel_hab_h = (slope_h / pop_m) if (pd.notna(slope_h) and pop_m and pop_m > 0) else np.nan
            rel_hab_c = (slope_c / pop_m) if (pd.notna(slope_c) and pop_m and pop_m > 0) else np.nan

            sensitivity_records.append({
                "country": country,
                "period": p_name,
                "mean_daily_peak_load_gw": round(p_peak_mean, 3),
                "mean_baseload_gw": round(p_base_mean, 3),
                "pop_million": round(pop_m, 3) if pop_m else None,
                "t_bas": t_bas, "t_haut": t_haut,
                "slope_heating_gw_c": round(slope_h, 4) if pd.notna(slope_h) else None,
                "slope_cooling_gw_c": round(slope_c, 4) if pd.notna(slope_c) else None,
                "rel_peak_heating": round(rel_h, 3) if pd.notna(rel_h) else None,
                "rel_peak_cooling": round(rel_c, 3) if pd.notna(rel_c) else None,
                "rel_heating": round(rel_h, 3) if pd.notna(rel_h) else None,
                "rel_cooling": round(rel_c, 3) if pd.notna(rel_c) else None,
                "rel_base_heating": round(rel_base_h, 3) if pd.notna(rel_base_h) else None,
                "rel_base_cooling": round(rel_base_c, 3) if pd.notna(rel_base_c) else None,
                "rel_hab_heating": round(rel_hab_h, 4) if pd.notna(rel_hab_h) else None,
                "rel_hab_cooling": round(rel_hab_c, 4) if pd.notna(rel_hab_c) else None,
                "r2_heat": round(r_h.rvalue**2, 4) if r_h is not None else None,
                "r2_cool": round(r_c.rvalue**2, 4) if r_c is not None else None,
                "n_heat": len(heat), "n_cool": len(cool),
            })
    except Exception as e:
        print(f"[{country}] UNEXPECTED ERROR during analysis: {e}. Skipping to next country.")

if all_scans:
    try:
        top5_df = pd.concat(all_scans, ignore_index=True)
        top5_csv = OUT_DIR / "thresholds_scan_top5_daily.csv"
        top5_df.to_csv(top5_csv, index=False)
        print(f"\nWrote {top5_csv}")
    except Exception as e:
        print(f"Error writing {top5_csv}: {e}")

if best_thresholds:
    try:
        yaml_snippet_path = OUT_DIR / "suggested_thresholds_daily.yaml"
        with open(yaml_snippet_path, "w", encoding="utf-8") as f:
            f.write("# Daily peak suggested thresholds (for comparison with hourly):\n")
            yaml.dump({"country_thresholds_daily": best_thresholds}, f, default_flow_style=None)
        print(f"Wrote {yaml_snippet_path}")
    except Exception as e:
        print(f"Error writing {yaml_snippet_path}: {e}")

if sensitivity_records:
    try:
        sens_df = pd.DataFrame(sensitivity_records)
        sens_csv = OUT_DIR / "sensitivity_summary_daily.csv"
        sens_df.to_csv(sens_csv, index=False)
        print(f"Wrote {sens_csv}")

        comp_df = build_comparison_table(sens_df)
        if comp_df is not None:
            comp_csv = OUT_DIR / "sensitivity_comparison_daily.csv"
            comp_df.to_csv(comp_csv, index=False)
            print(f"Wrote {comp_csv}")

        plot_cross_country_comparison(sens_df, "heating", value_type="absolute")
        plot_cross_country_comparison(sens_df, "cooling", value_type="absolute")
        plot_cross_country_comparison(sens_df, "heating", value_type="load")
        plot_cross_country_comparison(sens_df, "cooling", value_type="load")
        plot_cross_country_comparison(sens_df, "heating", value_type="baseload")
        plot_cross_country_comparison(sens_df, "cooling", value_type="baseload")
        plot_cross_country_comparison(sens_df, "heating", value_type="hab")
        plot_cross_country_comparison(sens_df, "cooling", value_type="hab")

        # Build maps for absolute, relative peak load, relative baseload, and per-capita metrics
        build_folium_maps(sens_df, value_type="absolute")
        build_folium_maps(sens_df, value_type="load")
        build_folium_maps(sens_df, value_type="baseload")
        build_folium_maps(sens_df, value_type="hab")
    except Exception as e:
        print(f"Error generating daily comparative reports: {e}")

print("\nDone.")


# if __name__ == "__main__":
#     main()