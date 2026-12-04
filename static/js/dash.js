/* ==========================================================================
   ACCOUNTING PRO — dashboard v3 charts + sparklines
   Data comes from the server (window.DX) — nothing here is hard-coded.
   ========================================================================== */
(function () {
  "use strict";
  var D = window.DX || {};
  var R = window.AP || {};
  var reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* --------------------------------- helpers ------------------------------- */
  function trim(series) {
    // cut the trailing months that have no activity at all
    var keys = ["income", "expenses", "profit"];
    var last = -1;
    keys.forEach(function (k) {
      var arr = D[k] || [];
      arr.forEach(function (v, i) { if (Number(v) !== 0) last = Math.max(last, i); });
    });
    if (last < 0) return series;
    return {
      labels: (D.labels || []).slice(0, last + 1),
      income: (D.income || []).slice(0, last + 1),
      expenses: (D.expenses || []).slice(0, last + 1),
      profit: (D.profit || []).slice(0, last + 1),
      sales: (D.sales || []).slice(0, last + 1)
    };
  }

  function money(v) {
    var n = Number(v || 0);
    var sign = n < 0 ? "-" : "";
    n = Math.abs(n);
    if (n >= 10000000) return sign + "Rs. " + (n / 10000000).toFixed(2) + " crore";
    if (n >= 100000) return sign + "Rs. " + (n / 100000).toFixed(2) + " lac";
    return sign + "Rs. " + n.toLocaleString(undefined, { maximumFractionDigits: 0 });
  }
  function shortMoney(v) {
    var n = Number(v || 0);
    if (Math.abs(n) >= 1000000) return (n / 1000000).toFixed(1) + "M";
    if (Math.abs(n) >= 1000) return Math.round(n / 1000) + "k";
    return String(Math.round(n));
  }

  var S = trim(D);

  /* ------------------------------- sparklines ------------------------------ */
  function drawSpark(svg, values, colour) {
    if (!svg || !values || !values.length) return;
    var W = 120, H = 34, pad = 3;
    var max = Math.max.apply(null, values), min = Math.min.apply(null, values);
    if (max === min) { max = min + 1; }
    var pts = values.map(function (v, i) {
      var x = values.length === 1 ? W : (i / (values.length - 1)) * (W - pad * 2) + pad;
      var y = H - pad - ((v - min) / (max - min)) * (H - pad * 2);
      return x.toFixed(1) + "," + y.toFixed(1);
    }).join(" ");
    svg.innerHTML = '<polyline points="' + pts + '" stroke="' + colour +
                    '" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>';
  }

  var seriesFor = {
    income: S.income || [],
    expenses: S.expenses || [],
    profit: S.profit || [],
    sales: S.sales || []
  };
  var colours = {
    income: "#2457d6", expenses: "#c0392b", profit: "#7c5cff", sales: "#0f7a56"
  };

  document.querySelectorAll("[data-spark]").forEach(function (svg) {
    var key = svg.getAttribute("data-spark");
    if (!seriesFor[key]) return;
    drawSpark(svg, seriesFor[key], colours[key] || "#2457d6");
  });

  /* --------------------------- month-over-month chips ---------------------- */
  function lastTwo(arr) {
    var vals = arr.filter(function (v) { return Number(v) !== 0; });
    if (vals.length < 2) return null;
    var a = Number(vals[vals.length - 2]), b = Number(vals[vals.length - 1]);
    if (!a) return null;
    return { change: ((b - a) / Math.abs(a)) * 100, good: b >= a };
  }
  document.querySelectorAll("[data-chip]").forEach(function (chip) {
    var key = chip.getAttribute("data-chip");
    var stat = lastTwo(seriesFor[key] || []);
    if (!stat) {
      chip.textContent = "—";
      chip.classList.add("is-flat");
      return;
    }
    var up = stat.change >= 0;
    var goodWhenUp = key !== "expenses";
    chip.textContent = (up ? "▲ " : "▼ ") + Math.abs(stat.change).toFixed(1) + "% MoM";
    chip.classList.add((up === goodWhenUp) ? "is-up" : "is-down");
  });

  /* --------------------------------- charts -------------------------------- */
  if (typeof Chart === "undefined") return;
  var labels = S.labels || [];
  var grid = { color: "#eef1f7", drawTicks: false };
  var baseOpts = {
    responsive: true,
    maintainAspectRatio: false,
    animation: reduce ? false : { duration: 700, easing: "easeOutQuart" },
    plugins: {
      legend: { position: "bottom", labels: { boxWidth: 8, boxHeight: 8, usePointStyle: true, padding: 14 } },
      tooltip: {
        callbacks: {
          label: function (ctx) { return ctx.dataset.label + ": " + money(ctx.parsed.y); }
        }
      }
    },
    scales: {
      x: { grid: { display: false }, ticks: { font: { size: 10.5 }, maxRotation: 0, autoSkip: true, autoSkipPadding: 12 } },
      y: {
        grid: grid, border: { display: false },
        ticks: { font: { size: 10.5 }, callback: function (v) { return shortMoney(v); } }
      }
    }
  };

  var perfEl = document.getElementById("dxPerformance");
  if (perfEl && labels.length) {
    new Chart(perfEl, {
      type: "bar",
      data: {
        labels: labels,
        datasets: [
          {
            label: "Revenue", data: S.income, borderRadius: 5, maxBarThickness: 26,
            backgroundColor: "#2457d6", hoverBackgroundColor: "#1c46ad"
          },
          {
            label: "Expenses", data: S.expenses, borderRadius: 5, maxBarThickness: 26,
            backgroundColor: "#7c5cff", hoverBackgroundColor: "#6a48f0"
          }
        ]
      },
      options: baseOpts
    });
  }

  var profitEl = document.getElementById("dxProfit");
  if (profitEl && labels.length) {
    var pctx = profitEl.getContext("2d");
    new Chart(profitEl, {
      type: "line",
      data: {
        labels: labels,
        datasets: [{
          label: "Net profit", data: S.profit, tension: 0.38, borderWidth: 2.4,
          borderColor: "#2457d6", pointRadius: 3, pointHoverRadius: 5,
          pointBackgroundColor: "#fff", pointBorderColor: "#2457d6", pointBorderWidth: 2,
          fill: true,
          backgroundColor: function (ctx) {
            var area = ctx.chart.chartArea;
            if (!area) return "rgba(36,87,214,.10)";
            var g = ctx.chart.ctx.createLinearGradient(0, area.top, 0, area.bottom);
            g.addColorStop(0, "rgba(36,87,214,.24)");
            g.addColorStop(1, "rgba(36,87,214,.02)");
            return g;
          }
        }]
      },
      options: Object.assign({}, baseOpts, {
        plugins: Object.assign({}, baseOpts.plugins, { legend: { display: false } })
      })
    });
  }

  /* ------------------------------ overview donut --------------------------- */
  var donutEl = document.getElementById("dxOverview");
  if (donutEl) {
    var summary = D.summary || {};
    var rows = [
      { label: "Revenue", value: Number(summary.income || 0), colour: "#2457d6" },
      { label: "Expenses", value: Number(summary.expenses || 0), colour: "#7c5cff" }
    ];
    var profit = Number(window.DX.profit_value || 0);
    if (profit > 0) rows.push({ label: "Net profit", value: profit, colour: "#0f9d78" });
    var total = rows.reduce(function (a, r) { return a + r.value; }, 0) || 1;

    new Chart(donutEl, {
      type: "doughnut",
      data: {
        labels: rows.map(function (r) { return r.label; }),
        datasets: [{
          data: rows.map(function (r) { return r.value; }),
          backgroundColor: rows.map(function (r) { return r.colour; }),
          borderWidth: 0, hoverOffset: 4
        }]
      },
      options: {
        responsive: true, maintainAspectRatio: false, cutout: "68%",
        animation: reduce ? false : { duration: 700 },
        plugins: { legend: { display: false } }
      }
    });

    var legend = document.getElementById("dxOverviewLegend");
    if (legend) {
      legend.innerHTML = rows.map(function (r) {
        var pct = ((r.value / total) * 100).toFixed(1);
        return '<li><i style="background:' + r.colour + '"></i>' + r.label +
               '<b>' + pct + "%</b></li>";
      }).join("");
    }
  }
})();
