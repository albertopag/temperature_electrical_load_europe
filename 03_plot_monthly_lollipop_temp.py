"""
Multi-country colored lollipop / dumbbell charts with centralized parameters in config.yaml.

Reads the monthly matrix from 02_temp_daily.py (country_monthly.parquet) and generates
ONE interactive Bokeh HTML chart per country: {country}_month_lollipop.html.
Additionally exports static 150 DPI PNG charts for each month and country in output_lollipop/png/{country}/.
"""

import re
import calendar
from pathlib import Path
import yaml
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.colors as mcolors
import matplotlib.cm as cm

from bokeh.io import output_file, save
from bokeh.layouts import column
from bokeh.models import (ColumnDataSource, CustomJS, Select, HoverTool,
                          ColorBar, Div, InlineStyleSheet)
from bokeh.palettes import Turbo256
from bokeh.plotting import figure
from bokeh.transform import linear_cmap

from plot_common import (read_monthly_matrix, available_countries,
                         load_month_data, month_options)

# ------------------------------ config ----------------------------------
with open("config.yaml", "r", encoding="utf-8") as f:
    cfg = yaml.safe_load(f)

FMT       = cfg["paths"].get("storage_format", "parquet")
EXT       = f".{FMT}" if FMT == "parquet" else ".pkl"
MATRIX    = Path(cfg["paths"]["output_weather_daily"]) / f"country_monthly{EXT}"
COUNTRIES = cfg["countries"]["default"]
OUT_DIR   = Path(cfg["paths"]["output_lollipop"])
NAMES     = cfg.get("countries", {}).get("names", {})

YEAR_MIN = 2000
YEAR_MAX = None
CAP      = 0.20

# ------------------------------ visuals ---------------------------------
fonts          = cfg["visuals"]["fonts"]
colors         = cfg["visuals"]["colors"]
FS_TITLE       = fonts["title"]
FS_AXIS_LABEL  = fonts["axis_label"]
FS_TICKS       = fonts["ticks"]
FS_CBAR_TITLE  = fonts["cbar_title"]
FS_CBAR_TICKS  = fonts["cbar_ticks"]
FS_SELECT      = fonts["select"]
FS_CAPTION     = fonts["caption"]

def _parse_pt(val, default):
    """Extracts numeric value from strings like '20pt' or '14px'."""
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        cleaned = re.sub(r"[^\d.]", "", val)
        if cleaned:
            return float(cleaned)
    return float(default)


def export_month_png(country, country_name, m, d, png_path):
    """Exports a single month to PNG format maintaining the lollipop style and adaptive colormap."""
    years = np.array(d["year"])
    lows = np.array(d["low"])
    means = np.array(d["mean"])
    highs = np.array(d["high"])

    if len(means) == 0:
        return

    lo, hi = float(np.min(means)), float(np.max(means))
    if hi == lo:
        hi = lo + 1e-6

    cmap = plt.get_cmap("turbo")
    norm = mcolors.Normalize(vmin=lo, vmax=hi)

    bg_col = colors.get("background", "#faf9fb")
    grid_col = colors.get("grid", "#dcdce4")
    grid_minor_col = colors.get("grid_minor", "#eeeef3")

    fig, ax = plt.subplots(figsize=(9.2, 4.7), dpi=150)
    fig.patch.set_facecolor(bg_col)
    ax.set_facecolor(bg_col)

    ax.grid(True, which="major", color=grid_col, linestyle="-", linewidth=0.8, alpha=0.8)
    ax.grid(True, which="minor", color=grid_minor_col, linestyle=":", linewidth=0.5, alpha=0.5)
    # ax.minorticks_on()
    ax.set_axisbelow(True)

    # Segmenti verticali (stem) e cappelli orizzontali (caps)
    for y, l, m_val, h in zip(years, lows, means, highs):
        col = cmap(norm(m_val))
        ax.plot([y, y], [l, h], color=col, linewidth=5.5, alpha=0.9, solid_capstyle="round", zorder=3)
        ax.plot([y - CAP, y + CAP], [l, l], color=col, linewidth=2.5, zorder=3)
        ax.plot([y - CAP, y + CAP], [h, h], color=col, linewidth=2.5, zorder=3)

    # Pallini centrali della media
    ax.scatter(years, means, c=means, cmap=cmap, norm=norm, s=80, edgecolors="white", linewidths=1.2, zorder=4)

    month_name = calendar.month_name[m]
    # display_country = f"{country_name} ({country})" if country_name != country else country
    display_country = f"{country_name}"
    # ax.set_title(f"{display_country} — {month_name} — min/mean/max temp per year",
                 # fontsize=_parse_pt(FS_TITLE, 14), pad=10, fontweight="bold", color="#222222")
    ax.set_title(f"{display_country} — {month_name}",
                 fontsize=_parse_pt(FS_TITLE, 14), pad=10, fontweight="bold", color="#222222")
    ax.set_xlabel("year", fontsize=_parse_pt(FS_AXIS_LABEL, 11), labelpad=6)
    ax.set_ylabel("temperature (°C)", fontsize=_parse_pt(FS_AXIS_LABEL, 11), labelpad=6)
    ax.tick_params(axis="both", labelsize=_parse_pt(FS_TICKS, 9))

    sm = cm.ScalarMappable(norm=norm, cmap=cmap)
    sm.set_array([])
    cbar = fig.colorbar(sm, ax=ax, fraction=0.035, pad=0.02)
    cbar.set_label(f"mean temp [°C]"    , fontsize=_parse_pt(FS_CBAR_TITLE, 10))
    cbar.ax.tick_params(labelsize=_parse_pt(FS_CBAR_TICKS, 8))

    fig.tight_layout()
    png_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(png_path, facecolor=fig.get_facecolor(), edgecolor="none")
    plt.close(fig)


