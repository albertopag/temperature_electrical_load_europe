# Multi-Country Power Load & Temperature Analytics Pipeline

This document provides the comprehensive scientific methodology, mathematical formulation, technical parametrization, and data lineage for the empirical research pipeline correlating ambient weather data (Meteostat) with macroeconomic electricity demand dynamics (ENTSO-E Transparency Platform and associated Transmission System Operators), governed centrally via `config.yaml`.

---

## 1. Executive Summary & Data Lineage

```
[cities_{country}.csv]
       │
       ├──► 01_temp_hourly.py ──► [output_weather_hourly/]
       │                             ├── temps_matrix_hourly.parquet
       │                             ├── country_hourly.parquet ────────┐
       │                             └── completeness_hourly.csv        │
       │                                                                │
       └──► 02_temp_daily.py  ──► [output_weather_daily/]              │
                                     ├── temps_matrix_daily.parquet     │
                                     ├── country_daily.parquet          │
                                     ├── country_monthly.parquet ──┐    │
                                     ├── country_yearly.parquet    │    │
                                     └── completeness_daily.csv    │    │
                                                                   │    │
                                 03_plot_monthly_lollipop_temp.py ◄┘    │
                                        (output_lollipop/*.html)        │
                                                                        │
     01_temp_hourly_europe.py ◄─────────────────────────────────────────┘
          (europe_hourly.parquet)
[ENTSO-E API]                                                          │
       │                                                                │
       └──► 04_req_entsoe_load.py (merged with 04b)                     │
               └──► [entsoe_load/]                                      │
                       ├── load_{country}_{start}_{end}.parquet ───┬────┤
                       └── completeness_load.csv                   │    │
                                                                   │    │
       ┌───────────────────────────────────────────────────────────┴────┤
       ▼                                                                ▼
06_plot_entsoe_load.py                                       07_read_conso_temp_corr.py (Hourly)
  (load_maxima_{country}.html & maxima_country.csv)           (temp_vs_conso_{country}_{hour}h.html)
                                                                        ▼
                                                             08_read_conso_temp_corr_daily.py (Daily Peak)
                                                              (temp_vs_conso_{country}_daily_peak.html)
```

---

## 2. Script-by-Script Specifications

### Script 01: `01_temp_hourly.py`
- **Objective**: Fetches hourly ambient 2m temperatures for representative regional capitals, selects the highest-completeness weather station within a specified radius, and aggregates per-country hourly temperatures.
- **External Libraries**: `meteostat` (`ms.hourly`, `ms.stations`), `pandas`, `csv`, `re`, `pathlib`.
- **Input**:
  - `cities_{country}.csv`: Must contain columns `capoluogo`, `latitudine`, `longitudine`, `popolazione_regione`.
- **Outputs**:
  - `cache_weather_hourly/{country}_{city}_{sid}_{start}_{end}.parquet`: Cached raw station data.
  - `output_weather_hourly/temps_matrix_hourly.parquet`: MultiIndex columns `(country, station_id, city)`.
  - `output_weather_hourly/country_hourly.parquet`: MultiIndex columns `(country, stat)` with `mean_simple` (arithmetic mean across cities) and `mean_weighted` (population-weighted mean).
  - `output_weather_hourly/completeness_hourly.csv`: Diagnostics table on chosen stations and completeness percentages.
- **Identified Issues**:
  - `load_or_download()` checks `glob(f"{prefix}*{EXT}")`. If `START` or `END` changes, it still reuses cached files matching the prefix even if they only cover an older or shorter time window.

