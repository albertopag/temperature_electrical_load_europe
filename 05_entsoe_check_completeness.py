# -*- coding: utf-8 -*-
"""
05 — ENTSO-E Load Completeness & Date Coverage Checker.

Analyzes all parquet files present in entsoe_load/ (both fetched via API
from 04_req_entsoe_load.py and converted from external files):
  1. Detects temporal resolution (15m, 30m, 60m) year by year.
  2. Computes internal completeness (between file dateMin and dateMax).
  3. Computes coverage against the target study interval from config.yaml.
  4. Flags missing days at boundary periods.
  5. Exports consolidated report to 'completeness_load.csv'.
"""

import os
import re
from glob import glob
from pathlib import Path
import yaml
import pandas as pd

# ----------------------------- config -----------------------------------
with open("config.yaml", "r", encoding="utf-8") as f:
    cfg = yaml.safe_load(f)

LOAD_DIR = Path(cfg["paths"]["entsoe_load"])
OUT_DIR  = Path(cfg["paths"].get("output_reports", "."))
TZ_STR   = cfg["entsoe"].get("tz", "Europe/Brussels")

START_CFG = pd.Timestamp(cfg["entsoe"]["start"], tz=TZ_STR)
END_CFG   = pd.Timestamp(cfg["entsoe"]["end"], tz=TZ_STR)
# Limit expected interval to today to avoid false missing counts in the future
TARGET_END   = min(END_CFG, pd.Timestamp.now(tz=TZ_STR))
TARGET_START = START_CFG

COUNTRIES = cfg["countries"]["default"]


def detect_resolution(s_utc):
    """Determines the median timestep of the series (15min, 30min, 1h)."""
    diffs = s_utc.index.to_series().diff().dropna()
    pos = diffs[diffs > pd.Timedelta(0)]
    if pos.empty:
        return "1h"
    step = pos.median()
    if step <= pd.Timedelta(minutes=20):
        return "15min"
    elif step <= pd.Timedelta(minutes=45):
        return "30min"
    return "1h"


def summarize_resolutions(yearly_res):
    """Summarizes resolution changes over time (e.g. '2015-2020: 1h, 2021-2026: 15min')."""
    if not yearly_res:
        return "N/A"

    spans = []
    sorted_years = sorted(yearly_res.keys())
    cur_res = yearly_res[sorted_years[0]]
    start_y = sorted_years[0]
    end_y = sorted_years[0]

    for y in sorted_years[1:]:
        r = yearly_res[y]
        if r == cur_res:
            end_y = y
        else:
            spans.append((cur_res, start_y, end_y))
            cur_res = r
            start_y = y
            end_y = y
    spans.append((cur_res, start_y, end_y))

    parts = []
    for r, sy, ey in spans:
        parts.append(f"{sy}: {r}" if sy == ey else f"{sy}-{ey}: {r}")
    return ", ".join(parts)


def evaluate_series_completeness(s, t_start, t_end):
    """
    Computes:
      - Detected resolution and historical transitions (e.g. 1h -> 15min)
      - Resolution history across year spans
      - Total number of timesteps in file
      - Valid internal samples vs expected
      - Valid samples in study range [t_start, t_end] vs expected
    """
    if s is None or s.empty:
        return {
            "resolution": "N/A", "file_min": None, "file_max": None,
            "res_history": "N/A", "total_timesteps": 0,
            "yearly_counts": {},
            "internal_valid": 0, "internal_expected": 0, "internal_compl_%": 0.0,
            "study_valid": 0, "study_expected": 0, "study_compl_%": 0.0,
        }

    s = s.dropna()
    if s.index.tz is None:
        s.index = s.index.tz_localize("UTC")
    else:
        s.index = s.index.tz_convert("UTC")
    s = s[~s.index.duplicated(keep="first")].sort_index()

    f_min = s.index.min()
    f_max = s.index.max()
    t_start_utc = t_start.tz_convert("UTC")
    t_end_utc = t_end.tz_convert("UTC")

    res = detect_resolution(s)

    # Target years for dynamic resolution
    y_min = min(f_min.year, t_start_utc.year)
    y_max = max(f_max.year, t_end_utc.year)

    int_exp, int_val = 0, 0
    study_exp, study_val = 0, 0
    yearly_res = {}
    yearly_counts = {}

    for yr in range(y_min, y_max + 1):
        yr_start = pd.Timestamp(f"{yr}-01-01", tz="UTC")
        yr_end = pd.Timestamp(f"{yr + 1}-01-01", tz="UTC") - pd.Timedelta(nanoseconds=1)

        sub_y = s.loc[(s.index >= yr_start) & (s.index <= yr_end)]
        yearly_counts[yr] = len(sub_y)
        freq = detect_resolution(sub_y) if not sub_y.empty else res
        if not sub_y.empty:
            # Specific annual resolution
            yearly_res[yr] = freq

        # 1. File internal completeness
        w_start = max(f_min, yr_start)
        w_end = min(f_max, yr_end)
        if w_start <= w_end:
            n_exp = len(pd.date_range(w_start, w_end, freq=freq))
            int_exp += n_exp
            int_val += min(len(s.loc[w_start:w_end]), n_exp)

        # 2. Completeness over study range from config
        s_start = max(t_start_utc, yr_start)
        s_end = min(t_end_utc, yr_end)
        if s_start <= s_end:
            n_exp_study = len(pd.date_range(s_start, s_end, freq=freq))
            study_exp += n_exp_study
            sub_study = s.loc[max(f_min, s_start):min(f_max, s_end)] if (f_min <= s_end and f_max >= s_start) else pd.Series(dtype=float)
            study_val += min(len(sub_study), n_exp_study)

    distinct_res = list(dict.fromkeys(yearly_res.values())) if yearly_res else [res]
    res_summary = " -> ".join(distinct_res)
    res_history = summarize_resolutions(yearly_res)

    int_pct = round((int_val / int_exp) * 100.0, 2) if int_exp > 0 else 0.0
    study_pct = round((study_val / study_exp) * 100.0, 2) if study_exp > 0 else 0.0

    return {
        "resolution": res_summary,
        "res_history": res_history,
        "total_timesteps": len(s),
        "yearly_counts": yearly_counts,
        "file_min": f_min.tz_convert(TZ_STR).strftime("%Y-%m-%d %H:%M"),
        "file_max": f_max.tz_convert(TZ_STR).strftime("%Y-%m-%d %H:%M"),
        "internal_valid": int_val,
        "internal_expected": int_exp,
        "internal_compl_%": int_pct,
        "study_valid": study_val,
        "study_expected": study_exp,
        "study_compl_%": study_pct,
    }


