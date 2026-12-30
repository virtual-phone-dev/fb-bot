
const ENDPOINT_BASE_OUVRIR = "http://127.0.0.1:8767";
const ENDPOINT_EXACT = `${ENDPOINT_BASE_OUVRIR}/tabs_exact`;
const ENDPOINT_CMD_OUVRIR = `${ENDPOINT_BASE_OUVRIR}/cmd_ouvrir`;
const ENDPOINT_BIND_EXT = `${ENDPOINT_BASE_OUVRIR}/bind_ext`;
const ENDPOINT_VIDEO_ASPI = "http://127.0.0.1:8766/video";

const SEGMENTS_EXCLUS = new Set([
  "reel", "reels", "watch", "videos", "video", "posts", "photo", "photos",
  "stories", "groups", "marketplace", "notifications", "messages", "friends",
  "bookmarks", "settings", "search", "gaming", "events", "pages", "saved",
  "memories", "login", "checkpoint", "help", "privacy", "policies", "home.php",
  "share", "permalink.php", "story.php", "video.php", "ads", "business"
]);

let monExtId = "";
let monProfil = "";
let fermerOngletAuto = false;
let timer = null;
let enCoursOuverture = false;
const fileOuverture = [];
const dernierUrlParTab = new Map();
const dernierOngletActifParFenetre = new Map();
const derniersVideosEnvoyes = new Map();
const derniersBinds = new Map();

function genererExtId() {
  return "ext_" + Date.now().toString(36) + "_" + Math.random().toString(36).slice(2, 10);
}

const identiteReady = (async () => {
  try {
    const data = await chrome.storage.local.get(["bm_ext_id", "bm_profil"]);
    if (data && data.bm_ext_id) {
      monExtId = String(data.bm_ext_id);
    } else {
      monExtId = genererExtId();
      await chrome.storage.local.set({ bm_ext_id: monExtId });
    }
    if (data && data.bm_profil) {
      monProfil = String(data.bm_profil);
    }
  } catch {
    if (!monExtId) monExtId = genererExtId();
  }
})();

function estFacebook(url) {
  if (!url) return false;
  try {
    const h = new URL(url).hostname.toLowerCase();
    return h === "facebook.com" || h.endsWith(".facebook.com") || h === "fb.watch";
  } catch {
    return false;
  }
}

async function fermerOuRemplacerOngletBind(tabId) {
  try {
    const tab = await chrome.tabs.get(tabId);
    const tabsInWin = await chrome.tabs.query({ windowId: tab.windowId });
    if (tabsInWin.length > 1) {
      await chrome.tabs.remove(tabId);
    } else {
      await chrome.tabs.update(tabId, { url: "chrome://newtab/" });
    }
  } catch {}
}

async function verifierEtLierBind(rawUrl, tabId) {
  if (!rawUrl || !rawUrl.startsWith(`${ENDPOINT_BASE_OUVRIR}/bind`)) return false;
  let u;
  try {
    u = new URL(rawUrl);
  } catch {
    return false;
  }
  const profil = (u.searchParams.get("profil") || "").trim();
  if (!profil) return false;

  const now = Date.now();
  if (now - (derniersBinds.get(profil) || 0) < 2000) {
    await fermerOuRemplacerOngletBind(tabId);
    return true;
  }
  derniersBinds.set(profil, now);

  await identiteReady;
  monProfil = profil;
  try {
    await chrome.storage.local.set({ bm_profil: monProfil });
  } catch {}

  try {
    await fetch(ENDPOINT_BIND_EXT, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ext_id: monExtId, profil: monProfil })
    });
  } catch {}

  await fermerOuRemplacerOngletBind(tabId);
  envoyerEtatExact();
  return true;
}

