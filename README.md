# European Power Load & Weather Sensitivity Portal (Article 2)

> 🚀 **Live Interactive Web Portal**:
> **[Open European Analytics Dashboard](https://<your-username>.github.io/<your-repo-name>/)**
> *(Replace `<your-username>` and `<your-repo-name>` with your GitHub username and repository name)*
>
> - 🌍 **Pan-European Analysis**: `https://<your-username>.github.io/<your-repo-name>/europe.html`
> - 📍 **Country Profiles**: `https://<your-username>.github.io/<your-repo-name>/countries.html`

---

This repository contains the scientific methodology, empirical data pipeline, and interactive publication portal correlating macroeconomic electricity demand (ENTSO-E Transparency Platform) with ambient weather conditions (Meteostat) across European nations.

---

## 🌐 Interactive Web Portals

The project features a generated web application hosted via **GitHub Pages**:

- **Main Landing Page & Project Guide**: Overview of the article, objectives, and code lineage.
- **🌍 Pan-European Aggregated Analytics**:
  - European choropleth maps (Seasonal Peak Classification: Winter vs Summer peaking).
  - Winter-to-Summer peak ratio trends ($2015\text{–}2019 \rightarrow 2021\text{–}2026$).
  - Heating and Cooling temperature sensitivity maps (relative $\% / ^\circ\text{C}$ and per capita).
  - European cross-country comparative rankings and pipeline CSV tables.
- **📍 Detailed Country Profiles**:
  - Daily Peak Load vs. Daily Mean Temperature piecewise regressions with interactive threshold scans.
  - Multi-year national load curves and historical peak markers.
  - Month-vs-Hour peak occurrence heatmaps.
  - Annual temperature spread dumbbell / lollipop charts.
  - High-resolution (300 DPI) publication figures.

---

## 📁 Repository Structure

```
├── config.yaml                          # Central pipeline configuration
├── build_pages.py                       # Static HTML portal generator
├── index.html                           # Landing page & article guide
├── europe.html                          # Pan-European dashboard
├── countries.html                       # Per-country interactive dashboard
├── 01_temp_hourly.py                    # Regional weather station ingestion
├── 02_temp_daily.py                     # Daily Meteostat aggregator
├── 03_plot_monthly_lollipop_temp.py     # Annual monthly dumbbell generator
├── 04_req_entsoe_load.py                # ENTSO-E API client & telemetry cleaner
├── 06_plot_entsoe_load.py               # Peak analysis, heatmaps & choropleths
├── 08_read_conso_temp_corr_daily.py     # Temperature sensitivity & hinge models
└── PIPELINE_DOCUMENTATION.md            # In-depth scientific & mathematical paper
```

---

## 🚀 Regenerating the Portals

```bash
python build_pages.py
```
This updates `index.html`, `europe.html`, and `countries.html` based on the settings in `config.yaml`.