def main():
    print(f"Study target (config.yaml): {TARGET_START.strftime('%Y-%m-%d')} -> {TARGET_END.strftime('%Y-%m-%d')} ({TZ_STR})\n")
    rows = []
    study_years = list(range(TARGET_START.year, TARGET_END.year + 1))

    for country in COUNTRIES:
        hits = sorted(glob(str(LOAD_DIR / f"load_{country}_*.parquet")))
        # Exclude annual chunks in cache_yearly if glob traversed inadvertently
        hits = [h for h in hits if "cache_yearly" not in h]

        if not hits:
            row_dict = {
                "country": country, "filename": "MISSING",
                "resolution": "N/A", "res_history": "N/A",
                "total_timesteps": 0,
                "file_min": None, "file_max": None,
                "internal_compl_%": 0.0, "study_compl_%": 0.0,
                "study_samples": 0, "expected_samples": 0, "status": "MISSING FILE"
            }
            for yr in study_years:
                row_dict[str(yr)] = 0
            rows.append(row_dict)
            continue

        # Select file picked by downstream scripts (latest alphabetically)
        target_file = Path(hits[-1])
        try:
            df = pd.read_parquet(target_file)
            s = df["Actual Load"] if "Actual Load" in df.columns else df.iloc[:, 0]
            s = pd.to_numeric(s, errors="coerce")
            metrics = evaluate_series_completeness(s, TARGET_START, TARGET_END)

            status = "OK" if metrics["study_compl_%"] >= 95.0 else ("PARTIAL" if metrics["study_compl_%"] >= 50.0 else "INCOMPLETE")
            row_dict = {
                "country": country,
                "filename": target_file.name,
                "resolution": metrics["resolution"],
                "res_history": metrics["res_history"],
                "total_timesteps": metrics["total_timesteps"],
                "file_min": metrics["file_min"],
                "file_max": metrics["file_max"],
                "internal_compl_%": metrics["internal_compl_%"],
                "study_compl_%": metrics["study_compl_%"],
                "study_samples": metrics["study_valid"],
                "expected_samples": metrics["study_expected"],
                "status": status,
            }
            for yr in study_years:
                row_dict[str(yr)] = metrics["yearly_counts"].get(yr, 0)
            rows.append(row_dict)
        except Exception as e:
            row_dict = {
                "country": country, "filename": target_file.name,
                "resolution": "ERR", "res_history": "ERR",
                "total_timesteps": 0,
                "file_min": None, "file_max": None,
                "internal_compl_%": 0.0, "study_compl_%": 0.0,
                "study_samples": 0, "expected_samples": 0, "status": f"ERROR: {e}"
            }
            for yr in study_years:
                row_dict[str(yr)] = 0
            rows.append(row_dict)

    df_report = pd.DataFrame(rows)
    out_csv = LOAD_DIR / "completeness_load.csv"
    df_report.to_csv(out_csv, index=False)

    # Annual timesteps matrix
    matrix_cols = ["country"] + [str(y) for y in study_years]
    df_matrix = df_report[matrix_cols]
    out_matrix_csv = LOAD_DIR / "completeness_load_yearly_matrix.csv"
    df_matrix.to_csv(out_matrix_csv, index=False)

    summary_cols = ["country", "resolution", "res_history", "total_timesteps", "study_compl_%", "status"]
    print("=== General Completeness ===")
    print(df_report[summary_cols].to_string(index=False))
    print("\n=== Annual Timesteps Matrix (Recorded Points per Year) ===")
    print(df_matrix.to_string(index=False))
    print(f"\nReport saved to: {out_csv.resolve()}")
    print(f"Annual matrix saved to: {out_matrix_csv.resolve()}")


if __name__ == "__main__":
    main()