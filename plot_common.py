"""
Libreria grafica e loader condiviso per la pipeline multi-paese.

Fornisce:
  - Caricamento configurazione unificata (config.yaml).
  - Lettura matrici multi-paese (parquet / pickle / csv).
  - Applicazione coerente di stili, font e colori alle figure Bokeh.
  - Generazione di fogli di stile (InlineStyleSheet) per widget e tabelle Bokeh.
"""

import calendar
from pathlib import Path

import yaml
import pandas as pd
from bokeh.models import InlineStyleSheet


def load_config(config_path="config.yaml"):
    """Carica il dizionario di configurazione da config.yaml."""
    p = Path(config_path)
    if not p.exists():
        return {}
    with open(p, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def read_monthly_matrix(path):
    """Legge la matrice mensile (parquet / pickle / csv) con indice datetime
    e colonne MultiIndex (country, stat)."""
    path = Path(path)
    suf = path.suffix.lower()
    if suf == ".parquet":
        df = pd.read_parquet(path)
    elif suf in (".pkl", ".pickle"):
        df = pd.read_pickle(path)
    elif suf == ".csv":
        # CSV: header MultiIndex a 2 righe (country, stat), prima colonna = time
        df = pd.read_csv(path, header=[0, 1], index_col=0, parse_dates=[0])
    else:
        raise ValueError(f"estensione non gestita: {suf}")
    df.index = pd.to_datetime(df.index)
    return df


def available_countries(df):
    """Elenco dei paesi (livello 0 delle colonne), ordine di apparizione."""
    return list(dict.fromkeys(df.columns.get_level_values(0)))


def load_month_data(df, country, year_min=None, year_max=None):
    """Ritorna (DATA, months, (vmin, vmax), (ylo, yhi)) per UN paese.

    df      : matrice mensile gia' letta (read_monthly_matrix)
    country : chiave del livello 0 delle colonne (es. "IT")

    DATA[str(mese)] = {year:[...], low:[...], mean:[...], high:[...]}
    vmin/vmax : range delle MEDIE (per la scala colore)
    ylo/yhi   : min e max assoluti nel periodo (per stripe a tutta altezza)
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
        # Rimuove righe con valori mancanti per evitare crash in JavaScript / Bokeh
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


# ----------------------- Stili e Componenti Bokeh -----------------------
def apply_figure_style(fig, cfg):
    """Applica tipografia, colori sfondo e griglia a una figure Bokeh secondo config.yaml."""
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
    """Genera l'InlineStyleSheet per DataTable basato sui font definiti in config.yaml."""
    fonts = cfg.get("visuals", {}).get("fonts", {})
    fs_head = fonts.get("table_head", "14px")
    fs_cell = fonts.get("table_cell", "14px")
    return InlineStyleSheet(css=f"""
        .slick-header-column {{ font-size: {fs_head}; font-weight: 700; }}
        .slick-cell {{ font-size: {fs_cell}; }}
    """)


def get_widget_stylesheet(cfg, widget_type="select"):
    """Genera l'InlineStyleSheet per widget Bokeh (Select, RangeSlider, ecc.)."""
    fonts = cfg.get("visuals", {}).get("fonts", {})
    fs = fonts.get(widget_type, "15px")
    return InlineStyleSheet(css=f"""
        :host {{ font-size: {fs}; }}
        label, .bk-slider-title {{ font-size: {fs}; }}
        select, .bk-input {{ font-size: {fs}; }}
    """)
