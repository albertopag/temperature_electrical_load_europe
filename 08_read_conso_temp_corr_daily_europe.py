# -*- coding: utf-8 -*-
"""
08 — Cumulative European Daily Peak Load vs. Weighted Daily Temperature.

Methodology:
  1. Temperature: Daily mean of European population-weighted temperature
     from output_weather_hourly/europe_hourly.parquet.
  2. Load: Synchronous hourly sum of all national loads (converted to UTC),
     aggregated to daily maximum (Cumulative European Daily Peak Load in GW).
  3. Filtering: Monday-Friday working days, holiday deadband (Dec 25 - Jan 06),
     and optional August deadband.
  4. Regression: Evaluates absolute heating and cooling sensitivities (GW/°C)
     using constant thresholds across historical periods.
  5. Outputs: Bokeh HTML interactive scatter plot and publication 300 DPI PNG.
"""

from glob import glob
from pathlib import Path
import yaml

import numpy as np
import pandas as pd
from scipy.stats import linregress
import matplotlib.pyplot as plt

from bokeh.plotting import figure, save, output_file
from bokeh.models import ColumnDataSource, RangeSlider, CustomJS, CustomJSFilter, CDSView, Div, Label
from bokeh.layouts import column
from bokeh.transform import factor_cmap

from plot_common import apply_figure_style, get_widget_stylesheet

# ----------------------------- Config -----------------------------------
with open("config.yaml", "r", encoding="utf-8") as f:
    cfg = yaml.safe_load(f)

COUNTRIES   = cfg["countries"]["default"]
PERIODS     = cfg["correlation"].get("periods", {"2015-2019": [2015, 2019], "2021-2026": [2021, 2026]})
LOAD_DIR    = Path(cfg["paths"]["entsoe_load"])
WEATHER_DIR = Path(cfg["paths"]["output_weather_hourly"])
OUT_DIR     = Path(cfg["paths"]["output_reports"])
OUT_DIR.mkdir(parents=True, exist_ok=True)

MIN_PTS     = cfg["correlation"].get("min_points", 15)
DROP_AUGUST = cfg["correlation"].get("drop_august", True)

# Constant threshold degrees
T_BAS, T_HAUT = 15.0, 20.0


def clean_load_series(s):
    """Drops invalid values and isolates single-timestamp spikes."""
    if s is None or s.empty:
        return s
    s = s[s > 0].copy()
    prev_s = s.shift(1)
    next_s = s.shift(-1)
    spikes = (s > 1.25 * prev_s) & (s > 1.25 * next_s) & (prev_s > 0) & (next_s > 0)
    if spikes.any():
        s.loc[spikes] = float("nan")
        s = s.interpolate(method="time").bfill().ffill()
    return s


def load_european_daily_peak_load():
    """Synchronously sums all national loads in UTC and resamples to daily peak."""
    country_loads = {}
    tz_ref = "UTC"

    for c in COUNTRIES:
        hits = sorted(glob(str(LOAD_DIR / f"load_{c}_*.parquet")))
        if not hits:
            continue
        df = pd.read_parquet(hits[-1])
        s = df["Actual Load"] if "Actual Load" in df.columns else df.iloc[:, 0]
        s = pd.to_numeric(s, errors="coerce").dropna()
        if s.empty:
            continue
        s.index = pd.to_datetime(s.index)
        if s.index.tz is None:
            s.index = s.index.tz_localize("UTC")
        else:
            s.index = s.index.tz_convert(tz_ref)
        s = s.tz_localize(None)
        if s.index.has_duplicates:
            s = s.groupby(s.index).mean()
        s = clean_load_series(s) / 1000.0  # MW -> GW
        country_loads[c] = s.resample("h").mean()

    if not country_loads:
        return None

    df_all = pd.DataFrame(country_loads)
    # Sum active reporting countries at each hour
    eu_hourly = df_all.sum(axis=1, min_count=max(1, int(len(country_loads) * 0.5)))
    eu_daily_peak = eu_hourly.resample("D").max().rename("load")
    return eu_daily_peak


def load_european_daily_mean_temperature():
    """Loads European population-weighted temperature and aggregates to daily mean."""
    eu_temp_file = WEATHER_DIR / "europe_hourly.parquet"
    if not eu_temp_file.exists():
        # Automatically compute if not present
        import subprocess
        print("europe_hourly.parquet not found. Running 01_temp_hourly_europe.py...")
        subprocess.run(["python", "01_temp_hourly_europe.py"], check=True)

    df_temp = pd.read_parquet(eu_temp_file)
    s = df_temp["temp_europe_weighted"]
    s.index = pd.to_datetime(s.index)
    return s.resample("D").mean().rename("temp")


def apply_filters(df):
    """Filters weekdays and holiday deadband."""
    local = df.index
    xmas = ((local.month == 12) & (local.day >= 25)) | ((local.month == 1) & (local.day <= 6))
    mask = (local.weekday < 5) & ~xmas
    if DROP_AUGUST:
        mask &= (local.month != 8)
    return df[mask]