def build_country_html(df, country):
    DATA, months, (vmin, vmax), (ylo, yhi) = load_month_data(
        df, country, YEAR_MIN, YEAR_MAX)
    if not months:
        print(f"[{country}] no monthly data, skipping.")
        return
    m0 = months[0]

    def cds(m):
        d = DATA[str(m)]
        yl = [y - CAP for y in d["year"]]
        yr = [y + CAP for y in d["year"]]
        return dict(year=d["year"], low=d["low"], mean=d["mean"], high=d["high"],
                    yl=yl, yr=yr)

    def mean_range(m):
        mv = DATA[str(m)]["mean"]
        if not mv:
            return (0.0, 1.0)
        lo, hi = float(min(mv)), float(max(mv))
        return (lo, hi + 1e-6) if hi == lo else (lo, hi)

    src = ColumnDataSource(cds(m0))
    lo0, hi0 = mean_range(m0)
    cmap = linear_cmap("mean", Turbo256, lo0, hi0)   # per-month adaptive color scale

    p = figure(height=470, width=920, tools="pan,box_zoom,wheel_zoom,reset,save",
               toolbar_location="above", x_axis_label="Year",
               y_axis_label="Temperature (°C)",
               title=f"{country} Temperature — Annual Min / Mean / Max",
               background_fill_color=colors["background"])

    p.segment("year", "low", "year", "high", source=src, color=cmap, line_width=7,
              line_alpha=0.9)
    p.segment("yl", "low",  "yr", "low",  source=src, color=cmap, line_width=3)
    p.segment("yl", "high", "yr", "high", source=src, color=cmap, line_width=3)
    dots = p.scatter("year", "mean", source=src, size=13, color=cmap,
                     line_color="white", line_width=1.5)

    p.grid.grid_line_color = colors["grid"]
    p.grid.minor_grid_line_color = colors["grid_minor"]

    # font sizes for publication readability
    p.title.text_font_size = FS_TITLE
    p.xaxis.axis_label_text_font_size = FS_AXIS_LABEL
    p.yaxis.axis_label_text_font_size = FS_AXIS_LABEL
    p.xaxis.major_label_text_font_size = FS_TICKS
    p.yaxis.major_label_text_font_size = FS_TICKS

    p.add_layout(ColorBar(color_mapper=cmap["transform"], title="Mean °C",
                          width=12, title_text_font_size=FS_CBAR_TITLE,
                          major_label_text_font_size=FS_CBAR_TICKS), "right")

    p.add_tools(HoverTool(renderers=[dots], tooltips=[
        ("Year", "@year"), ("Max", "@high{0.0}°C"),
        ("Mean", "@mean{0.0}°C"), ("Min", "@low{0.0}°C")]))

    select_css = InlineStyleSheet(css=f"""
        :host {{ font-size: {FS_SELECT}; }}
        label {{ font-size: {FS_SELECT}; }}
        select, .bk-input {{ font-size: {FS_SELECT}; }}
    """)
    select = Select(title="Month", value=str(m0), options=month_options(months),
                    stylesheets=[select_css])
    select.js_on_change("value", CustomJS(
        args=dict(src=src, DATA=DATA, cap=CAP, mapper=cmap["transform"]), code="""
        const d = DATA[cb_obj.value];
        if (!d || !d.mean || d.mean.length === 0) {
            return;
        }
        src.data = {year:d.year, low:d.low, mean:d.mean, high:d.high,
                    yl:d.year.map(y=>y-cap), yr:d.year.map(y=>y+cap)};
        const valid = d.mean.filter(v => v !== null && !isNaN(v));
        let lo = valid.length ? Math.min(...valid) : 0;
        let hi = valid.length ? Math.max(...valid) : 1;
        if (hi === lo) hi = lo + 1e-6;
        mapper.low = lo; mapper.high = hi;   // recalculate color scale for selected month
        src.change.emit();
    """))

    out_html = OUT_DIR / f"{country}_month_lollipop.html"
    output_file(out_html, title=f"{country} Monthly — Lollipop")
    save(column(select, p, Div(text="Color = Annual mean temperature.",
                               styles={"font-size": FS_CAPTION})))
    print("Wrote", out_html)

    # Static PNG chart export for each month
    country_name = NAMES.get(country, country)
    png_country_dir = OUT_DIR / "png" / country
    for m in months:
        d = DATA.get(str(m))
        if not d or not d.get("mean"):
            continue
        m_name = calendar.month_name[m]
        png_file = png_country_dir / f"{country}_{m:02d}_{m_name.lower()}_lollipop.png"
        export_month_png(country, country_name, m, d, png_file)
    print(f"[{country}] Wrote {len(months)} monthly PNGs to {png_country_dir}")


def main():
    df = read_monthly_matrix(MATRIX)
    countries = COUNTRIES if COUNTRIES else available_countries(df)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for country in countries:
        build_country_html(df, country)


if __name__ == "__main__":
    main()