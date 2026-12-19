"""
Multi-country hourly ambient temperature — unified pipeline.

Iterates over countries specified in config.yaml. For each capital city in cities_{country}.csv:
  1. Identifies the N nearest Meteostat weather stations.
  2. Downloads hourly ambient temperature validating required date bounds.
  3. Evaluates data completeness over the START+ interval and selects the BEST station
     (highest completeness percentage among candidates).
Then, across ALL countries jointly:
  4. Concatenates temperatures into a SINGLE DataFrame
       MultiIndex columns (country, station_id, city) -> parquet
  5. Calculates national hourly temperatures via 2 aggregation methods:
       a) simple arithmetic mean across cities
       b) population-weighted mean based on regional population ("popolazione_regione")
     MultiIndex columns (country, stat) with stat in {mean_simple, mean_weighted}
     -> parquet

Raw cache: one file per downloaded (country, city, station).
Filename = {country}_{cityname}_{stationID}_{start}_{end}.parquet
If the file exists and satisfies the requested range, it reuses it without redownloading.
"""

import os
import re
from datetime import date
from pathlib import Path
import csv
import yaml

import pandas as pd
import meteostat as ms

# ----------------------------- config -----------------------------------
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
CITIES_DIR  = Path(cfg["paths"].get("cities_dir", "input_cities"))
CSV_TMPL    = cfg["paths"]["cities_template"]
CACHE_DIR   = Path(cfg["paths"]["cache_weather_hourly"])
OUT_DIR     = Path(cfg["paths"]["output_weather_hourly"])

cfg_start   = cfg["weather"]["hourly"]["start"]
cfg_end     = cfg["weather"]["hourly"]["end"]
START       = pd.Timestamp(cfg_start)
END         = pd.Timestamp(cfg_end) if cfg_end else pd.Timestamp(date.today())

N_STATIONS  = cfg["weather"]["hourly"]["n_stations"]
RADIUS      = cfg["weather"]["hourly"]["radius_meters"]
FMT         = cfg["paths"].get("storage_format", "parquet")

EXT = ".parquet" if FMT == "parquet" else ".pkl"
CACHE_DIR.mkdir(exist_ok=True)
OUT_DIR.mkdir(exist_ok=True)

ms.config.block_large_requests = False        # unlock queries spanning > 3 years
FULL = pd.date_range(START, END, freq="h")    # reference hourly grid

# ----------------------------- utils ------------------------------------
def slug(s):
    """Safe filename slug: preserves letters/digits, converts spaces/slashes -> _."""
    s = re.sub(r"[\\/\s]+", "_", str(s).strip())
    s = re.sub(r"[^\w.\-]", "", s, flags=re.UNICODE)
    return s


def _norm(df):
    """Naive datetime index for clean alignment with FULL reference grid."""
    if df is None or df.empty:
        return df
    df = df.copy()
    df.index = pd.to_datetime(df.index)
    if df.index.tz is not None:
        df.index = df.index.tz_localize(None)
    return df


def _read(path):
    df = pd.read_parquet(path) if FMT == "parquet" else pd.read_pickle(path)
    return _norm(df)


def _write(df, path):
    if FMT == "parquet":
        df.to_parquet(path)
    else:
        df.to_pickle(path)


def load_or_download(country, city, sid):
    """Reuses cached file for station if already downloaded, otherwise fetches."""
    prefix = f"{country}_{slug(city)}_{sid}_"
    hits = sorted(CACHE_DIR.glob(f"{prefix}*{EXT}"))
    if hits:
        df = _read(hits[-1])
        if df is not None:
            return df

    fname = f"{country}_{slug(city)}_{sid}_{START:%Y%m%d}_{END:%Y%m%d}{EXT}"
    target_path = CACHE_DIR / fname
    df = _norm(ms.hourly(sid, START, END, parameters=[ms.Parameter.TEMP]).fetch())
    if df is not None:
        _write(df, target_path)
    return df


def completeness(df, col="temp"):
    """Percentage of hours covered on reference START+ grid (not on returned rows)."""
    if df is None or df.empty or col not in df:
        return 0.0
    return 100 * (1 - df[col].reindex(FULL).isna().mean())


