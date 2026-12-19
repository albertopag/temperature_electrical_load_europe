# -*- coding: utf-8 -*-
"""
Multi-Page Site Generator for Power Load & Weather Analytics Portal.

Generates:
  1. index.html      -> Project Landing Page & Article Guide (Overview, References, Routing)
  2. europe.html     -> Dedicated Pan-European Maps, Cross-Country Rankings & Data Tables
  3. countries.html  -> Dedicated Country-Specific Analytics & Profiles
  4. .nojekyll       -> Bypasses Jekyll on GitHub Pages
"""

import json
from pathlib import Path
import yaml


def main():
    cfg_path = Path("config.yaml")
    if not cfg_path.exists():
        print("config.yaml not found!")
        return

    with open(cfg_path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    countries = cfg.get("countries", {}).get("default", [])
    names = cfg.get("countries", {}).get("names", {})
    periods = list(cfg.get("correlation", {}).get("periods", {"2015-2019": [2015, 2019], "2021-2026": [2021, 2026]}).keys())
    p1 = periods[0] if len(periods) > 0 else "2015-2019"
    p2 = periods[1] if len(periods) > 1 else "2021-2026"
    p1_s = p1.replace("-", "_")
    p2_s = p2.replace("-", "_")

    lollipop_dir = cfg.get("paths", {}).get("output_lollipop", "output_lollipop")
    load_dir = cfg.get("paths", {}).get("output_load", cfg.get("paths", {}).get("output_reports", "entsoe_load_out"))
    reports_dir = cfg.get("paths", {}).get("output_reports", "output_reports")

    country_catalog = []
    for c in countries:
        c_name = names.get(c, c)
        country_catalog.append({
            "code": c,
            "name": c_name,
            "lollipop": f"{lollipop_dir}/{c}_month_lollipop.html",
            "load_maxima": f"{load_dir}/html/load_maxima_{c}.html",
            "load_heatmap": f"{load_dir}/html/load_daily_peak_heatmap_{c}.html",
            "temp_corr": f"{reports_dir}/temp_vs_conso_{c}_daily_peak.html",
            "png_hourly": f"{load_dir}/png_hourly_2025/{c}_load_2024_hourly.png",
            "png_daily": f"{load_dir}/png_daily_2025/{c}_load_2024_daily_peak.png",
        })

    pan_european_items = [
        {"title": "Seasonal Peak Regime Map", "path": f"{load_dir}/maps/seasonal_peak_map.html", "group": "European Maps (Load)"},
        {"title": f"Winter/Summer Peak Ratio Shift ({p1} → {p2})", "path": f"{load_dir}/maps/winter_summer_ratio_trend_map.html", "group": "European Maps (Load)"},
        {"title": f"Winter Peak Shift ({p1} → {p2})", "path": f"{load_dir}/maps/winter_peak_trend_map.html", "group": "European Maps (Load)"},
        {"title": f"Summer Peak Shift ({p1} → {p2})", "path": f"{load_dir}/maps/summer_peak_trend_map.html", "group": "European Maps (Load)"},
        {"title": "Winter/Summer Peak Ratio Time Series", "path": f"{load_dir}/html/winter_summer_ratio_evolution.html", "group": "Load Dynamics"},
        {"title": f"Heating Sensitivity Map ({p1})", "path": f"{reports_dir}/map_heating_{p1_s}_daily.html", "group": "Sensitivity Maps (Daily Peak)"},
        {"title": f"Heating Sensitivity Map ({p2})", "path": f"{reports_dir}/map_heating_{p2_s}_daily.html", "group": "Sensitivity Maps (Daily Peak)"},
        {"title": f"Cooling Sensitivity Map ({p1})", "path": f"{reports_dir}/map_cooling_{p1_s}_daily.html", "group": "Sensitivity Maps (Daily Peak)"},
        {"title": f"Cooling Sensitivity Map ({p2})", "path": f"{reports_dir}/map_cooling_{p2_s}_daily.html", "group": "Sensitivity Maps (Daily Peak)"},
        {"title": "Heating Sensitivity Comparison (%/°C)", "path": f"{reports_dir}/sensitivity_heating_comparison_daily.html", "group": "Cross-Country Rankings"},
        {"title": "Cooling Sensitivity Comparison (%/°C)", "path": f"{reports_dir}/sensitivity_cooling_comparison_daily.html", "group": "Cross-Country Rankings"},
        {"title": "Heating Sensitivity per Capita (GW/°C / M hab)", "path": f"{reports_dir}/sensitivity_hab_heating_comparison_daily.html", "group": "Cross-Country Rankings"},
        {"title": "Cooling Sensitivity per Capita (GW/°C / M hab)", "path": f"{reports_dir}/sensitivity_hab_cooling_comparison_daily.html", "group": "Cross-Country Rankings"},
    ]

    tables = [
        {"title": "Historical Annual Peak Maxima (CSV)", "path": f"{load_dir}/tables/maxima_country.csv"},
        {"title": "Winter vs. Summer Peak Ratios (CSV)", "path": f"{load_dir}/tables/winter_summer_peak_ratios.csv"},
        {"title": "Winter / Summer Trend Statistics (CSV)", "path": f"{load_dir}/tables/winter_summer_ratio_trends.csv"},
        {"title": "Yearly Energy & Mean Load Evolution (CSV)", "path": f"{load_dir}/tables/yearly_energy_load_evolution.csv"},
        {"title": "Seasonal Peak Classification (CSV)", "path": f"{load_dir}/tables/seasonal_peak_classification.csv"},
        {"title": "Daily Sensitivity Metrics Summary (CSV)", "path": f"{reports_dir}/sensitivity_summary_daily.csv"},
        {"title": "Period 1 vs Period 2 Sensitivity Comparison (CSV)", "path": f"{reports_dir}/sensitivity_comparison_daily.csv"},
        {"title": "Top 5 Suggested Thresholds Scans (CSV)", "path": f"{reports_dir}/thresholds_scan_top5_daily.csv"},
    ]

    countries_json = json.dumps(country_catalog, ensure_ascii=False)
    pan_european_json = json.dumps(pan_european_items, ensure_ascii=False)
    tables_json = json.dumps(tables, ensure_ascii=False)

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>European Power Load & Temperature Analytics Dashboard</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
  <style>
    :root {{
      --bg: #f8fafc;
      --sidebar-bg: #1e293b;
      --sidebar-text: #e2e8f0;
      --sidebar-hover: #334155;
      --accent: #2563eb;
      --accent-hover: #1d4ed8;
      --border: #e2e8f0;
      --text: #0f172a;
      --muted: #64748b;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: 'Inter', sans-serif;
      background-color: var(--bg);
      color: var(--text);
      display: flex;
      height: 100vh;
      overflow: hidden;
    }}
    #sidebar {{
      width: 320px;
    .badge-tag {{
      display: inline-block;
      padding: 2px 8px;
      border-radius: 4px;
      font-size: 11px;
      font-weight: 600;
      background: #e2e8f0;
      color: #334155;
    }}
    footer {{
      text-align: center;
      padding: 32px 20px;
      font-size: 13px;
      color: var(--muted);
      border-top: 1px solid var(--border);
    }}
  </style>
</head>
<body>

  <header class="hero">
    <div class="article-badge">Research Pipeline • Working Paper Series</div>
    <h1>European Power Load & Weather Sensitivity Portal</h1>
    <p>
      An empirical macroeconomic research pipeline correlating national hourly ambient temperatures
      (Meteostat weather stations) with electricity demand dynamics (ENTSO-E Transparency Platform) across Europe.
    </p>
  </header>

  <div class="container">
    <!-- Primary Route Gateways -->
    <div class="gateways">

      <!-- Gateway 1: Europe -->
      <div class="card">
        <div>
          <h2>🌍 Pan-European Overview</h2>
          <p>Macro-level cross-country regimes, choropleth sensitivity cartography, and structural shifts between periods ({p1} vs {p2}).</p>
          <ul>
            <li>Seasonal Peak Regime Choropleth (Winter vs Summer peaking)</li>
            <li>Winter / Summer Peak Ratio Trend Maps & Timeseries</li>
            <li>Heating & Cooling Sensitivity Maps (%/°C and per Capita)</li>
            <li>European Grouped Cross-Country Rankings</li>
            <li>Pipeline Processed Data Tables (.csv)</li>
          </ul>
        </div>
        <a class="btn-action" href="europe.html">Explore European Visualizations →</a>
      </div>

      <!-- Gateway 2: Country Profiles -->
      <div class="card">
        <div>
          <h2>📍 Country Profiles & Graphs</h2>
          <p>Detailed national profiles for all {len(countries)} analyzed countries with interactive sliders, telemetry cleaners, and regressions.</p>
          <ul>
            <li>Daily Peak Load vs Temperature 1D Hinge Regression</li>
            <li>Annual Electricity Load Curves & Historical Maxima</li>
            <li>Diurnal Month-vs-Hour Peak Heatmaps</li>
            <li>Monthly Temperature Lollipop Dumbbell Charts</li>
            <li>Direct Country Selector & Fullscreen View</li>
          </ul>
        </div>
        <a class="btn-action" href="countries.html" style="background:#0f172a;">Explore Country Profiles →</a>
      </div>

    </div>

    <!-- Research Documentation & Code Lineage -->
    <div class="details-box">
      <h3 class="section-title">Research Methodology & Data Lineage</h3>
      <p style="font-size:14px; color:#475569; margin-bottom:16px;">
        This web application is generated directly from the analytical pipeline defined in <code>config.yaml</code>.
        All econometric models apply timezone localization, working-day filtering, holiday deadband rejection (Dec 25 – Jan 06),
        and population-weighted regional temperatures.
      </p>
      <div class="grid-2">
        <div>
          <h4 style="font-size:14px; font-weight:700; margin-bottom:8px;">Analytical Scripts</h4>
          <ul style="font-size:13px; color:#64748b; line-height:1.8; list-style:square; padding-left:18px;">
            <li><code>01_temp_hourly.py</code> / <code>02_temp_daily.py</code>: Meteostat temperature ingestion</li>
            <li><code>03_plot_monthly_lollipop_temp.py</code>: Monthly temperature distributions</li>
            <li><code>04_req_entsoe_load.py</code>: ENTSO-E native grid telemetry downloads</li>
            <li><code>06_plot_entsoe_load.py</code>: Seasonal regime analysis & heatmaps</li>
            <li><code>08_read_conso_temp_corr_daily.py</code>: Piecewise temperature sensitivity</li>
          </ul>
        </div>
        <div>
          <h4 style="font-size:14px; font-weight:700; margin-bottom:8px;">Exported Publication Artifacts</h4>
          <ul style="font-size:13px; color:#64748b; line-height:1.8; list-style:square; padding-left:18px;">
            <li>300 DPI Figures in <code>entsoe_load_out/png_hourly_2025/</code></li>
            <li>300 DPI Figures in <code>entsoe_load_out/png_daily_2025/</code></li>
            <li>Choropleth Maps in <code>entsoe_load_out/maps/</code></li>
            <li>Full documentation: <code>PIPELINE_DOCUMENTATION.md</code></li>
          </ul>
        </div>
      </div>
    </div>
  </div>

  <footer>
    Electricity & Weather Analytics Pipeline • Article 2 • Hosted on GitHub Pages
  </footer>

</body>
</html>
"""

    # -------------------------------------------------------------------------
    # 2. PAN-EUROPEAN SUBPAGE (europe.html)
    # -------------------------------------------------------------------------
    europe_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Pan-European Visualizations & Data Tables</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
  <style>
    :root {{
      --bg: #f8fafc;
      --sidebar-bg: #1e293b;
      --sidebar-text: #e2e8f0;
      --sidebar-hover: #334155;
      --accent: #2563eb;
      --accent-hover: #1d4ed8;
      --border: #e2e8f0;
      --text: #0f172a;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: 'Inter', sans-serif;
      background-color: var(--bg);
      color: var(--text);
      display: flex;
      height: 100vh;
      overflow: hidden;
    }}
    #sidebar {{
      width: 340px;
      background: var(--sidebar-bg);
      color: var(--sidebar-text);
      display: flex;
      flex-direction: column;
      border-right: 1px solid #0f172a;
      flex-shrink: 0;
    }}
    .brand {{
      padding: 14px 18px;
      font-size: 15px;
      font-weight: 700;
      border-bottom: 1px solid rgba(255,255,255,0.1);
      color: #ffffff;
      display: flex;
      align-items: center;
      justify-content: space-between;
    }}
    .nav-tabs {{
      display: flex;
      background: #0f172a;
      border-bottom: 1px solid rgba(255,255,255,0.1);
    }}
    .nav-tab {{
      flex: 1;
      text-align: center;
      padding: 10px 8px;
      font-size: 12px;
      font-weight: 600;
      color: #94a3b8;
      text-decoration: none;
      transition: all 0.15s ease;
    }}
    .nav-tab:hover {{ color: #ffffff; background: rgba(255,255,255,0.05); }}
    .nav-tab.active {{
      color: #ffffff;
      border-bottom: 2px solid var(--accent);
      background: #1e293b;
    }}
    .nav-sections {{
      flex: 1;
      overflow-y: auto;
      padding: 12px 0;
    }}
    .nav-category {{
      padding: 10px 18px 4px 18px;
      font-size: 11px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: #94a3b8;
    }}
    .nav-item {{
      padding: 9px 18px;
      font-size: 13px;
      color: var(--sidebar-text);
      cursor: pointer;
      display: flex;
      align-items: center;
      justify-content: space-between;
      transition: all 0.15s ease;
    }}
    .nav-item:hover {{ background: var(--sidebar-hover); color: #ffffff; }}
    .nav-item.active {{ background: var(--accent); color: #ffffff; font-weight: 600; }}
    .badge {{
      font-size: 10px;
      padding: 2px 6px;
      border-radius: 4px;
      background: rgba(255,255,255,0.15);
    }}
    #content {{
      flex: 1;
      display: flex;
      flex-direction: column;
      height: 100vh;
      overflow: hidden;
    }}
    .topbar {{
      background: #ffffff;
      border-bottom: 1px solid var(--border);
      padding: 10px 24px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      height: 52px;
    }}
    .chart-title {{ font-size: 15px; font-weight: 600; }}
    .btn {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 6px 14px;
      font-size: 12px;
      font-weight: 500;
      color: var(--text);
      background: #f1f5f9;
      border: 1px solid #cbd5e1;
      border-radius: 6px;
      text-decoration: none;
      cursor: pointer;
    }}
    .btn:hover {{ background: #e2e8f0; }}
    .frame-container {{ flex: 1; background: #faf9fb; }}
    iframe {{ width: 100%; height: 100%; border: none; }}
  </style>
</head>
<body>

  <nav id="sidebar">
    <div class="brand">
      <span>🌍 Pan-European</span>
      <a href="index.html" style="color:#94a3b8; font-size:12px; text-decoration:none;">← Home</a>
    </div>
    <div class="nav-tabs">
      <a class="nav-tab active" href="europe.html">Europe Aggregated</a>
      <a class="nav-tab" href="countries.html">Country Profiles →</a>
    </div>
    <div class="nav-sections" id="navSections"></div>
  </nav>

  <main id="content">
    <header class="topbar">
      <div class="chart-title" id="activeTitle">Loading visualization...</div>
      <div>
        <a id="openTabBtn" class="btn" href="#" target="_blank" rel="noopener">Open Fullscreen ↗</a>
      </div>
    </header>
    <section class="frame-container">
      <iframe id="displayFrame" src="about:blank"></iframe>
    </section>
  </main>

  <script>
    const panEuropean = {pan_european_json};
    const tables = {tables_json};

    function init() {{
      const container = document.getElementById("navSections");
      container.innerHTML = "";

      let lastGroup = "";
      panEuropean.forEach(item => {{
        if (item.group !== lastGroup) {{
          const catGroup = document.createElement("div");
          catGroup.className = "nav-category";
          catGroup.textContent = item.group;
          container.appendChild(catGroup);
          lastGroup = item.group;
        }}
        appendNavItem(container, item.title, item.path, "Europe");
      }});

      const catTables = document.createElement("div");
      catTables.className = "nav-category";
      catTables.textContent = "Pipeline Tables (.csv)";
      container.appendChild(catTables);
      tables.forEach(t => appendNavItem(container, t.title, t.path, "CSV"));

      loadChart(panEuropean[0].title, panEuropean[0].path);
    }}

    function appendNavItem(container, title, path, badgeText) {{
      const item = document.createElement("div");
      item.className = "nav-item";
      item.dataset.path = path;
      item.innerHTML = `<span>${{title}}</span><span class="badge">${{badgeText}}</span>`;
      item.onclick = () => loadChart(title, path, item);
      container.appendChild(item);
    }}

    function loadChart(title, path, elem) {{
      document.getElementById("activeTitle").textContent = title;
      document.getElementById("openTabBtn").href = path;
      document.getElementById("displayFrame").src = path;
      document.querySelectorAll(".nav-item").forEach(el => el.classList.remove("active"));
      if (elem) {{
        elem.classList.add("active");
      }} else {{
        const match = document.querySelector(`.nav-item[data-path='${{path}}']`);
        if (match) match.classList.add("active");
      }}
    }}

    window.addEventListener("DOMContentLoaded", init);
  </script>
</body>
</html>
"""

    # -------------------------------------------------------------------------
    # 3. COUNTRY PROFILES SUBPAGE (countries.html)
    # -------------------------------------------------------------------------
    countries_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>National Country Profiles & Visualizations</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
  <style>
    :root {{
      --bg: #f8fafc;
      --sidebar-bg: #1e293b;
      --sidebar-text: #e2e8f0;
      --sidebar-hover: #334155;
      --accent: #2563eb;
      --accent-hover: #1d4ed8;
      --border: #e2e8f0;
      --text: #0f172a;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: 'Inter', sans-serif;
      background-color: var(--bg);
      color: var(--text);
      display: flex;
      height: 100vh;
      overflow: hidden;
    }}
    #sidebar {{
      width: 340px;
      background: var(--sidebar-bg);
      color: var(--sidebar-text);
      display: flex;
      flex-direction: column;
      border-right: 1px solid #0f172a;
      flex-shrink: 0;
    }}
    .brand {{
      padding: 14px 18px;
      font-size: 15px;
      font-weight: 700;
      border-bottom: 1px solid rgba(255,255,255,0.1);
      color: #ffffff;
      display: flex;
      align-items: center;
      justify-content: space-between;
    }}
    .nav-tabs {{
      display: flex;
      background: #0f172a;
      border-bottom: 1px solid rgba(255,255,255,0.1);
    }}
    .nav-tab {{
      flex: 1;
      text-align: center;
      padding: 10px 8px;
      font-size: 12px;
      font-weight: 600;
      color: #94a3b8;
      text-decoration: none;
      transition: all 0.15s ease;
    }}
    .nav-tab:hover {{ color: #ffffff; background: rgba(255,255,255,0.05); }}
    .nav-tab.active {{
      color: #ffffff;
      border-bottom: 2px solid var(--accent);
      background: #1e293b;
    }}
    .filter-box {{
      padding: 14px 18px;
      border-bottom: 1px solid rgba(255,255,255,0.08);
      background: #151e2e;
    }}
    .filter-box label {{
      font-size: 11px;
      color: #94a3b8;
      display: block;
      margin-bottom: 6px;
      text-transform: uppercase;
      font-weight: 700;
      letter-spacing: 0.04em;
    }}
    .filter-box select {{
      width: 100%;
      padding: 8px 12px;
      border-radius: 6px;
      border: 1px solid #475569;
      background: #0f172a;
      color: #fff;
      font-size: 13px;
      outline: none;
    }}
    .nav-sections {{
      flex: 1;
      overflow-y: auto;
      padding: 12px 0;
    }}
    .nav-category {{
      padding: 10px 18px 4px 18px;
      font-size: 11px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: #94a3b8;
    }}
    .nav-item {{
      padding: 9px 18px;
      font-size: 13px;
      color: var(--sidebar-text);
      cursor: pointer;
      display: flex;
      align-items: center;
      justify-content: space-between;
      transition: all 0.15s ease;
    }}
    .nav-item:hover {{ background: var(--sidebar-hover); color: #ffffff; }}
    .nav-item.active {{ background: var(--accent); color: #ffffff; font-weight: 600; }}
    .badge {{
      font-size: 10px;
      padding: 2px 6px;
      border-radius: 4px;
      background: rgba(255,255,255,0.15);
    }}
    #content {{
      flex: 1;
      display: flex;
      flex-direction: column;
      height: 100vh;
      overflow: hidden;
    }}
    .topbar {{
      background: #ffffff;
      border-bottom: 1px solid var(--border);
      padding: 10px 24px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      height: 52px;
    }}
    .chart-title {{ font-size: 15px; font-weight: 600; }}
    .btn {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 6px 14px;
      font-size: 12px;
      font-weight: 500;
      color: var(--text);
      background: #f1f5f9;
      border: 1px solid #cbd5e1;
      border-radius: 6px;
      text-decoration: none;
      cursor: pointer;
    }}
    .btn:hover {{ background: #e2e8f0; }}
    .frame-container {{ flex: 1; background: #faf9fb; }}
    iframe {{ width: 100%; height: 100%; border: none; }}
  </style>
</head>
<body>

  <nav id="sidebar">
    <div class="brand">
      <span>📍 Country Profiles</span>
      <a href="index.html" style="color:#94a3b8; font-size:12px; text-decoration:none;">← Home</a>
    </div>
    <div class="nav-tabs">
      <a class="nav-tab" href="europe.html">← Europe Aggregated</a>
      <a class="nav-tab active" href="countries.html">Country Profiles</a>
    </div>
    <div class="filter-box">
      <label for="countrySelect">Select Country Profile</label>
      <select id="countrySelect" onchange="onCountryChange()"></select>
    </div>
    <div class="nav-sections" id="navSections"></div>
  </nav>

  <main id="content">
    <header class="topbar">
      <div class="chart-title" id="activeTitle">Loading visualization...</div>
      <div>
        <a id="openTabBtn" class="btn" href="#" target="_blank" rel="noopener">Open Fullscreen ↗</a>
      </div>
    </header>
    <section class="frame-container">
      <iframe id="displayFrame" src="about:blank"></iframe>
    </section>
  </main>

  <script>
    const countries = {countries_json};
    let currentCountry = countries[0] ? countries[0].code : "IT";

    function init() {{
      const sel = document.getElementById("countrySelect");
      countries.forEach(c => {{
        const opt = document.createElement("option");
        opt.value = c.code;
        opt.textContent = `${{c.name}} (${{c.code}})`;
        if (c.code === currentCountry) opt.selected = true;
        sel.appendChild(opt);
      }});
      renderNavigation();
      const c = countries.find(x => x.code === currentCountry) || countries[0];
      loadChart(`${{c.name}} — Daily Peak vs Temperature`, c.temp_corr);
    }}

    function onCountryChange() {{
      currentCountry = document.getElementById("countrySelect").value;
      renderNavigation();
      const c = countries.find(x => x.code === currentCountry);
      if (c) {{
        loadChart(`${{c.name}} — Daily Peak vs Temperature`, c.temp_corr);
      }}
    }}

    function renderNavigation() {{
      const c = countries.find(x => x.code === currentCountry) || countries[0];
      const container = document.getElementById("navSections");
      container.innerHTML = "";

      const catCountry = document.createElement("div");
      catCountry.className = "nav-category";
      catCountry.textContent = `${{c.name}} Visualizations`;
      container.appendChild(catCountry);

      const countryViews = [
        {{ title: "Daily Peak Load vs Temperature (08)", path: c.temp_corr, badge: "Daily Peak" }},
        {{ title: "Annual Load Curve & Maxima (06)", path: c.load_maxima, badge: "Load" }},
        {{ title: "Daily Peak Hour Heatmap (06)", path: c.load_heatmap, badge: "Heatmap" }},
        {{ title: "Monthly Temperature Lollipop (03)", path: c.lollipop, badge: "Weather" }},
      ];

      countryViews.forEach(v => appendNavItem(container, v.title, v.path, v.badge));

      const catStatic = document.createElement("div");
      catStatic.className = "nav-category";
      catStatic.textContent = "Publication PNGs (300 DPI)";
      container.appendChild(catStatic);

      const staticViews = [
        {{ title: "2024 Hourly Load Profile (PNG)", path: c.png_hourly, badge: "PNG" }},
        {{ title: "2024 Daily Peak Profile (PNG)", path: c.png_daily, badge: "PNG" }},
      ];
      staticViews.forEach(v => appendNavItem(container, v.title, v.path, v.badge));
    }}

    function appendNavItem(container, title, path, badgeText) {{
      const item = document.createElement("div");
      item.className = "nav-item";
      item.dataset.path = path;
      item.innerHTML = `<span>${{title}}</span><span class="badge">${{badgeText}}</span>`;
      item.onclick = () => loadChart(title, path, item);
      container.appendChild(item);
    }}

    function loadChart(title, path, elem) {{
      document.getElementById("activeTitle").textContent = title;
      document.getElementById("openTabBtn").href = path;
      document.getElementById("displayFrame").src = path;
      document.querySelectorAll(".nav-item").forEach(el => el.classList.remove("active"));
      if (elem) {{
        elem.classList.add("active");
      }} else {{
        const match = document.querySelector(`.nav-item[data-path='${{path}}']`);
        if (match) match.classList.add("active");
      }}
    }}

    window.addEventListener("DOMContentLoaded", init);
  </script>
</body>
</html>
"""

    # Write out pages
    Path("index.html").write_text(index_html, encoding="utf-8")
    Path("europe.html").write_text(europe_html, encoding="utf-8")
    Path("countries.html").write_text(countries_html, encoding="utf-8")
    Path(".nojekyll").touch()
    print("Generated multi-page portal: index.html, europe.html, countries.html, .nojekyll")


if __name__ == "__main__":
    main()
    }}
    .brand span {{
      background: var(--accent);
      font-size: 11px;
      padding: 2px 6px;
      border-radius: 4px;
    }}
    .filter-box {{
      padding: 12px 16px;
      border-bottom: 1px solid rgba(255,255,255,0.08);
    }}
    .filter-box select, .filter-box input {{
      width: 100%;
      padding: 8px 12px;
      border-radius: 6px;
      border: 1px solid #475569;
      background: #0f172a;
      color: #fff;
      font-size: 13px;
      outline: none;
    }}
    .nav-sections {{
      flex: 1;
      overflow-y: auto;
      padding: 12px 0;
    }}
    .nav-category {{
      padding: 8px 16px 4px 16px;
      font-size: 11px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: #94a3b8;
    }}
    .nav-item {{
      padding: 9px 18px;
      font-size: 13px;
      color: var(--sidebar-text);
      cursor: pointer;
      display: flex;
      align-items: center;
      justify-content: space-between;
      transition: all 0.15s ease;
    }}
    .nav-item:hover {{
      background: var(--sidebar-hover);
      color: #ffffff;
    }}
    .nav-item.active {{
      background: var(--accent);
      color: #ffffff;
      font-weight: 600;
    }}
    .badge {{
      font-size: 10px;
      padding: 1px 6px;
      border-radius: 4px;
      background: rgba(255,255,255,0.15);
    }}
    #content {{
      flex: 1;
      display: flex;
      flex-direction: column;
      height: 100vh;
      overflow: hidden;
    }}
    .topbar {{
      background: #ffffff;
      border-bottom: 1px solid var(--border);
      padding: 12px 24px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      height: 54px;
    }}
    .chart-title {{
      font-size: 15px;
      font-weight: 600;
      color: var(--text);
    }}
    .top-actions {{
      display: flex;
      gap: 12px;
    }}
    .btn {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 6px 14px;
      font-size: 12px;
      font-weight: 500;
      color: var(--text);
      background: #f1f5f9;
      border: 1px solid #cbd5e1;
      border-radius: 6px;
      text-decoration: none;
      cursor: pointer;
      transition: background 0.15s;
    }}
    .btn:hover {{ background: #e2e8f0; }}
    .frame-container {{
      flex: 1;
      position: relative;
      background: #faf9fb;
    }}
    iframe {{
      width: 100%;
      height: 100%;
      border: none;
    }}
  </style>
</head>
<body>

  <nav id="sidebar">
    <div class="brand">
      Temperature and Load in Europe <span>Article 2</span>
    </div>

    <div class="filter-box">
      <label for="countrySelect" style="font-size:11px; color:#94a3b8; display:block; margin-bottom:4px; text-transform:uppercase; font-weight:600;">Select Country</label>
      <select id="countrySelect" onchange="onCountryChange()"></select>
    </div>

    <div class="nav-sections" id="navSections"></div>
  </nav>

  <main id="content">
    <header class="topbar">
      <div class="chart-title" id="activeTitle">Loading visualization...</div>
      <div class="top-actions">
        <a id="openTabBtn" class="btn" href="#" target="_blank" rel="noopener">Open Fullscreen ↗</a>
      </div>
    </header>
    <section class="frame-container">
      <iframe id="displayFrame" src="about:blank"></iframe>
    </section>
  </main>

  <script>
    const countries = {countries_json};
    const panEuropean = {pan_european_json};
    const tables = {tables_json};

    let currentCountry = countries[0] ? countries[0].code : "IT";

    function init() {{
      const sel = document.getElementById("countrySelect");
      countries.forEach(c => {{
        const opt = document.createElement("option");
        opt.value = c.code;
        opt.textContent = `${{c.name}} (${{c.code}})`;
        if (c.code === currentCountry) opt.selected = true;
        sel.appendChild(opt);
      }});
      renderNavigation();
      // Load default view
      loadChart(panEuropean[0].title, panEuropean[0].path);
    }}

    function onCountryChange() {{
      currentCountry = document.getElementById("countrySelect").value;
      renderNavigation();
      const c = countries.find(x => x.code === currentCountry);
      if (c) {{
        loadChart(`${{c.name}} — Daily Peak vs Temperature`, c.temp_corr);
      }}
    }}

    function renderNavigation() {{
      const c = countries.find(x => x.code === currentCountry) || countries[0];
      const container = document.getElementById("navSections");
      container.innerHTML = "";

      // Country-Specific Visualizations
      const catCountry = document.createElement("div");
      catCountry.className = "nav-category";
      catCountry.textContent = `${{c.name}} (${{c.code}}) Profiles`;
      container.appendChild(catCountry);

      const countryViews = [
        {{ title: "Daily Peak Load vs Temperature (08)", path: c.temp_corr, badge: "Daily Peak" }},
        {{ title: "Annual Load Curve & Peaks (06)", path: c.load_maxima, badge: "Load" }},
        {{ title: "Daily Peak Hour Heatmap (06)", path: c.load_heatmap, badge: "Heatmap" }},
        {{ title: "Monthly Temperature Lollipop (03)", path: c.lollipop, badge: "Weather" }},
      ];

      countryViews.forEach(v => appendNavItem(container, v.title, v.path, v.badge));

      // Pan-European Maps & Rankings
      let lastGroup = "";
      panEuropean.forEach(item => {{
        if (item.group !== lastGroup) {{
          const catGroup = document.createElement("div");
          catGroup.className = "nav-category";
          catGroup.textContent = item.group;
          container.appendChild(catGroup);
          lastGroup = item.group;
        }}
        appendNavItem(container, item.title, item.path, "Europe");
      }});

      // Tables / Downloads
      const catTables = document.createElement("div");
      catTables.className = "nav-category";
      catTables.textContent = "Data Tables (.csv)";
      container.appendChild(catTables);
      tables.forEach(t => appendNavItem(container, t.title, t.path, "CSV"));
    }}

    function appendNavItem(container, title, path, badgeText) {{
      const item = document.createElement("div");
      item.className = "nav-item";
      item.dataset.path = path;
      item.innerHTML = `<span>${{title}}</span><span class="badge">${{badgeText}}</span>`;
      item.onclick = () => loadChart(title, path, item);
      container.appendChild(item);
    }}

    function loadChart(title, path, elem) {{
      document.getElementById("activeTitle").textContent = title;
      document.getElementById("openTabBtn").href = path;
      document.getElementById("displayFrame").src = path;

      document.querySelectorAll(".nav-item").forEach(el => el.classList.remove("active"));
      if (elem) {{
        elem.classList.add("active");
      }} else {{
        const match = document.querySelector(`.nav-item[data-path='${{path}}']`);
        if (match) match.classList.add("active");
      }}
    }}

    window.addEventListener("DOMContentLoaded", init);
  </script>
</body>
</html>
"""
    out_index = Path("index.html")
    with open(out_index, "w", encoding="utf-8") as f:
        f.write(html_content)
    print(f"Generated GitHub Pages portal successfully: {out_index.resolve()}")


if __name__ == "__main__":
    main()