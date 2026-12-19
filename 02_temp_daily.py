"""
Temperatura giornaliera multi-paese — pipeline unico (GIORNALIERO).

Cicla su 4 paesi (IT, FR, DE, ES). Per ogni capoluogo in cities_{country}.csv:
  1. trova le N stazioni Meteostat piu' vicine
  2. scarica tmin/temp/tmax giornaliere (o riusa la cache su disco)
  3. misura la completezza e tiene la stazione MIGLIORE (completezza piu' alta)
Poi, su TUTTI i paesi insieme:
  4. concatena in UN SOLO DataFrame per-citta'
       colonne MultiIndex (country, station_id, city, stat), stat in {tmin,temp,tmax}
       -> parquet
  5. temperatura di paese giornaliera, SOLO media semplice fra le citta':
       min  <- media semplice di tmin
       mean <- media semplice di temp
       max  <- media semplice di tmax
       colonne MultiIndex (country, stat) con stat in {min, mean, max} -> parquet
  6. aggregazioni MENSILE e ANNUALE coerenti col significato:
       min -> minimo del periodo, mean -> media, max -> massimo   -> parquet

Cache raw: un file per (paese, citta', stazione) scaricata.
Nome = {country}_{cityname}_{stationID}_{start}_{end}.parquet
Se il file esiste NON riscarica. Interrompere e rilanciare e' sicuro.
Cartelle cache/output DISTINTE da quelle orarie.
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
CACHE_DIR   = Path(cfg["paths"]["cache_weather_daily"])
OUT_DIR     = Path(cfg["paths"]["output_weather_daily"])
START       = pd.Timestamp(cfg["weather"]["daily"]["start"])
cfg_end     = cfg["weather"]["daily"]["end"]
END         = pd.Timestamp(cfg_end) if cfg_end else pd.Timestamp(date.today())
N_STATIONS  = cfg["weather"]["daily"]["n_stations"]
RADIUS      = cfg["weather"]["daily"]["radius_meters"]
FMT         = cfg["paths"].get("storage_format", "parquet")

PARAMS = [ms.Parameter.TEMP, ms.Parameter.TMIN, ms.Parameter.TMAX]
STATS  = ["tmin", "temp", "tmax"]             # ordine colonne per-citta'
LABELS = ["min",  "mean", "max"]              # etichette paese corrispondenti

# Giorni con troppe poche citta' disponibili sono inaffidabili (es. giugno 2010:
# solo Aosta con tmin -> media di paese falsata). Il valore di paese di quel
# giorno viene messo a NaN, cosi' mensile/annuale lo saltano automaticamente.
# Soglia per-stat e per-giorno. Abbassala se un paese ha poche citta'.
MIN_CITIES = cfg["weather"]["daily"].get("min_cities", 5)

EXT = ".parquet" if FMT == "parquet" else ".pkl"
CACHE_DIR.mkdir(exist_ok=True)
OUT_DIR.mkdir(exist_ok=True)

ms.config.block_large_requests = False        # sblocca query lunghe
FULL = pd.date_range(START, END, freq="D")    # griglia GIORNALIERA di riferimento

# ----------------------------- utils ------------------------------------
def slug(s):
    """Nome file sicuro: tiene lettere accentate/cifre, spazi/slash -> _."""
    s = re.sub(r"[\\/\s]+", "_", str(s).strip())
    s = re.sub(r"[^\w.\-]", "", s, flags=re.UNICODE)
    return s


def _norm(df):
    """Indice datetime naive normalizzato a mezzanotte."""
    if df is None or df.empty:
        return df
    df = df.copy()
    df.index = pd.to_datetime(df.index)
    if df.index.tz is not None:
        df.index = df.index.tz_localize(None)
    df.index = df.index.normalize()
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
    """Riusa il file in cache per la stazione se gia' scaricato, altrimenti scarica."""
    prefix = f"{country}_{slug(city)}_{sid}_"
    hits = sorted(CACHE_DIR.glob(f"{prefix}*{EXT}"))
    if hits:
        df = _read(hits[-1])
        if df is not None:
            return df

    fname = f"{country}_{slug(city)}_{sid}_{START:%Y%m%d}_{END:%Y%m%d}{EXT}"
    target_path = CACHE_DIR / fname
    df = _norm(ms.daily(sid, START, END, parameters=PARAMS).fetch())
    if df is not None:
        _write(df, target_path)
    return df


def three_cols(df):
    """DataFrame [tmin, temp, tmax] allineato a FULL (colonne mancanti = NaN)."""
    out = pd.DataFrame(index=FULL)
    for c in STATS:
        if df is not None and not df.empty and c in df:
            out[c] = df[c].reindex(FULL)
        else:
            out[c] = pd.Series(index=FULL, dtype="float64")
    return out


def completeness(df):
    """Media della copertura giornaliera su tmin/temp/tmax presenti."""
    if df is None or df.empty:
        return 0.0
    cols = [c for c in STATS if c in df]
    if not cols:
        return 0.0
    covs = [1 - df[c].reindex(FULL).isna().mean() for c in cols]
    return 100 * sum(covs) / len(covs)


