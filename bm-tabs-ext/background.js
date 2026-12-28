const ENDPOINT_EXACT = "http://127.0.0.1:8767/tabs_exact";
const ENDPOINT_CMD_OUVRIR = "http://127.0.0.1:8767/cmd_ouvrir";
const ENDPOINT_VIDEO_ASPI = "http://127.0.0.1:8766/video";

const SEGMENTS_EXCLUS = new Set([
  "reel", "reels", "watch", "videos", "video", "posts", "photo", "photos",
  "stories", "groups", "marketplace", "notifications", "messages", "friends",
  "bookmarks", "settings", "search", "gaming", "events", "pages", "saved",
  "memories", "login", "checkpoint", "help", "privacy", "policies", "home.php",
  "share", "permalink.php", "story.php", "video.php", "ads", "business"
]);

let timer = null;
let enCoursOuverture = false;
const dernierUrlParTab = new Map();
const derniersVideosEnvoyes = new Map();

function estFacebook(url) {
  if (!url) return false;
  try {
    const h = new URL(url).hostname.toLowerCase();
    return h === "facebook.com" || h.endsWith(".facebook.com") || h === "fb.watch";
  } catch {
    return false;
  }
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
        source: "ext"
      })
    });
  } catch {
    // aspirateur-presse-papier.py arrêté : ignore silencieusement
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
        dernierUrlParTab.set(t.id, url);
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
    // ouvrir-liens.py arrêté : ignore silencieusement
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

chrome.tabs.onCreated.addListener((tab) => {
  const url = tab.pendingUrl || tab.url || "";
  if (url) {
    dernierUrlParTab.set(tab.id, url);
    envoyerVideoRapide(url, tab.id, tab.openerTabId, "");
  }
  planifierEnvoi();
});

chrome.tabs.onUpdated.addListener((tabId, info, tab) => {
  if (info.url) {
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
  planifierEnvoi();
});

chrome.tabs.onActivated.addListener(planifierEnvoi);

setInterval(envoyerEtatExact, 2000);
setInterval(verifierOuvertures, 600);
envoyerEtatExact();