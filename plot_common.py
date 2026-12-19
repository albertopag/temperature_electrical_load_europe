"""
Graphics library and shared data loader for the multi-country pipeline.

Provides:
  - Unified configuration loading (config.yaml).
  - Multi-country matrix reading (parquet / pickle / csv).
  - Consistent application of styles, typography, and colors to Bokeh figures.
  - Generation of stylesheets (InlineStyleSheet) for Bokeh widgets and tables.
"""

import calendar
from pathlib import Path

import yaml
import pandas as pd
from bokeh.models import InlineStyleSheet


def load_config(config_path="config.yaml"):
    """Loads configuration dictionary from config.yaml."""
    p = Path(config_path)
    if not p.exists():
        return {}
    with open(p, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def read_monthly_matrix(path):
    """Reads monthly matrix (parquet / pickle / csv) with datetime index
    and MultiIndex columns (country, stat)."""
    path = Path(path)
    suf = path.suffix.lower()
    if suf == ".parquet":
        df = pd.read_parquet(path)
    elif suf in (".pkl", ".pickle"):
        df = pd.read_pickle(path)
    elif suf == ".csv":
        # CSV: 2-row MultiIndex header (country, stat), first column = time
        df = pd.read_csv(path, header=[0, 1], index_col=0, parse_dates=[0])
    else:
        raise ValueError(f"Unsupported file extension: {suf}")
    df.index = pd.to_datetime(df.index)
    return df


def available_countries(df):
    """List of countries (column level 0) in order of appearance."""
    return list(dict.fromkeys(df.columns.get_level_values(0)))


def load_month_data(df, country, year_min=None, year_max=None):
    """Returns (DATA, months, (vmin, vmax), (ylo, yhi)) for ONE country.

    df      : pre-loaded monthly matrix (read_monthly_matrix)
    country : column level 0 key (e.g. "IT")

    DATA[str(mese)] = {year:[...], low:[...], mean:[...], high:[...]}
    vmin/vmax : range of MEAN values (for dynamic colormap)
    ylo/yhi   : absolute min and max in period (for full-height stripes)
    """
    sub = df[country].copy()          # colonne (min, mean, max)
    sub["year"] = sub.index.year
    sub["month"] = sub.index.month
    if year_min is not None:
        sub = sub[sub["year"] >= year_min]
    if year_max is not None:
        sub = sub[sub["year"] <= year_max]

    DATA = {}
    for m in range(1, 13):
        g = sub[sub["month"] == m].sort_values("year")
        # Remove rows with missing values to avoid crashes in JavaScript / Bokeh
        valid_mask = g["min"].notna() & g["mean"].notna() & g["max"].notna()
        g_valid = g[valid_mask]
        if g_valid.empty:
            continue
        DATA[str(m)] = {
            "year": g_valid["year"].astype(int).tolist(),
            "low":  g_valid["min"].round(2).tolist(),
            "mean": g_valid["mean"].round(2).tolist(),
            "high": g_valid["max"].round(2).tolist(),
        }

    months = sorted(int(k) for k in DATA)
    clean_mean = sub["mean"].dropna()
    clean_min = sub["min"].dropna()
    clean_max = sub["max"].dropna()
    vmin = float(clean_mean.min()) if not clean_mean.empty else 0.0
    vmax = float(clean_mean.max()) if not clean_mean.empty else 1.0
    ylo = float(clean_min.min()) if not clean_min.empty else 0.0
    yhi = float(clean_max.max()) if not clean_max.empty else 1.0
    return DATA, months, (vmin, vmax), (ylo, yhi)


def month_options(months):
    return [(str(m), calendar.month_name[m]) for m in months]


# ----------------------- Bokeh Styles and Components -----------------------
def apply_figure_style(fig, cfg):
    """Applies typography, background colors, and grid styling to a Bokeh figure per config.yaml."""
    fonts = cfg.get("visuals", {}).get("fonts", {})
    colors = cfg.get("visuals", {}).get("colors", {})

    if "background" in colors:
        fig.background_fill_color = colors["background"]
    if hasattr(fig, "grid"):
        if "grid" in colors:
            fig.grid.grid_line_color = colors["grid"]
        if "grid_minor" in colors:
            fig.grid.minor_grid_line_color = colors["grid_minor"]

    if fig.title and "title" in fonts:
        fig.title.text_font_size = fonts["title"]

    if "axis_label" in fonts:
        if hasattr(fig.xaxis, "axis_label_text_font_size"):
            fig.xaxis.axis_label_text_font_size = fonts["axis_label"]
        if hasattr(fig.yaxis, "axis_label_text_font_size"):
            fig.yaxis.axis_label_text_font_size = fonts["axis_label"]

    if "ticks" in fonts:
        if hasattr(fig.xaxis, "major_label_text_font_size"):
            fig.xaxis.major_label_text_font_size = fonts["ticks"]
        if hasattr(fig.yaxis, "major_label_text_font_size"):
            fig.yaxis.major_label_text_font_size = fonts["ticks"]


def get_table_stylesheet(cfg):
    """Generates InlineStyleSheet for DataTable based on typography defined in config.yaml."""
    fonts = cfg.get("visuals", {}).get("fonts", {})
    fs_head = fonts.get("table_head", "14px")
    fs_cell = fonts.get("table_cell", "14px")
    return InlineStyleSheet(css=f"""
        .slick-header-column {{ font-size: {fs_head}; font-weight: 700; }}
        .slick-cell {{ font-size: {fs_cell}; }}
    """)


def get_widget_stylesheet(cfg, widget_type="select"):
    """Generates InlineStyleSheet for Bokeh widgets (Select, RangeSlider, etc.)."""
    fonts = cfg.get("visuals", {}).get("fonts", {})
    fs = fonts.get(widget_type, "15px")
    return InlineStyleSheet(css=f"""
        :host {{ font-size: {fs}; }}
        label, .bk-slider-title {{ font-size: {fs}; }}
        select, .bk-input {{ font-size: {fs}; }}
    """)