# ----------------------------- 1-3: scarico e scelta --------------------
raw_by_country     = {}   # country -> DataFrame colonne (station_id, city, stat)
daily_by_country   = {}   # country -> DataFrame colonne {min, mean, max}
completeness_rows  = []

for country in COUNTRIES:
    csv_path = CITIES_DIR / CSV_TMPL.format(country=country)
    if not csv_path.exists():
        print(f"[{country}] {csv_path} mancante, salto paese.")
        continue

    with open(csv_path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    daily_city = {}   # (station_id, city) -> DataFrame[tmin,temp,tmax] su FULL
    chosen     = {}   # city -> (sid, completeness, distance_km, station_name)

    for r in rows:
        city = r["capoluogo"]
        lat, lon = float(r["latitudine"]), float(r["longitudine"])

        cand = ms.stations.nearby(ms.Point(lat, lon), radius=RADIUS, limit=N_STATIONS)
        if cand.empty:
            print(f"[{country}/{city}] nessuna stazione entro {RADIUS/1000:.0f}km, salto.")
            continue

        best = None   # (sid, compl, frame, dist_km, name)
        for sid, meta in cand.iterrows():
            df = load_or_download(country, city, sid)
            c = completeness(df)
            dist_km = meta["distance"] / 1000
            print(f"[{country}/{city}] {sid} {meta['name']} {dist_km:.0f}km -> {c:.1f}%")
            if best is None or c > best[1]:
                best = (sid, c, three_cols(df), dist_km, meta["name"])

        sid, c, frame, dist_km, name = best
        daily_city[(sid, city)] = frame
        chosen[city] = (sid, c, dist_km, name)
        completeness_rows.append((country, city, sid, c, dist_km, name))
        print(f"[{country}/{city}] SCELGO {sid} ({c:.1f}%)\n")

    if not daily_city:
        print(f"[{country}] nessuna citta' valida, salto paese.\n")
        continue

    # matrice per-citta' del paese: colonne (station_id, city, stat)
    temps_c = pd.concat(daily_city, axis=1)
    temps_c.columns = temps_c.columns.set_names(["station_id", "city", "stat"])
    temps_c.index.name = "time"
    raw_by_country[country] = temps_c

    # temperatura di paese: SOLO media semplice fra le citta', per ogni stat.
    # Scarta i giorni con meno di MIN_CITIES citta' disponibili (per quello stat):
    # quei giorni diventano NaN e mensile/annuale li ignorano (skipna).
    d = {}
    for stat, lab in zip(STATS, LABELS):
        sub = temps_c.xs(stat, level="stat", axis=1)     # colonne (station_id, city)
        n_avail = sub.notna().sum(axis=1)                 # citta' con dato quel giorno
        d[lab] = sub.mean(axis=1).where(n_avail >= MIN_CITIES)
    daily_by_country[country] = pd.DataFrame(d)[LABELS]
    daily_by_country[country].index.name = "time"

# ----------------------------- 4: matrice unica per-citta' --------------
if not raw_by_country:
    raise SystemExit("Nessun dato scaricato per nessun paese.")

all_temps = pd.concat(raw_by_country, axis=1)
all_temps.columns = all_temps.columns.set_names(["country", "station_id", "city", "stat"])
all_temps.index.name = "time"

# ----------------------------- 5: temperatura di paese giornaliera ------
all_daily = pd.concat(daily_by_country, axis=1)
all_daily.columns = all_daily.columns.set_names(["country", "stat"])
all_daily.index.name = "time"

# ----------------------------- 6: aggregazioni mensile / annuale --------
def agg_period(freq):
    """Aggrega per periodo: min->min, mean->mean, max->max, per ogni paese."""
    parts = []
    for lab, fn in zip(LABELS, ["min", "mean", "max"]):
        sel = all_daily.xs(lab, level="stat", axis=1)        # colonne = country
        r = getattr(sel.resample(freq), fn)()
        r.columns = pd.MultiIndex.from_product([r.columns, [lab]],
                                               names=["country", "stat"])
        parts.append(r)
    out = pd.concat(parts, axis=1).sort_index(axis=1)
    out.index.name = "time"
    return out


monthly = agg_period("MS")
yearly  = agg_period("YS")

completeness_df = pd.DataFrame(
    completeness_rows,
    columns=["country", "city", "station_id", "completeness_%", "distance_km", "station_name"],
).sort_values(["country", "completeness_%"])

# ----------------------------- output -----------------------------------
_write(all_temps, OUT_DIR / f"temps_matrix_daily{EXT}")   # per-citta' (MultiIndex)
_write(all_daily, OUT_DIR / f"country_daily{EXT}")
_write(monthly,   OUT_DIR / f"country_monthly{EXT}")
_write(yearly,    OUT_DIR / f"country_yearly{EXT}")
completeness_df.to_csv(OUT_DIR / "completeness_daily.csv", index=False)

print("\n=== completezza (stazione scelta per citta') ===")
print(completeness_df.to_string(index=False))
print("\n=== yearly (min/mean/max per paese) ===")
print(yearly.round(2).to_string())
print("\nFatto. Output in", OUT_DIR.resolve())