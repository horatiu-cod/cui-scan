(() => {
  const $ = (id) => document.getElementById(id);

  let currentReport = null;
  let revenueChart = null;
  let altmanChart = null;
  let syncPollTimer = null;

  const fmtNum = (val) => {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
    return new Intl.NumberFormat("ro-RO", { maximumFractionDigits: 0 }).format(Number(val));
  };

  const esc = (str) =>
    String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");

  // Tabs
  document.querySelectorAll("#reportTabs .tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#reportTabs .tab").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      $(`tab-${btn.dataset.tab}`).classList.add("active");
    });
  });

  // Modals
  const openModal = (id) => $(id).classList.remove("hidden");
  const closeModal = (id) => $(id).classList.add("hidden");
  document.querySelectorAll("[data-close-modal]").forEach((el) => {
    el.addEventListener("click", () => closeModal(el.dataset.closeModal));
  });

  $("btnOpenSync").addEventListener("click", () => {
    refreshOnrcStatus();
    openModal("syncModal");
  });
  $("btnTriggerBpiImport").addEventListener("click", () => {
    refreshOnrcStatus();
    openModal("syncModal");
  });
  $("btnTriggerRestanteImport")?.addEventListener("click", () => {
    refreshOnrcStatus();
    openModal("syncModal");
    requestAnimationFrame(() => {
      const form = $("restanteUploadForm");
      if (form) {
        form.scrollIntoView({ behavior: "smooth", block: "center" });
        $("restanteFileInput")?.focus();
      }
    });
  });

  // Quick example chips
  document.querySelectorAll(".chip[data-cui]").forEach((chip) => {
    chip.addEventListener("click", () => {
      $("cuiInput").value = chip.dataset.cui;
      runScan(chip.dataset.cui);
    });
  });

  $("scanForm").addEventListener("submit", (e) => {
    e.preventDefault();
    runScan($("cuiInput").value.trim());
  });

  async function runScan(cui) {
    if (!cui) return;
    $("scanError").classList.add("hidden");
    $("reportRoot").classList.add("hidden");
    $("loadingState").classList.remove("hidden");

    try {
      const resp = await fetch(`/api/scan/${encodeURIComponent(cui)}`);
      const data = await resp.json();
      if (!resp.ok) {
        throw new Error(data.detail || `Eroare HTTP ${resp.status}`);
      }
      currentReport = data;
      renderReport(data);
      $("reportRoot").classList.remove("hidden");
    } catch (err) {
      $("scanError").textContent = err.message || "Eroare la scanarea CUI-ului.";
      $("scanError").classList.remove("hidden");
    } finally {
      $("loadingState").classList.add("hidden");
    }
  }

  function renderReport(r) {
    renderInsolvencyBanner(r.insolventa);
    renderHeader(r);
    renderAnaf(r.anaf);
    renderAnafRestante(r.restante_anaf);
    renderOnrc(r.onrc);
    renderFinancials(r.financiar);
    renderCases(r.dosare);
    renderInsolvencyTab(r.insolventa, r.onrc);
  }

  function renderInsolvencyBanner(ins) {
    const el = $("insolvencyBanner");
    let cls = "ok";
    if (ins.nivel_alerta === "critical") cls = "critical";
    else if (ins.nivel_alerta === "warning") cls = "warning";
    el.className = `alert-banner ${cls}`;
    const dosareHtml = ins.dosare_active?.length
      ? `<div class="mt-sm"><strong>Dosare active detectate:</strong> ${ins.dosare_active.map(esc).join(", ")}</div>`
      : "";
    el.innerHTML = `<h3>${esc(ins.titlu)}</h3><p>${esc(ins.mesaj)}</p>${dosareHtml}`;
  }

  function renderHeader(r) {
    const name = r.anaf.denumire || r.onrc.denumire || `CUI ${r.cui}`;
    $("compName").textContent = name;

    const chips = [
      `<span class="badge blue">CUI: ${esc(r.cui)}</span>`,
      r.anaf.nr_reg_com || r.onrc.cod_inmatriculare
        ? `<span class="badge">Reg. Com.: ${esc(r.anaf.nr_reg_com || r.onrc.cod_inmatriculare)}</span>`
        : "",
      r.onrc.euid
        ? `<span class="badge">EUID: ${esc(r.onrc.euid)}${r.onrc.euid_estimat ? " (derivat)" : ""}</span>`
        : "",
      r.anaf.cod_caen ? `<span class="badge">CAEN: ${esc(r.anaf.cod_caen)}</span>` : "",
      r.anaf.found
        ? r.anaf.este_inactiv
          ? `<span class="badge red">ANAF: INACTIV</span>`
          : `<span class="badge green">ANAF: ACTIV</span>`
        : `<span class="badge amber">ANAF: Negăsit</span>`,
      r.restante_anaf?.gasit
        ? `<span class="badge red">Datorii ANAF: ${fmtNum(r.restante_anaf.total_restante)} lei</span>`
        : "",
      r.onrc.stare_text
        ? `<span class="badge ${r.insolventa.are_procedura_activa ? "red" : ""}">ONRC: ${esc(r.onrc.stare_text)}</span>`
        : "",
      !r.cui_valid_checksum ? `<span class="badge amber">Atenție: cifră de control CUI atipică</span>` : "",
    ].filter(Boolean);
    $("compMeta").innerHTML = chips.join("");

    const alt = r.financiar.ultim_altman || {};
    $("altmanScoreValue").textContent = alt.z_prime !== null && alt.z_prime !== undefined ? alt.z_prime.toFixed(2) : "—";
    const zoneEl = $("altmanZoneLabel");
    zoneEl.textContent = alt.eticheta_risc || "Indisponibil";
    zoneEl.style.color =
      alt.zona_risc === "sigura" ? "#6ee7b7" : alt.zona_risc === "gri" ? "#fcd34d" : alt.zona_risc === "ridicata" ? "#fca5a5" : "#93a4c3";
  }

  function renderAnaf(a) {
    if (a.error && !a.found) {
      $("anafFlags").innerHTML = `<div class="info-box">${esc(a.error)}</div>`;
      $("anafDetails").innerHTML = "";
      $("anafAddresses").innerHTML = "";
      $("tvaPeriodsWrap").innerHTML = "";
      return;
    }

    const flags = [
      { label: "Stare activitate", val: a.este_inactiv ? "INACTIV" : "ACTIV", good: !a.este_inactiv },
      { label: "Plătitor TVA", val: a.platitor_tva ? "DA (Activ)" : "NU", good: a.platitor_tva },
      { label: "RO e-Factura", val: a.e_factura_inregistrat ? `DA (${a.data_inreg_e_factura || "înregistrat"})` : "Neînregistrat", good: a.e_factura_inregistrat },
      { label: "Split TVA", val: a.split_tva ? "ACTIV" : "Nu aplică", good: !a.split_tva },
      { label: "TVA la încasare", val: a.tva_la_incasare ? "DA" : "NU", good: true },
      { label: "Data interogării ANAF v9", val: a.data_interogare || "—", good: true },
    ];
    $("anafFlags").innerHTML = flags
      .map(
        (f) =>
          `<div class="flag-box"><div class="flabel">${esc(f.label)}</div><div class="fval" style="color:${
            f.good ? "#6ee7b7" : "#fca5a5"
          }">${esc(f.val)}</div></div>`
      )
      .join("");

    const kvs = [
      ["Stare înregistrare", a.stare_inregistrare],
      ["Dată înregistrare", a.data_inregistrare],
      ["Formă juridică", a.forma_juridica],
      ["Formă proprietate", a.forma_de_proprietate],
      ["Organ fiscal", a.organ_fiscal_competent],
      ["Telefon / IBAN", [a.telefon, a.iban].filter(Boolean).join(" / ") || "—"],
      ["Dată inactivare / reactivare", [a.data_inactivare, a.data_reactivare].filter(Boolean).join(" → ") || "—"],
      ["Dată radiere", a.data_radiere || "—"],
    ];
    $("anafDetails").innerHTML = kvs.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v || "—")}</dd>`).join("");

    const sediuStr = a.adresa || formatStructuredAddr(a.adresa_sediu_social, true);
    const domStr = formatStructuredAddr(a.adresa_domiciliu_fiscal, false);
    $("anafAddresses").innerHTML = `
      <div class="addr-item"><strong>Sediu Social (ANAF)</strong>${esc(sediuStr || "—")}</div>
      <div class="addr-item"><strong>Domiciliu Fiscal</strong>${esc(domStr || sediuStr || "—")}</div>
    `;

    if (!a.perioade_tva?.length) {
      $("tvaPeriodsWrap").innerHTML = `<p class="muted-text">Nu există perioade TVA înregistrate.</p>`;
    } else {
      $("tvaPeriodsWrap").innerHTML = `
        <div class="table-wrap">
          <table>
            <thead><tr><th>Început TVA</th><th>Sfârșit TVA</th><th>Anulare din oficiu</th><th>Mesaj</th></tr></thead>
            <tbody>
              ${a.perioade_tva
                .map(
                  (p) =>
                    `<tr><td>${esc(p.data_inceput || "—")}</td><td>${esc(p.data_sfarsit || "Activ")}</td><td>${esc(
                      p.data_anul_imp || "—"
                    )}</td><td>${esc(p.mesaj || "—")}</td></tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>`;
    }
  }

  function renderAnafRestante(rest) {
    const badge = $("anafRestanteBadge");
    const wrap = $("anafRestanteWrap");
    if (!rest || !rest.gasit) {
      badge.className = "badge";
      badge.textContent = "Neidentificat în lista locală";
      wrap.innerHTML = `<p class="muted-text">${esc(
        rest?.status_mesaj ||
          "Nu figurează în lista trimestrială ANAF importată local. Verificați pe anaf.ro/restante."
      )}</p>`;
      return;
    }

    badge.className = "badge red";
    badge.textContent = `RESTANȚE: ${fmtNum(rest.total_restante)} lei`;

    const rows = (rest.inregistrari || [])
      .map(
        (it) => `
        <tr>
          <td>${esc(it.data_publicare || "—")}</td>
          <td>${esc(it.categorie || "—")}</td>
          <td class="num">${fmtNum(it.buget_stat)}</td>
          <td class="num">${fmtNum(it.buget_asig_sociale)}</td>
          <td class="num">${fmtNum(it.buget_somaj)}</td>
          <td class="num">${fmtNum(it.buget_sanatate)}</td>
          <td class="num"><strong>${fmtNum(it.total_restante)}</strong></td>
        </tr>`
      )
      .join("");

    wrap.innerHTML = `
      <div class="info-box" style="border-color: rgba(239,68,68,0.45); color: #fecaca;">
        ${esc(rest.status_mesaj)}
      </div>
      <div class="table-wrap mt-sm">
        <table>
          <thead>
            <tr>
              <th>Data publicare</th>
              <th>Categorie</th>
              <th class="num">Buget de stat</th>
              <th class="num">Asig. sociale</th>
              <th class="num">Șomaj</th>
              <th class="num">Sănătate</th>
              <th class="num">Total (lei)</th>
            </tr>
          </thead>
          <tbody>${rows}</tbody>
        </table>
      </div>`;
  }

  function formatStructuredAddr(obj, prefixed) {
    if (!obj || !Object.keys(obj).length) return "";
    const p = prefixed ? "s" : "";
    const parts = [
      obj[`${p}denumire_Judet`],
      obj[`${p}denumire_Localitate`],
      obj[`${p}denumire_Strada`],
      obj[`${p}numar_Strada`] ? `Nr. ${obj[`${p}numar_Strada`]}` : "",
      obj[`${p}detalii_Adresa`],
    ].filter(Boolean);
    return parts.join(", ");
  }

  function renderOnrc(o) {
    const notice = $("onrcNotice");
    if (o.note) {
      notice.textContent = o.note;
      notice.classList.remove("hidden");
    } else {
      notice.classList.add("hidden");
    }

    const kvs = [
      ["Sursă ONRC", o.source],
      ["Snapshot ONRC", o.snapshot_date || "—"],
      ["Nr. înmatriculare", o.cod_inmatriculare || "—"],
      ["EUID European", `${o.euid || "—"}${o.euid_estimat ? " (derivat din Nr. Reg. Com.)" : ""}`],
      ["Dată înmatriculare", o.data_inmatriculare || "—"],
      ["Formă juridică", o.forma_juridica || "—"],
      ["Stare înregistrare ONRC", o.stare_text ? `${o.stare_text} (cod ${o.stare_cod})` : "—"],
      ["Adresă ONRC", o.adresa_curenta || "—"],
      ["Website", o.web || "—"],
    ];
    $("onrcDetails").innerHTML = kvs.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("");

    // Istoric sedii
    if (!o.istoric_sedii?.length) {
      $("seatHistoryTimeline").innerHTML = `<p class="muted-text">Nu există înregistrări istorice de sediu disponibile încă.</p>`;
    } else {
      $("seatHistoryTimeline").innerHTML = o.istoric_sedii
        .map(
          (s) => `
          <div class="timeline-item">
            <div class="tdate">${esc(s.first_seen || "—")} → ${esc(s.last_seen || "prezent")} · ${esc(s.sursa)}</div>
            <div class="taddr">${esc(s.adresa)}</div>
          </div>`
        )
        .join("");
    }

    // Reprezentanti & alte firme
    $("repCountBadge").textContent = `${o.reprezentanti?.length || 0} reprezentanți`;
    if (!o.reprezentanti?.length) {
      $("representativesWrap").innerHTML = `<p class="muted-text">Sincronizați baza ONRC Open Data (butonul „Sincronizare ONRC / BPI”) pentru a încărca administratorii, împuterniciții și firmele asociate.</p>`;
      return;
    }

    $("representativesWrap").innerHTML = o.reprezentanti
      .map((rep) => {
        const metaParts = [
          rep.calitate,
          rep.data_nastere ? `n. ${rep.data_nastere}` : "",
          [rep.localitate, rep.judet, rep.tara].filter(Boolean).join(", "),
        ].filter(Boolean);

        const relatedRows = (rep.alte_firme || [])
          .map(
            (rel) => `
            <tr>
              <td>${rel.cui ? `<button class="btn btn-secondary btn-sm" onclick="window.__scanRelated('${esc(rel.cui)}')">${esc(rel.cui)}</button>` : "—"}</td>
              <td>${esc(rel.denumire)}</td>
              <td>${esc(rel.cod_inmatriculare)}</td>
              <td>${esc(rel.calitate || "—")}</td>
              <td><span class="badge ${rel.este_insolventa_sau_radiata ? "red" : "green"}">${esc(rel.stare_text || "Necunoscută")}</span></td>
            </tr>`
          )
          .join("");

        return `
          <div class="rep-card">
            <div class="rep-head">
              <div>
                <strong>${esc(rep.nume)}</strong>
                <div class="footnote">${esc(metaParts.join(" · "))}</div>
              </div>
              <span class="badge ${rep.alte_firme_count > 0 ? "blue" : ""}">
                Apare în ${rep.alte_firme_count} alte firme
              </span>
            </div>
            ${
              rep.alte_firme?.length
                ? `<div class="rep-related table-wrap">
                    <table>
                      <thead><tr><th>CUI</th><th>Denumire firmă</th><th>Nr. Reg. Com.</th><th>Calitate</th><th>Stare ONRC</th></tr></thead>
                      <tbody>${relatedRows}</tbody>
                    </table>
                  </div>`
                : ""
            }
          </div>`;
      })
      .join("");
  }

  window.__scanRelated = (cui) => {
    $("cuiInput").value = cui;
    runScan(cui);
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  function renderFinancials(fin) {
    const hist = fin.istoric || [];
    $("altmanMethodNote").textContent = fin.note_metodologice || "";

    if (revenueChart) revenueChart.destroy();
    if (altmanChart) altmanChart.destroy();

    if (!hist.length) {
      $("altmanBreakdown").innerHTML = `<p class="muted-text">Nu există bilanțuri publice ANAF disponibile pentru acest CUI.</p>`;
      $("financialTableWrap").innerHTML = "";
      return;
    }

    const labels = hist.map((y) => String(y.an));

    revenueChart = new Chart($("chartRevenue"), {
      type: "bar",
      data: {
        labels,
        datasets: [
          {
            label: "Cifră de afaceri (RON)",
            data: hist.map((y) => y.cifra_afaceri),
            backgroundColor: "rgba(59, 130, 246, 0.72)",
            borderRadius: 6,
          },
          {
            label: "Datorii totale (RON)",
            data: hist.map((y) => y.datorii),
            backgroundColor: "rgba(245, 158, 11, 0.6)",
            borderRadius: 6,
          },
          {
            label: "Profit net (RON)",
            data: hist.map((y) => y.profit_net),
            type: "line",
            borderColor: "#10b981",
            backgroundColor: "#10b981",
            tension: 0.25,
            borderWidth: 2.5,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { labels: { color: "#e8eef9" } } },
        scales: {
          x: { ticks: { color: "#93a4c3" }, grid: { color: "rgba(255,255,255,0.05)" } },
          y: { ticks: { color: "#93a4c3" }, grid: { color: "rgba(255,255,255,0.06)" } },
        },
      },
    });

    altmanChart = new Chart($("chartAltman"), {
      type: "line",
      data: {
        labels,
        datasets: [
          {
            label: "Scor Altman Z’",
            data: hist.map((y) => y.altman?.z_prime ?? null),
            borderColor: "#38bdf8",
            backgroundColor: "rgba(56, 189, 248, 0.2)",
            yAxisID: "y",
            tension: 0.25,
            borderWidth: 2.5,
          },
          {
            label: "Prag Siguranță (2.90)",
            data: hist.map(() => 2.9),
            borderColor: "rgba(16, 185, 129, 0.6)",
            borderDash: [5, 5],
            pointRadius: 0,
            yAxisID: "y",
          },
          {
            label: "Prag Risc (1.23)",
            data: hist.map(() => 1.23),
            borderColor: "rgba(239, 68, 68, 0.65)",
            borderDash: [5, 5],
            pointRadius: 0,
            yAxisID: "y",
          },
          {
            label: "Salariați (nr.)",
            data: hist.map((y) => y.salariati),
            type: "bar",
            backgroundColor: "rgba(148, 163, 184, 0.28)",
            yAxisID: "y1",
            borderRadius: 4,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { labels: { color: "#e8eef9" } } },
        scales: {
          x: { ticks: { color: "#93a4c3" }, grid: { color: "rgba(255,255,255,0.05)" } },
          y: { position: "left", ticks: { color: "#93a4c3" }, grid: { color: "rgba(255,255,255,0.06)" } },
          y1: { position: "right", ticks: { color: "#93a4c3" }, grid: { drawOnChartArea: false } },
        },
      },
    });

    const latest = hist[hist.length - 1];
    const alt = latest.altman || {};
    const compCards = [
      ["X1 (Capital lucru / Active)", alt.x1_working_capital_to_assets, "pondere 0.717"],
      ["X2 (Rezerve & profit / Active)", alt.x2_retained_earnings_to_assets, "pondere 0.847"],
      ["X3 (EBIT / Active)", alt.x3_ebit_to_assets, "pondere 3.107"],
      ["X4 (Capital propriu / Datorii)", alt.x4_equity_to_liabilities, "pondere 0.420"],
      ["X5 (Cifră afaceri / Active)", alt.x5_sales_to_assets, "pondere 0.998"],
      [`Z’ (${latest.an})`, alt.z_prime, alt.eticheta_risc],
      [`Z’’ (referință)`, alt.z_double_prime, "model fără rotație active"],
    ];
    $("altmanBreakdown").innerHTML = compCards
      .map(
        ([k, v, sub]) => `
        <div class="altman-card">
          <div class="k">${esc(k)}</div>
          <div class="v">${v !== null && v !== undefined ? Number(v).toFixed(3) : "—"}</div>
          <div class="footnote">${esc(sub)}</div>
        </div>`
      )
      .join("");

    $("financialTableWrap").innerHTML = `
      <table>
        <thead>
          <tr>
            <th>An</th>
            <th class="num">Cifră de afaceri</th>
            <th class="num">Profit net</th>
            <th class="num">Marjă %</th>
            <th class="num">Salariați</th>
            <th class="num">Active totale</th>
            <th class="num">Capitaluri proprii</th>
            <th class="num">Datorii</th>
            <th class="num">Altman Z’</th>
          </tr>
        </thead>
        <tbody>
          ${[...hist]
            .reverse()
            .map(
              (y) => `
              <tr>
                <td><strong>${y.an}</strong></td>
                <td class="num">${fmtNum(y.cifra_afaceri)}</td>
                <td class="num" style="color:${y.profit_net >= 0 ? "#6ee7b7" : "#fca5a5"}">${fmtNum(y.profit_net)}</td>
                <td class="num">${y.marja_profit_pct !== null && y.marja_profit_pct !== undefined ? `${y.marja_profit_pct}%` : "—"}</td>
                <td class="num">${fmtNum(y.salariati)}</td>
                <td class="num">${fmtNum(y.active_totale)}</td>
                <td class="num">${fmtNum(y.capitaluri_proprii)}</td>
                <td class="num">${fmtNum(y.datorii)}</td>
                <td class="num"><strong>${y.altman?.z_prime !== null && y.altman?.z_prime !== undefined ? y.altman.z_prime.toFixed(2) : "—"}</strong></td>
              </tr>`
            )
            .join("")}
        </tbody>
      </table>`;
  }

  function renderCases(dosare) {
    $("casesCountBadge").textContent = `${dosare.total} dosare`;
    const noteEl = $("casesNote");
    if (dosare.error) {
      noteEl.textContent = dosare.error;
      noteEl.classList.remove("hidden");
    } else if (dosare.limita_ecris_atinsa) {
      noteEl.textContent = "ECRIS returnează maximum 1.000 de dosare per interogare. Folosiți filtrele de mai jos.";
      noteEl.classList.remove("hidden");
    } else {
      noteEl.classList.add("hidden");
    }

    const cats = [...new Set((dosare.dosare || []).map((d) => d.categorie_caz).filter(Boolean))].sort();
    const roles = [...new Set((dosare.dosare || []).map((d) => d.calitate_firma).filter(Boolean))].sort();
    $("caseFilterCategory").innerHTML = `<option value="">Toate categoriile</option>${cats.map((c) => `<option value="${esc(c)}">${esc(c)}</option>`).join("")}`;
    $("caseFilterRole").innerHTML = `<option value="">Toate calitățile</option>${roles.map((r) => `<option value="${esc(r)}">${esc(r)}</option>`).join("")}`;

    drawCasesTable();
  }

  function drawCasesTable() {
    if (!currentReport) return;
    const list = currentReport.dosare?.dosare || [];
    const q = $("caseFilterText").value.trim().toLowerCase();
    const cat = $("caseFilterCategory").value;
    const role = $("caseFilterRole").value;

    const filtered = list.filter((d) => {
      if (cat && d.categorie_caz !== cat) return false;
      if (role && d.calitate_firma !== role) return false;
      if (q) {
        const hay = `${d.numar} ${d.institutie} ${d.obiect} ${d.calitate_firma}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    if (!filtered.length) {
      $("casesTableWrap").innerHTML = `<p class="muted-text">Nu au fost găsite dosare conform filtrelor selectate.</p>`;
      return;
    }

    $("casesTableWrap").innerHTML = `
      <table>
        <thead>
          <tr>
            <th>Nr. Dosar</th>
            <th>Instanță</th>
            <th>Categorie</th>
            <th>Calitate firmă</th>
            <th>Obiect</th>
            <th>Ultima modificare</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          ${filtered
            .slice(0, 200)
            .map((d, idx) => {
              const badgeCls = d.rol_insolventa_debitor ? "red" : d.este_dosar_insolventa ? "amber" : "";
              return `
              <tr>
                <td><strong>${esc(d.numar)}</strong></td>
                <td>${esc(d.institutie)}</td>
                <td><span class="badge ${badgeCls}">${esc(d.categorie_caz || "—")}</span></td>
                <td>${esc(d.calitate_firma || "—")}</td>
                <td>${esc(d.obiect || "—")}</td>
                <td>${esc(d.data_modificare || d.data || "—")}</td>
                <td><button class="btn btn-secondary btn-sm" onclick="window.__openCase(${idx}, '${esc(d.numar)}')">Detalii</button></td>
              </tr>`;
            })
            .join("")}
        </tbody>
      </table>`;
  }

  ["caseFilterText", "caseFilterCategory", "caseFilterRole"].forEach((id) => {
    $(id).addEventListener("input", drawCasesTable);
    $(id).addEventListener("change", drawCasesTable);
  });

  window.__openCase = (_idx, numar) => {
    const d = (currentReport?.dosare?.dosare || []).find((item) => item.numar === numar);
    if (!d) return;
    $("caseModalTitle").textContent = `Dosar ${d.numar} — ${d.institutie}`;
    const partiHtml = (d.parti || [])
      .map((p) => `<li><strong>${esc(p.calitate || "Parte")}:</strong> ${esc(p.nume)}</li>`)
      .join("");
    const sedinteHtml = (d.sedinte || [])
      .slice(0, 15)
      .map(
        (s) => `
        <div class="addr-item">
          <strong>${esc(s.data || "—")} ${esc(s.ora)} · Complet ${esc(s.complet || "—")} · ${esc(s.solutie || "Fără soluție")}</strong>
          <div>${esc(s.solutie_sumar || "")}</div>
        </div>`
      )
      .join("");
    $("caseModalBody").innerHTML = `
      <dl class="kv-list">
        <dt>Instanță / Secție</dt><dd>${esc(d.institutie)} — ${esc(d.departament || "—")}</dd>
        <dt>Categorie / Stadiu</dt><dd>${esc(d.categorie_caz)} / ${esc(d.stadiu_procesual)}</dd>
        <dt>Obiect</dt><dd>${esc(d.obiect || "—")}</dd>
        <dt>Calitate firmă</dt><dd>${esc(d.calitate_firma || "—")}</dd>
      </dl>
      <h4 class="mt-md">Părți (${d.parti?.length || 0})</h4>
      <ul>${partiHtml || "<li>—</li>"}</ul>
      <h4 class="mt-md">Ședințe și soluții recente</h4>
      <div class="address-stack">${sedinteHtml || '<p class="muted-text">Nu există ședințe.</p>'}</div>
    `;
    openModal("caseModal");
  };

  function renderInsolvencyTab(ins, onrc) {
    const activeHtml = ins.dosare_detalii?.length
      ? ins.dosare_detalii
          .map(
            (d) => `
            <div class="addr-item" style="border-color: rgba(239,68,68,0.5);">
              <strong>Dosar ${esc(d.numar)} · ${esc(d.institutie)}</strong>
              <div>Calitate: <b>${esc(d.calitate_firma)}</b> · Stare: ${d.pare_activa ? "Activă" : "Posibil închisă"}</div>
              <div class="footnote mt-sm">${esc(d.obiect)}</div>
            </div>`
          )
          .join("")
      : `<p class="muted-text">Niciun dosar de insolvență/faliment ca debitor în ECRIS.</p>`;

    $("insolvencyDetailsWrap").innerHTML = `
      <div class="flag-grid">
        <div class="flag-box"><div class="flabel">Procedură activă</div><div class="fval">${ins.are_procedura_activa ? "DA — ALERTĂ" : "NU"}</div></div>
        <div class="flag-box"><div class="flabel">Creditor în alte insolvențe</div><div class="fval">${ins.creditor_in_dosare_insolventa} dosare</div></div>
      </div>
      ${onrc.stare_text ? `<p class="footnote">Stare oficială ONRC: <strong>${esc(onrc.stare_text)}</strong></p>` : ""}
      ${activeHtml}
    `;

    const bpiHtml = ins.notificari_bpi?.length
      ? ins.notificari_bpi
          .map(
            (b) => `
            <div class="addr-item">
              <strong>BPI ${esc(b.numar_buletin || "—")} (${esc(b.data_buletin || "—")}) · Dosar ${esc(b.numar_dosar || "—")}</strong>
              <div>${esc(b.tip_act)} — ${esc(b.instanta)}</div>
            </div>`
          )
          .join("")
      : `<p class="muted-text">${esc(ins.bpi_portal_status)}</p>`;
    $("bpiWrap").innerHTML = `<div class="address-stack">${bpiHtml}</div>`;
  }

  // ONRC sync & BPI upload
  async function refreshOnrcStatus() {
    try {
      const resp = await fetch("/api/onrc/status");
      const st = await resp.json();
      const pill = $("onrcPill");
      if (st.sync_running) {
        pill.className = "status-pill warn";
        $("onrcPillText").textContent = `ONRC: sincronizare ${Math.round(st.sync_progress_pct)}%`;
      } else if (st.indexed) {
        pill.className = "status-pill ok";
        $("onrcPillText").textContent = `ONRC indexat (${fmtNum(st.firms_count)} firme · ${st.latest_snapshot_date})`;
      } else {
        pill.className = "status-pill warn";
        $("onrcPillText").textContent = "ONRC: neindexat";
      }

      $("syncStatusBox").innerHTML = `
        <div><strong>Stare bază locală:</strong> ${st.indexed ? `Indexată (${fmtNum(st.firms_count)} firme, ${fmtNum(st.representatives_count)} reprezentanți)` : "Neindexată încă"}</div>
        <div><strong>Ultimul snapshot:</strong> ${esc(st.dataset_name || "—")} (${esc(st.latest_snapshot_date || "—")})</div>
        <div><strong>Istoric sedii:</strong> ${fmtNum(st.seat_history_count)} · <strong>Notificări BPI:</strong> ${fmtNum(st.bpi_notices_count)} · <strong>Datorii ANAF:</strong> ${fmtNum(st.anaf_restante_count)}</div>
      `;

      if (st.sync_running || st.sync_stage === "done" || st.sync_error) {
        $("syncProgressWrap").classList.remove("hidden");
        $("syncProgressFill").style.width = `${st.sync_progress_pct || 0}%`;
        $("syncProgressText").textContent = st.sync_error || st.sync_detail || "";
      }

      if (st.sync_running && !syncPollTimer) {
        syncPollTimer = setInterval(refreshOnrcStatus, 2500);
      } else if (!st.sync_running && syncPollTimer) {
        clearInterval(syncPollTimer);
        syncPollTimer = null;
      }
    } catch {
      // ignore transient poll error
    }
  }

  $("btnStartOnrcSync").addEventListener("click", async () => {
    await fetch("/api/onrc/sync", { method: "POST" });
    refreshOnrcStatus();
  });

  $("bpiUploadForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const file = $("bpiFileInput").files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    $("bpiUploadResult").textContent = "Se procesează fișierul BPI...";
    const resp = await fetch("/api/bpi/import", { method: "POST", body: fd });
    const data = await resp.json();
    if (!resp.ok) {
      $("bpiUploadResult").textContent = `Eroare: ${data.detail || resp.status}`;
    } else {
      $("bpiUploadResult").textContent = `Importate ${data.imported} notificări BPI din ${data.filename}.`;
      refreshOnrcStatus();
      if (currentReport) runScan(currentReport.cui);
    }
  });

  $("restanteUploadForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const file = $("restanteFileInput").files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    $("restanteUploadResult").textContent = "Se procesează lista de datorii ANAF...";
    const resp = await fetch("/api/anaf/restante/import", { method: "POST", body: fd });
    const data = await resp.json();
    if (!resp.ok) {
      $("restanteUploadResult").textContent = `Eroare: ${data.detail || resp.status}`;
    } else {
      $("restanteUploadResult").textContent = `Importate ${data.imported} înregistrări ANAF restanțe din ${data.filename}.`;
      refreshOnrcStatus();
      if (currentReport) runScan(currentReport.cui);
    }
  });

  refreshOnrcStatus();
})();