### Script 02: `02_temp_daily.py`
- **Objective**: Fetches daily summaries (`tmin`, `temp`, `tmax`) directly from Meteostat daily endpoint. Aggregates to national daily metrics and derives monthly/yearly aggregations.
- **External Libraries**: `meteostat` (`ms.daily`, `ms.stations`), `pandas`, `csv`, `re`, `pathlib`.
- **Input**: `cities_{country}.csv`.
- **Outputs**:
  - `cache_weather_daily/{country}_{city}_{sid}_{start}_{end}.parquet`.
  - `output_weather_daily/temps_matrix_daily.parquet`: `(country, station_id, city, stat)` where `stat ∈ {tmin, temp, tmax}`.
  - `output_weather_daily/country_daily.parquet`: National daily metrics `(country, stat)` with `stat ∈ {min, mean, max}` applying `MIN_CITIES` threshold.
  - `output_weather_daily/country_monthly.parquet`: Monthly resampled values (`min` = minimum daily min, `mean` = average daily mean, `max` = maximum daily max).
  - `output_weather_daily/country_yearly.parquet`: Annual resampled values.
  - `output_weather_daily/completeness_daily.csv`.
- **Identified Issues**:
  - Cache invalidation flaw identical to Script 01.

### Script 03: `03_plot_monthly_lollipop_temp.py` & `plot_common.py`
- **Objective**: Generates an interactive Bokeh lollipop / dumbbell chart for each country showing annual temperature spreads (`min` to `max` with `mean` dot) for any selected month.
- **External Libraries**: `bokeh`, `pandas`, `calendar`.
- **Input**: `output_weather_daily/country_monthly.parquet`.
- **Outputs**: `output_lollipop/{country}_month_lollipop.html`.
- **Identified Issues**:
  - `plot_common.py` converts values via `.round(2).tolist()`. If any year or month has missing data (`NaN`/`NaT`), JavaScript callback operations `Math.min(...d.mean)` and Bokeh CDS crash or draw empty artifacts. Missing values must be filtered or sanitized gracefully without dropping valid years.

### Scripts 04 & 04b: `04_req_entsoe_load.py` & `04b_req_entsoe_load_completeness.py`
- **Objective**: Downloads actual total grid electricity load (MW) from ENTSO-E Transparency Platform via API and evaluates data completeness.
- **External Libraries**: `entsoe-py` (`EntsoePandasClient`), `pandas`, `pathlib`.
- **Proposed Merged Script**: `04_req_entsoe_load.py`.
  - Unifies downloading, cache/parquet writing, and completeness computation in one single pass.
  - Eliminates the redundant catch-all loop in `04b`.
  - Manages API key through `config.yaml` or an environment variable `ENTSOE_API_KEY`.

### Script 06: `06_plot_entsoe_load.py`
- **Objective**: Evaluates multi-year electricity demand dynamics, filters telemetry artifacts, extracts annual and intra-day peak characteristics, and quantifies the macro-structural evolution between winter and summer peak demand regimes across Europe.
- **External Libraries**: `bokeh`, `pandas`, `scipy.stats`, `matplotlib`, `folium`, `branca`, `openpyxl`.
- **Inputs**:
  - `entsoe_load/load_{country}_*.parquet` (raw native load series in MW).
  - `europe.geojson` (geographical country boundaries for choropleth cartography).

#### Detailed Methodology & Evaluated Quantities:

1. **Automated Telemetry Cleaning & Outlier Rejection (`clean_load_series`)**:
   - **Physical Bound Check**: Drops non-physical demand values ($L_t \le 0$).
   - **Isolated Spike Detection**: Filters single-timestamp isolated artifacts where $L_t > 1.25 L_{t-1}$ and $L_t > 1.25 L_{t+1}$.
   - **Pair Spike Detection**: Detects double-timestamp spikes that abruptly return to nominal levels ($L_t > 1.25 L_{t-1}$ and $L_{t+1} > 1.25 L_{t+2}$).
   - **Hampel Local Median Filter**: Computes a 25-step rolling window median $\widetilde{L}_t$ and Median Absolute Deviation ($\text{MAD}_t$). Identifies anomalies where $L_t > 1.30 \widetilde{L}_t$ and $(L_t - \widetilde{L}_t) > 4 \cdot \text{MAD}_t$. Corrupt entries are replaced via continuous time-weighted linear interpolation.

