# syntax=docker/dockerfile:1
FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DATA_DIR=/data OMP_THREAD_LIMIT=1
WORKDIR /app
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng fonts-dejavu-core ca-certificates tzdata \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 10001 --no-create-home --home-dir /data desk && mkdir -p /data
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY bot.py appeal.py storage.py tracking.py documents.py start.py ./
# The two /helper assets are included inline so GitHub uploads can omit subfolders.
COPY <<"APPEALDESK_MANIFEST" /app/browser/manifest.json
{
  "manifest_version": 3,
  "name": "Appeal Desk for GAC",
  "version": "1.0.0",
  "description": "Load a local case, fill matching fields and attach two PDFs on the Indian GAC form.",
  "content_scripts": [
    {
      "matches": ["https://gac.gov.in/*", "https://www.gac.gov.in/*"],
      "js": ["AppealDesk.user.js"],
      "run_at": "document_idle",
      "all_frames": false
    }
  ]
}
APPEALDESK_MANIFEST
COPY <<"APPEALDESK_SCRIPT" /app/browser/AppealDesk.user.js
// ==UserScript==
// @name         Appeal Desk for GAC
// @namespace    local.appeal.desk
// @version      1.0.0
// @description  Import one local case on the GAC appeal form. No server connection.
// @match        https://gac.gov.in/*
// @match        https://www.gac.gov.in/*
// @grant        none
// @run-at       document-idle
// @noframes
// ==/UserScript==
(() => {
  "use strict";
  if (
    !["https://gac.gov.in", "https://www.gac.gov.in"].includes(
      location.origin,
    ) ||
    window.self !== window.top ||
    document.getElementById("appeal-desk-local")
  )
    return;
  const root = document.createElement("aside");
  root.id = "appeal-desk-local";
  document.body.append(root);
  const ui = root.attachShadow({ mode: "closed" });
  ui.innerHTML = [
    "<style>",
    ":host{all:initial;position:fixed;z-index:2147483646;right:14px;bottom:max(18px,env(safe-area-inset-bottom));font:14px/1.45 system-ui,sans-serif;color:#152b3c;letter-spacing:0;direction:ltr}",
    "*{box-sizing:border-box} [hidden]{display:none!important}",
    "section{background:#fff;width:min(375px,calc(100vw - 28px));max-height:76vh;max-height:76dvh;overflow:auto;border:1px solid #d2e0e1;border-radius:18px;box-shadow:0 9px 36px #19344636}",
    "header{background:#0e3340;color:white;display:flex;align-items:center;justify-content:space-between;padding:16px 17px}",
    "header b{font-size:17px}small{display:block;color:#496370;font-size:12px}header small{color:#a4e8d8;letter-spacing:1.3px;font-weight:650;font-size:10px}main{padding:16px}",
    "p{margin:0 0 12px;white-space:pre-wrap;overflow-wrap:anywhere}button,.button{font:600 13px system-ui;display:inline-block;color:#073c3b;background:#e5f4f2;border:0;border-radius:9px;padding:11px 13px;cursor:pointer;text-align:center;min-height:40px}",
    "#launch{font-size:15px;background:#103a46;color:white;border-radius:26px;box-shadow:0 3px 15px #273e5152;padding:13px 18px}#hide{background:#ffffff24;color:white}",
    "#load,#fill{width:100%;color:white;background:#07675e;font-size:14px}button:disabled{opacity:.55}#clear{width:100%;background:white;color:#9c3535}",
    "summary{cursor:pointer;padding:10px 0;font-weight:600}details{border-bottom:1px solid #dfebec;padding-bottom:4px}details p{font-size:13px}.line{display:flex;gap:7px;margin:8px 0}.line button{flex:1}#msg{font-size:13px;margin:10px 0;color:#224a59;white-space:pre-wrap;overflow-wrap:anywhere}#who{font-size:19px;font-weight:750;overflow-wrap:anywhere}",
    "</style>",
    '<button type="button" id="launch">Appeal Desk</button>',
    '<section hidden><header><div><small>GAC INDIA</small><b>Appeal Desk</b></div><button type="button" id="hide">Hide</button></header><main>',
    '<div id="ready"><p>Open your appeal form and select Instagram. Import the case file you received in Telegram.</p>',
    '<input id="file" type="file" accept=".json,application/json" hidden><button type="button" id="load">Choose GAC.json</button></div>',
    '<div id="case" hidden><div id="who"></div><p id="meta"></p><div id="fields"></div>',
    '<p style="margin:12px 0">Check the account and dates first. Attaching a file may upload it to GAC immediately.</p>',
    '<button type="button" id="fill">Fill and attach both PDFs</button>',
    '<div class="line"><button type="button" id="get1">Save complaint</button><button type="button" id="get2">Save statement</button></div></div>',
    '<p id="msg" role="status"></p><small>Review the portal’s upload confirmations. Sign-in, OTP, declarations and submission stay with you.</small>',
    '<button type="button" id="clear" hidden>Clear local case</button></main></section>',
  ].join("");
  const $ = (s) => ui.querySelector(s);
  const toggle = (on) => {
    $("section").hidden = !on;
    $("#launch").hidden = on;
  };
  const status = (s) => {
    $("#msg").textContent = s;
  };
  $("#launch").onclick = () => toggle(true);
  $("#hide").onclick = () => toggle(false);
  $("#load").onclick = () => $("#file").click();
  let packet = null;
  let pdfs = [];
  let attached = new WeakSet();
  const titles = {
    ticket: "Ticket number",
    complaint: "Complaint date",
    reply: "Reply date",
    contact: "Officer contact",
    subject: "Subject",
    brief: "Brief of complaint",
    why: "Grounds for appeal",
    relief: "Relief requested",
    proof: "Complaint PDF",
    extra: "Statement PDF",
  };
  const rules = {
    ticket:
      /ticket.*(?:docket|number|no\b)|docket\s*(?:number|no\b)|complaint\s*(?:reference|number|no\b|id\b)/,
    complaint:
      /date.*(?:complaint|grievance).*(?:registered|made|filed)|(?:complaint|registration|grievance)\s*date|date of complaint/,
    reply:
      /date.*(?:decision|response|reply|disposal)|(?:decision|response|reply|disposal)\s*date/,
    contact:
      /contact details.*(?:grievance officer|intermediary)|other than email|officer contact/,
    subject: /subject|keyword.*(?:tag|specific)/,
    brief: /brief.*complaint|complaint brief|brief.*grievance/,
    why: /justification|grounds? (?:for|of) appeal|appeal grounds?/,
    relief: /relief|remedy sought|prayer|outcome sought|request.*committee/,
    proof:
      /copy of.*(?:complaint|grievance)|complaint.*(?:document|file|attachment)|complaint.*(?:4 mb|4mb)|(?:file|upload).*complaint|complaintcopy/,
    extra:
      /any other relevant|(?:other|additional|supporting).*(?:information|document|file|attachment)|(?:file|upload).*other|otherinfo/,
  };
  function unpack(s) {
    const b = atob(s);
    if (!b.startsWith("%PDF-") || !b.slice(-128).includes("%%EOF"))
      throw Error("bad PDF");
    return Uint8Array.from(b, (c) => c.charCodeAt(0));
  }
  function read(p) {
    if (
      p?.format !== "appeal-desk-1" ||
      typeof p.user !== "string" ||
      !/^[a-z0-9._]{1,30}$/.test(p.user) ||
      !Array.isArray(p.files) ||
      p.files.length !== 2 ||
      !p.fields ||
      p.fields.platform !== "Instagram"
    )
      throw Error("wrong file");
    for (const k of [
      "ticket",
      "complaint",
      "subject",
      "brief",
      "why",
      "relief",
    ]) {
      if (
        typeof p.fields[k] !== "string" ||
        !p.fields[k].trim() ||
        p.fields[k].length > 3600
      )
        throw Error("missing fields");
    }
    if (
      !p.fields.subject.includes("@" + p.user) ||
      !p.fields.brief.includes("@" + p.user) ||
      p.fields.subject.length > 100 ||
      p.fields.brief.length > 1000 ||
      p.fields.why.trim().split(/\s+/).length > 250
    )
      throw Error("field limits");
    const files = p.files.map((s, i) => {
      const b = unpack(s);
      if (b.length > (i ? 1000000 : 4000000)) throw Error("size");
      return new File([b], i ? "Statement.pdf" : "Complaint.pdf", {
        type: "application/pdf",
      });
    });
    return files;
  }
  function download(i) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(pdfs[i]);
    a.download = pdfs[i].name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 30000);
  }
  $("#get1").onclick = () => download(0);
  $("#get2").onclick = () => download(1);
  $("#clear").onclick = () => {
    packet = null;
    pdfs = [];
    attached = new WeakSet();
    $("#fields").replaceChildren();
    $("#who").textContent = "";
    $("#meta").textContent = "";
    $("#case").hidden = $("#clear").hidden = true;
    $("#ready").hidden = false;
    status(
      "Cleared this panel. Verify any fields and documents already added on GAC.",
    );
  };
  $("#file").onchange = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    e.target.value = "";
    try {
      if (file.size > 7000000) throw Error("too large");
      const p = JSON.parse(await file.text());
      pdfs = read(p);
      packet = p;
      $("#who").textContent = "@" + p.user;
      $("#meta").textContent = p.fields.ticket;
      $("#ready").hidden = true;
      $("#case").hidden = $("#clear").hidden = false;
      $("#fields").replaceChildren();
      for (const [key, title] of Object.entries(titles)) {
        const txt = p.fields[key];
        if (typeof txt !== "string" || key === "proof" || key === "extra")
          continue;
        const item = document.createElement("details"),
          name = document.createElement("summary"),
          para = document.createElement("p"),
          button = document.createElement("button");
        name.textContent = title;
        para.textContent = txt;
        button.textContent = "Copy";
        button.type = "button";
        button.onclick = async () => {
          try {
            await navigator.clipboard.writeText(txt);
            button.textContent = "Copied";
          } catch {
            status("Select the displayed text and copy it manually.");
          }
        };
        item.append(name, para, button);
        $("#fields").append(item);
      }
      status("Loaded on this device. Check that this is the correct case.");
    } catch {
      status("Choose a valid GAC.json file made by Appeal Desk.");
    }
  };
  function words(s) {
    return String(s || "")
      .replace(/([a-z])([A-Z])/g, "$1 $2")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, " ")
      .trim();
  }
  function describe(el) {
    const result = [...(el.labels || [])].map((x) => x.innerText);
    result.push(el.getAttribute("aria-label"), el.placeholder, el.id, el.name);
    const by = el.getAttribute("aria-labelledby");
    if (by) result.push(document.getElementById(by)?.innerText);
    let item = el;
    for (let j = 0; j < 4 && item; j++, item = item.parentElement) {
      const prev = item.previousElementSibling;
      if (
        prev &&
        !prev.querySelector("input,textarea,select") &&
        prev.tagName !== "SCRIPT"
      )
        result.push((prev.innerText || "").slice(-435));
      const parent = item.parentElement;
      if (
        parent &&
        parent.querySelectorAll("input:not([type=hidden]),textarea,select")
          .length === 1
      ) {
        result.push((parent.innerText || "").slice(0, 510));
      }
    }
    return result.filter(Boolean).map(words).filter(Boolean);
  }
  function kind(el) {
    if (el.disabled || el.readOnly || el.closest("[inert]")) return null;
    const upload = el.type === "file";
    if (
      !upload &&
      (!["text", "search", "textarea", "date", "tel", "number"].includes(
        el.type,
      ) ||
        !el.getClientRects().length)
    )
      return null;
    const hints = describe(el);
    const personal =
      /(?:\botp\b|captcha|password|mobile|verification code|signature|appellant name|pan number|aadhaar)/;
    if (!upload && hints.slice(0, 4).some((s) => personal.test(s))) return null;
    for (const hint of hints) {
      const matches = Object.keys(rules).filter(
        (key) =>
          upload === ["proof", "extra"].includes(key) && rules[key].test(hint),
      );
      if (matches.length === 1) return matches[0];
      if (matches.length > 1) return null;
    }
    return null;
  }
  function scan() {
    const fields = {};
    for (const el of document.querySelectorAll("input,textarea")) {
      const k = kind(el);
      if (k) (fields[k] ||= []).push(el);
    }
    return fields;
  }
  const one = (f, k) => (f[k]?.length === 1 ? f[k][0] : null);
  function dateFor(el, v) {
    const d = v.split("-");
    if (el.type === "date" || /yyyy.mm.dd/i.test(el.placeholder)) return v;
    return d.reverse().join(/dd-mm/i.test(el.placeholder) ? "-" : "/");
  }
  function put(el, key, txt) {
    if (["complaint", "reply"].includes(key)) txt = dateFor(el, txt);
    if (el.value.trim()) return el.value.trim() === txt;
    if (el.maxLength >= 0 && txt.length > el.maxLength) return false;
    const proto =
      el instanceof HTMLTextAreaElement
        ? HTMLTextAreaElement.prototype
        : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, "value").set.call(el, txt);
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    return el.value.trim() === txt;
  }
  function attach(el, file) {
    if (!el || el.files.length || attached.has(el)) return false;
    const dt = new DataTransfer();
    dt.items.add(file);
    el.files = dt.files;
    if (el.files.length !== 1) return false;
    attached.add(el);
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  }
  $("#fill").onclick = async () => {
    if (!packet) return;
    const f = scan();
    const keys = Object.keys(titles).filter(
      (k) => k !== "proof" && k !== "extra" && packet.fields[k],
    );
    if (
      !one(f, "subject") &&
      !one(f, "brief") &&
      !one(f, "why") &&
      !one(f, "ticket") &&
      !one(f, "proof")
    ) {
      status("Open the English GAC appeal form first. No changes were made.");
      return;
    }
    const mismatch = keys.some((k) => {
      const el = one(f, k);
      if (!el || !el.value.trim()) return false;
      let value = packet.fields[k];
      if (["complaint", "reply"].includes(k)) value = dateFor(el, value);
      return el.value.trim() !== value;
    });
    if (mismatch) {
      status(
        "A field already contains different information. Check the existing case before attaching files.",
      );
      return;
    }
    const selected = [...document.querySelectorAll("select")].find(
      (el) =>
        !el.disabled &&
        el.getClientRects().length &&
        [...el.options].some((o) => words(o.textContent) === "instagram"),
    );
    if (
      selected &&
      words(selected.selectedOptions[0]?.textContent) !== "instagram"
    ) {
      status("Choose Instagram in the intermediary list, then try again.");
      return;
    }
    $("#fill").disabled = $("#clear").disabled = true;
    let count = 0;
    const added = [],
      manual = [];
    try {
      for (const k of keys) {
        const el = one(f, k);
        if (el && put(el, k, packet.fields[k])) count++;
        else manual.push(titles[k]);
      }
      await new Promise((r) => setTimeout(r, 180));
      for (const [i, k] of ["proof", "extra"].entries()) {
        const el = one(scan(), k);
        if (el && attach(el, pdfs[i])) added.push(titles[k]);
        else manual.push(titles[k]);
        if (i === 0 && added.length)
          await new Promise((r) => setTimeout(r, 850));
      }
      status(
        [
          count + " text fields matched.",
          added.length
            ? "Selected in the form • " + added.join(", ")
            : "No new files selected.",
          manual.length ? "Check manually • " + manual.join(", ") : "",
          "Verify both filenames on GAC before submitting.",
        ]
          .filter(Boolean)
          .join("\n"),
      );
    } catch {
      status(
        "Review each field and upload. For any missing items, copy the text or save the PDFs above.",
      );
    } finally {
      $("#fill").disabled = $("#clear").disabled = false;
    }
  };
})();
APPEALDESK_SCRIPT
RUN test -s /app/browser/manifest.json && test -s /app/browser/AppealDesk.user.js
RUN tesseract --list-langs | grep -Fx eng && python -c "import bot, documents, tracking"
CMD ["python", "start.py"]