# ----------------------------- 1-3: download & selection ----------------
raw_by_country  = {}   # country -> DataFrame columns (station_id, city)
means_by_country = {}  # country -> DataFrame {mean_simple, mean_weighted}
completeness_rows = []  # rows for final diagnostics report

for country in COUNTRIES:
    csv_path = CITIES_DIR / CSV_TMPL.format(country=country)
    if not csv_path.exists():
        print(f"[{country}] {csv_path} missing, skipping country.")
        continue

    with open(csv_path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    series  = {}    # (station_id, city) -> Series aligned to FULL
    weights = {}    # city -> regional population
    chosen  = {}    # city -> (sid, completeness, distance_km, station_name)

    for r in rows:
        city = r["capoluogo"]
        lat, lon = float(r["latitudine"]), float(r["longitudine"])
        weights[city] = float(r["popolazione_regione"])

        cand = ms.stations.nearby(ms.Point(lat, lon), radius=RADIUS, limit=N_STATIONS)
        if cand.empty:
            print(f"[{country}/{city}] no stations within {RADIUS/1000:.0f} km, skipping.")
            continue

        best = None   # (sid, compl, series, dist_km, name)
        for sid, meta in cand.iterrows():
            df = load_or_download(country, city, sid)
            c = completeness(df)
            dist_km = meta["distance"] / 1000
            print(f"[{country}/{city}] {sid} {meta['name']} {dist_km:.0f}km -> {c:.1f}%")
            if best is None or c > best[1]:
                s = (df["temp"].reindex(FULL)
                     if (df is not None and not df.empty and "temp" in df)
                     else pd.Series(index=FULL, dtype="float64"))
                best = (sid, c, s, dist_km, meta["name"])

        sid, c, s, dist_km, name = best
        series[(sid, city)] = s
        chosen[city] = (sid, c, dist_km, name)
        completeness_rows.append((country, city, sid, c, dist_km, name))
        print(f"[{country}/{city}] SELECTED {sid} ({c:.1f}%)\n")

    if not series:
        print(f"[{country}] no valid cities, skipping country.\n")
        continue

    # National temperature matrix: columns (station_id, city)
    temps_c = pd.DataFrame(series)
    temps_c.columns = pd.MultiIndex.from_tuples(temps_c.columns,
                                                names=["station_id", "city"])
    temps_c.index.name = "time"

    # a) simple arithmetic mean across cities
    simple = temps_c.mean(axis=1)                      # default skipna=True
    # b) population-weighted mean across cities
    w = pd.Series({(sid, city): weights[city]
                   for (sid, city) in temps_c.columns}).reindex(temps_c.columns)
    num = temps_c.mul(w.values, axis=1).sum(axis=1, min_count=1)
    den = temps_c.notna().mul(w.values, axis=1).sum(axis=1).where(lambda x: x > 0)
    weighted = num / den

    raw_by_country[country] = temps_c
    means_by_country[country] = pd.DataFrame({"mean_simple": simple,
                                              "mean_weighted": weighted})
    means_by_country[country].index.name = "time"

# ----------------------------- 4: unified matrix ------------------------
if not raw_by_country:
    raise SystemExit("No data downloaded for any country.")

all_temps = pd.concat(raw_by_country, axis=1)
all_temps.columns = all_temps.columns.set_names(["country", "station_id", "city"])
all_temps.index.name = "time"

# ----------------------------- 5: country temperature -------------------
all_means = pd.concat(means_by_country, axis=1)
all_means.columns = all_means.columns.set_names(["country", "stat"])
all_means.index.name = "time"

completeness_df = pd.DataFrame(
    completeness_rows,
    columns=["country", "city", "station_id", "completeness_%", "distance_km", "station_name"],
).sort_values(["country", "completeness_%"])

# ----------------------------- output -----------------------------------
_write(all_temps, OUT_DIR / f"temps_matrix_hourly{EXT}")
_write(all_means, OUT_DIR / f"country_hourly{EXT}")
completeness_df.to_csv(OUT_DIR / "completeness_hourly.csv", index=False)

print("\n=== Completeness (chosen station per city) ===")
print(completeness_df.to_string(index=False))
print("\nDone. Output in", OUT_DIR.resolve())