2. **Annual Peak Validation (`yearly_maxima`)**:
   - Extracts candidate annual maximum load timestamps and magnitudes.
   - **Neighborhood Continuity Verification**: Ensures the peak candidate is supported by adjacent hours. If $L_{\text{peak}} > 1.30 \times \overline{L}_{\text{neighbors}}$ and the deviation exceeds $1.0\text{ GW}$, the isolated anomaly is rejected in favor of the next highest validated continuous peak.

3. **Intra-Day Peak Heatmap Matrix (`build_daily_peak_heatmap`)**:
   - For the contemporary era (2021–2026), determines the exact timestamp of each calendar day's peak load:
     $$t_{\text{daily\_peak}} = \arg\max_{t \in \text{day}} L_t$$
   - Bins occurrences into a 12 (months) $\times$ 24 (local wall-clock hours) frequency matrix.
   - Exports tabular matrices (`peak_hours_matrix_{country}.csv`) and interactive Bokeh heatmaps with a minimum occurrence threshold ($N \ge 5\text{ days}$) to reveal diurnal shifting (e.g., solar-driven midday suppression vs evening lighting/heating peaks).

4. **Winter vs. Summer Peak Ratios (`compute_winter_summer_ratios`)**:
   - **Validated Seasonal Peak Extraction**: Uses the neighborhood continuity verification methodology (`extract_validated_peak`) directly on the load time series rather than estimating high-order quantiles on hourly aggregated data.
   - **Seasonal Windows**:
     - **Winter**: December, January, February, March (Months 12, 1, 2, 3).
     - **Summer**: June, July, August, September (Months 6, 7, 8, 9).
     - Minimum data requirement: $\ge 500\text{ samples}$ per seasonal window.
   - **Metrics Evaluated**:
     - Validated seasonal maxima: $W_{\text{peak}} = \text{validated\_peak}(L_{\text{winter}})$, $S_{\text{peak}} = \text{validated\_peak}(L_{\text{summer}})$.
     - Peak Ratio:
       $$\text{Ratio}_{W/S} = \frac{W_{\text{peak}}}{S_{\text{peak}}}$$
       - $\text{Ratio}_{W/S} > 1.0$: Winter-peaking power system.
       - $\text{Ratio}_{W/S} < 1.0$: Summer-peaking power system.

5. **Evolution Trend of Peak Regimes (`compute_ratio_trends`)**:
   - Models the multi-year trajectory of the Winter/Summer ratio via ordinary least squares (OLS) linear regression:
     $$\text{Ratio}_{W/S}(y) = \alpha + \beta \cdot y$$
   - **Independent Seasonal Peak Evolution Decomposition**:
     Calculates period-averaged winter and summer peaks ($\overline{W}_{P1}, \overline{W}_{P2}, \overline{S}_{P1}, \overline{S}_{P2}$) and respective percentage shifts:
     $$\%\Delta W = \frac{\overline{W}_{P2} - \overline{W}_{P1}}{\overline{W}_{P1}} \times 100, \qquad \%\Delta S = \frac{\overline{S}_{P2} - \overline{S}_{P1}}{\overline{S}_{P1}} \times 100$$
     This distinguishes whether a declining ratio $\text{Ratio}_{W/S}$ is caused by expanding summer cooling peaks, contracting winter heating peaks, or a combination.
   - **Slope Interpretation ($\beta = \text{slope\_per\_year}$)**:
     - **$\beta < 0$ (Summer-Peaking Shift / Toward Red)**: Summer peak growth outpaces winter peak growth. Typical of Mediterranean and transition systems with expanding air-conditioning penetration and recurring summer heatwaves.
     - **$\beta > 0$ (Winter-Peaking Shift / Toward Blue)**: Winter peak growth outpaces summer peak growth. Typical of Northern/Continental systems undergoing electrification of space heating (heat pumps, direct resistance) or where industrial loads contract more in summer.
   - **Associated Metrics**: $R^2$, $p$-value, base ratio, recent ratio, total ratio percentage change ($\%\Delta$), and independent winter/summer period means and percentage shifts.

