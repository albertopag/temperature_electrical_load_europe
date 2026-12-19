# -*- coding: utf-8 -*-
"""
ENTSO-E Load Downloader (Risoluzione nativa).

Scarica la potenza totale di carico (MW) da ENTSO-E Transparency Platform per
i paesi indicati in config.yaml alla risoluzione nativa (15/30/60 min),
e salva in formato parquet consolidato. La completezza e' analizzata da 05_entsoe_check_completeness.py.

Caratteristiche:
  - Conserva la risoluzione temporale nativa (nessuna perdita per picchi reali).
  - Download suddiviso per anno con barra di avanzamento e log real-time.
  - Cache intermedia per anno (se interrotto riparte dagli anni mancanti).
  - Capping automatico alla data odierna (evita query a vuoto nel futuro).
"""

import os
from pathlib import Path
import yaml
import pandas as pd
from entsoe import EntsoePandasClient

def progress_bar(current, total, bar_len=20):
    """Restituisce una barra di avanzamento in formato testuale."""
    frac = current / total if total > 0 else 1.0
    filled = int(bar_len * frac)
    bar = "=" * filled + (">" if filled < bar_len else "")
    return f"[{bar:<{bar_len}}] {frac * 100:5.1f}%"

# ----------------------------- config -----------------------------------
with open("config.yaml", "r", encoding="utf-8") as f:
    cfg = yaml.safe_load(f)

OUT_DIR = Path(cfg["paths"]["entsoe_load"])
OUT_DIR.mkdir(exist_ok=True)
CACHE_DIR = OUT_DIR / "cache_yearly"
CACHE_DIR.mkdir(exist_ok=True)

# ----------------------------- proxy ------------------------------------
proxy_cfg = cfg.get("proxy", {})
proxies = None
if proxy_cfg.get("enabled", False):
    proxies = {}
    for proto in ("http", "https"):
        val = proxy_cfg.get(proto)
        if val:
            proxies[proto] = val
            os.environ[f"{proto}_proxy"] = val
            os.environ[f"{proto.upper()}_PROXY"] = val

API_KEY = os.environ.get("ENTSOE_API_KEY", cfg["entsoe"]["api_key"])
client = EntsoePandasClient(api_key=API_KEY, proxies=proxies)

tz_str = cfg["entsoe"].get("tz", "Europe/Brussels")
str_start = str(cfg["entsoe"]["start"]).replace("-", "")
str_end = str(cfg["entsoe"]["end"]).replace("-", "")
start = pd.Timestamp(cfg["entsoe"]["start"], tz=tz_str)
end = pd.Timestamp(cfg["entsoe"]["end"], tz=tz_str)
cfg_end = pd.Timestamp(cfg["entsoe"]["end"], tz=tz_str)
# Non ha senso richiedere Actual Load nel futuro: limitiamo a oggi
end = min(cfg_end, pd.Timestamp.now(tz=tz_str))

COUNTRIES = cfg["countries"]["default"]
years = list(range(start.year, end.year + 1))

total_countries = len(COUNTRIES)
print(f"Intervallo effettivo: {start.strftime('%Y-%m-%d')} -> {end.strftime('%Y-%m-%d')} ({len(years)} anni)")
print(f"Paesi da elaborare: {total_countries}\n")

for c_idx, country in enumerate(COUNTRIES, start=1):
    out_file = OUT_DIR / f"load_{country}_{str_start}_{str_end}.parquet"
    try:
        if out_file.exists():
            print(f"[{c_idx:02d}/{total_countries:02d}] [{country}] File consolidato presente: {out_file.name}")
            continue

        print(f"\n[{c_idx:02d}/{total_countries:02d}] [{country}] Elaborazione ({len(years)} annualita'):")
        yearly_dfs = []

        for y_idx, year in enumerate(years, start=1):
            cache_year_file = CACHE_DIR / f"load_{country}_{year}.parquet"
            y_start = max(start, pd.Timestamp(f"{year}-01-01", tz=tz_str))
            y_end = min(end, pd.Timestamp(f"{year + 1}-01-01", tz=tz_str))

            if y_start >= y_end:
                continue

            bar = progress_bar(y_idx, len(years))

            if cache_year_file.exists():
                try:
                    df_y = pd.read_parquet(cache_year_file)
                    if not df_y.empty:
                        yearly_dfs.append(df_y)
                        print(f"   {bar} {year}: cache OK ({len(df_y):,} campioni)")
                        continue
                except Exception:
                    pass

            print(f"   {bar} {year}: download API...", end="", flush=True)
            try:
                df_y = client.query_load(country, start=y_start, end=y_end)
                if isinstance(df_y, pd.Series):
                    df_y = df_y.to_frame(name="Actual Load")
                elif isinstance(df_y, pd.DataFrame):
                    if "Actual Load" in df_y.columns:
                        df_y = df_y[["Actual Load"]]
                    else:
                        df_y = df_y.iloc[:, [0]].copy()
                        df_y.columns = ["Actual Load"]

                if df_y is not None and not df_y.empty:
                    df_y.to_parquet(cache_year_file)
                    yearly_dfs.append(df_y)
                    print(f" OK ({len(df_y):,} campioni)")
                else:
                    print(" nessun dato restituito.")
            except Exception as e_year:
                print(f" ERRORE: {e_year}")

        if not yearly_dfs:
            print(f"[{country}] Nessun dato scaricato per nessun anno.")
            continue

        # Concatena e deduplica le serie annuali
        df = pd.concat(yearly_dfs).sort_index()
        df = df[~df.index.duplicated(keep="first")]
        df.to_parquet(out_file)
        print(f"[{country}] CONSOLIDAMENTO COMPLETATO -> {out_file.name} ({len(df):,} campioni)")
    except Exception as e:
        print(f"[{country}] ERRORE durante elaborazione/download: {e}")
print("\nElaborazione terminata. Esegui 05_entsoe_check_completeness.py per verificare la copertura.")
