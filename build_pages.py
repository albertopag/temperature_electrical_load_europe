# -*- coding: utf-8 -*-
"""
GitHub Pages Site Generator for Power Load & Temperature Analytics Pipeline.

Reads config.yaml and generates a responsive index.html portal featuring:
  - Dynamic Sidebar categorized by:
      1. Overview & European Maps
      2. Ambient Temperature Dynamics (03_plot_monthly_lollipop_temp)
      3. Power Load & Seasonal Regimes (06_plot_entsoe_load)
      4. Daily Peak Load vs Temperature Sensitivity (08_read_conso_temp_corr_daily)
      5. Tabular Data Downloads (.csv)
  - Country-picker for quick cross-country switching
  - Isolated iframe viewer with direct "Open in new tab" link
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

    # Country items metadata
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
        })

    # Pan-European and cross-country items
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
      background: var(--sidebar-bg);
      color: var(--sidebar-text);
      display: flex;
      flex-direction: column;
      border-right: 1px solid #0f172a;
      flex-shrink: 0;
    }}
    .brand {{
      padding: 16px 20px;
      font-size: 15px;
      font-weight: 700;
      letter-spacing: -0.02em;
      border-bottom: 1px solid rgba(255,255,255,0.1);
      color: #ffffff;
      display: flex;
      align-items: center;
      gap: 10px;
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