#### Generated Outputs & Visualizations:
- **Data Tables (`entsoe_load_out/tables/`)**:
  - `maxima_country.csv` & `load_maxima.xlsx`: Multi-year national maximum timestamps and levels.
  - `peak_hours_matrix_{country}.csv`: 12x24 month-hour daily peak distributions.
  - `winter_summer_peak_ratios.csv`: Full annual time series of $W_{\text{peak}}$, $S_{\text{peak}}$, $\text{Ratio}_{W/S}$, `yearly_energy`, and `yearly_mean_load`.
  - `yearly_energy_load_evolution.csv`: Period-averaged yearly energy and mean load comparison ($P_1$ vs $P_2$), ratios ($P_2/P_1$), and percentage changes.
  - `winter_summer_ratio_trends.csv`: Slope $\beta$, $R^2$, $p$-values, base/recent ratios, percentage shift, and independent winter/summer peak period levels ($\overline{W}_{P1}, \overline{W}_{P2}, \overline{S}_{P1}, \overline{S}_{P2}$) with $\% \Delta W$ and $\% \Delta S$.
  - `seasonal_peak_classification.csv`: Dominant contemporary regime (Winter vs Summer) and peak timestamp.
- **Interactive Graphics & Cartography (`entsoe_load_out/html/` & `maps/`)**:
  - `load_maxima_{country}.html`: Full historical load curve with peak markers and interactive data table.
  - `load_daily_peak_heatmap_{country}.html`: Color-coded month-hour peak concentration.
  - `winter_summer_ratio_evolution.html`: Interactive multi-country comparative time series of $\text{Ratio}_{W/S}$.
  - `seasonal_peak_map.html`: European choropleth showing current regime (Blue = Winter, Red = Summer).
  - `winter_summer_ratio_trend_map.html`: European choropleth with diverging colormap based on the slope $\beta$.
  - `winter_peak_trend_map.html`: European choropleth of winter peak percentage change ($\%\Delta W$).
  - `summer_peak_trend_map.html`: European choropleth of summer peak percentage change ($\%\Delta S$).
- **Publication Figures (300 DPI PNG)**:
  - `winter_summer_ratio_trend_ranking.png`: Horizontal bar chart ranking all European nations by their annual rate of ratio shift ($\beta$).
  - `seasonal_peak_map.png`: Publication-grade map of Europe's seasonal regimes.
  - `winter_summer_ratio_trend_map.png`: Static 300 DPI map of ratio shift.
  - `winter_peak_trend_map.png`: Static 300 DPI map of winter peak percentage change.
  - `summer_peak_trend_map.png`: Static 300 DPI map of summer peak percentage change.
  - `png_hourly_2025/{country}_load_2025_hourly.png` & `png_daily_2025/{country}_load_2025_daily_peak.png`: High-resolution focal plots for 2025.

### Script 07: `07_read_conso_temp_corr.py`
- **Objective**: Models temperature sensitivity of electricity demand (heating slope in GW/°C and cooling slope in GW/°C) at reference hours (15:00 and 19:00) across target historical eras (`2015-2019` vs `2021-2026`).
- **External Libraries**: `scipy.stats` (`linregress`), `holidays`, `numpy`, `pandas`, `bokeh`, `folium`.
- **Inputs**:
  - `entsoe_load/load_{country}_*.parquet`
  - `output_weather_hourly/country_hourly.parquet` (`mean_weighted`)
