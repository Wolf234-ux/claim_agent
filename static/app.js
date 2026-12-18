const daysAgo = (n) => new Date(Date.now() - n * 864e5).toISOString().slice(0, 10);
const SAMPLES = {
  "CLM-001": { claim_id: "CLM-001", policy_id: "POL-1001", claim_type: "hospitalization", incident_date: daysAgo(13), amount: 85000,
    documents: "discharge_summary, hospital_bills, id_proof",
    description: "Admitted to Apollo Hospital, Ahmedabad for 3 days with dengue fever. Discharged after 3 days. Requesting reimbursement of hospital bills." },
  "CLM-002": { claim_id: "CLM-002", policy_id: "POL-1002", claim_type: "theft", incident_date: "2026-12-01", amount: 290000,
    documents: "fir_copy",
    description: "My car was stolen from outside my house at night. FIR filed at the local police station the next morning." },
  "LATE": { claim_id: "CLM-004", policy_id: "POL-1001", claim_type: "hospitalization", incident_date: daysAgo(64), amount: 60000,
    documents: "discharge_summary, hospital_bills", description: "Hospital stay for 4 days. Forgot to file the claim earlier." },
  "CLM-003": { claim_id: "CLM-003", policy_id: "POL-1003", claim_type: "hospitalization", incident_date: "2026-09-05", amount: 40000,
    documents: "discharge_summary, hospital_bills", description: "Hospitalized for 2 days due to food poisoning." },
};

const form = document.getElementById("claimForm");
const keyInput = document.getElementById("apiKey");
try { keyInput.value = sessionStorage.getItem("claimKey") || ""; } catch (e) {}

document.querySelectorAll("[data-sample]").forEach((btn) =>
  btn.addEventListener("click", () => {
    const s = SAMPLES[btn.dataset.sample];
    for (const [k, v] of Object.entries(s)) form.elements[k].value = v;
  }));

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text; // textContent only: never inject HTML
  return e;
}

form.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = form.elements;
  const key = keyInput.value.trim();
  try { sessionStorage.setItem("claimKey", key); } catch (e) {}
  const body = {
    claim_id: f.claim_id.value.trim(),
    policy_id: f.policy_id.value.trim(),
    claim_type: f.claim_type.value,
    incident_date: f.incident_date.value,
    amount: Number(f.amount.value),
    documents: f.documents.value.split(",").map((d) => d.trim()).filter(Boolean),
    description: f.description.value,
  };
  const card = document.getElementById("resultCard");
  const out = document.getElementById("decision");
  const trace = document.getElementById("trace");
  card.classList.remove("hidden");
  out.replaceChildren(el("p", "muted", "Processing…"));
  trace.replaceChildren();
  document.getElementById("notice").textContent = "";

  try {
    const res = await fetch(`/claims?mode=${encodeURIComponent(f.mode.value)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-API-Key": key },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) {
      const msg = Array.isArray(data.detail)
        ? data.detail.map((d) => `${(d.loc || []).slice(-1)[0]}: ${d.msg}`).join("; ")
        : data.detail;
      out.replaceChildren(el("p", "error", msg || `Error ${res.status}`));
      return;
    }
    const d = data.decision;
    const badge = el("span", `badge ${d.decision.toLowerCase()}`, d.decision);
    const head = el("p", "big");
    head.append(badge, ` Payout: ₹${Number(d.payout).toLocaleString("en-IN")}`);
    out.replaceChildren(head, el("p", "", d.reason));
    if (d.guardrail_override) out.append(el("p", "warn", "A safety check overrode the AI's decision."));
    for (const t of data.trace) {
      const li = el("li");
      li.append(el("strong", "", t.tool), el("code", "", JSON.stringify(t.output)));
      trace.append(li);
    }
    document.getElementById("notice").textContent = data.notice || "";
  } catch (e) {
    out.replaceChildren(el("p", "error", "Could not reach the server."));
  }
});


// ---- PDF upload: read a claim form and pre-fill the form for review ----
const pdfInput = document.getElementById("pdfFile");
const pdfStatus = document.getElementById("pdfStatus");
const FIELD_LABELS = { claim_id: "Claim ID", policy_id: "Policy ID", claim_type: "Claim type",
                       incident_date: "Incident date", amount: "Amount" };

document.getElementById("readPdf").addEventListener("click", async () => {
  const file = pdfInput.files[0];
  pdfStatus.replaceChildren();
  form.querySelectorAll(".needs-check").forEach((e) => e.classList.remove("needs-check"));
  if (!file) { pdfStatus.append(el("p", "error", "Choose a PDF first.")); return; }
  if (file.size > 5 * 1024 * 1024) { pdfStatus.append(el("p", "error", "PDF is too large (max 5 MB).")); return; }
  const key = keyInput.value.trim();
  try { sessionStorage.setItem("claimKey", key); } catch (e) {}
  pdfStatus.append(el("p", "muted", "Reading PDF…"));
  const fd = new FormData();
  fd.append("file", file);
  try {
    const res = await fetch("/claims/extract", { method: "POST", headers: { "X-API-Key": key }, body: fd });
    const data = await res.json();
    pdfStatus.replaceChildren();
    if (!res.ok) { pdfStatus.append(el("p", "error", data.detail || `Error ${res.status}`)); return; }
    const f = data.fields;
    for (const k of ["claim_id", "policy_id", "claim_type", "incident_date", "amount", "description"]) {
      if (f[k] !== undefined) form.elements[k].value = f[k];
    }
    form.elements.documents.value = (f.documents || []).join(", ");
    pdfStatus.append(el("p", "ok", "Form filled from the PDF. Check the details, then click Process claim."));
    if (f.missing.length) {
      pdfStatus.append(el("p", "warn", "Not found in the PDF, please fill in: " + f.missing.map((m) => FIELD_LABELS[m]).join(", ")));
      f.missing.forEach((m) => form.elements[m].classList.add("needs-check"));
    }
    const det = el("details");
    det.append(el("summary", "", "Text read from the PDF"), el("pre", "pdftext", data.text_preview));
    pdfStatus.append(det);
    form.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (e) {
    pdfStatus.replaceChildren(el("p", "error", "Could not reach the server."));
  }
});