function extraireVideoPropre(rawUrl) {
  if (!rawUrl || !estFacebook(rawUrl)) return null;
  let u;
  try {
    u = new URL(rawUrl);
  } catch {
    return null;
  }
  const host = u.hostname.toLowerCase();
  const path = u.pathname.replace(/\/+$/, "");

  if (host === "fb.watch") {
    const seg = path.split("/").filter(Boolean)[0];
    return seg ? `https://fb.watch/${seg}` : null;
  }
  let m = path.match(/^\/reel\/(\d+)$/i);
  if (m) return `https://www.facebook.com/reel/${m[1]}`;

  m = path.match(/^\/([^/]+)\/videos\/(?:[^/]+\/)?(\d+)$/i);
  if (m) return `https://www.facebook.com${path}`;

  m = path.match(/^\/videos\/(?:[^/]+\/)?(\d+)$/i);
  if (m) return `https://www.facebook.com${path}`;

  if (/^\/(watch|video\.php)$/i.test(path)) {
    const v = u.searchParams.get("v");
    return (v && /^\d+$/.test(v)) ? `https://www.facebook.com${path}?v=${v}` : null;
  }
  m = path.match(/^\/share\/([rv])\/([^/?#]+)$/i);
  if (m) return `https://www.facebook.com/share/${m[1]}/${m[2]}`;

  return null;
}

function extraireProfilPropre(rawUrl) {
  if (!rawUrl || !estFacebook(rawUrl)) return "";
  let u;
  try {
    u = new URL(rawUrl);
  } catch {
    return "";
  }
  const path = u.pathname.replace(/\/+$/, "");
  if (path.toLowerCase() === "/profile.php") {
    const id = u.searchParams.get("id");
    return (id && /^\d+$/.test(id)) ? `https://www.facebook.com/profile.php?id=${id}` : "";
  }
  const segs = path.split("/").filter(Boolean);
  if (segs.length === 0) return "";
  const premier = segs[0].toLowerCase();
  if (SEGMENTS_EXCLUS.has(premier)) return "";
  if (segs.length === 1 || (segs.length === 2 && /^(reels|reels_tab|videos|photos|about|followers|mentions)$/i.test(segs[1]))) {
    return `https://www.facebook.com/${segs[0]}`;
  }
  return "";
}

function cleVideo(url) {
  if (!url) return "";
  let m = url.match(/\/reel\/(\d+)/i);
  if (m) return "reel:" + m[1];
  m = url.match(/\/videos\/(?:[^/]+\/)?(\d+)/i);
  if (m) return "video:" + m[1];
  m = url.match(/[?&]v=([^&]+)/i);
  if (m) return "v:" + m[1];
  return url.replace(/\/+$/, "").toLowerCase();
}

async function envoyerVideoRapide(rawUrl, tabId, openerTabId, prevUrl) {
  const videoUrl = extraireVideoPropre(rawUrl);
  if (!videoUrl) return;
  await identiteReady;
  const cle = cleVideo(videoUrl);
  const now = Date.now();
  if (now - (derniersVideosEnvoyes.get(cle) || 0) < 10000) return;
  derniersVideosEnvoyes.set(cle, now);
  if (derniersVideosEnvoyes.size > 100) {
    for (const [k, ts] of derniersVideosEnvoyes) {
      if (now - ts > 60000) derniersVideosEnvoyes.delete(k);
    }
  }

  let profilUrl = extraireProfilPropre(prevUrl);
  if (!profilUrl && openerTabId !== undefined && openerTabId !== null) {
    try {
      const opener = await chrome.tabs.get(openerTabId);
      if (opener) {
        profilUrl = extraireProfilPropre(opener.url || opener.pendingUrl || "");
      }
    } catch {}
  }

  try {
    await fetch(ENDPOINT_VIDEO_ASPI, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url: videoUrl,
        profil_url: profilUrl,
        nom: "",
        tab_id: `ext_${tabId}`,
        profil: monProfil,
        source: "ext"
      })
    });
  } catch {
    // aspirateur-presse-papier.py arrêté : ignore silencieusement
  }
}

function ajouterFileOuverture(urls) {
  if (!Array.isArray(urls) || urls.length === 0) return;
  for (const url of urls) {
    if (!url) continue;
    if (!fileOuverture.includes(url)) {
      fileOuverture.push(url);
    }
  }
  traiterFileOuverture();
}

async function traiterFileOuverture() {
  if (enCoursOuverture || fileOuverture.length === 0) return;
  enCoursOuverture = true;
  let cachedWinId = undefined;
  try {
    while (fileOuverture.length > 0) {
      const url = fileOuverture.shift();
      if (cachedWinId === undefined) {
        try {
          const wins = await chrome.windows.getAll({ windowTypes: ["normal"] });
          if (wins && wins.length > 0) {
            const focused = wins.find(w => w.focused);
            cachedWinId = (focused || wins[0]).id;
          }
        } catch (e) {
          console.error("bm-tabs-ext getAll error:", e);
        }
      }

      if (cachedWinId === undefined) {
        try {
          const newWin = await chrome.windows.create({ url: url, focused: false });
          if (newWin && newWin.id !== undefined) {
            cachedWinId = newWin.id;
          }
        } catch (e) {
          console.error("bm-tabs-ext windows.create error:", e);
        }
      } else {
        try {
          await chrome.tabs.create({ url: url, windowId: cachedWinId, active: false });
        } catch (e) {
          try {
            const newWin = await chrome.windows.create({ url: url, focused: false });
            cachedWinId = (newWin && newWin.id !== undefined) ? newWin.id : undefined;
          } catch (e2) {
            console.error("bm-tabs-ext tabs.create + windows.create error:", e, e2);
            cachedWinId = undefined;
          }
        }
      }
    }
  } finally {
    enCoursOuverture = false;
    planifierEnvoi();
  }
}