- **Methodology**:
  - Timezone harmonization: Converts UTC naive weather data to local wall-clock time per country (`Europe/Rome`, `Europe/Paris`, etc.).
  - Filtering: Weekdays only, exclusion of public national holidays (via `holidays`), exclusion of holiday deadbands (Dec 25 – Jan 06), and optional exclusion of August.
  - Piecewise linear regression: Segment $T \le T_{bas}$ (heating) and $T \ge T_{haut}$ (cooling).
  - **Option C Relative Sensitivity**: Relative sensitivity $(\% / ^\circ\text{C}) = \frac{|\text{slope}|}{\overline{\text{load}}_{\text{period}}} \times 100$, where $\overline{\text{load}}_{\text{period}}$ is the national mean load across all hours of the target period.
  - **Outputs**:
    - `thresholds_scan_top5.csv` and `suggested_thresholds.yaml` (copy-pasteable into `config.yaml`).
    - `sensitivity_summary.csv`: Full absolute & relative metrics per country, period, and hour.
    - `sensitivity_heating_comparison.html` & `sensitivity_cooling_comparison.html`: Bokeh grouped bar charts ranked high to low.
    - 4 Folium Choropleth maps: `map_heating_{period}.html` (Blues) and `map_cooling_{period}.html` (Reds).

---

### Script 08: `08_read_conso_temp_corr_daily.py`
- **Objective**: Models the temperature sensitivity of macroeconomic electricity demand at the daily resolution by correlating the **Daily Peak Load** ($L_{\text{daily\_peak}}$ in GW) with the **Daily Mean Temperature** ($T_{\text{daily\_mean}}$ in °C) for each country across historical eras (`2015-2019` vs `2021-2026`).
- **External Libraries**: `scipy.stats` (`linregress`), `holidays`, `numpy`, `pandas`, `bokeh`, `folium`, `branca`, `yaml`.
- **Inputs**:
  - `entsoe_load/load_{country}_*.parquet` (native load time series in MW).
  - `output_weather_hourly/country_hourly.parquet` (hourly population-weighted ambient temperature `mean_weighted` in °C).
  - `europe.geojson` (geographical boundaries for choropleth mapping).

#### Detailed Mathematical Methodology & Equations:

1. **Daily Aggregation & Timezone Harmonization**:
   - Series are localized to the national wall-clock timezone $\text{TZ}_{\text{country}}$ prior to aggregation.
   - **Daily Peak Load**:
     $$L_{\text{daily\_peak}}(d) = \frac{1}{1000} \cdot \max_{t \in d} L_{\text{actual}}(t) \quad [\text{GW}]$$
   - **Daily Mean Temperature** (population-weighted):
     $$T_{\text{daily\_mean}}(d) = \frac{1}{24} \sum_{t=0}^{23} T_{\text{mean\_weighted}}(d, t) \quad [^\circ\text{C}]$$

2. **Calendar & Activity Filtering (`apply_filters_daily`)**:
   - **Working Days Only**: Monday through Friday ($\text{weekday}(d) < 5$).
   - **Public Holiday Rejection**: National public holidays per country eliminated via `holidays.country_holidays(country)`.
   - **Festive Deadband**: Dec 25 through Jan 06 excluded to eliminate seasonal industrial shutdowns.
   - **Summer Industrial Deadband**: August optionally dropped (`DROP_AUGUST = true`).

