const ENDPOINT_EXACT = "http://127.0.0.1:8767/tabs_exact";
const ENDPOINT_CMD_OUVRIR = "http://127.0.0.1:8767/cmd_ouvrir";
let timer = null;
let enCoursOuverture = false;

function estFacebook(url) {
  if (!url) return false;
  try {
    const h = new URL(url).hostname.toLowerCase();
    return h === "facebook.com" || h.endsWith(".facebook.com") || h === "fb.watch";
  } catch {
    return false;
  }
}

async function ouvrirUrlsArrierePlan(urls) {
  if (enCoursOuverture || !Array.isArray(urls) || urls.length === 0) return;
  enCoursOuverture = true;
  try {
    let winId = undefined;
    try {
      const wins = await chrome.windows.getAll({ windowTypes: ["normal"] });
      if (wins && wins.length > 0) {
        const focused = wins.find(w => w.focused);
        winId = (focused || wins[0]).id;
      }
    } catch {}
    for (const url of urls) {
      if (!url) continue;
      try {
        const opts = { url: url, active: false };
        if (winId !== undefined) opts.windowId = winId;
        await chrome.tabs.create(opts);
      } catch {}
    }
  } finally {
    enCoursOuverture = false;
    planifierEnvoi();
  }
}

async function envoyerEtatExact() {
  try {
    const tabs = await chrome.tabs.query({});
    const fbTabs = [];
    for (const t of tabs) {
      const url = t.pendingUrl || t.url || "";
      if (estFacebook(url)) {
        fbTabs.push({ id: t.id, url: url });
      }
    }
    const resp = await fetch(ENDPOINT_EXACT, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ count: fbTabs.length, tabs: fbTabs })
    });
    if (resp && resp.ok) {
      const data = await resp.json();
      if (data && Array.isArray(data.ouvrir_urls) && data.ouvrir_urls.length > 0) {
        await ouvrirUrlsArrierePlan(data.ouvrir_urls);
      }
    }
  } catch {
    // ouvrir-liens.py arrêté : on ignore silencieusement
  }
}

async function verifierOuvertures() {
  if (enCoursOuverture) return;
  try {
    const resp = await fetch(ENDPOINT_CMD_OUVRIR, { method: "GET" });
    if (resp && resp.ok) {
      const data = await resp.json();
      if (data && Array.isArray(data.urls) && data.urls.length > 0) {
        await ouvrirUrlsArrierePlan(data.urls);
      }
    }
  } catch {}
}

function planifierEnvoi() {
  if (timer) clearTimeout(timer);
  timer = setTimeout(envoyerEtatExact, 120);
}

chrome.tabs.onCreated.addListener(planifierEnvoi);
chrome.tabs.onRemoved.addListener(planifierEnvoi);
chrome.tabs.onActivated.addListener(planifierEnvoi);
chrome.tabs.onUpdated.addListener((_id, info) => {
  if (info.url || info.status === "loading" || info.status === "complete") {
    planifierEnvoi();
  }
});

setInterval(envoyerEtatExact, 2000);
setInterval(verifierOuvertures, 600);
envoyerEtatExact();