def main():
    s_load = load_european_daily_peak_load()
    s_temp = load_european_daily_mean_temperature()

    if s_load is None or s_temp is None:
        raise SystemExit("Missing load or temperature data for European regression.")

    df = pd.concat([s_load, s_temp], axis=1, sort=True).dropna()
    df = apply_filters(df)
    if df.empty:
        raise SystemExit("No valid data remaining after filtering.")

    colors = cfg["visuals"]["colors"]["regimes"]
    regime = np.where(df["temp"] <= T_BAS, "Heating",
             np.where(df["temp"] >= T_HAUT, "Cooling", "Deadband"))

    source = ColumnDataSource(data=dict(
        x=df["temp"].to_numpy(),
        y=df["load"].to_numpy(),
        year=df.index.year.to_numpy(),
        date=df.index.strftime("%Y-%m-%d").to_numpy(),
        regime=regime,
    ))

    # --- Piecewise Regressions ---
    lines = []
    fits = {}
    for idx_p, (p_name, (y_start, y_end)) in enumerate(PERIODS.items()):
        p_mask = (df.index.year >= y_start) & (df.index.year <= y_end)
        df_p = df[p_mask]
        heat = df_p[df_p["temp"] <= T_BAS]
        cool = df_p[df_p["temp"] >= T_HAUT]

        r_h = linregress(heat["temp"], heat["load"]) if len(heat) >= MIN_PTS else None
        r_c = linregress(cool["temp"], cool["load"]) if len(cool) >= MIN_PTS else None
        fits[p_name] = (r_h, r_c, heat, cool)

        style = "dashed" if idx_p == 0 else "solid"
        sh_str = f"{abs(r_h.slope):.2f} GW/°C (R²={r_h.rvalue**2:.2f}, n={len(heat)})" if r_h else "N/A"
        sc_str = f"{r_c.slope:.2f} GW/°C (R²={r_c.rvalue**2:.2f}, n={len(cool)})" if r_c else "N/A"
        lines.append(f"<b>{p_name} ({style})</b>: Heating = {sh_str} | Cooling = {sc_str}")
        print(f"[{p_name}] Heating: {sh_str} (T ≤ {T_BAS}°C) | Cooling: {sc_str} (T ≥ {T_HAUT}°C)")

    # --- 1. Interactive Bokeh HTML ---
    y0, y1 = int(df.index.year.min()), int(df.index.year.max())
    slider = RangeSlider(start=y0, end=y1, value=(y0, y1), step=1, title="Filter Years",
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
        title="Europe Aggregate — Daily Peak Load vs Weighted Mean Temperature",
        x_axis_label="European Daily Mean Temperature (°C)",
        y_axis_label="Cumulative European Daily Peak Load (GW)",
        width=940, height=540, tools="pan,wheel_zoom,box_zoom,reset,save"
    )
    p.scatter("x", "y", source=source, view=view, size=4, alpha=0.45,
              color=factor_cmap("regime", [colors["heating"], colors["cooling"], colors["deadband"]],
                                ["Heating", "Cooling", "Deadband"]),
              legend_field="regime")

    for idx_p, (p_name, (r_h, r_c, heat, cool)) in enumerate(fits.items()):
        dash = "dashed" if idx_p == 0 else "solid"
        if r_h:
            xh = np.array([float(heat["temp"].min()), float(T_BAS)])
            p.line(xh, r_h.slope * xh + r_h.intercept, color="#000000", line_width=2.5, line_dash=dash,
                   legend_label=f"Heating {p_name}")
        if r_c:
            xc = np.array([float(T_HAUT), float(cool["temp"].max())])
            p.line(xc, r_c.slope * xc + r_c.intercept, color="#000000", line_width=2.5, line_dash=dash,
                   legend_label=f"Cooling {p_name}")

    p.add_layout(Label(x=10, y=10, x_units="screen", y_units="screen",
                       text=f"Thresholds: T_bas={T_BAS}°C, T_haut={T_HAUT}°C",
                       text_font_size="11pt", text_color="#555555"))
    p.legend.location = "top_center"
    apply_figure_style(p, cfg)

    slider.js_on_change("value", CustomJS(args=dict(source=source), code="source.change.emit();"))
    summary = Div(text="<b>European Absolute Sensitivities (GW/°C):</b><br>" + "<br>".join(lines),
                  styles={"font-size": "13px", "margin-top": "8px"})

    out_html = OUT_DIR / "temp_vs_conso_europe_daily_peak.html"
    output_file(out_html, title="Europe Aggregate — Daily Peak Load vs Temp")
    save(column(slider, p, summary))
    print(f"Wrote {out_html}")

    # --- 2. Static Publication PNG (300 DPI) ---
    fig, ax = plt.subplots(figsize=(8.5, 5.2), dpi=300)
    ax.scatter(df["temp"], df["load"], c="#2b8cbe", alpha=0.35, s=12, edgecolors="none", label="Daily Working Days")
    for idx_p, (p_name, (r_h, r_c, heat, cool)) in enumerate(fits.items()):
        ls = "--" if idx_p == 0 else "-"
        if r_h:
            xh = np.array([float(heat["temp"].min()), float(T_BAS)])
            ax.plot(xh, r_h.slope * xh + r_h.intercept, color="#b10026", linestyle=ls, linewidth=2.0,
                    label=f"Heating {p_name} ({abs(r_h.slope):.1f} GW/°C)")
        if r_c:
            xc = np.array([float(T_HAUT), float(cool["temp"].max())])
            ax.plot(xc, r_c.slope * xc + r_c.intercept, color="#045a8d", linestyle=ls, linewidth=2.0,
                    label=f"Cooling {p_name} ({r_c.slope:.1f} GW/°C)")

    ax.set_title("Europe Aggregate: Cumulative Daily Peak Load vs. Weighted Temperature", fontsize=11, fontweight="bold", pad=10)
    ax.set_xlabel("European Population-Weighted Daily Mean Temperature (°C)", fontsize=9)
    ax.set_ylabel("Cumulative European Daily Peak Load (GW)", fontsize=9)
    ax.grid(True, linestyle=":", alpha=0.55)
    ax.legend(loc="upper center", fontsize=8, framealpha=0.9)
    fig.tight_layout()
    out_png = OUT_DIR / "temp_vs_conso_europe_daily_peak.png"
    fig.savefig(out_png, dpi=300)
    plt.close(fig)
    print(f"Wrote {out_png}")


if __name__ == "__main__":
    main()