3. **Threshold Optimization via 1D Hinge Regression (`scan_regime_thresholds`)**:
   Thresholds $T_{\text{bas}}$ (heating base) and $T_{\text{haut}}$ (cooling base) are scanned **independently** over fixed temperature domains to eliminate sample-size variance distortion:
   - **Heating Threshold Scan ($T_{\text{bas}} \in [8.0^\circ\text{C}, 19.5^\circ\text{C}]$, step $0.5^\circ\text{C}$)**:
     - Evaluated on fixed lower domain $T \le 22.0^\circ\text{C}$.
     - Hinge basis function:
       $$x_h(T) = (T_{\text{bas}} - T)^+ = \max(T_{\text{bas}} - T, 0)$$
     - OLS regression: $L = \alpha_h + \gamma_h \cdot x_h(T) + \varepsilon$.
     - Slope conversion: $\beta_h = -\gamma_h$. Physically constrained to $\gamma_h > 0 \implies \beta_h < 0$ ($\frac{dL}{dT} < 0$).
   - **Cooling Threshold Scan ($T_{\text{haut}} \in [17.0^\circ\text{C}, 27.5^\circ\text{C}]$, step $0.5^\circ\text{C}$)**:
     - Evaluated on fixed upper domain $T \ge 14.0^\circ\text{C}$.
     - Hinge basis function:
       $$x_c(T) = (T - T_{\text{haut}})^+ = \max(T - T_{\text{haut}}, 0)$$
     - OLS regression: $L = \alpha_c + \beta_c \cdot x_c(T) + \varepsilon$.
     - Physically constrained to $\beta_c > 0$ ($\frac{dL}{dT} > 0$).
   - **Macro-Averaged Score (`scan_thresholds_full`)**:
     For candidate pairs where $T_{\text{bas}} < T_{\text{haut}}$, equal weight is given to both regimes:
     $$R^2_{\text{combine}} = \frac{R^2_{\text{heat}}(T_{\text{bas}}) + R^2_{\text{cool}}(T_{\text{haut}})}{2}$$

4. **Period Normalization & The 8 Coefficients**:
   For each historical period $P$ (e.g. $P_1 = \text{2015–2019}$, $P_2 = \text{2021–2026}$), the pipeline evaluates:
   - **Period Mean Baseload Load**:
     $$\overline{L}_{\text{baseload}, P} = \frac{1}{|H_P|} \sum_{t \in H_P} L_{\text{hourly}}(t) \quad [\text{GW}]$$
   - **Period Mean Daily Peak Load**:
     $$\overline{L}_{\text{peak}, P} = \frac{1}{|D_P|} \sum_{d \in D_P} L_{\text{daily\_peak}}(d) \quad [\text{GW}]$$
   - **Coefficients 1 & 2: Absolute Sensitivity ($\text{GW}/^\circ\text{C}$)** (un-normalized):
     $$\text{Slope}_{\text{heat}} = |\beta_h| \quad [\text{GW}/^\circ\text{C}], \qquad \text{Slope}_{\text{cool}} = \beta_c \quad [\text{GW}/^\circ\text{C}]$$
   - **Coefficients 3 & 4: Baseload-Normalized Sensitivity ($\% \text{ of Baseload}/^\circ\text{C}$)**:
     $$\text{RelBase}_{\text{heat}} = \frac{|\beta_h|}{\overline{L}_{\text{baseload}, P}} \times 100, \qquad \text{RelBase}_{\text{cool}} = \frac{\beta_c}{\overline{L}_{\text{baseload}, P}} \times 100 \quad [\% \text{ of Baseload}/^\circ\text{C}]$$
   - **Coefficients 5 & 6: Peak-Normalized Sensitivity ($\% \text{ of Peak}/^\circ\text{C}$)**:
     $$\text{RelPeak}_{\text{heat}} = \frac{|\beta_h|}{\overline{L}_{\text{peak}, P}} \times 100, \qquad \text{RelPeak}_{\text{cool}} = \frac{\beta_c}{\overline{L}_{\text{peak}, P}} \times 100 \quad [\% \text{ of Peak}/^\circ\text{C}]$$
   - **Coefficients 7 & 8: Per-Capita Sensitivity ($\text{GW}/^\circ\text{C} / \text{M hab}$)**:
     $$\text{RelHab}_{\text{heat}} = \frac{|\beta_h|}{N_{\text{pop}}}, \qquad \text{RelHab}_{\text{cool}} = \frac{\beta_c}{N_{\text{pop}}} \quad [\text{GW}/^\circ\text{C} / \text{M hab}]$$

