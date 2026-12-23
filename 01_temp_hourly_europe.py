# -*- coding: utf-8 -*-
"""
European Hourly Population-Weighted Ambient Temperature Aggregator.

Combines all available country-level temperature series into a single
time series representing the population-weighted European hourly temperature.

Methodology:
  1. Ingests national hourly weighted temperatures (from country_hourly.parquet
     or reconstructed from weather cache files).
  2. Obtains country populations from europe_country_populations_2025.csv or city files.
  3. Computes the hourly European population-weighted mean:
       T_EU(t) = sum(w_c * T_c(t)) / sum(w_c for c with non-null T_c(t))
  4. Exports output_weather_hourly/europe_hourly.parquet and .csv.
"""

import csv
import re
from pathlib import Path
import yaml
import pandas as pd

# ----------------------------- Config -----------------------------------
with open("config.yaml", "r", encoding="utf-8") as f:
    cfg = yaml.safe_load(f)

COUNTRIES   = cfg["countries"]["default"]
CITIES_DIR  = Path(cfg["paths"].get("cities_dir", "input_cities"))
CSV_TMPL    = cfg["paths"]["cities_template"]
CACHE_DIR   = Path(cfg["paths"]["cache_weather_hourly"])
OUT_DIR     = Path(cfg["paths"]["output_weather_hourly"])
FMT         = cfg["paths"].get("storage_format", "parquet")
EXT         = f".{FMT}" if FMT == "parquet" else ".pkl"

POP_FILE    = CITIES_DIR / "europe_country_populations_2025.csv"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def slug(s):
    s = re.sub(r"[\\/\s]+", "_", str(s).strip())
    return re.sub(r"[^\w.\-]", "", s, flags=re.UNICODE)


def load_populations():
    """Loads country population in millions from CSV or city regional sums."""
    pops = {}
    if POP_FILE.exists():
        with open(POP_FILE, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                cc = r.get("country_code", "").strip()
                inh = r.get("inhabitants", "").strip()
                if cc and inh:
                    pops[cc] = float(inh) / 1_000_000

    # Fallback / fill from cities_{country}.csv regional populations
    for country in COUNTRIES:
        if country not in pops:
            csv_path = CITIES_DIR / CSV_TMPL.format(country=country)
            if csv_path.exists():
                with open(csv_path, newline="", encoding="utf-8") as f:
                    rows = list(csv.DictReader(f))
                    p_sum = sum(float(r["popolazione_regione"]) for r in rows if r.get("popolazione_regione"))
                    if p_sum > 0:
                        pops[country] = p_sum / 1_000_000
    return pops


def load_country_temperatures():
    """Loads hourly country temperature series."""
    national_file = OUT_DIR / f"country_hourly{EXT}"
    if national_file.exists():
        df = pd.read_parquet(national_file) if FMT == "parquet" else pd.read_pickle(national_file)
        temps = {}
        for c in COUNTRIES:
            if (c, "mean_weighted") in df.columns:
                s = df[(c, "mean_weighted")].dropna()
                if not s.empty:
                    temps[c] = s
            elif (c, "mean_simple") in df.columns:
                s = df[(c, "mean_simple")].dropna()
                if not s.empty:
                    temps[c] = s
        if temps:
            return pd.DataFrame(temps)

    # Fallback to reading raw cached station files
    series = {}
    for country in COUNTRIES:
        csv_path = CITIES_DIR / CSV_TMPL.format(country=country)
        if not csv_path.exists():
            continue
        with open(csv_path, newline="", encoding="utf-8") as f:
            cities = [r["capoluogo"] for r in csv.DictReader(f)]
        c_frames = []
        for city in cities:
            hits = sorted(CACHE_DIR.glob(f"{country}_{slug(city)}_*_*{EXT}"))
            if hits:
                f_df = pd.read_parquet(hits[-1]) if FMT == "parquet" else pd.read_pickle(hits[-1])
                if "temp" in f_df:
                    c_frames.append(f_df["temp"])
        if c_frames:
            series[country] = pd.concat(c_frames, axis=1).mean(axis=1)
    return pd.DataFrame(series)


def main():
    pops = load_populations()
    df_temps = load_country_temperatures()

    if df_temps.empty:
        raise SystemExit("No country hourly temperature series available to aggregate.")

    common_countries = [c for c in df_temps.columns if c in pops]
    print(f"Aggregating {len(common_countries)} European countries with population weights:")
    for c in sorted(common_countries):
        print(f"  {c}: {pops[c]:.2f}M inhabitants")

    df_sub = df_temps[common_countries].copy()
    w = pd.Series({c: pops[c] for c in common_countries})

    # Hourly population-weighted European temperature
    num = df_sub.mul(w.values, axis=1).sum(axis=1, min_count=1)
    den = df_sub.notna().mul(w.values, axis=1).sum(axis=1).where(lambda x: x > 0)
    temp_eu = num / den

    total_pop = sum(pops[c] for c in common_countries)
    coverage_pop_pct = (den / total_pop) * 100.0

    out_df = pd.DataFrame({
        "temp_europe_weighted": temp_eu,
        "active_population_million": den,
        "coverage_pct": coverage_pop_pct
    })
    out_df.index.name = "time"

    out_parquet = OUT_DIR / f"europe_hourly{EXT}"
    out_csv = OUT_DIR / "europe_hourly.csv"
    out_df.to_parquet(out_parquet) if FMT == "parquet" else out_df.to_pickle(out_parquet)
    out_df.to_csv(out_csv)

    print(f"\nWrote European hourly temperature to:\n  {out_parquet}\n  {out_csv}")


if __name__ == "__main__":
    main()