async function envoyerEtatExact() {
  await identiteReady;
  try {
    const tabs = await chrome.tabs.query({});
    const fbTabs = [];
    for (const t of tabs) {
      const url = t.pendingUrl || t.url || "";
      if (t.active && t.windowId !== undefined) {
        dernierOngletActifParFenetre.set(t.windowId, { id: t.id, url: url });
      }
      if (url.startsWith(`${ENDPOINT_BASE_OUVRIR}/bind`)) {
        verifierEtLierBind(url, t.id);
        continue;
      }
      if (estFacebook(url)) {
        fbTabs.push({ id: t.id, url: url });
        dernierUrlParTab.set(t.id, url);
      }
    }
    const resp = await fetch(ENDPOINT_EXACT, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ext_id: monExtId,
        profil: monProfil,
        count: fbTabs.length,
        tabs: fbTabs
      })
    });
    if (resp && resp.ok) {
      const data = await resp.json();
      if (typeof data.fermer_onglet === "boolean") {
        fermerOngletAuto = data.fermer_onglet;
      }
      if (data && Array.isArray(data.ouvrir_urls) && data.ouvrir_urls.length > 0) {
        ajouterFileOuverture(data.ouvrir_urls);
      }
    }
  } catch {
    // ouvrir-liens.py arrêté : ignore silencieusement
  }
}

async function verifierOuvertures() {
  await identiteReady;
  try {
    const qs = `ext_id=${encodeURIComponent(monExtId)}&profil=${encodeURIComponent(monProfil)}`;
    const resp = await fetch(`${ENDPOINT_CMD_OUVRIR}?${qs}`, { method: "GET" });
    if (resp && resp.ok) {
      const data = await resp.json();
      if (typeof data.fermer_onglet === "boolean") {
        fermerOngletAuto = data.fermer_onglet;
      }
      if (data && Array.isArray(data.urls) && data.urls.length > 0) {
        ajouterFileOuverture(data.urls);
      }
    }
  } catch {}
}

function planifierEnvoi() {
  if (timer) clearTimeout(timer);
  timer = setTimeout(envoyerEtatExact, 50);
}

chrome.tabs.onCreated.addListener((tab) => {
  const url = tab.pendingUrl || tab.url || "";
  if (url) {
    if (url.startsWith(`${ENDPOINT_BASE_OUVRIR}/bind`)) {
      verifierEtLierBind(url, tab.id);
      return;
    }
    dernierUrlParTab.set(tab.id, url);
    envoyerVideoRapide(url, tab.id, tab.openerTabId, "");
  }
  planifierEnvoi();
});

chrome.tabs.onUpdated.addListener((tabId, info, tab) => {
  if (info.url) {
    if (info.url.startsWith(`${ENDPOINT_BASE_OUVRIR}/bind`)) {
      verifierEtLierBind(info.url, tabId);
      return;
    }
    const prevUrl = dernierUrlParTab.get(tabId) || "";
    dernierUrlParTab.set(tabId, info.url);
    envoyerVideoRapide(info.url, tabId, tab ? tab.openerTabId : undefined, prevUrl);
  }
  if (info.url || info.status === "loading" || info.status === "complete") {
    planifierEnvoi();
  }
});

chrome.tabs.onRemoved.addListener((tabId) => {
  dernierUrlParTab.delete(tabId);
  for (const [winId, prev] of dernierOngletActifParFenetre) {
    if (prev.id === tabId) dernierOngletActifParFenetre.delete(winId);
  }
  planifierEnvoi();
});

chrome.tabs.onActivated.addListener(async ({ tabId, windowId }) => {
  const prev = dernierOngletActifParFenetre.get(windowId);
  let newUrl = "";
  try {
    const newTab = await chrome.tabs.get(tabId);
    newUrl = newTab.pendingUrl || newTab.url || "";
  } catch {}
  dernierOngletActifParFenetre.set(windowId, { id: tabId, url: newUrl });

  if (fermerOngletAuto && prev && prev.id !== tabId) {
    try {
      const prevTab = await chrome.tabs.get(prev.id);
      const prevUrl = prevTab.pendingUrl || prevTab.url || "";
      if (estFacebook(prevUrl) && !prevTab.pinned) {
        const tabsInWin = await chrome.tabs.query({ windowId: prevTab.windowId });
        if (tabsInWin.length > 1) {
          await chrome.tabs.remove(prev.id);
        }
      }
    } catch {}
  }

  planifierEnvoi();
});

setInterval(envoyerEtatExact, 2000);
setInterval(verifierOuvertures, 200);
envoyerEtatExact();