5. **Generated Visualizations**:
   - **8 Comparison Bar Plots (P1 vs P2)**: Bokeh HTML and 300 DPI PNG (4 for heating, 4 for cooling).
   - **16 European Choropleth Maps**: Folium HTML and 300 DPI PNG (8 for Period 1, 8 for Period 2).

5. **Cartography with Polygon Centroids & Label Overlays**:
   - Rendered on ArcGIS World Light Gray canvas with global scale limits $[v_{\min}, v_{\max}]$ locked across periods.
   - Centroids computed via the polygon Shoelace area formula:
     $$A = \frac{1}{2}\sum_{i=0}^{N-1} (x_i y_{i+1} - x_{i+1} y_i), \quad C_x = \frac{1}{6A}\sum_{i=0}^{N-1} (x_i + x_{i+1})(x_i y_{i+1} - x_{i+1} y_i), \quad C_y = \frac{1}{6A}\sum_{i=0}^{N-1} (y_i + y_{i+1})(x_i y_{i+1} - x_{i+1} y_i)$$
     with manual centroid overrides (`CENTROID_OVERRIDES`) for non-convex geometries (e.g., HR, GR).
   - Coefficients are rendered directly inside country polygons as black text labels with a white shadow halo via `folium.DivIcon`.

#### Generated Outputs:
- **Data Tables**:
  - `thresholds_scan_top5_daily.csv`: Top 5 threshold pairs per country ranked by macro-averaged $R^2$.
  - `suggested_thresholds_daily.yaml`: Optimized daily $T_{\text{bas}}$ and $T_{\text{haut}}$ per country.
  - `sensitivity_summary_daily.csv`: Absolute and relative sensitivities per country and period.
- **Interactive Visualizations**:
  - `temp_vs_conso_{country}_daily_peak.html`: Bokeh scatter plots with year sliders and piecewise regression lines.
  - `sensitivity_heating_comparison_daily.html` & `sensitivity_cooling_comparison_daily.html`: Bokeh grouped bar charts.
  - `map_heating_{period}_daily.html` & `map_cooling_{period}_daily.html`: European choropleth maps with numerical DivIcon overlay.

---

## 3. Unified Configuration Blueprint (`config.yaml`)

```yaml
paths:
  cities_template: "cities_{country}.csv"
  cache_weather_hourly: "cache_weather_hourly"
  output_weather_hourly: "output_weather_hourly"
  cache_weather_daily: "cache_weather_daily"
  output_weather_daily: "output_weather_daily"
  entsoe_load: "entsoe_load"
  output_lollipop: "output_lollipop"
  output_reports: "."
  storage_format: "parquet" # "parquet" or "pickle"

countries:
  default: ["AT", "BE", "BG", "CZ", "DE", "ES", "FR", "GB", "GR", "HU", "IT", "NL", "NO", "PL", "PT", "RO", "SE"]
  timezones:
    IT: "Europe/Rome"
    FR: "Europe/Paris"
    DE: "Europe/Berlin"
    ES: "Europe/Madrid"
    AT: "Europe/Vienna"
    BE: "Europe/Brussels"
    NL: "Europe/Amsterdam"
    PL: "Europe/Warsaw"
    PT: "Europe/Lisbon"
    SE: "Europe/Stockholm"
    NO: "Europe/Oslo"
    CZ: "Europe/Prague"
    HU: "Europe/Budapest"
    RO: "Europe/Bucharest"
    BG: "Europe/Sofia"
    GR: "Europe/Athens"
    GB: "Europe/London"

weather:
  hourly:
    start: "2015-01-01"
    end: null # null defaults to today
    n_stations: 3
    radius_meters: 80000
  daily:
    start: "2000-01-01"
    end: null
    n_stations: 3
    radius_meters: 80000
    min_cities: 5

entsoe:
  api_key: "032e54c1-c927-40b2-a710-1669620eb58e"
  start: "20150101"
  end: "20270101"

visuals:
  fonts:
    title: "20pt"
    axis_label: "16pt"
    ticks: "13pt"
    legend: "14pt"
    legend_title: "15pt"
    cbar_title: "14pt"
    cbar_ticks: "12pt"
    table_head: "14px"
    table_cell: "14px"
    caption: "15px"
    select: "15px"
    slider: "15px"
  dimensions:
    table_row_height: 30
    plot_height: 470
    plot_width: 920
  colors:
    background: "#faf9fb"
    grid: "#dcdce4"
    grid_minor: "#eeeef3"
    primary_line: "#2166ac"
    peak_span: "#b2182b"
    regimes:
      heating: "#2166ac"
      cooling: "#b2182b"
      deadband: "#b8b8b8"

correlation:
  hours: [15, 19]
  min_points: 15
  drop_august: true
  default_thresholds: [15.0, 22.0]
  country_thresholds:
    IT: [13.0, 23.0]
    FR: [13.0, 25.0]
    ES: [17.0, 27.0]
    DE: [12.0, 23.0]
```

---

## 4. Refactoring Hypotheses & Validation Checklist

1. **Cache Invalidation & Exact Date Range Matching (Scripts 01 & 02)**:
   - *Hypothesis*: Cached file lookup currently matches `{country}_{city}_{sid}_*.parquet`. If the user changes `START` or `END`, old partial files are used instead of downloading missing spans.
   - *Solution*: Include target date boundaries in filename matching (`{country}_{city}_{sid}_{start}_{end}.parquet`) and inspect the actual index bounds of any cached file before accepting it.
2. **Missing Data Handling (Script 03 & `plot_common.py`)**:
   - *Hypothesis*: `NaN` entries in `min`/`mean`/`max` cause Bokeh JavaScript `Math.min(...d.mean)` to return `NaN` and crash the dynamic colormap and hover renderer.
   - *Solution*: Filter out records with non-finite values during preprocessing or sanitize arrays so Bokeh plots all available data without breaking.
3. **Consolidation of 04 & 04b**:
   - *Hypothesis*: 04 downloads and computes basic bounds; 04b re-reads the files and computes completeness percentage while catching exceptions silently.
   - *Solution*: Compute start, end, total expected entries vs actual non-null load directly at download time and output `completeness_load.csv` cleanly in a single script.
4. **Consolidation of 06 and 06b**:
   - *Hypothesis*: 06 and 06b differ primarily by year range clipping (`X_RANGE`/`Y_RANGE`), units (MW vs GW), and output formats (Excel + CSV).
   - *Solution*: Combine them with command-line flags or configuration flags (`zoom_year: 2025`, `unit: "GW"` or `"MW"`).
5. **Future Calculations & Publication Steps Tracking**:
   - *Placeholder*: Add user-specified additions (e.g., Degree Days calculations, cooling/heating degree day normalization, Eurostat demographic updating) in this tracking document.

### Script: `01_temp_hourly_europe.py`
- **Objective**: Computes the consolidated hourly European ambient temperature weighted across all active countries using their regional/national population weights.
- **Outputs**: `output_weather_hourly/europe_hourly.parquet` and `output_weather_hourly/europe_hourly.csv`.

### Script: `08_read_conso_temp_corr_daily_europe.py`
- **Objective**: Synchronously sums all national load series into a single European total load, extracts the daily peak load (GW), correlates it against the European weighted daily mean temperature, and determines the absolute heating and cooling sensitivities (GW/°C) using fixed temperature thresholds ($T_{\text{bas}} = 15.0^\circ\text{C}$, $T_{\text{haut}} = 20.0^\circ\text{C}$).
- **Outputs**: `output_reports/temp_vs_conso_europe_daily_peak.html` and `output_reports/temp_vs_conso_europe_daily_peak.png` (300 DPI).