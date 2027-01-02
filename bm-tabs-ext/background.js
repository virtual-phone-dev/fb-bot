

const ENDPOINT_BASE_OUVRIR = "http://127.0.0.1:8767";
const ENDPOINT_EXACT = `${ENDPOINT_BASE_OUVRIR}/tabs_exact`;
const ENDPOINT_CMD_OUVRIR = `${ENDPOINT_BASE_OUVRIR}/cmd_ouvrir`;
const ENDPOINT_BIND_EXT = `${ENDPOINT_BASE_OUVRIR}/bind_ext`;
const ENDPOINT_VIDEO_ASPI = "http://127.0.0.1:8766/video";

// --- Ajouts isolés pour gerer-pages.py (port 8768) ---
const ENDPOINT_BASE_PAGES = "http://127.0.0.1:8768";
const ENDPOINT_PAGES_BIND = `${ENDPOINT_BASE_PAGES}/bind`;
const ENDPOINT_PAGES_BIND_EXT = `${ENDPOINT_BASE_PAGES}/bind_ext`;
const ENDPOINT_PAGES_CMD = `${ENDPOINT_BASE_PAGES}/cmd_pages`;
const ENDPOINT_PAGES_CMD_TAB = `${ENDPOINT_BASE_PAGES}/cmd`;
const ENDPOINT_PAGES_CLICKED = `${ENDPOINT_BASE_PAGES}/bascule_clicked`;
const ENDPOINT_PAGES_DONE = `${ENDPOINT_BASE_PAGES}/done`;
const ENDPOINT_PAGES_LOG = `${ENDPOINT_BASE_PAGES}/log_ext`;
const TTL_BASCULE_MS = 45000;
const TTL_TOAST_PERSIST_MS = 8000;
const basculesEnCours = new Map();
const toastPersistants = new Map();
const derniersBindsPages = new Map();
let monProfilDir = "";
let enCoursCmdPages = false;

// --- Ajouts isolés pour mentions-pages.py (port 8769) ---
const ENDPOINT_BASE_MENTIONS = "http://127.0.0.1:8769";
const ENDPOINT_MENTIONS_BIND = `${ENDPOINT_BASE_MENTIONS}/bind`;
const ENDPOINT_MENTIONS_BIND_EXT = `${ENDPOINT_BASE_MENTIONS}/bind_ext`;
const ENDPOINT_MENTIONS_CMD = `${ENDPOINT_BASE_MENTIONS}/cmd_mentions`;
const ENDPOINT_MENTIONS_CLICKED = `${ENDPOINT_BASE_MENTIONS}/bascule_clicked`;
const ENDPOINT_MENTIONS_DONE = `${ENDPOINT_BASE_MENTIONS}/done`;
const ENDPOINT_MENTIONS_LOG = `${ENDPOINT_BASE_MENTIONS}/log_ext`;
const ENDPOINT_MENTIONS_SAVE_FOLLOWERS = `${ENDPOINT_BASE_MENTIONS}/save_followers`;
const mentionsBasculesEnCours = new Map();
const derniersBindsMentions = new Map();
let enCoursCmdMentions = false;
let dernierTabMentionId = null;
let dernierLogMentionTs = 0;

// --- Ajouts isolés pour filtre-artistes.py (port 8770) ---
const ENDPOINT_BASE_FILTRE = "http://127.0.0.1:8770";
const ENDPOINT_FILTRE_BIND = `${ENDPOINT_BASE_FILTRE}/bind`;
const ENDPOINT_FILTRE_BIND_EXT = `${ENDPOINT_BASE_FILTRE}/bind_ext`;
const ENDPOINT_FILTRE_CMD = `${ENDPOINT_BASE_FILTRE}/cmd_filtre`;
const ENDPOINT_FILTRE_DONE = `${ENDPOINT_BASE_FILTRE}/done`;
const ENDPOINT_FILTRE_LOG = `${ENDPOINT_BASE_FILTRE}/log_ext`;
const derniersBindsFiltre = new Map();
let enCoursCmdFiltre = false;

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
    const data = await chrome.storage.local.get(["bm_ext_id", "bm_profil", "bm_profil_dir"]);
    if (data && data.bm_ext_id) {
      monExtId = String(data.bm_ext_id);
    } else {
      monExtId = genererExtId();
      await chrome.storage.local.set({ bm_ext_id: monExtId });
    }
    if (data && data.bm_profil) {
      monProfil = String(data.bm_profil);
    }
    if (data && data.bm_profil_dir) {
      monProfilDir = String(data.bm_profil_dir);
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

function nettoyerUrlSansHash(rawUrl) {
  return String(rawUrl || "").split("#")[0].replace(/\/+$/, "").toLowerCase();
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
      if (url.startsWith(ENDPOINT_PAGES_BIND)) {
        verifierEtLierBindPages(url, t.id);
        continue;
      }
      if (url.startsWith(ENDPOINT_MENTIONS_BIND)) {
        verifierEtLierBindMentions(url, t.id);
        continue;
      }
      if (url.startsWith(ENDPOINT_FILTRE_BIND)) {
        verifierEtLierBindFiltre(url, t.id);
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

// ======================= MODULE BASCULE PAGE & COOKIES (8768) =======================

function logExt(msg) {
  try {
    fetch(ENDPOINT_PAGES_LOG, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ profil_dir: monProfilDir, msg: String(msg || "") })
    }).catch(() => {});
  } catch {}
}

async function injecterToastDansTab(tabId, texte, bg, fg, seulementSiAbsent = false) {
  try {
    await chrome.scripting.executeScript({
      target: { tabId },
      injectImmediately: true,
      func: (msg, bgColor, fgColor, skipIfSame) => {
        if (!document.documentElement) return;
        let box = document.getElementById("bm-switch-toast");
        if (skipIfSame && box && box.style.display === "block" && box.textContent === msg) {
          return;
        }
        if (!box) {
          box = document.createElement("div");
          box.id = "bm-switch-toast";
          box.style.position = "fixed";
          box.style.right = "18px";
          box.style.bottom = "18px";
          box.style.zIndex = "2147483647";
          box.style.padding = "10px 14px";
          box.style.borderRadius = "8px";
          box.style.fontFamily = "Segoe UI, Arial, sans-serif";
          box.style.fontSize = "13px";
          box.style.fontWeight = "600";
          box.style.boxShadow = "0 4px 16px rgba(0,0,0,0.45)";
          box.style.border = "1px solid rgba(255,255,255,0.2)";
          box.style.pointerEvents = "none";
          document.documentElement.appendChild(box);
        }
        box.style.background = bgColor;
        box.style.color = fgColor;
        box.textContent = msg;
        box.style.display = "block";
        clearTimeout(box._timer);
        box._timer = setTimeout(() => {
          if (box) box.style.display = "none";
        }, 4500);
      },
      args: [String(texte || ""), bg, fg, Boolean(seulementSiAbsent)]
    });
  } catch {}
}

async function reafficherToastSiEfface(tabId) {
  const tData = toastPersistants.get(tabId);
  if (!tData) return;
  if (Date.now() > tData.expiresAt) {
    toastPersistants.delete(tabId);
    return;
  }
  tData.lastCheck = Date.now();
  await injecterToastDansTab(tabId, tData.text, tData.bg, tData.fg, true);
}

async function afficherToastNavigateur(texte, bg = "#14532d", fg = "#86efac") {
  try {
    let winCible = null;
    try {
      winCible = await chrome.windows.getLastFocused({ windowTypes: ["normal"], populate: true });
    } catch {
      const wins = await chrome.windows.getAll({ windowTypes: ["normal"], populate: true });
      if (wins && wins.length > 0) {
        winCible = wins.find(w => w.focused) || wins[0];
      }
    }
    const tab = winCible
      ? (winCible.tabs || []).find(t => t.active && estFacebook(t.url || t.pendingUrl || ""))
      : null;
    if (!tab || tab.id === undefined) return;

    const now = Date.now();
    toastPersistants.set(tab.id, {
      text: String(texte || ""),
      bg,
      fg,
      expiresAt: now + TTL_TOAST_PERSIST_MS,
      lastCheck: now
    });
    await injecterToastDansTab(tab.id, texte, bg, fg, false);
  } catch {}
}

async function verifierEtLierBindPages(rawUrl, tabId) {
  if (!rawUrl || !rawUrl.startsWith(ENDPOINT_PAGES_BIND)) return false;
  let u;
  try {
    u = new URL(rawUrl);
  } catch {
    return false;
  }
  const profilDir = (u.searchParams.get("profil") || "").trim();
  if (!profilDir) return false;

  const now = Date.now();
  if (now - (derniersBindsPages.get(profilDir) || 0) < 2000) {
    await fermerOuRemplacerOngletBind(tabId);
    return true;
  }
  derniersBindsPages.set(profilDir, now);

  await identiteReady;
  monProfilDir = profilDir;
  try {
    await chrome.storage.local.set({ bm_profil_dir: monProfilDir });
  } catch {}

  const ck = await lireCookiesActeurFb();
  try {
    await fetch(ENDPOINT_PAGES_BIND_EXT, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ext_id: monExtId,
        profil_dir: monProfilDir,
        profil: monProfil,
        c_user: ck.c_user,
        i_user: ck.i_user
      })
    });
  } catch {}

  await fermerOuRemplacerOngletBind(tabId);
  return true;
}

async function lireCookiesActeurFb() {
  let cUser = "";
  let iUser = "";
  let iUserMeta = null;
  try {
    const cList = await chrome.cookies.getAll({ domain: "facebook.com", name: "c_user" });
    if (cList && cList.length > 0) {
      cUser = String(cList[0].value || "").trim();
    }
    const iList = await chrome.cookies.getAll({ domain: "facebook.com", name: "i_user" });
    if (iList && iList.length > 0) {
      const c = iList[0];
      iUser = String(c.value || "").trim();
      iUserMeta = {
        domain: c.domain || ".facebook.com",
        path: c.path || "/",
        secure: Boolean(c.secure),
        httpOnly: Boolean(c.httpOnly),
        sameSite: c.sameSite || "no_restriction",
        hostOnly: Boolean(c.hostOnly),
        storeId: c.storeId
      };
    }
  } catch {}
  return { c_user: cUser, i_user: iUser, i_user_meta: iUserMeta };
}

async function supprimerCookiesIUser() {
  try {
    const iList = await chrome.cookies.getAll({ domain: "facebook.com", name: "i_user" });
    for (const c of iList || []) {
      const proto = c.secure ? "https://" : "http://";
      const host = (c.domain || "www.facebook.com").replace(/^\./, "");
      const url = `${proto}${host}${c.path || "/"}`;
      const details = { url, name: "i_user" };
      if (c.storeId) details.storeId = c.storeId;
      await chrome.cookies.remove(details);
    }
  } catch {}
}

async function appliquerCookieIUser(cookieData) {
  const val = String(cookieData && cookieData.i_user ? cookieData.i_user : "").trim();
  if (!val) throw new Error("Valeur i_user vide");

  await supprimerCookiesIUser();

  const sameSiteRaw = String(cookieData.sameSite || "no_restriction").toLowerCase();
  const sameSiteOk = (sameSiteRaw === "strict" || sameSiteRaw === "lax" || sameSiteRaw === "no_restriction")
    ? sameSiteRaw
    : "no_restriction";
  const secure = sameSiteOk === "no_restriction" ? true : (cookieData.secure !== false);

  const details = {
    url: "https://www.facebook.com/",
    name: "i_user",
    value: val,
    path: cookieData.path || "/",
    secure,
    httpOnly: Boolean(cookieData.httpOnly),
    sameSite: sameSiteOk,
    expirationDate: Math.floor(Date.now() / 1000) + 30 * 24 * 3600
  };
  if (!cookieData.hostOnly) {
    details.domain = cookieData.domain || ".facebook.com";
  }
  await chrome.cookies.set(details);
}

async function rafraichirOuOuvrirFbApresCookie(targetUrl, ecraserOnglet) {
  const urlFinale = targetUrl || "https://www.facebook.com/";
  try {
    let winCible = null;
    try {
      winCible = await chrome.windows.getLastFocused({ windowTypes: ["normal"], populate: true });
    } catch {
      const wins = await chrome.windows.getAll({ windowTypes: ["normal"], populate: true });
      if (wins && wins.length > 0) {
        winCible = wins.find(w => w.focused) || wins[0];
      }
    }

    if (!ecraserOnglet) {
      const createOpts = { url: urlFinale, active: true };
      if (winCible && winCible.id !== undefined) {
        createOpts.windowId = winCible.id;
      }
      const created = await chrome.tabs.create(createOpts);
      if (created && created.windowId !== undefined) {
        try {
          await chrome.windows.update(created.windowId, { focused: true });
        } catch {}
      }
      return { mode: "new_tab", tabId: created ? created.id : undefined, prevUrl: "" };
    }

    const cible = winCible ? (winCible.tabs || []).find(t => t.active) : null;

    if (cible && cible.id !== undefined) {
      const prevUrl = nettoyerUrlSansHash(cible.url || cible.pendingUrl || "");
      if (targetUrl) {
        await chrome.tabs.update(cible.id, { url: targetUrl, active: true });
      } else {
        await chrome.tabs.update(cible.id, { active: true });
        await chrome.tabs.reload(cible.id);
      }
      if (cible.windowId !== undefined) {
        try {
          await chrome.windows.update(cible.windowId, { focused: true });
        } catch {}
      }
      return { mode: "overwrite", tabId: cible.id, prevUrl };
    }

    const created = await chrome.tabs.create({ url: urlFinale, active: true });
    return { mode: "new_tab_fallback", tabId: created ? created.id : undefined, prevUrl: "" };
  } catch (e) {
    const created = await chrome.tabs.create({ url: urlFinale, active: true });
    return { mode: "new_tab_error", tabId: created ? created.id : undefined, prevUrl: "" };
  }
}

async function executerCommandePages(cmd) {
  if (!cmd || !cmd.action) return;
  const action = cmd.action;
  const token = cmd.token || "";
  const ecraserOnglet = Boolean(cmd.ecraser_onglet);

  if (action === "save_cookie") {
    const ck = await lireCookiesActeurFb();
    await fetch(ENDPOINT_PAGES_DONE, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        token,
        action: "save_cookie",
        ok: true,
        status: "cookie_read",
        profil_dir: monProfilDir,
        profil: monProfil,
        c_user: ck.c_user,
        i_user: ck.i_user,
        meta: ck.i_user_meta
      })
    });
    return;
  }

  if (action === "set_cookie") {
    try {
      await appliquerCookieIUser(cmd.cookie || {});
      const resTab = await rafraichirOuOuvrirFbApresCookie(cmd.target_url || "", ecraserOnglet);
      const ck = await lireCookiesActeurFb();
      await fetch(ENDPOINT_PAGES_DONE, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          token,
          action: "set_cookie",
          ok: true,
          status: "cookie_switched",
          message: `i_user appliqué (${resTab.mode})`,
          c_user: ck.c_user,
          i_user: ck.i_user
        })
      });
    } catch (e) {
      await fetch(ENDPOINT_PAGES_DONE, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          token,
          action: "set_cookie",
          ok: false,
          status: "error",
          message: String(e && e.message ? e.message : e)
        })
      });
    }
    return;
  }

  if (action === "clear_cookie") {
    try {
      await supprimerCookiesIUser();
      const resTab = await rafraichirOuOuvrirFbApresCookie(cmd.target_url || "", ecraserOnglet);

      if (cmd.auto_token && resTab.tabId !== undefined) {
        const now = Date.now();
        const targetClean = nettoyerUrlSansHash(cmd.target_url || "");
        const prevUrlBloquant = (resTab.prevUrl && resTab.prevUrl !== targetClean) ? resTab.prevUrl : "";
        logExt(`Tab prêt pour auto-bascule [${cmd.page_code}] tabId=${resTab.tabId} mode=${resTab.mode}`);
        basculesEnCours.set(resTab.tabId, {
          token: String(cmd.auto_token),
          phase: "pending",
          nom: String(cmd.nom_page || ""),
          prevUrl: prevUrlBloquant,
          createdAt: now,
          ts: now,
          enCours: false
        });
        try {
          const tInfo = await chrome.tabs.get(resTab.tabId);
          const urlActuelle = nettoyerUrlSansHash((tInfo && tInfo.url) || "");
          if (tInfo && tInfo.status === "complete" && (!prevUrlBloquant || urlActuelle !== prevUrlBloquant)) {
            traiterBasculePourOnglet(resTab.tabId);
          }
        } catch {}
      }

      const ck = await lireCookiesActeurFb();
      await fetch(ENDPOINT_PAGES_DONE, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          token,
          action: "clear_cookie",
          ok: true,
          status: "cleared",
          message: `Profil perso actif (${resTab.mode})`,
          c_user: ck.c_user,
          i_user: ck.i_user
        })
      });
    } catch (e) {
      logExt(`Erreur clear_cookie: ${String(e && e.message ? e.message : e)}`);
      await fetch(ENDPOINT_PAGES_DONE, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          token,
          action: "clear_cookie",
          ok: false,
          status: "error",
          message: String(e && e.message ? e.message : e)
        })
      });
    }
  }
}

async function pollGererPages() {
  if (enCoursCmdPages) return;
  enCoursCmdPages = true;
  try {
    await identiteReady;
    const ck = await lireCookiesActeurFb();
    const qs =
      `ext_id=${encodeURIComponent(monExtId)}` +
      `&profil_dir=${encodeURIComponent(monProfilDir)}` +
      `&profil=${encodeURIComponent(monProfil)}` +
      `&c_user=${encodeURIComponent(ck.c_user)}` +
      `&i_user=${encodeURIComponent(ck.i_user)}`;
    const resp = await fetch(`${ENDPOINT_PAGES_CMD}?${qs}`, { method: "GET" });
    if (resp && resp.ok) {
      const data = await resp.json();
      if (data && data.toast && data.toast.text) {
        afficherToastNavigateur(data.toast.text, data.toast.bg || "#14532d", data.toast.fg || "#86efac");
      }
      if (data && data.cmd) {
        await executerCommandePages(data.cmd);
      }
    }
  } catch {
  } finally {
    enCoursCmdPages = false;
  }

  const now = Date.now();
  for (const [tid, tData] of toastPersistants) {
    if (now > tData.expiresAt) {
      toastPersistants.delete(tid);
      continue;
    }
    if (now - tData.lastCheck >= 1000) {
      reafficherToastSiEfface(tid);
    }
  }

  for (const [tid, st] of basculesEnCours) {
    if (now - st.ts > TTL_BASCULE_MS) {
      logExt(`TTL expiré pour tabId=${tid} phase=${st.phase} (${st.nom || ""})`);
      basculesEnCours.delete(tid);
      continue;
    }
    if (!st.enCours && st.phase === "pending" && (now - (st.createdAt || st.ts)) >= 800) {
      chrome.tabs.get(tid).then((t) => {
        const u = (t && t.url) || "";
        const uClean = nettoyerUrlSansHash(u);
        if (st.prevUrl && uClean === st.prevUrl) return;
        if (estFacebook(u)) {
          logExt(`Injection rapide (status=${t.status}) tabId=${tid}`);
          traiterBasculePourOnglet(tid);
        }
      }).catch(() => {
        basculesEnCours.delete(tid);
      });
    } else if (!st.enCours && st.phase === "clicked" && (now - st.ts) >= 2500) {
      chrome.tabs.get(tid).then((t) => {
        const u = (t && (t.url || t.pendingUrl)) || "";
        if (estFacebook(u)) {
          logExt(`Vérification après clic (status=${t.status}) tabId=${tid}`);
          traiterBasculePourOnglet(tid);
        }
      }).catch(() => {
        basculesEnCours.delete(tid);
      });
    }
  }
}

function capturerBasculeToken(rawUrl, tabId) {
  if (!rawUrl || !estFacebook(rawUrl)) return false;
  const m = rawUrl.match(/#bm_switch=([a-zA-Z0-9_-]+)/);
  if (!m) return false;
  const token = m[1];
  const exist = basculesEnCours.get(tabId);
  if (exist && exist.token === token) return true;
  const now = Date.now();
  basculesEnCours.set(tabId, {
    token,
    phase: "pending",
    nom: "",
    prevUrl: "",
    createdAt: now,
    ts: now,
    enCours: false
  });
  return true;
}

async function envoyerDoneBascule(tabId, token, ok, status, message) {
  const ck = await lireCookiesActeurFb();
  logExt(`POST /done ok=${ok} status=${status} i_user=${ck.i_user || "(vide)"} msg=${message}`);
  try {
    await fetch(ENDPOINT_PAGES_DONE, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        token,
        action: "auto_click",
        ok,
        status,
        message,
        c_user: ck.c_user,
        i_user: ck.i_user,
        meta: ck.i_user_meta
      })
    });
  } catch {}
  const cur = basculesEnCours.get(tabId);
  if (cur && cur.token === token) {
    basculesEnCours.delete(tabId);
  }
}

async function scriptBasculeDansPage(token, nomPage, prevUrl) {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const cleanUrl = (u) => String(u || "").split("#")[0].replace(/\/+$/, "").toLowerCase();

  if (prevUrl && cleanUrl(window.location.href) === cleanUrl(prevUrl)) {
    return { ok: false, status: "old_page", message: "Encore sur l'ancienne Page" };
  }

  const normaliser = (txt) =>
    String(txt || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/\s+/g, " ")
      .trim()
      .toLowerCase();
  const premiereLigneNorm = (txt) => normaliser(String(txt || "").split("\n")[0] || "");

  const estVisible = (el) => {
    if (!el || !el.getBoundingClientRect) return false;
    const rect = el.getBoundingClientRect();
    if (rect.width < 2 || rect.height < 2) return false;
    const st = window.getComputedStyle(el);
    return st.display !== "none" && st.visibility !== "hidden" && st.opacity !== "0";
  };

  const afficherToast = (texte, bg = "#18181b", fg = "#f4f4f5") => {
    if (!document.documentElement) return;
    let box = document.getElementById("bm-switch-toast");
    if (!box) {
      box = document.createElement("div");
      box.id = "bm-switch-toast";
      box.style.position = "fixed";
      box.style.right = "18px";
      box.style.bottom = "18px";
      box.style.zIndex = "2147483647";
      box.style.padding = "10px 14px";
      box.style.borderRadius = "8px";
      box.style.fontFamily = "Segoe UI, Arial, sans-serif";
      box.style.fontSize = "13px";
      box.style.fontWeight = "600";
      box.style.boxShadow = "0 4px 16px rgba(0,0,0,0.45)";
      box.style.border = "1px solid rgba(255,255,255,0.2)";
      box.style.pointerEvents = "none";
      document.documentElement.appendChild(box);
    }
    box.style.background = bg;
    box.style.color = fg;
    box.textContent = texte;
    box.style.display = "block";
    clearTimeout(box._timer);
    box._timer = setTimeout(() => {
      if (box) box.style.display = "none";
    }, 5000);
  };

  const texteElement = (el) => {
    const aria = el.getAttribute("aria-label") || "";
    const txt = el.innerText || el.textContent || "";
    return { ariaNorm: normaliser(aria), txtNorm: normaliser(txt), premiereNorm: premiereLigneNorm(txt) };
  };

  const estBoutonDangereux = (txtNorm, ariaNorm) => {
    const c = `${txtNorm} ${ariaNorm}`;
    return (
      c.includes("deconn") ||
      c.includes("log out") ||
      c.includes("logout") ||
      c.includes("supprimer") ||
      c.includes("delete") ||
      c.includes("desactiver") ||
      c.includes("deactivate") ||
      c.includes("annuler") ||
      c.includes("cancel")
    );
  };

  const estLibelleBasculeExact = (s) => (
    s === "bascule" ||
    s === "basculer" ||
    s === "bascule maintenant" ||
    s === "basculer maintenant" ||
    s === "utiliser la page" ||
    s === "switch" ||
    s === "switch now"
  );

  const trouverBoutonBasculeDirect = (nomNorm) => {
    const candidats = document.querySelectorAll('div[role="button"], button, a[role="button"], [tabindex="0"]');
    let meilleur = null;
    let meilleurScore = 0;

    for (const el of candidats) {
      if (!estVisible(el)) continue;
      const { ariaNorm, txtNorm, premiereNorm } = texteElement(el);
      if (!txtNorm && !ariaNorm) continue;
      if (estBoutonDangereux(txtNorm, ariaNorm)) continue;

      let score = 0;
      if (
        txtNorm === "bascule maintenant" || ariaNorm === "bascule maintenant" ||
        txtNorm === "basculer maintenant" || ariaNorm === "basculer maintenant" ||
        txtNorm === "switch now" || ariaNorm === "switch now"
      ) {
        score = 100;
      } else if (nomNorm && (
        txtNorm.includes(`bascule vers ${nomNorm}`) || ariaNorm.includes(`bascule vers ${nomNorm}`) ||
        txtNorm.includes(`bascule sur ${nomNorm}`) || ariaNorm.includes(`bascule sur ${nomNorm}`) ||
        txtNorm.includes(`basculer vers ${nomNorm}`) || ariaNorm.includes(`basculer vers ${nomNorm}`) ||
        txtNorm.includes(`basculer sur ${nomNorm}`) || ariaNorm.includes(`basculer sur ${nomNorm}`) ||
        txtNorm.includes(`switch into ${nomNorm}`) || ariaNorm.includes(`switch into ${nomNorm}`) ||
        txtNorm.includes(`switch to ${nomNorm}`) || ariaNorm.includes(`switch to ${nomNorm}`)
      )) {
        score = 98;
      } else if (
        estLibelleBasculeExact(txtNorm) ||
        estLibelleBasculeExact(ariaNorm) ||
        estLibelleBasculeExact(premiereNorm)
      ) {
        score = 92;
      } else if (
        txtNorm.startsWith("bascule vers ") || ariaNorm.startsWith("bascule vers ") ||
        txtNorm.startsWith("bascule sur ") || ariaNorm.startsWith("bascule sur ") ||
        txtNorm.startsWith("basculer vers ") || ariaNorm.startsWith("basculer vers ") ||
        txtNorm.startsWith("basculer sur ") || ariaNorm.startsWith("basculer sur ") ||
        txtNorm.startsWith("switch into ") || ariaNorm.startsWith("switch into ")
      ) {
        score = 70;
      }

      if (score > meilleurScore) {
        meilleurScore = score;
        meilleur = el;
      }
    }

    if (meilleur) return meilleur;

    const spans = document.querySelectorAll("span");
    for (const sp of spans) {
      if (!estVisible(sp)) continue;
      const t = normaliser(sp.innerText || sp.textContent || "");
      if (estLibelleBasculeExact(t)) {
        const cliquable = sp.closest('div[role="button"], button, a[role="button"], a, [tabindex="0"]');
        if (cliquable && estVisible(cliquable)) return cliquable;
      }
    }
    return null;
  };

  const detecteDejaSurPage = () => {
    const elems = document.querySelectorAll('a, div[role="button"], button, span');
    for (const el of elems) {
      if (!estVisible(el)) continue;
      const t = normaliser(el.innerText || el.textContent || "");
      if (
        t === "tableau de bord professionnel" ||
        t === "professional dashboard" ||
        t === "promouvoir la page" ||
        t === "boost page"
      ) {
        return true;
      }
    }
    return false;
  };

  const cliquerConfirmationSiPresente = async () => {
    for (let i = 0; i < 6; i++) {
      await sleep(200);
      for (const dlg of document.querySelectorAll('div[role="dialog"]')) {
        if (!estVisible(dlg)) continue;
        for (const b of dlg.querySelectorAll('div[role="button"], button')) {
          if (!estVisible(b)) continue;
          const { ariaNorm, txtNorm } = texteElement(b);
          if (estBoutonDangereux(txtNorm, ariaNorm)) continue;
          if (
            estLibelleBasculeExact(txtNorm) || estLibelleBasculeExact(ariaNorm) ||
            txtNorm === "continuer" || ariaNorm === "continuer" ||
            txtNorm === "continue" || ariaNorm === "continue"
          ) {
            b.click();
            return true;
          }
        }
      }
    }
    return false;
  };

  const trouverBoutonMenuProfil = () => {
    const selecteurs = [
      '[aria-label="Votre profil"]',
      '[aria-label="Your profile"]',
      '[aria-label="Compte"]',
      '[aria-label="Account"]',
      '[aria-label*="Votre profil" i]',
      '[aria-label*="Your profile" i]',
      '[aria-label*="Contrôles et paramètres du compte" i]',
      '[aria-label*="Account controls and settings" i]'
    ];
    for (const sel of selecteurs) {
      for (const el of document.querySelectorAll(sel)) {
        if (estVisible(el)) return el;
      }
    }
    return null;
  };

  const trouverDansConteneurParTexte = (conteneur, ciblesExactes) => {
    const els = conteneur.querySelectorAll(
      'div[role="button"], div[role="menuitem"], div[role="radio"], a[role="link"], a, button, span'
    );
    for (const el of els) {
      if (!estVisible(el)) continue;
      const { txtNorm, premiereNorm, ariaNorm } = texteElement(el);
      for (const cible of ciblesExactes) {
        if (txtNorm === cible || premiereNorm === cible || ariaNorm === cible) {
          return el.closest('div[role="button"], div[role="menuitem"], div[role="radio"], a, button') || el;
        }
      }
    }
    return null;
  };

  const signalerClic = () => {
    try {
      chrome.runtime.sendMessage({ type: "bm_bascule_clicked", token });
    } catch {}
  };

  const logPage = (m) => {
    try {
      chrome.runtime.sendMessage({ type: "bm_bascule_log", msg: String(m || "") });
    } catch {}
  };

  try {
    if ((window.location.hash || "").includes("bm_switch=")) {
      history.replaceState(null, "", window.location.pathname + window.location.search);
    }
  } catch {}

  const nomNorm = normaliser(nomPage);
  afficherToast(`🔀 Recherche 'Bascule' pour ${nomPage}...`, "#1e3a8a", "#e0f2fe");
  logPage(`Recherche rapide 'Bascule' sur ${window.location.href} pour ${nomPage}`);

  let btnDirect = null;
  for (let i = 0; i < 75; i++) {
    btnDirect = trouverBoutonBasculeDirect(nomNorm);
    if (btnDirect) break;
    await sleep(200);
  }

  if (btnDirect) {
    const labelTxt = (btnDirect.innerText || "").trim().slice(0, 30);
    const labelAria = (btnDirect.getAttribute("aria-label") || "").trim().slice(0, 40);
    logPage(`Bouton direct trouvé (txt='${labelTxt}', aria='${labelAria}') → clic !`);
    afficherToast(`⚡ Clic sur 'Bascule' (${nomPage})...`, "#14532d", "#86efac");
    signalerClic();
    btnDirect.click();
    const confirmed = await cliquerConfirmationSiPresente();
    logPage(`Clic fait (confirmation=${confirmed}), attente 800ms...`);
    await sleep(800);
    return {
      ok: true,
      status: "switched",
      message: confirmed ? "Clic 'Bascule' + confirmation" : "Clic 'Bascule'"
    };
  }

  if (detecteDejaSurPage()) {
    logPage("Tableau de bord déjà visible (déjà sur la Page ?)");
    afficherToast(`ℹ️ Déjà actif sur ${nomPage}`, "#1e3a8a", "#93c5fd");
    return { ok: true, status: "already", message: "Tableau de bord déjà visible" };
  }

  logPage("Bouton 'Bascule' introuvable après 15s → fallback menu profil...");
  afficherToast(`🔄 Menu profil → ${nomPage}...`, "#1e3a8a", "#e0f2fe");

  const btnMenu = trouverBoutonMenuProfil();
  if (!btnMenu) {
    logPage("Menu profil introuvable !");
    afficherToast("⚠️ Bouton 'Bascule' et menu profil introuvables", "#7c2d12", "#fdba74");
    return { ok: false, status: "error", message: "Bouton 'Bascule' et menu profil introuvables" };
  }

  btnMenu.click();
  await sleep(700);

  const dialogs = Array.from(document.querySelectorAll('div[role="dialog"], div[role="menu"]')).filter(estVisible);
  const zone = dialogs[dialogs.length - 1] || document.body;

  const liensHaut = zone.querySelectorAll('a[role="link"], div[role="button"], span');
  for (const el of liensHaut) {
    if (!estVisible(el)) continue;
    const { premiereNorm } = texteElement(el);
    if (premiereNorm === nomNorm && (el.closest('a[href*="/me"]') || el.closest('a[role="link"]'))) {
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      afficherToast(`ℹ️ Déjà actif sur ${nomPage}`, "#1e3a8a", "#93c5fd");
      return { ok: true, status: "already", message: "Profil actif déjà identique" };
    }
  }

  let btnTous = trouverDansConteneurParTexte(zone, ["voir tous les profils", "see all profiles"]);
  if (!btnTous) {
    await sleep(600);
    btnTous = trouverDansConteneurParTexte(document.body, ["voir tous les profils", "see all profiles"]);
  }
  if (btnTous) {
    logPage("Clic 'Voir tous les profils'...");
    btnTous.click();
    await sleep(900);
  }

  for (let essai = 0; essai < 10; essai++) {
    const dlgs = Array.from(document.querySelectorAll('div[role="dialog"], div[role="menu"]')).filter(estVisible);
    const scope = dlgs[dlgs.length - 1] || document.body;
    const match = trouverDansConteneurParTexte(scope, [nomNorm]);
    if (match) {
      logPage(`Match menu profil trouvé pour '${nomPage}' → clic !`);
      signalerClic();
      match.click();
      await cliquerConfirmationSiPresente();
      await sleep(900);
      return { ok: true, status: "switched", message: "Basculé via menu profils" };
    }
    await sleep(300);
  }

  document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  logPage(`'${nomPage}' introuvable dans le menu profils !`);
  afficherToast(`⚠️ '${nomPage}' introuvable`, "#7c2d12", "#fdba74");
  return { ok: false, status: "error", message: `Page '${nomPage}' introuvable` };
}

async function scriptVerifierApresReload() {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const normaliser = (txt) =>
    String(txt || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/\s+/g, " ")
      .trim()
      .toLowerCase();

  await sleep(400);
  let encoreBascule = false;
  for (const el of document.querySelectorAll('div[role="button"], button, a[role="button"]')) {
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) continue;
    const t = normaliser(el.innerText || el.textContent || "");
    const a = normaliser(el.getAttribute("aria-label") || "");
    if (
      t === "bascule" || t === "basculer" || t === "bascule maintenant" || t === "basculer maintenant" ||
      a === "bascule" || a === "basculer" || a === "bascule maintenant" || a === "basculer maintenant"
    ) {
      encoreBascule = true;
      break;
    }
  }

  if (!encoreBascule) {
    return { ok: true, status: "switched", message: "Confirmé après rechargement" };
  }
  return { ok: false, status: "still_button", message: "Bouton 'Bascule' encore présent" };
}

async function traiterBasculePourOnglet(tabId) {
  const st = basculesEnCours.get(tabId);
  if (!st || st.enCours) return;
  if (Date.now() - st.ts > TTL_BASCULE_MS) {
    basculesEnCours.delete(tabId);
    return;
  }

  if (st.phase === "pending" && st.prevUrl) {
    try {
      const tCheck = await chrome.tabs.get(tabId);
      const uClean = nettoyerUrlSansHash((tCheck && tCheck.url) || "");
      if (uClean === st.prevUrl) return;
    } catch {
      basculesEnCours.delete(tabId);
      return;
    }
  }

  st.enCours = true;
  try {
    if (st.phase === "clicked") {
      logExt(`tabId=${tabId} vérif après clic...`);
      const injected = await chrome.scripting.executeScript({
        target: { tabId },
        injectImmediately: true,
        func: scriptVerifierApresReload
      });
      const res = injected && injected[0] && injected[0].result;
      if (res && res.ok) {
        await envoyerDoneBascule(tabId, st.token, true, res.status, res.message);
      } else if (res && res.status === "still_button") {
        await envoyerDoneBascule(tabId, st.token, false, "error", res.message);
      }
      return;
    }

    let nomPage = st.nom || "";
    if (!nomPage) {
      try {
        const resp = await fetch(`${ENDPOINT_PAGES_CMD_TAB}?token=${encodeURIComponent(st.token)}`, { method: "GET" });
        if (resp && resp.ok) {
          const data = await resp.json();
          if (data && data.cmd && data.cmd.nom) {
            nomPage = String(data.cmd.nom).trim();
          }
        }
      } catch {}
    }
    if (!nomPage) {
      logExt(`tabId=${tabId} abandonné : nomPage introuvable pour token=${st.token}`);
      basculesEnCours.delete(tabId);
      return;
    }

    st.nom = nomPage;
    st.phase = "running";
    st.ts = Date.now();
    logExt(`Injection scriptBasculeDansPage tabId=${tabId} (${nomPage})`);

    const injected = await chrome.scripting.executeScript({
      target: { tabId },
      injectImmediately: true,
      func: scriptBasculeDansPage,
      args: [st.token, st.nom, st.prevUrl || ""]
    });
    const res = injected && injected[0] && injected[0].result;
    if (res && res.status === "old_page") {
      logExt(`tabId=${tabId} encore sur ancienne Page, attente navigation...`);
      st.phase = "pending";
      return;
    }
    if (res && typeof res.ok === "boolean") {
      await envoyerDoneBascule(tabId, st.token, res.ok, res.status || "switched", res.message || "");
    } else {
      logExt(`tabId=${tabId} executeScript retourné vide (reload en cours ?)`);
    }
  } catch (err) {
    const errMsg = String(err && err.message ? err.message : err);
    logExt(`Erreur executeScript tabId=${tabId} phase=${st.phase}: ${errMsg}`);
    if (st.phase !== "clicked") {
      st.phase = "pending";
      if (!st.nbEssais) st.nbEssais = 0;
      st.nbEssais += 1;
      if (st.nbEssais >= 3) {
        await envoyerDoneBascule(tabId, st.token, false, "error", errMsg);
      }
    }
  } finally {
    const cur = basculesEnCours.get(tabId);
    if (cur) cur.enCours = false;
  }
}

// ======================= MODULE MENTIONS @ARTISTE (8769) =======================

function logMentions(msg) {
  dernierLogMentionTs = Date.now();
  try {
    fetch(ENDPOINT_MENTIONS_LOG, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ profil_dir: monProfilDir, msg: String(msg || "") })
    }).catch(() => {});
  } catch {}
}

async function verifierEtLierBindMentions(rawUrl, tabId) {
  if (!rawUrl || !rawUrl.startsWith(ENDPOINT_MENTIONS_BIND)) return false;
  let u;
  try {
    u = new URL(rawUrl);
  } catch {
    return false;
  }
  const profilDir = (u.searchParams.get("profil") || "").trim();
  if (!profilDir) return false;

  const now = Date.now();
  if (now - (derniersBindsMentions.get(profilDir) || 0) < 2000) {
    await fermerOuRemplacerOngletBind(tabId);
    return true;
  }
  derniersBindsMentions.set(profilDir, now);

  await identiteReady;
  monProfilDir = profilDir;
  try {
    await chrome.storage.local.set({ bm_profil_dir: monProfilDir });
  } catch {}

  const ck = await lireCookiesActeurFb();
  try {
    await fetch(ENDPOINT_MENTIONS_BIND_EXT, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ext_id: monExtId,
        profil_dir: monProfilDir,
        profil: monProfil,
        c_user: ck.c_user,
        i_user: ck.i_user
      })
    });
  } catch {}

  await fermerOuRemplacerOngletBind(tabId);
  return true;
}

async function envoyerDoneMentions(token, action, ok, status, message, extra = {}) {
  const ck = await lireCookiesActeurFb();
  try {
    await fetch(ENDPOINT_MENTIONS_DONE, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        token,
        action,
        ok,
        status,
        message,
        c_user: ck.c_user,
        i_user: ck.i_user,
        meta: ck.i_user_meta,
        ...extra
      })
    });
  } catch {}
}

async function scriptLireFollowersSurPageArtiste() {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const normaliser = (txt) =>
    String(txt || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/[\u2018\u2019\u02bc]/g, "'")
      .replace(/\u00a0/g, " ")
      .replace(/\s+/g, " ")
      .trim()
      .toLowerCase();

  const parserNombreFollowers = (texte) => {
    const s = normaliser(texte);
    const m = s.match(/(\d+(?:[., ]\d+)*)\s*(k|m)?\s*(?:de\s*|d')?(?:followers?|abonnes?|suivi(?:e|s)?\s+par)/i);
    if (!m) return 0;
    let numStr = m[1].replace(/\s+/g, "");
    const unit = (m[2] || "").toLowerCase();
    if (unit === "k" || unit === "m") {
      numStr = numStr.replace(",", ".");
      const val = parseFloat(numStr);
      if (Number.isNaN(val)) return 0;
      return Math.round(val * (unit === "m" ? 1000000 : 1000));
    }
    numStr = numStr.replace(/[.,]/g, "");
    const val = parseInt(numStr, 10);
    return Number.isNaN(val) ? 0 : val;
  };

  for (let i = 0; i < 24; i++) {
    await sleep(450);
    const links = Array.from(document.querySelectorAll("a, span, div"));
    for (const el of links) {
      const t = el.innerText || "";
      if (!t || t.length > 80) continue;
      if (/followers?|abonn[eé]s?/i.test(t)) {
        const nb = parserNombreFollowers(t);
        if (nb > 0) {
          return { ok: true, followers: nb, brut: t.replace(/\s+/g, " ").trim() };
        }
      }
    }
    const bodyHead = ((document.body && document.body.innerText) || "").slice(0, 2500);
    const nbBody = parserNombreFollowers(bodyHead);
    if (nbBody > 0) {
      return { ok: true, followers: nbBody, brut: "body" };
    }
  }
  return { ok: false, followers: 0, brut: "" };
}

async function lireFollowersViaLienFb(lienFb) {
  if (!lienFb) return { ok: false, followers: 0 };
  let tabId = null;
  try {
    const created = await chrome.tabs.create({ url: lienFb, active: false });
    tabId = created ? created.id : null;
    if (tabId === null || tabId === undefined) return { ok: false, followers: 0 };

    for (let i = 0; i < 20; i++) {
      await new Promise((r) => setTimeout(r, 500));
      try {
        const t = await chrome.tabs.get(tabId);
        if (t && t.status === "complete") break;
      } catch {
        break;
      }
    }
    const injected = await chrome.scripting.executeScript({
      target: { tabId },
      injectImmediately: true,
      func: scriptLireFollowersSurPageArtiste
    });
    const res = injected && injected[0] && injected[0].result;
    return res || { ok: false, followers: 0 };
  } catch {
    return { ok: false, followers: 0 };
  } finally {
    if (tabId !== null && tabId !== undefined) {
      try {
        await chrome.tabs.remove(tabId);
      } catch {}
    }
  }
}

async function scriptPreparerMentionDansPage(cfg) {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const normaliser = (txt) =>
    String(txt || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/[\u2018\u2019\u02bc]/g, "'")
      .replace(/\u00a0/g, " ")
      .replace(/\s+/g, " ")
      .trim()
      .toLowerCase();

  const logM = (m) => {
    try {
      chrome.runtime.sendMessage({ type: "bm_mentions_log", msg: String(m || "") });
    } catch {}
  };

  try {
    const parserFollowersTexte = (texte) => {
      const s = normaliser(texte);
      const m = s.match(/(\d+(?:[., ]\d+)*)\s*(k|m)?\s*(?:de\s*|d')?(?:followers?|abonnes?)/i);
      if (!m) return 0;
      let numStr = m[1].replace(/\s+/g, "");
      const unit = (m[2] || "").toLowerCase();
      if (unit === "k" || unit === "m") {
        numStr = numStr.replace(",", ".");
        const val = parseFloat(numStr);
        return Number.isNaN(val) ? 0 : Math.round(val * (unit === "m" ? 1000000 : 1000));
      }
      numStr = numStr.replace(/[.,]/g, "");
      const val = parseInt(numStr, 10);
      return Number.isNaN(val) ? 0 : val;
    };

    const afficherToast = (texte, bg = "#1e3a8a", fg = "#e0f2fe") => {
      if (!document.documentElement) return;
      let box = document.getElementById("bm-switch-toast");
      if (!box) {
        box = document.createElement("div");
        box.id = "bm-switch-toast";
        box.style.position = "fixed";
        box.style.right = "18px";
        box.style.bottom = "18px";
        box.style.zIndex = "2147483647";
        box.style.padding = "10px 14px";
        box.style.borderRadius = "8px";
        box.style.fontFamily = "Segoe UI, Arial, sans-serif";
        box.style.fontSize = "13px";
        box.style.fontWeight = "600";
        box.style.boxShadow = "0 4px 16px rgba(0,0,0,0.45)";
        box.style.border = "1px solid rgba(255,255,255,0.2)";
        box.style.pointerEvents = "none";
        document.documentElement.appendChild(box);
      }
      box.style.background = bg;
      box.style.color = fg;
      box.textContent = texte;
      box.style.display = "block";
      clearTimeout(box._timer);
      box._timer = setTimeout(() => { if (box) box.style.display = "none"; }, 6000);
    };

    const estVisible = (el) => {
      if (!el || !el.getBoundingClientRect) return false;
      const r = el.getBoundingClientRect();
      if (r.width < 2 || r.height < 2) return false;
      const st = window.getComputedStyle(el);
      return st.display !== "none" && st.visibility !== "hidden" && st.opacity !== "0";
    };

    const detecterBlocus = () => {
      const url = (window.location.href || "").toLowerCase();
      if (url.includes("/checkpoint") || url.includes("/login")) {
        return `URL bloquée / connexion requise : ${window.location.href}`;
      }
      const bodyTxt = normaliser((document.body && document.body.innerText) || "").slice(0, 4000);
      const marqueurs = [
        "temporairement bloque",
        "action bloquee",
        "vous ne pouvez pas utiliser cette fonctionnalite",
        "votre compte est restreint",
        "nous avons suspendu",
        "temporarily blocked",
        "you're temporarily blocked",
        "account restricted",
        "we suspended"
      ];
      for (const mq of marqueurs) {
        if (bodyTxt.includes(mq)) return `Blocus Facebook détecté ('${mq}')`;
      }
      return "";
    };

    const blocusInitial = detecterBlocus();
    if (blocusInitial) {
      afficherToast(`🛑 ${blocusInitial}`, "#7f1d1d", "#fecaca");
      logM(`🛑 BLOCUS : ${blocusInitial}`);
      return { ok: false, status: "blocked", message: blocusInitial };
    }

    const estReapply = Boolean(cfg.reapply_only);
    const finishHomonyme = Boolean(cfg.finish_homonyme);
    const margePct = Math.max(1, Number(cfg.marge_followers_pct || 15));
    const margeMin = Math.max(5, Number(cfg.marge_followers_min || 30));

    if (!estReapply && !finishHomonyme) {
      const dlgsOuverts = Array.from(document.querySelectorAll('div[role="dialog"]')).filter(estVisible);
      for (const dlg of dlgsOuverts) {
        if (dlg.querySelector('div[role="textbox"][contenteditable="true"]')) {
          const btnClose = dlg.querySelector('[aria-label="Fermer"], [aria-label="Close"]');
          if (btnClose && estVisible(btnClose)) {
            btnClose.click();
            await sleep(450);
          } else {
            document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
            await sleep(450);
          }
        }
      }
    }

    const artistes = Array.isArray(cfg.artistes) ? cfg.artistes : [];
    const cibleForcee = String(cfg.artiste_cible || "").trim();
    const filtrePost = normaliser(cfg.texte_recherche_post || "");
    const STOP_WORDS = new Set(["avec", "donnez", "svp", "qui", "est", "pour", "dans", "sur", "mais", "elle", "il", "les", "des", "une", "un", "la", "le", "son", "ses", "nos", "vos", "tres", "trop"]);

    const variantesBd = [];
    for (const art of artistes) {
      const listeV = [art.nom, art.ecriture, art.ecriture2, art.ecriture3].filter(Boolean);
      for (const v of listeV) {
        const vn = normaliser(v);
        if (vn.length >= 2) {
          variantesBd.push({
            id: art.id || null,
            nom: art.nom,
            nom_mention: String(art.nom_mention || "").trim(),
            lien_fb: String(art.lien_fb || "").trim(),
            nb_followers: Number(art.nb_followers || 0),
            variante: v,
            vn,
            toutes: listeV
          });
        }
      }
    }
    variantesBd.sort((a, b) => b.vn.length - a.vn.length);

    const extraireTexteBrutSansLiens = (container) => {
      const parts = [];
      const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT, null);
      let node;
      while ((node = walker.nextNode())) {
        const parent = node.parentElement;
        if (!parent || parent.closest("a[href]")) continue;
        if (node.nodeValue && node.nodeValue.trim()) {
          parts.push(node.nodeValue.replace(/\u00a0/g, " "));
        }
      }
      return parts.join(" ");
    };

    const trouverInfosBdPourCible = (nom) => {
      const nn = normaliser(nom);
      for (const item of variantesBd) {
        if (normaliser(item.nom) === nn || item.vn === nn) {
          return {
            id: item.id,
            nom_mention: item.nom_mention,
            lien_fb: item.lien_fb,
            nb_followers: item.nb_followers
          };
        }
      }
      return { id: null, nom_mention: "", lien_fb: "", nb_followers: 0 };
    };

    const trouverSpanMention = (textbox, texteNormAttendu) => {
      const spans = Array.from(textbox.querySelectorAll('span[spellcheck="false"][data-lexical-text="true"]'));
      for (const sp of spans) {
        if (normaliser(sp.innerText || sp.textContent || "") === texteNormAttendu) {
          return sp;
        }
      }
      return null;
    };

    const raccourcirMentionSiNecessaire = async (textbox, nomCompletInsere, nomCourtVoulu) => {
      const pleinClean = String(nomCompletInsere || "").replace(/\u00a0/g, " ").replace(/\s+/g, " ").trim();
      const courtClean = String(nomCourtVoulu || "").replace(/\u00a0/g, " ").replace(/\s+/g, " ").trim();
      if (!courtClean) return { ok: true, skipped: true };

      const pleinNorm = normaliser(pleinClean);
      const courtNorm = normaliser(courtClean);
      if (pleinNorm === courtNorm) return { ok: true, skipped: true };

      if (!pleinNorm.startsWith(courtNorm + " ")) {
        logM(`⚠️ nom_mention '${courtClean}' ne correspond pas au début de '${pleinClean}' → raccourcissement ignoré.`);
        return { ok: false, skipped: true, reason: "prefix_mismatch" };
      }

      const motsPleins = pleinClean.split(" ").filter(Boolean);
      const motsCourts = courtClean.split(" ").filter(Boolean);
      const nbMotsAEnlever = motsPleins.length - motsCourts.length;
      if (nbMotsAEnlever <= 0 || nbMotsAEnlever > 5) {
        return { ok: true, skipped: true };
      }

      logM(`Raccourcissement mention : '${pleinClean}' → '${courtClean}' (${nbMotsAEnlever} mot(s) à retirer)...`);

      const placerCurseurFinMention = (attenduNorm) => {
        const sp = trouverSpanMention(textbox, attenduNorm);
        if (sp && sp.firstChild && sp.firstChild.nodeType === Node.TEXT_NODE) {
          const node = sp.firstChild;
          const end = (node.nodeValue || "").length;
          const r = document.createRange();
          r.setStart(node, end);
          r.setEnd(node, end);
          const sel = window.getSelection();
          sel.removeAllRanges();
          sel.addRange(r);
          return { node, text: node.nodeValue || "" };
        }
        return null;
      };

      textbox.focus();
      await sleep(150);

      let attenduCourant = pleinClean;
      for (let k = 0; k < nbMotsAEnlever; k++) {
        const motsCourants = attenduCourant.split(" ").filter(Boolean);
        const motARetirer = motsCourants[motsCourants.length - 1];
        const cibleCourante = motsCourants.slice(0, -1).join(" ");
        const placed = placerCurseurFinMention(normaliser(attenduCourant));
        if (!placed) {
          logM(`⚠️ span[spellcheck="false"] introuvable pour '${attenduCourant}'.`);
          return { ok: false, skipped: false, reason: "span_not_found" };
        }

        const avant = (textbox.innerText || "").replace(/\u00a0/g, " ").trim();
        let apres = avant;
        let methode = "";

        textbox.dispatchEvent(new KeyboardEvent("keydown", {
          key: "Backspace", code: "Backspace", keyCode: 8, which: 8, bubbles: true, cancelable: true
        }));
        textbox.dispatchEvent(new KeyboardEvent("keyup", {
          key: "Backspace", code: "Backspace", keyCode: 8, which: 8, bubbles: true
        }));
        await sleep(250);
        apres = (textbox.innerText || "").replace(/\u00a0/g, " ").trim();
        if (apres !== avant) methode = "keydown_Backspace";

        if (apres === avant) {
          textbox.dispatchEvent(new InputEvent("beforeinput", {
            inputType: "deleteContentBackward", bubbles: true, cancelable: true
          }));
          await sleep(250);
          apres = (textbox.innerText || "").replace(/\u00a0/g, " ").trim();
          if (apres !== avant) methode = "beforeinput";
        }

        if (apres === avant) {
          const nodeText = placed.node.nodeValue || "";
          const suffixeRegex = new RegExp(`\\s+${motARetirer.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}$`, "i");
          const mSuf = nodeText.match(suffixeRegex);
          if (mSuf && mSuf.index !== undefined) {
            const rs = document.createRange();
            rs.setStart(placed.node, mSuf.index);
            rs.setEnd(placed.node, nodeText.length);
            const sel = window.getSelection();
            sel.removeAllRanges();
            sel.addRange(rs);
            await sleep(120);
            document.execCommand("delete", false, null);
            await sleep(280);
            apres = (textbox.innerText || "").replace(/\u00a0/g, " ").trim();
            if (apres !== avant) methode = "range_delete_suffix";
          }
        }

        const resteBleu = Boolean(trouverSpanMention(textbox, normaliser(cibleCourante)));
        logM(`  Mot #${k + 1} (${methode || "AUCUN"}) : resteBleu=${resteBleu} | texte=${JSON.stringify(apres.slice(0, 140))}`);

        if (apres === avant) {
          logM("⚠️ Aucune méthode JS n'a retiré le mot.");
          return { ok: false, skipped: false, reason: "js_delete_ignored" };
        }
        if (!resteBleu) {
          logM(`⚠️ Après suppression, '${cibleCourante}' n'est plus un span bleu !`);
          return { ok: false, skipped: false, reason: "mention_broken" };
        }
        attenduCourant = cibleCourante;
      }

      logM(`✓ Raccourcissement réussi ! HTML=${(textbox.innerHTML || "").slice(0, 320)}`);
      return { ok: true, skipped: false };
    };

    if (estReapply) {
      let tbOuvert = null;
      for (const d of Array.from(document.querySelectorAll('div[role="dialog"]')).filter(estVisible)) {
        const tb = d.querySelector('div[role="textbox"][contenteditable="true"]');
        if (tb && estVisible(tb)) {
          tbOuvert = tb;
          break;
        }
      }
      if (!tbOuvert) {
        return { ok: false, status: "no_dialog", message: "Aucune modale d'édition ouverte pour refaire la mention." };
      }

      const spansBleus = Array.from(tbOuvert.querySelectorAll('span[spellcheck="false"][data-lexical-text="true"]'));
      for (const sp of spansBleus) {
        const nomActuel = (sp.innerText || sp.textContent || "").replace(/\u00a0/g, " ").trim();
        if (!nomActuel) continue;
        const infoBd = trouverInfosBdPourCible(cibleForcee || nomActuel);
        if (infoBd.nom_mention) {
          if (normaliser(nomActuel) === normaliser(infoBd.nom_mention)) {
            afficherToast(`✓ Déjà raccourci en '${infoBd.nom_mention}'`, "#14532d", "#86efac");
            return {
              ok: true,
              status: "ready_to_validate",
              message: `Mention déjà exacte : '${infoBd.nom_mention}'`,
              artiste_id: infoBd.id,
              cible: nomActuel,
              nom_mention: infoBd.nom_mention
            };
          }
          const resTrim = await raccourcirMentionSiNecessaire(tbOuvert, nomActuel, infoBd.nom_mention);
          if (resTrim.ok && !resTrim.skipped) {
            afficherToast(`✓ Mention raccourcie → ${infoBd.nom_mention}`, "#14532d", "#86efac");
            return {
              ok: true,
              status: "ready_to_validate",
              message: `Mention bleue raccourcie en '${infoBd.nom_mention}' (NON enregistrée).`,
              artiste_id: infoBd.id,
              cible: nomActuel,
              nom_mention: infoBd.nom_mention
            };
          }
          return {
            ok: false,
            status: "trim_failed",
            message: `Impossible de raccourcir '${nomActuel}' → '${infoBd.nom_mention}' (${resTrim.reason || "erreur"}).`
          };
        }
      }
      logM("Refaire mention : aucun span bleu existant, recherche de texte brut dans la modale ouverte...");
    }

    let trouve = null;
    let textbox = null;

    if (finishHomonyme) {
      for (const d of Array.from(document.querySelectorAll('div[role="dialog"]')).filter(estVisible)) {
        const tb = d.querySelector('div[role="textbox"][contenteditable="true"]');
        if (tb && estVisible(tb)) {
          textbox = tb;
          break;
        }
      }
      if (!textbox) {
        return { ok: false, status: "no_dialog", message: "Modale d'édition fermée pendant la lecture des abonnés." };
      }
      const cOrig = String(cfg.homonyme_cible || cibleForcee || "").trim();
      const infoBd = trouverInfosBdPourCible(cOrig);
      trouve = {
        artiste_id: cfg.homonyme_artiste_id || infoBd.id,
        cible: cOrig,
        nom_mention: cfg.homonyme_nom_mention || infoBd.nom_mention || "",
        lien_fb: cfg.homonyme_lien_fb || infoBd.lien_fb || "",
        nb_followers: Number(cfg.homonyme_nb_followers || infoBd.nb_followers || 0),
        texteBrut: `@${cOrig}`,
        variantes: [cOrig],
        extrait: (textbox.innerText || "").slice(0, 140),
        source: "homonyme_followers"
      };
    } else if (estReapply) {
      for (const d of Array.from(document.querySelectorAll('div[role="dialog"]')).filter(estVisible)) {
        const tb = d.querySelector('div[role="textbox"][contenteditable="true"]');
        if (tb && estVisible(tb)) {
          textbox = tb;
          break;
        }
      }
      if (textbox) {
        const txtBrut = extraireTexteBrutSansLiens(textbox);
        let cible = cibleForcee;
        let texteBrut = cibleForcee;
        let variantes = [cibleForcee].filter(Boolean);
        if (!cible && txtBrut.includes("@")) {
          const mAt = txtBrut.match(/@([^\s@#.,!?;:()[\]{}]+(?:\s+[^\s@#.,!?;:()[\]{}]+){0,3})/);
          if (mAt) {
            cible = mAt[1].trim();
            texteBrut = `@${cible}`;
            variantes = [cible];
          }
        }
        if (cible) {
          const infoBd = trouverInfosBdPourCible(cible);
          trouve = {
            cible,
            nom_mention: infoBd.nom_mention,
            artiste_id: infoBd.id,
            lien_fb: infoBd.lien_fb,
            nb_followers: infoBd.nb_followers,
            texteBrut,
            variantes,
            extrait: (textbox.innerText || "").slice(0, 140),
            source: "reapply"
          };
        }
      }
    }

    if (!trouve) {
      logM(`Chargement des posts sur ${window.location.href}...`);
      for (let i = 0; i < 30; i++) {
        const b = detecterBlocus();
        if (b) return { ok: false, status: "blocked", message: b };
        const nbM = document.querySelectorAll('[data-ad-preview="message"], [data-ad-comet-preview="message"]').length;
        const nbP = document.querySelectorAll('[aria-posinset]').length;
        if (nbM > 0 || nbP > 0) break;
        await sleep(400);
      }
      await sleep(900);

      const cliquerVoirPlusDansZone = async (zone) => {
        const btns = Array.from(zone.querySelectorAll('div[role="button"], span[role="button"], button'));
        for (const b of btns) {
          if (!estVisible(b)) continue;
          const t = normaliser(b.innerText || b.textContent || "");
          if (t === "voir plus" || t === "see more" || t.endsWith("voir plus") || t.endsWith("see more")) {
            logM("Clic 'Voir plus' pour lire tout le post...");
            b.click();
            await sleep(350);
            return true;
          }
        }
        return false;
      };

      const extraireArtisteApresAt = (texteSansLiens) => {
        const idxAt = texteSansLiens.indexOf("@");
        if (idxAt === -1) return null;
        const apresRaw = texteSansLiens.slice(idxAt + 1);
        const apresClean = apresRaw.replace(/^\s+/, "");
        const apresNorm = normaliser(apresClean);
        if (!apresNorm) return null;

        for (const item of variantesBd) {
          if (apresNorm === item.vn || apresNorm.startsWith(item.vn + " ") ||
              apresNorm.startsWith(item.vn + ".") || apresNorm.startsWith(item.vn + ",") ||
              apresNorm.startsWith(item.vn + "!") || apresNorm.startsWith(item.vn + "?")) {
            const brut = apresClean.slice(0, item.variante.length).replace(/[.,!?;:]+$/, "").trim();
            return {
              artiste_id: item.id,
              cible: item.nom,
              nom_mention: item.nom_mention,
              lien_fb: item.lien_fb,
              nb_followers: item.nb_followers,
              texteBrut: `@${brut}`,
              variantes: item.toutes,
              source: "bm.db"
            };
          }
        }

        const brutSegment = apresClean.split(/[.,!?;:\r\n()[\]{}]/)[0] || "";
        const mots = brutSegment.trim().split(/\s+/).filter(Boolean);
        const gardes = [];
        for (const mot of mots) {
          if (!/[a-zA-Z0-9À-ÿ]/.test(mot)) break;
          const mn = normaliser(mot);
          if (gardes.length >= 1 && STOP_WORDS.has(mn)) break;
          gardes.push(mot);
          if (gardes.length >= 4) break;
        }
        if (gardes.length === 0) return null;
        const nomExtrait = gardes.join(" ").replace(/[.,!?;:]+$/, "").trim();
        if (nomExtrait.length < 2) return null;
        return {
          artiste_id: null,
          cible: nomExtrait,
          nom_mention: "",
          lien_fb: "",
          nb_followers: 0,
          texteBrut: `@${nomExtrait}`,
          variantes: [nomExtrait],
          source: "@brut"
        };
      };

      const trouverBoutonActionsEtCarteComplete = (zone) => {
        let btnTrouve = null;
        let btnLabel = "";
        let cardComplete = null;
        let cur = zone;

        for (let depth = 0; depth < 20 && cur && cur !== document.body; depth++) {
          if (!btnTrouve) {
            const btnPrecis = cur.querySelector(
              '[aria-label*="Actions pour cette publication" i], ' +
              '[aria-label*="Actions sur cette publication" i], ' +
              '[aria-label*="Actions pour ce post" i], ' +
              '[aria-label*="Actions for this post" i], ' +
              '[aria-label*="Plus d\'options" i], ' +
              '[aria-label*="More options" i]'
            );
            if (btnPrecis && estVisible(btnPrecis)) {
              btnTrouve = btnPrecis;
              btnLabel = btnPrecis.getAttribute("aria-label") || "";
            } else {
              const isPostAttr = cur.hasAttribute("aria-posinset") ||
                cur.getAttribute("role") === "article" ||
                String(cur.getAttribute("data-pagelet") || "").startsWith("FeedUnit");
              if (isPostAttr) {
                const menus = Array.from(cur.querySelectorAll('[aria-haspopup="menu"][role="button"]')).filter(estVisible);
                if (menus.length > 0) {
                  btnTrouve = menus[0];
                  btnLabel = menus[0].getAttribute("aria-label") || "(menu)";
                }
              }
            }
          }

          if (btnTrouve) {
            const aFooter = Boolean(
              cur.querySelector(
                '[aria-label*="Commenter" i], [aria-label*="Comment" i], ' +
                '[aria-label*="J\'aime" i], [aria-label*="J’aime" i], [aria-label*="Like" i]'
              )
            );
            if (cur.hasAttribute("aria-posinset") || String(cur.getAttribute("data-pagelet") || "").startsWith("FeedUnit") || aFooter) {
              cardComplete = cur;
              if (cur.hasAttribute("aria-posinset") || String(cur.getAttribute("data-pagelet") || "").startsWith("FeedUnit")) {
                break;
              }
            }
          }
          cur = cur.parentElement;
        }
        if (!btnTrouve) return null;
        return { card: cardComplete || cur, btn: btnTrouve, label: btnLabel };
      };

      const maxSansProgres = Math.max(0, Number(cfg.scroll_max_sans_progres ?? 25));
      const limiteGlobale = Math.max(0, Number(cfg.scroll_limite_globale ?? 250));
      const scrollPasPx = Math.max(200, Number(cfg.scroll_pas_px || 1000));
      const scrollDelaiMs = Math.max(250, Number(cfg.scroll_delai_ms || 900));
      const scrollDelaiRebondMs = Math.max(500, Number(cfg.scroll_delai_rebond_ms || 1700));

      const getScrollHeight = () => Math.max(
        (document.documentElement && document.documentElement.scrollHeight) || 0,
        (document.body && document.body.scrollHeight) || 0
      );

      const getMaxPosinset = () => {
        let mx = 0;
        for (const el of document.querySelectorAll("[aria-posinset]")) {
          const v = parseInt(el.getAttribute("aria-posinset") || "0", 10);
          if (!Number.isNaN(v) && v > mx) mx = v;
        }
        return mx;
      };

      const zonesDejaDepliees = new WeakSet();
      const zonesDejaLoguees = new WeakSet();
      let nbBloques = 0;
      let nbSansProgres = 0;
      let scrollTry = 0;
      let maxScrollY = -1;
      let maxScrollHeight = -1;
      let maxMessages = -1;
      let maxPosSeen = -1;

      while (true) {
        scrollTry++;
        const blScroll = detecterBlocus();
        if (blScroll) return { ok: false, status: "blocked", message: blScroll };

        const nbArticles = document.querySelectorAll('[role="article"]').length;
        const nbPos = document.querySelectorAll("[aria-posinset]").length;
        const maxPosActuel = getMaxPosinset();
        const msgNodes = Array.from(document.querySelectorAll('[data-ad-preview="message"], [data-ad-comet-preview="message"]'));
        const curY = Math.round(window.scrollY);
        const curH = getScrollHeight();

        if (scrollTry === 1) {
          maxScrollY = curY;
          maxScrollHeight = curH;
          maxMessages = msgNodes.length;
          maxPosSeen = maxPosActuel;
          nbSansProgres = 0;
        } else {
          const aProgresse =
            msgNodes.length > maxMessages ||
            maxPosActuel > maxPosSeen ||
            curY > maxScrollY + 40 ||
            curH > maxScrollHeight + 40;
          if (aProgresse) {
            nbSansProgres = 0;
            if (msgNodes.length > maxMessages) maxMessages = msgNodes.length;
            if (maxPosActuel > maxPosSeen) maxPosSeen = maxPosActuel;
            if (curY > maxScrollY) maxScrollY = curY;
            if (curH > maxScrollHeight) maxScrollHeight = curH;
          } else {
            nbSansProgres++;
          }
        }

        const infoSansProgres = maxSansProgres > 0 ? `${nbSansProgres}/${maxSansProgres}` : `${nbSansProgres}`;
        logM(`Scan #${scrollTry} (scrollY=${curY}, H=${curH}, sansProgrès=${infoSansProgres}) : articles=${nbArticles}, posinset=${nbPos}, maxPos=${maxPosActuel}, messages=${msgNodes.length}`);

        const zones = msgNodes.length > 0
          ? msgNodes
          : Array.from(document.querySelectorAll('[aria-posinset] [dir="auto"], [role="article"] [dir="auto"]'));

        for (const zone of zones) {
          if (!estVisible(zone)) continue;
          if (zone.closest('div[role="dialog"]')) continue;
          if (zone.closest("form")) continue;

          if (!zonesDejaDepliees.has(zone)) {
            zonesDejaDepliees.add(zone);
            await cliquerVoirPlusDansZone(zone);
          }

          const texteComplet = (zone.innerText || "").replace(/\u00a0/g, " ").trim();
          if (!texteComplet) continue;
          if (filtrePost && !normaliser(texteComplet).includes(filtrePost)) continue;

          const texteSansLiens = extraireTexteBrutSansLiens(zone);
          if (!zonesDejaLoguees.has(zone) && texteComplet.includes("@")) {
            zonesDejaLoguees.add(zone);
            const aUnAtBrut = texteSansLiens.includes("@");
            logM(`  Post @ (${aUnAtBrut ? "BRUT non-tagué" : "déjà bleu <a>"}) : ${texteComplet.slice(0, 90)}`);
          }

          let matchInfo = null;
          if (cibleForcee) {
            const cn = normaliser(cibleForcee);
            if (normaliser(texteSansLiens).includes(cn)) {
              const texteBrut = normaliser(texteSansLiens).includes(`@${cn}`) ? `@${cibleForcee}` : cibleForcee;
              const infoBd = trouverInfosBdPourCible(cibleForcee);
              matchInfo = {
                artiste_id: infoBd.id,
                cible: cibleForcee,
                nom_mention: infoBd.nom_mention,
                lien_fb: infoBd.lien_fb,
                nb_followers: infoBd.nb_followers,
                texteBrut,
                variantes: [cibleForcee],
                source: "manuel"
              };
            }
          } else if (texteSansLiens.includes("@")) {
            matchInfo = extraireArtisteApresAt(texteSansLiens);
          }

          if (!matchInfo) continue;

          const foundBtn = trouverBoutonActionsEtCarteComplete(zone);
          if (!foundBtn) {
            logM(`  Post '@${matchInfo.cible}' trouvé mais bouton '...' introuvable.`);
            continue;
          }

          trouve = {
            zone,
            card: foundBtn.card,
            btnActions: foundBtn.btn,
            btnLabel: foundBtn.label,
            extrait: texteComplet.slice(0, 140),
            ...matchInfo
          };
          break;
        }

        if (trouve) break;

        if (maxSansProgres > 0 && nbSansProgres >= maxSansProgres) {
          logM(`Arrêt : ${nbSansProgres} scans consécutifs sans nouveau post ni avance.`);
          break;
        }
        if (limiteGlobale > 0 && scrollTry >= limiteGlobale) {
          logM(`Arrêt : limite globale atteinte (${limiteGlobale} scans).`);
          break;
        }

        const yAvant = Math.round(window.scrollY);
        const hAvant = getScrollHeight();
        window.scrollBy(0, scrollPasPx);
        await sleep(scrollDelaiMs);
        const yApres = Math.round(window.scrollY);
        const hApres = getScrollHeight();

        if (Math.abs(yApres - yAvant) < 40) {
          nbBloques++;
          const recul = nbBloques >= 2 ? 1100 : 650;
          const attenteBas = nbBloques >= 2 ? scrollDelaiRebondMs : Math.min(scrollDelaiRebondMs, 1200);
          logM(`↪ Scroll bloqué (y:${yAvant}→${yApres}, H:${hAvant}→${hApres}, sansProgrès=${infoSansProgres}) → remontée -${recul}px puis redescente...`);
          window.scrollBy(0, -recul);
          window.dispatchEvent(new Event("scroll"));
          await sleep(550);
          const hCible = getScrollHeight();
          window.scrollTo(0, hCible);
          window.dispatchEvent(new Event("scroll"));
          await sleep(attenteBas);
          logM(`↪ Rebond fini (scrollY=${Math.round(window.scrollY)}, H=${getScrollHeight()})`);
        } else {
          nbBloques = 0;
        }
      }

      if (!trouve) {
        const msg = `Aucun post avec @ brut non-tagué trouvé (${scrollTry} scans, ${Math.max(0, maxMessages)} messages vus, maxPos=${Math.max(0, maxPosSeen)}, ${nbSansProgres} essais sans progrès).`;
        afficherToast(`⚠️ ${msg}`, "#7c2d12", "#ffedd5");
        logM(msg);
        return { ok: false, status: "no_post", message: msg };
      }

      document.querySelectorAll('[data-bm-post-cible="1"]').forEach(el => el.removeAttribute("data-bm-post-cible"));
      if (trouve.card) {
        trouve.card.setAttribute("data-bm-post-cible", "1");
      }

      logM(`Post sélectionné (${trouve.source}) → cible='${trouve.cible}' | nom_mention='${trouve.nom_mention || "(aucun)"}' | followers_bd=${trouve.nb_followers || 0} | btn='${trouve.btnLabel}'`);
      logM(`Extrait : ${trouve.extrait}`);
      trouve.btnActions.scrollIntoView({ block: "center" });
      await sleep(500);

      trouve.btnActions.click();

      let menuOuvert = null;
      let btnModifier = null;
      for (let i = 0; i < 32; i++) {
        await sleep(250);
        const menus = Array.from(document.querySelectorAll('[role="menu"]')).filter(estVisible);
        if (menus.length > 0) {
          menuOuvert = menus[menus.length - 1];
          const items = Array.from(menuOuvert.querySelectorAll('[role="menuitem"]')).filter(estVisible);
          for (const it of items) {
            const t = normaliser(it.innerText || it.textContent || "");
            if (t === "modifier la publication" || t === "edit post" ||
                t.startsWith("modifier la publication") || t.startsWith("edit post")) {
              btnModifier = it;
              break;
            }
          }
          if (!btnModifier) {
            for (const it of items) {
              const t = normaliser(it.innerText || it.textContent || "");
              if (t === "modifier" || t === "edit") {
                btnModifier = it;
                break;
              }
            }
          }
          if (btnModifier) break;
        }
      }

      if (!btnModifier) {
        if (menuOuvert) {
          document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
        }
        const msg = menuOuvert
          ? "Option 'Modifier la publication' absente du menu '...' ouvert."
          : "Menu '...' ne s'est pas ouvert après 8s.";
        logM(msg);
        return { ok: false, status: "no_edit_btn", message: msg };
      }

      const labelModif = (btnModifier.innerText || "").replace(/\s+/g, " ").trim().slice(0, 50);
      logM(`Clic strict dans [role="menu"] sur : '${labelModif}'`);
      btnModifier.click();

      for (let i = 0; i < 25; i++) {
        await sleep(300);
        const dlgs = Array.from(document.querySelectorAll('div[role="dialog"]')).filter(estVisible);
        for (const d of dlgs) {
          const tb = d.querySelector('div[role="textbox"][contenteditable="true"]');
          if (tb && estVisible(tb)) {
            textbox = tb;
            break;
          }
        }
        if (textbox) break;
      }
    }

    if (!textbox) {
      const msg = "Zone d'édition introuvable dans la modale.";
      logM(msg);
      return { ok: false, status: "no_textbox", message: msg };
    }

    let options = [];
    if (finishHomonyme) {
      options = Array.from(
        document.querySelectorAll('[role="listbox"] [role="option"], ul[role="listbox"] li, div[role="option"]')
      ).filter(estVisible);
    }

    if (options.length === 0) {
      const texteOriginal = (textbox.innerText || "").replace(/\u00a0/g, " ").trim();
      if (!finishHomonyme) {
        logM(`Texte original dans l'éditeur : ${JSON.stringify(texteOriginal.slice(0, 220))}`);
      }

      const chercherNoeudCible = (root, needles) => {
        const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null);
        let node;
        while ((node = walker.nextNode())) {
          if (node.parentElement && node.parentElement.closest("a[href]")) continue;
          const val = (node.nodeValue || "").replace(/\u00a0/g, " ");
          const valLower = val.toLowerCase();
          for (const nd of needles) {
            if (!nd) continue;
            const idx = valLower.indexOf(nd.toLowerCase());
            if (idx !== -1) {
              return { node, start: idx, end: idx + nd.length, matchedText: val.slice(idx, idx + nd.length) };
            }
          }
        }
        return null;
      };

      const needles = [trouve.texteBrut, `@${trouve.cible}`, trouve.cible].filter(Boolean);
      const loc = chercherNoeudCible(textbox, needles);
      if (!loc) {
        const msg = `Texte '${trouve.texteBrut}' introuvable en texte brut dans l'éditeur (déjà mentionné ?).`;
        logM(msg);
        return { ok: false, status: "already_or_missing", message: msg };
      }

      logM(`Cible localisée : '${loc.matchedText}' → frappe native '@${trouve.cible}'...`);
      textbox.focus();
      await sleep(200);

      const range = document.createRange();
      range.setStart(loc.node, loc.start);
      range.setEnd(loc.node, loc.end);
      const sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
      await sleep(150);

      document.execCommand("delete", false, null);
      await sleep(180);

      const saisie = `@${trouve.cible}`;
      for (const ch of saisie) {
        document.execCommand("insertText", false, ch);
        await sleep(65);
      }

      for (let i = 0; i < 16; i++) {
        await sleep(300);
        const bl = detecterBlocus();
        if (bl) return { ok: false, status: "blocked", message: bl };
        const found = Array.from(
          document.querySelectorAll('[role="listbox"] [role="option"], ul[role="listbox"] li, div[role="option"]')
        ).filter(estVisible);
        if (found.length > 0) {
          await sleep(600);
          options = Array.from(
            document.querySelectorAll('[role="listbox"] [role="option"], ul[role="listbox"] li, div[role="option"]')
          ).filter(estVisible);
          break;
        }
      }
    }

    if (options.length === 0) {
      const msg = "Menu @ NON ouvert via execCommand seul. Rien enregistré.";
      logM(`⚠️ ${msg}`);
      afficherToast("⚠️ Menu @ non ouvert — rien n'a été enregistré", "#7c2d12", "#ffedd5");
      return { ok: false, status: "no_suggestions", message: msg, artiste_id: trouve.artiste_id, cible: trouve.cible, nom_mention: trouve.nom_mention };
    }

    const listeLogs = options.slice(0, 20).map((o, idx) => `${idx + 1}. ${(o.innerText || "").replace(/\s+/g, " ").trim().slice(0, 70)}`);
    logM(`Suggestions @ trouvées (${options.length}) : ${listeLogs.join(" | ")}`);

    const ciblesNorm = new Set(
      [trouve.cible, ...(trouve.variantes || []), trouve.nom_mention].filter(Boolean).map(normaliser)
    );
    const exacts = [];
    const starts = [];
    const contains = [];
    for (const opt of options) {
      const txtOptNorm = normaliser(opt.innerText || "");
      if (txtOptNorm.includes("mentions desactivees") || txtOptNorm.includes("mentions disabled")) continue;
      const premiere = normaliser(String(opt.innerText || "").split("\n")[0] || "");
      if (ciblesNorm.has(premiere)) exacts.push(opt);
      else if (Array.from(ciblesNorm).some(c => c.length >= 2 && premiere.startsWith(c))) starts.push(opt);
      else if (Array.from(ciblesNorm).some(c => c.length >= 3 && premiere.includes(c))) contains.push(opt);
    }

    let choix = null;
    let choixIdx = 0;
    let candidatsAmbigus = [];

    if (exacts.length === 1) {
      choix = exacts[0];
    } else if (exacts.length > 1) {
      candidatsAmbigus = exacts;
    } else if (starts.length === 1) {
      choix = starts[0];
    } else if (starts.length > 1) {
      candidatsAmbigus = starts;
    } else if (contains.length === 1) {
      choix = contains[0];
    } else {
      candidatsAmbigus = contains;
    }

    if (!choix && candidatsAmbigus.length > 1) {
      const nbFollowersRef = Number(trouve.nb_followers || 0);
      if (nbFollowersRef > 0) {
        const tol = Math.max(margeMin, Math.round((nbFollowersRef * margePct) / 100));
        const minOk = Math.max(0, nbFollowersRef - tol);
        const maxOk = nbFollowersRef + tol;
        const matchesFollowers = [];
        for (const opt of candidatsAmbigus) {
          const nbOpt = parserFollowersTexte(opt.innerText || "");
          if (nbOpt > 0 && nbOpt >= minOk && nbOpt <= maxOk) {
            matchesFollowers.push({ opt, nbOpt });
          }
        }
        logM(`Départage homonymes (BD=${nbFollowersRef}, marge=[${minOk}..${maxOk}]) → ${matchesFollowers.length} match(s)`);
        if (matchesFollowers.length === 1) {
          choix = matchesFollowers[0].opt;
          logM(`✓ Homonyme choisi par abonnés : '${(choix.innerText || "").replace(/\s+/g, " ").trim().slice(0, 60)}' (${matchesFollowers[0].nbOpt} ≈ ${nbFollowersRef})`);
        }
      }

      if (!choix && !finishHomonyme) {
        if (trouve.lien_fb) {
          logM(`🔍 Homonymes (${candidatsAmbigus.length}) → lecture du nombre exact d'abonnés sur ${trouve.lien_fb}...`);
          return {
            ok: false,
            status: "need_followers_lookup",
            message: `Ambiguïté (${candidatsAmbigus.length}) — lecture abonnés sur lien_fb...`,
            suggestions: listeLogs,
            artiste_id: trouve.artiste_id,
            cible: trouve.cible,
            nom_mention: trouve.nom_mention,
            lien_fb: trouve.lien_fb
          };
        }
        const msg = `Ambiguïté : ${candidatsAmbigus.length} suggestions pour '${trouve.cible}' et aucun lien_fb en BD !`;
        logM(`⚠️ ${msg}`);
        afficherToast(`⚠️ Homonymes (${candidatsAmbigus.length}) sans lien_fb en BD`, "#7c2d12", "#ffedd5");
        return {
          ok: false,
          status: "ambiguous",
          message: msg,
          suggestions: listeLogs,
          artiste_id: trouve.artiste_id,
          cible: trouve.cible,
          nom_mention: trouve.nom_mention
        };
      }

      if (!choix) {
        const msg = `Ambiguïté non résolue pour '${trouve.cible}' (followers=${trouve.nb_followers || 0}). Rien enregistré !`;
        logM(`⚠️ ${msg}`);
        afficherToast(`⚠️ Homonymes non départagés — vérifie !`, "#7c2d12", "#ffedd5");
        return {
          ok: false,
          status: "ambiguous",
          message: msg,
          suggestions: listeLogs,
          artiste_id: trouve.artiste_id,
          cible: trouve.cible,
          nom_mention: trouve.nom_mention
        };
      }
    }

    if (!choix) {
      const msg = `Aucune correspondance unique pour '${trouve.cible}'. Rien enregistré !`;
      logM(`⚠️ ${msg}`);
      afficherToast(`⚠️ Aucune suggestion unique — rien enregistré`, "#7c2d12", "#ffedd5");
      return {
        ok: false,
        status: "no_exact_match",
        message: msg,
        suggestions: listeLogs,
        artiste_id: trouve.artiste_id,
        cible: trouve.cible,
        nom_mention: trouve.nom_mention
      };
    }

    choixIdx = options.indexOf(choix);
    const choixPremierNom = String(choix.innerText || "").split("\n")[0].trim();
    const choixTxt = (choix.innerText || "").replace(/\s+/g, " ").trim().slice(0, 70);
    const htmlAvant = textbox.innerHTML || "";

    const mentionEstCommitee = (tb, htmlBefore) => {
      const htmlApres = tb.innerHTML || "";
      const txtBrut = extraireTexteBrutSansLiens(tb);
      const hasAtBrut = txtBrut.includes("@");
      const mentionSpans = tb.querySelectorAll('span[spellcheck="false"][data-lexical-text="true"], span[style*="background"], a[href], span[data-lexical-mention]');
      return {
        commitee: (!hasAtBrut && htmlApres !== htmlBefore) || (!hasAtBrut && mentionSpans.length > 0),
        hasAtBrut,
        htmlApres
      };
    };

    choix.scrollIntoView({ block: "nearest" });
    logM(`Essai 1 : choix.click() sur #${choixIdx + 1} '${choixTxt}'...`);
    choix.click();
    await sleep(650);
    let check = mentionEstCommitee(textbox, htmlAvant);

    if (!check.commitee && estVisible(choix)) {
      logM("Essai 2 : clic sur l'élément interne de la suggestion...");
      const inner = choix.querySelector('[role="button"], span, div');
      if (inner) inner.click();
      await sleep(650);
      check = mentionEstCommitee(textbox, htmlAvant);
    }

    if (!check.commitee) {
      const stillOpen = document.querySelectorAll('[role="listbox"] [role="option"]').length > 0;
      if (stillOpen) {
        logM(`Essai 3 : ArrowDown(${choixIdx}) + Enter sur textbox...`);
        textbox.focus();
        for (let step = 0; step < Math.max(0, choixIdx); step++) {
          textbox.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowDown", code: "ArrowDown", keyCode: 40, which: 40, bubbles: true, cancelable: true }));
          await sleep(100);
        }
        textbox.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true, cancelable: true }));
        textbox.dispatchEvent(new KeyboardEvent("keyup", { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true }));
        await sleep(700);
        check = mentionEstCommitee(textbox, htmlAvant);
      }
    }

    if (!check.commitee) {
      logM(`🛑 Mention NON convertie en entité bleue (encore_@brut=${check.hasAtBrut}) → sauvegarde bloquée !`);
      afficherToast("🛑 La suggestion n'a pas été validée par Facebook — rien enregistré !", "#7f1d1d", "#fecaca");
      return {
        ok: false,
        status: "mention_not_committed",
        message: "La mention est restée en '@texte' brut. Rien enregistré !",
        suggestions: listeLogs,
        artiste_id: trouve.artiste_id,
        cible: trouve.cible,
        nom_mention: trouve.nom_mention
      };
    }

    logM(`✓ Mention bleue confirmée dans Lexical ! HTML=${(textbox.innerHTML || "").slice(0, 260)}`);

    if (!trouve.nom_mention) {
      const infoApres = trouverInfosBdPourCible(choixPremierNom);
      if (infoApres.nom_mention) {
        trouve.nom_mention = infoApres.nom_mention;
        trouve.artiste_id = infoApres.id;
        logM(`✓ nom_mention retrouvé via '${choixPremierNom}' → '${trouve.nom_mention}' !`);
      }
    }

    if (trouve.nom_mention) {
      const resTrim = await raccourcirMentionSiNecessaire(textbox, choixPremierNom, trouve.nom_mention);
      if (!resTrim.skipped && !resTrim.ok) {
        afficherToast(`⚠ Raccourcissement stoppé (${resTrim.reason}) — vérifie !`, "#7c2d12", "#ffedd5");
        return {
          ok: false,
          status: "trim_failed",
          message: `Mention bleue insérée, mais raccourcissement stoppé (${resTrim.reason}). Ne valide pas automatiquement !`,
          suggestions: listeLogs,
          artiste_id: trouve.artiste_id,
          cible: trouve.cible,
          nom_mention: trouve.nom_mention
        };
      }
    }

    const texteApres = (textbox.innerText || "").replace(/\u00a0/g, " ").trim();
    logM(`✓ PRÊT : texte=${JSON.stringify(texteApres.slice(0, 220))}`);

    afficherToast(`👀 Mention bleue prête (${trouve.nom_mention || choixPremierNom}) — valide dans mentions-pages.py !`, "#14532d", "#86efac");
    return {
      ok: true,
      status: "ready_to_validate",
      message: `Mention bleue confirmée : '${trouve.nom_mention || choixPremierNom}' (NON enregistrée).`,
      suggestions: listeLogs,
      extrait: trouve.extrait,
      artiste_id: trouve.artiste_id,
      cible: trouve.cible,
      nom_mention: trouve.nom_mention,
      nom_facebook: choixPremierNom
    };
  } catch (err) {
    const errMsg = String(err && err.stack ? err.stack : (err && err.message ? err.message : err)).slice(0, 400);
    logM(`❌ ERREUR JS dans scriptPreparerMentionDansPage : ${errMsg}`);
    return { ok: false, status: "js_error", message: String(err && err.message ? err.message : err) };
  }
}

async function scriptValiderOuAnnulerEdit(mode, likerSiPasFait) {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const normaliser = (txt) =>
    String(txt || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/[\u2018\u2019\u02bc]/g, "'")
      .replace(/\u00a0/g, " ")
      .replace(/\s+/g, " ")
      .trim()
      .toLowerCase();
  const estVisible = (el) => {
    if (!el || !el.getBoundingClientRect) return false;
    const r = el.getBoundingClientRect();
    return r.width > 2 && r.height > 2;
  };
  const logM = (m) => {
    try {
      chrome.runtime.sendMessage({ type: "bm_mentions_log", msg: String(m || "") });
    } catch {}
  };

  const likerPostCibleSiPossible = async () => {
    const card = document.querySelector('[data-bm-post-cible="1"]');
    if (!card) {
      logM("ℹ️ Auto-like : carte du post non retrouvée dans le DOM.");
      return "not_found";
    }

    const btns = Array.from(card.querySelectorAll('div[role="button"], button')).filter(estVisible);
    const debugBtns = [];
    let likeBtn = null;
    let likeAria = "";

    for (const b of btns) {
      if (b.closest('[role="article"] [role="article"]')) continue;
      const aria = normaliser(b.getAttribute("aria-label") || "");
      const txt = normaliser(b.innerText || "");
      const pressed = b.getAttribute("aria-pressed");
      if (aria || txt) debugBtns.push(`(aria='${aria.slice(0, 55)}', txt='${txt.slice(0, 20)}', pressed=${pressed})`);

      if (aria.includes("commentaire") || aria.includes("comment")) continue;

      const dejaLike =
        pressed === "true" ||
        aria.includes("supprimer j") ||
        aria.includes("retirer j") ||
        aria.includes("supprimer la reaction") ||
        aria.includes("retirer la reaction") ||
        aria.includes("ne plus aimer") ||
        aria.includes("remove like") ||
        aria.includes("remove reaction") ||
        (aria.includes("supprimer") && aria.includes("aime")) ||
        aria === "unlike" ||
        aria.startsWith("unlike ") ||
        aria.includes("changer la reaction") ||
        aria.includes("change reaction") ||
        aria.includes("reagir avec j'adore") ||
        aria.includes("reagir avec solidaire") ||
        aria.includes("reagir avec haha") ||
        aria.includes("reagir avec wouah") ||
        aria.includes("reagir avec triste") ||
        aria.includes("reagir avec grrr") ||
        txt === "j'adore" || txt === "solidaire" || txt === "haha" || txt === "wouah" || txt === "triste" || txt === "grrr" ||
        txt === "love" || txt === "care" || txt === "wow" || txt === "sad" || txt === "angry";

      if (dejaLike) {
        logM(`ℹ️ Auto-like : post déjà liké (aria='${aria}', txt='${txt}', pressed=${pressed}) → rien fait.`);
        return "already_liked";
      }

      const estPouceLike =
        pressed !== "true" && (
          aria === "j'aime" ||
          aria === "jaime" ||
          aria === "like" ||
          aria === "laisser un j'aime" ||
          aria === "mention j'aime" ||
          aria.startsWith("reagir avec j'aime") ||
          aria.startsWith("reagir avec jaime") ||
          aria.startsWith("react with like") ||
          txt === "j'aime" ||
          txt === "jaime" ||
          txt === "like"
        );

      if (estPouceLike) {
        likeBtn = b;
        likeAria = aria || txt;
        break;
      }
    }

    if (!likeBtn) {
      logM(`ℹ️ Auto-like : bouton pouce J'aime non trouvé. Boutons vus sur card : ${debugBtns.slice(0, 12).join(" | ")}`);
      return "not_found";
    }

    likeBtn.scrollIntoView({ block: "center" });
    await sleep(300);
    likeBtn.click();
    logM(`👍 Auto-like effectué sur : '${likeAria}'`);
    return "liked";
  };

  const dlgs = Array.from(document.querySelectorAll('div[role="dialog"]')).filter(estVisible);
  for (const dlg of dlgs) {
    const tb = dlg.querySelector('div[role="textbox"][contenteditable="true"]');
    if (!tb) continue;
    if (mode === "save") {
      logM(`Avant Enregistrer : ${JSON.stringify((tb.innerText || "").replace(/\u00a0/g, " ").trim().slice(0, 220))}`);
      for (const b of dlg.querySelectorAll('div[role="button"], button')) {
        if (!estVisible(b)) continue;
        const t = normaliser(b.innerText || b.getAttribute("aria-label") || "");
        if (t === "enregistrer" || t === "save") {
          b.click();
          for (let w = 0; w < 18; w++) {
            await sleep(300);
            const encoreOuverte = Array.from(document.querySelectorAll('div[role="dialog"]'))
              .some(d => estVisible(d) && d.querySelector('div[role="textbox"][contenteditable="true"]'));
            if (!encoreOuverte) break;
          }
          await sleep(500);
          let likeStat = "";
          if (likerSiPasFait) {
            likeStat = await likerPostCibleSiPossible();
          }
          const msgLike = likeStat === "liked" ? " + 👍 Liké !" : (likeStat === "already_liked" ? " (déjà liké)" : "");
          return { ok: true, status: "saved", message: `Enregistré${msgLike}` };
        }
      }
      return { ok: false, status: "no_save_btn", message: "Bouton 'Enregistrer' introuvable." };
    } else {
      const btnClose = dlg.querySelector('[aria-label="Fermer"], [aria-label="Close"]');
      if (btnClose && estVisible(btnClose)) {
        btnClose.click();
        return { ok: true, status: "cancelled", message: "Modale fermée sans enregistrer." };
      }
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      return { ok: true, status: "cancelled", message: "Escape envoyé pour annuler." };
    }
  }
  return { ok: false, status: "no_dialog", message: "Aucune modale d'édition ouverte." };
}

async function traiterBasculeMentionsPourOnglet(tabId) {
  const st = mentionsBasculesEnCours.get(tabId);
  if (!st || st.enCours) return;
  if (Date.now() - st.ts > TTL_BASCULE_MS) {
    mentionsBasculesEnCours.delete(tabId);
    return;
  }
  st.enCours = true;
  try {
    if (st.phase === "clicked") {
      const injected = await chrome.scripting.executeScript({
        target: { tabId },
        injectImmediately: true,
        func: scriptVerifierApresReload
      });
      const res = injected && injected[0] && injected[0].result;
      if (res && res.ok) {
        mentionsBasculesEnCours.delete(tabId);
        await envoyerDoneMentions(st.token, "auto_bascule", true, "switched", res.message || "Basculé !");
      } else if (res && res.status === "still_button") {
        mentionsBasculesEnCours.delete(tabId);
        await envoyerDoneMentions(st.token, "auto_bascule", false, "error", res.message || "Bascule non confirmée");
      }
      return;
    }
    st.phase = "running";
    st.ts = Date.now();
    logMentions(`Injection scriptBasculeDansPage pour ${st.nom} (tabId=${tabId})`);
    const injected = await chrome.scripting.executeScript({
      target: { tabId },
      injectImmediately: true,
      func: scriptBasculeDansPage,
      args: [st.token, st.nom, ""]
    });
    const res = injected && injected[0] && injected[0].result;
    if (res && typeof res.ok === "boolean") {
      mentionsBasculesEnCours.delete(tabId);
      await envoyerDoneMentions(st.token, "auto_bascule", res.ok, res.status || "switched", res.message || "");
    }
  } catch (err) {
    if (st.phase !== "clicked") {
      st.phase = "pending";
      st.nbEssais = (st.nbEssais || 0) + 1;
      if (st.nbEssais >= 3) {
        mentionsBasculesEnCours.delete(tabId);
        await envoyerDoneMentions(st.token, "auto_bascule", false, "error", String(err));
      }
    }
  } finally {
    const cur = mentionsBasculesEnCours.get(tabId);
    if (cur) cur.enCours = false;
  }
}

async function executerCommandeMentions(cmd) {
  if (!cmd || !cmd.action) return;
  const action = cmd.action;
  const token = cmd.token || "";

  if (action === "switch_and_prepare") {
    try {
      if (cmd.cookie && cmd.cookie.i_user) {
        await appliquerCookieIUser(cmd.cookie);
        const resTab = await rafraichirOuOuvrirFbApresCookie(cmd.target_url, false);
        dernierTabMentionId = resTab.tabId;
        logMentions(`Onglet bmfr ouvert (cookie instantané) tabId=${resTab.tabId}`);
        await envoyerDoneMentions(token, "switch_ready", true, "ready", "Cookie appliqué");
      } else {
        await supprimerCookiesIUser();
        const resTab = await rafraichirOuOuvrirFbApresCookie(cmd.target_url, false);
        dernierTabMentionId = resTab.tabId;
        if (resTab.tabId !== undefined) {
          const now = Date.now();
          mentionsBasculesEnCours.set(resTab.tabId, {
            token,
            phase: "pending",
            nom: String(cmd.nom_page || ""),
            createdAt: now,
            ts: now,
            enCours: false
          });
          logMentions(`Cookie absent : bascule auto lancée sur tabId=${resTab.tabId}`);
        }
      }
    } catch (e) {
      await envoyerDoneMentions(token, "switch_ready", false, "error", String(e));
    }
    return;
  }

  if (action === "prepare_mention") {
    let tabId = dernierTabMentionId;
    if (tabId === null || tabId === undefined) {
      try {
        const winCible = await chrome.windows.getLastFocused({ windowTypes: ["normal"], populate: true });
        const actif = winCible ? (winCible.tabs || []).find(t => t.active && estFacebook(t.url || t.pendingUrl || "")) : null;
        if (actif && actif.id !== undefined) {
          tabId = actif.id;
          dernierTabMentionId = tabId;
        }
      } catch {}
    }
    if (tabId === null || tabId === undefined) {
      await envoyerDoneMentions(token, "prepare_mention", false, "error", "Aucun onglet cible ouvert.");
      return;
    }

    let timerDiag = null;
    let enLookupFollowers = false;
    try {
      dernierLogMentionTs = Date.now();
      let dejaSignaleSilence = false;
      timerDiag = setInterval(async () => {
        if (enLookupFollowers) return;
        const silenceMs = Date.now() - dernierLogMentionTs;
        if (silenceMs >= 15000 && !dejaSignaleSilence) {
          dejaSignaleSilence = true;
          try {
            const t = await chrome.tabs.get(tabId);
            const msg = `⚠️ Silence depuis ${Math.round(silenceMs / 1000)}s | tabId=${tabId} status=${t.status} discarded=${Boolean(t.discarded)} url=${(t.url || "").slice(0, 70)}`;
            fetch(ENDPOINT_MENTIONS_LOG, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ profil_dir: monProfilDir, msg })
            }).catch(() => {});
          } catch {
            fetch(ENDPOINT_MENTIONS_LOG, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ profil_dir: monProfilDir, msg: `⚠️ Silence depuis ${Math.round(silenceMs / 1000)}s | tabId=${tabId} introuvable (fermé ?)` })
            }).catch(() => {});
          }
        } else if (silenceMs < 5000) {
          dejaSignaleSilence = false;
        }
      }, 5000);

      const injected = await chrome.scripting.executeScript({
        target: { tabId },
        injectImmediately: true,
        func: scriptPreparerMentionDansPage,
        args: [cmd]
      });
      let res = injected && injected[0] && injected[0].result;

      if (res && res.status === "need_followers_lookup" && res.lien_fb) {
        enLookupFollowers = true;
        logMentions(`Ouverture arrière-plan ${res.lien_fb} pour compter les followers...`);
        const fRes = await lireFollowersViaLienFb(res.lien_fb);
        enLookupFollowers = false;
        dernierLogMentionTs = Date.now();
        if (fRes && fRes.ok && fRes.followers > 0) {
          logMentions(`✓ Followers lus sur la page : ${fRes.followers} (${fRes.brut}) → sauvegarde BD...`);
          try {
            await fetch(ENDPOINT_MENTIONS_SAVE_FOLLOWERS, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                page_code: cmd.page_code || "",
                artiste_id: res.artiste_id,
                nom: res.cible || "",
                nb_followers: fRes.followers
              })
            });
          } catch {}

          const cmdSuite = {
            ...cmd,
            finish_homonyme: true,
            homonyme_artiste_id: res.artiste_id,
            homonyme_cible: res.cible,
            homonyme_nom_mention: res.nom_mention || "",
            homonyme_lien_fb: res.lien_fb,
            homonyme_nb_followers: fRes.followers
          };
          const inj2 = await chrome.scripting.executeScript({
            target: { tabId },
            injectImmediately: true,
            func: scriptPreparerMentionDansPage,
            args: [cmdSuite]
          });
          res = (inj2 && inj2[0] && inj2[0].result) || res;
        } else {
          res = {
            ok: false,
            status: "ambiguous",
            message: `Ambiguïté sur '${res.cible}' : impossible de lire les followers sur ${res.lien_fb}`,
            suggestions: res.suggestions || []
          };
        }
      }

      if (res) {
        await envoyerDoneMentions(token, "prepare_mention", Boolean(res.ok), res.status || "", res.message || "", {
          suggestions: res.suggestions || [],
          extrait: res.extrait || "",
          artiste_id: res.artiste_id || null,
          cible: res.cible || "",
          nom_mention: res.nom_mention || "",
          nom_facebook: res.nom_facebook || ""
        });
      } else {
        await envoyerDoneMentions(token, "prepare_mention", false, "empty", "Retour vide (page rechargée ?)");
      }
    } catch (e) {
      logMentions(`❌ Erreur executeScript prepare_mention : ${String(e && e.message ? e.message : e)}`);
      await envoyerDoneMentions(token, "prepare_mention", false, "error", String(e));
    } finally {
      if (timerDiag) clearInterval(timerDiag);
    }
    return;
  }

  if (action === "save_edit" || action === "cancel_edit") {
    const tabId = dernierTabMentionId;
    if (tabId === null || tabId === undefined) {
      await envoyerDoneMentions(token, action, false, "error", "Aucun onglet cible.");
      return;
    }
    try {
      const mode = action === "save_edit" ? "save" : "cancel";
      const injected = await chrome.scripting.executeScript({
        target: { tabId },
        injectImmediately: true,
        func: scriptValiderOuAnnulerEdit,
        args: [mode, Boolean(cmd.liker_apres)]
      });
      const res = injected && injected[0] && injected[0].result;
      await envoyerDoneMentions(token, action, Boolean(res && res.ok), (res && res.status) || "", (res && res.message) || "");
    } catch (e) {
      await envoyerDoneMentions(token, action, false, "error", String(e));
    }
  }
}

async function pollMentions() {
  if (enCoursCmdMentions) return;
  enCoursCmdMentions = true;
  try {
    await identiteReady;
    const ck = await lireCookiesActeurFb();
    const qs =
      `ext_id=${encodeURIComponent(monExtId)}` +
      `&profil_dir=${encodeURIComponent(monProfilDir)}` +
      `&profil=${encodeURIComponent(monProfil)}` +
      `&c_user=${encodeURIComponent(ck.c_user)}` +
      `&i_user=${encodeURIComponent(ck.i_user)}`;
    const resp = await fetch(`${ENDPOINT_MENTIONS_CMD}?${qs}`, { method: "GET" });
    if (resp && resp.ok) {
      const data = await resp.json();
      if (data && data.cmd) {
        await executerCommandeMentions(data.cmd);
      }
    }
  } catch {
  } finally {
    enCoursCmdMentions = false;
  }

  const now = Date.now();
  for (const [tid, st] of mentionsBasculesEnCours) {
    if (now - st.ts > TTL_BASCULE_MS) {
      mentionsBasculesEnCours.delete(tid);
      continue;
    }
    if (!st.enCours && st.phase === "pending" && (now - (st.createdAt || st.ts)) >= 900) {
      chrome.tabs.get(tid).then((t) => {
        if (estFacebook((t && t.url) || "")) {
          traiterBasculeMentionsPourOnglet(tid);
        }
      }).catch(() => mentionsBasculesEnCours.delete(tid));
    } else if (!st.enCours && st.phase === "clicked" && (now - st.ts) >= 2500) {
      chrome.tabs.get(tid).then((t) => {
        if (estFacebook((t && (t.url || t.pendingUrl)) || "")) {
          traiterBasculeMentionsPourOnglet(tid);
        }
      }).catch(() => mentionsBasculesEnCours.delete(tid));
    }
  }
}

// ======================= MODULE FILTRE BIO ARTISTES (8770) =======================

function logFiltre(msg) {
  try {
    fetch(ENDPOINT_FILTRE_LOG, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ profil_dir: monProfilDir, msg: String(msg || "") })
    }).catch(() => {});
  } catch {}
}

async function verifierEtLierBindFiltre(rawUrl, tabId) {
  if (!rawUrl || !rawUrl.startsWith(ENDPOINT_FILTRE_BIND)) return false;
  let u;
  try {
    u = new URL(rawUrl);
  } catch {
    return false;
  }
  const profilDir = (u.searchParams.get("profil") || "").trim();
  if (!profilDir) return false;

  const now = Date.now();
  if (now - (derniersBindsFiltre.get(profilDir) || 0) < 2000) {
    await fermerOuRemplacerOngletBind(tabId);
    return true;
  }
  derniersBindsFiltre.set(profilDir, now);

  await identiteReady;
  monProfilDir = profilDir;
  try {
    await chrome.storage.local.set({ bm_profil_dir: monProfilDir });
  } catch {}

  try {
    await fetch(ENDPOINT_FILTRE_BIND_EXT, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ext_id: monExtId,
        profil_dir: monProfilDir,
        profil: monProfil
      })
    });
  } catch {}

  await fermerOuRemplacerOngletBind(tabId);
  return true;
}

async function envoyerDoneFiltre(token, payload) {
  try {
    await fetch(ENDPOINT_FILTRE_DONE, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token, ...payload })
    });
  } catch {}
}

async function scriptLireBioDansPage(attenteChargementMs, debugBio) {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const normaliser = (txt) =>
    String(txt || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/[\u2018\u2019\u02bc]/g, "'")
      .replace(/\u00a0/g, " ")
      .replace(/\s+/g, " ")
      .trim()
      .toLowerCase();

  const estVisible = (el) => {
    if (!el || !el.getBoundingClientRect) return false;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    const st = window.getComputedStyle(el);
    return st.display !== "none" && st.visibility !== "hidden" && st.opacity !== "0";
  };

  const parserFollowers = (texte) => {
    const s = normaliser(texte);
    const m = s.match(/(\d+(?:[., ]\d+)*)\s*(k|m)?\s*(?:de\s*|d')?(?:followers?|abonnes?|j'aime|mentions j'aime|suivi(?:e|s)?\s+par)/i);
    if (!m) return 0;
    let numStr = m[1].replace(/\s+/g, "");
    const unit = (m[2] || "").toLowerCase();
    if (unit === "k" || unit === "m") {
      numStr = numStr.replace(",", ".");
      const val = parseFloat(numStr);
      return Number.isNaN(val) ? 0 : Math.round(val * (unit === "m" ? 1000000 : 1000));
    }
    numStr = numStr.replace(/[.,]/g, "");
    const val = parseInt(numStr, 10);
    return Number.isNaN(val) ? 0 : val;
  };

  const detecterBlocus = () => {
    const url = (window.location.href || "").toLowerCase();
    if (url.includes("/checkpoint") || url.includes("/login")) {
      return `URL bloquée / connexion requise : ${window.location.href}`;
    }
    const bodyTxt = normaliser((document.body && document.body.innerText) || "").slice(0, 4000);
    const marqueurs = [
      "temporairement bloque",
      "action bloquee",
      "vous ne pouvez pas utiliser cette fonctionnalite",
      "votre compte est restreint",
      "nous avons suspendu",
      "temporarily blocked",
      "you're temporarily blocked",
      "account restricted",
      "we suspended"
    ];
    for (const mq of marqueurs) {
      if (bodyTxt.includes(mq)) return `Blocus Facebook détecté ('${mq}')`;
    }
    return "";
  };

  const detecterIndisponible = () => {
    const bodyTxt = normaliser((document.body && document.body.innerText) || "").slice(0, 3000);
    const marqueurs = [
      "ce contenu n'est pas disponible",
      "cette page n'est pas disponible",
      "this content isn't available",
      "this page isn't available",
      "page not found"
    ];
    for (const mq of marqueurs) {
      if (bodyTxt.includes(mq)) return `Page indisponible ('${mq}')`;
    }
    return "";
  };

  const ONGLETS_STOP = new Set([
    "publications", "posts", "a propos", "about", "mentions", "abonnes",
    "followers", "photos", "reels", "videos", "plus", "more", "amis", "friends",
    "a la une", "featured", "creer une publication", "filtrer", "voir tout", "see all",
    "confidentialite", "privacy"
  ]);

  const BOUTONS_ET_BRUIT = new Set([
    "intro", "bio", "details", "suivre", "follow", "suivi", "suivi(e)", "following",
    "j'aime", "jaime", "like", "envoyer un message", "message", "contacter",
    "rechercher", "search", "ajouter une bio", "modifier la bio", "modifier les infos",
    "ajouter a la une", "ajouter des details", "aucune publication disponible",
    "suivi(e)s", "a propos de", "en ligne", "actuellement", "partager", "share",
    "commenter", "comment", "profil verrouille", "compte prive", "notifications",
    "menu", "facebook", "voir les infos a propos de", "modifier le profil",
    "tableau de bord professionnel", "promouvoir la page", "appeler", "e-mail",
    "email", "envoyer un e-mail", "ecrire un message", "ecrire sur le mur",
    "publier", "voir les photos", "voir les videos", "tout voir", "voir plus",
    "see more", "voir moins", "see less", "en savoir plus", "learn more",
    "ajouter un ami", "add friend", "inviter", "invite", "s'abonner", "subscribe",
    "profil verifie", "verified account", "meta verified", "whatsapp",
    "informations personnelles", "personal info", "details personnels", "infos personnelles"
  ]);

  const estLigneFollowers = (ln) =>
    /^\d+(?:[., ]\d+)*\s*(k|m)?\s*(?:de\s*|d')?(?:followers?|abonnes?|amis?|friends?|suivi\(e\)s?|j'aime|mentions j'aime|vues?|views?)(\s|[·•]|$)/i.test(ln);

  const EST_BRUIT = (ligneNorm, nomFbNorm) => {
    if (!ligneNorm || ligneNorm.length < 3) return true;
    if (nomFbNorm && ligneNorm === nomFbNorm) return true;
    if (/^[\W_]+$/.test(ligneNorm)) return true;
    if (ONGLETS_STOP.has(ligneNorm)) return true;
    if (BOUTONS_ET_BRUIT.has(ligneNorm)) return true;
    if (ligneNorm.startsWith("voir les infos a propos de ") || ligneNorm.startsWith("see about info for ")) return true;
    if (ligneNorm.includes("pas encore evalue") || ligneNorm.includes("not yet rated") || ligneNorm.includes("0 avis")) return true;
    if (estLigneFollowers(ligneNorm)) return true;
    if (/^(?:amis|friends)\s+en\s+commun/i.test(ligneNorm)) return true;
    if (/^(?:mutual\s+friends)/i.test(ligneNorm)) return true;
    if (/^(?:toujours\s+ouvert|always\s+open|ouvert\s+24|ferme\s+maintenant|closed\s+now)/i.test(ligneNorm)) return true;
    if (/^(?:https?:\/\/|www\.)\S+$/i.test(ligneNorm)) return true;
    if (/^[a-z0-9-]+(?:\.[a-z0-9-]+)+\/\S*$/i.test(ligneNorm)) return true;
    if (/^[\w.+-]+@[\w-]+\.[\w.-]+$/.test(ligneNorm)) return true;
    if (/^\+?\d[\d\s().-]{6,}$/.test(ligneNorm)) return true;
    if (/^(?:habite a|de |vit a|lives in|from |travaille|works at|etudie|studied at|a etudie|rejoint en|joined |rejoint |page creee|membre depuis|site web|website|adresse|address)/i.test(ligneNorm)) return true;
    return false;
  };

  // Détecte une catégorie Facebook QUELLE QU'ELLE SOIT (artiste ou non)
  const extraireCategorieLigne = (ligne, nomFbNorm) => {
    const clean = String(ligne || "").trim();
    const ln = normaliser(clean);
    if (!clean || clean.length < 3 || clean.length > 65) return "";
    if (nomFbNorm && ln === nomFbNorm) return "";
    if (ONGLETS_STOP.has(ln) || BOUTONS_ET_BRUIT.has(ln)) return "";
    if (estLigneFollowers(ln)) return "";
    if (/(?:https?:\/\/|www\.|@)/i.test(clean)) return "";
    if (/[a-z0-9-]+\.[a-z]{2,}\//i.test(clean)) return ""; // ex: beacons.ai/...

    // 1. Format explicite "Page · Catégorie" ou "Profil · Catégorie"
    let m = clean.match(/^(?:page|profil|profile)\s*[·•-]\s*(.+)$/i);
    if (m && m[1].trim().length >= 2) {
      return m[1].trim().slice(0, 65);
    }

    // 2. Format court avec slash "Musique/groupe", "Restaurant/café", "Produit/service"...
    if (
      /^[A-Za-zÀ-ÿ][^/]{1,28}\s*\/\s*[^/]{2,28}$/.test(clean) &&
      !/\d{2,}/.test(clean) &&
      !/[.!?]/.test(clean)
    ) {
      return clean;
    }

    return "";
  };

  // Indique si une ligne courte placée juste après Suivre/Rechercher/Message ressemble à une catégorie FB
  const ressembleCategorieHeader = (ligne, nomFbNorm) => {
    const clean = String(ligne || "").trim();
    const ln = normaliser(clean);
    if (!clean || clean.length < 3 || clean.length > 42) return false;
    if (nomFbNorm && ln === nomFbNorm) return false;
    if (EST_BRUIT(ln, nomFbNorm)) return false;
    if (/[.!?;\d@]/.test(clean)) return false;
    const nbMots = clean.split(/\s+/).filter(Boolean).length;
    if (nbMots > 4) return false;
    // Doit contenir uniquement des lettres/espaces/tirets/slash/apostrophes/esperluettes
    return /^[A-Za-zÀ-ÿ'’\s&/\-·•()]+$/.test(clean);
  };

  try {
    // Attend l'apparition du h1 principal (max 8s)
    for (let i = 0; i < 20; i++) {
      const bl = detecterBlocus();
      if (bl) return { ok: false, status: "blocked", message: bl, final_url: window.location.href };
      const ind = detecterIndisponible();
      if (ind) return { ok: false, status: "unavailable", message: ind, final_url: window.location.href };
      const h1s = Array.from(document.querySelectorAll("h1")).filter(estVisible);
      const aUnNom = h1s.some((h) => {
        const tn = normaliser(h.innerText || "");
        return tn && tn !== "facebook" && tn !== "notifications" && tn !== "menu";
      });
      if (aUnNom) break;
      await sleep(400);
    }

    window.scrollBy(0, 350);
    await sleep(Math.max(500, Number(attenteChargementMs || 2500)));

    const bl2 = detecterBlocus();
    if (bl2) return { ok: false, status: "blocked", message: bl2, final_url: window.location.href };
    const ind2 = detecterIndisponible();
    if (ind2) return { ok: false, status: "unavailable", message: ind2, final_url: window.location.href };

    // Clique "Voir plus" uniquement hors posts (zone Intro / Header)
    for (const b of Array.from(document.querySelectorAll('div[role="button"], span[role="button"], button'))) {
      if (!estVisible(b)) continue;
      if (b.closest("[aria-posinset]") || b.closest('[role="article"]')) continue;
      const bt = normaliser(b.innerText || "");
      if (bt === "voir plus" || bt === "see more") {
        b.click();
        await sleep(350);
        break;
      }
    }

    // Nom principal Facebook : h1 visible le plus grand, sinon document.title
    let nomFb = "";
    let bestHeight = 0;
    for (const h1 of document.querySelectorAll("h1")) {
      if (!estVisible(h1)) continue;
      const t = (h1.innerText || "").replace(/\u00a0/g, " ").replace(/\s+/g, " ").trim();
      const tn = normaliser(t);
      if (!t || tn === "facebook" || tn === "notifications" || tn === "menu") continue;
      const r = h1.getBoundingClientRect();
      if (r.height >= bestHeight) {
        bestHeight = r.height;
        nomFb = t;
      }
    }
    if (!nomFb) {
      const titleClean = String(document.title || "")
        .replace(/^\(\d+\+?\)\s*/, "")
        .replace(/\s*\|\s*Facebook\s*$/i, "")
        .trim();
      if (titleClean && normaliser(titleClean) !== "facebook") {
        nomFb = titleClean;
      }
    }
    const nomFbNorm = normaliser(nomFb);

    const bodyTextTop = String((document.body && document.body.innerText) || "").slice(0, 7500);
    const lignesAll = bodyTextTop
      .split(/\r?\n/)
      .map((s) => s.replace(/\u00a0/g, " ").replace(/\s+/g, " ").trim())
      .filter(Boolean);

    let categorie = "";
    let nbFollowers = parserFollowers(bodyTextTop.slice(0, 3500));
    const bioCandidates = [];
    const seenBio = new Set();

    const ajouterBio = (ligne) => {
      const k = normaliser(ligne);
      if (!k || seenBio.has(k)) return;
      seenBio.add(k);
      bioCandidates.push(ligne);
    };

    const traiterLigne = (ligne) => {
      const cat = extraireCategorieLigne(ligne, nomFbNorm);
      if (cat) {
        if (!categorie) categorie = cat;
        return false; // jamais dans la bio !
      }
      if (nbFollowers === 0) {
        const nf = parserFollowers(ligne);
        if (nf > 0) nbFollowers = nf;
      }
      const ln = normaliser(ligne);
      if (categorie && ln === normaliser(categorie)) return false;
      if (EST_BRUIT(ln, nomFbNorm)) return false;
      if (ligne.length >= 4 && ligne.length <= 400) {
        ajouterBio(ligne);
        return true;
      }
      return false;
    };

    // Passe 1 : scan catégorie explicite (Page · / Profil · / Xxx/yyy) + followers sur les 100 premières lignes
    for (let i = 0; i < Math.min(lignesAll.length, 100); i++) {
      const l = lignesAll[i];
      if (!categorie) {
        const c = extraireCategorieLigne(l, nomFbNorm);
        if (c) categorie = c;
      }
      if (nbFollowers === 0) {
        const nf = parserFollowers(l);
        if (nf > 0) nbFollowers = nf;
      }
    }

    // Index du nom h1 dans lignesAll
    let idxNom = 0;
    if (nomFbNorm) {
      const foundIdx = lignesAll.findIndex((l) => normaliser(l) === nomFbNorm);
      if (foundIdx !== -1) idxNom = foundIdx;
    }

    // Zone A : juste sous le h1 (avant les onglets)
    const zoneALignes = [];
    let vuActionHeader = false;
    for (let i = idxNom + 1; i < Math.min(lignesAll.length, idxNom + 15); i++) {
      const l = lignesAll[i];
      const ln = normaliser(l);
      if (ln === "intro" || ln === "bio" || ONGLETS_STOP.has(ln)) break;
      zoneALignes.push(l);

      if (ln === "suivre" || ln === "follow" || ln === "rechercher" || ln === "search" || ln === "message" || ln === "envoyer un message" || ln === "j'aime" || ln === "jaime" || ln === "like") {
        vuActionHeader = true;
        continue;
      }
      // Si la ligne courte arrive juste après Suivre/Rechercher/Message, c'est très souvent la catégorie (même non-artiste !)
      if (!categorie && vuActionHeader && ressembleCategorieHeader(l, nomFbNorm)) {
        categorie = l;
        continue;
      }
      traiterLigne(l);
    }

    // Zone B : section Intro / Bio
    const zoneBLignes = [];
    let idxIntro = -1;
    for (let i = idxNom; i < Math.min(lignesAll.length, 150); i++) {
      const ln = normaliser(lignesAll[i]);
      if (ln === "intro" || ln === "bio") {
        idxIntro = i;
        break;
      }
    }
    if (idxIntro !== -1) {
      for (let i = idxIntro + 1; i < Math.min(lignesAll.length, idxIntro + 20); i++) {
        const l = lignesAll[i];
        const ln = normaliser(l);
        if (
          ln === "photos" || ln === "amis" || ln === "friends" ||
          ln === "publications" || ln === "posts" ||
          ln === "a la une" || ln === "featured" ||
          ln === "creer une publication" || ln === "filtrer" ||
          ln.startsWith("confidentialite") || ln.startsWith("meta ")
        ) {
          break;
        }
        zoneBLignes.push(l);
        traiterLigne(l);
      }
    }

    // Zone C (secours DOM) : carte DOM contenant "Intro" / "Bio"
    if (bioCandidates.length === 0) {
      for (const el of document.querySelectorAll("h2, h3, span, div")) {
        if (!estVisible(el)) continue;
        const t = (el.innerText || "").replace(/\u00a0/g, " ").trim();
        if (!t || t.length > 20) continue;
        const tn = normaliser(t);
        if (tn === "intro" || tn === "bio") {
          let cur = el.parentElement;
          let carte = null;
          for (let d = 0; d < 8 && cur && cur !== document.body; d++) {
            const lignes = String(cur.innerText || "").split(/\r?\n/).map(s => s.trim()).filter(Boolean);
            const txtLen = (cur.innerText || "").length;
            if (lignes.length >= 2 && txtLen <= 2500) {
              carte = cur;
            }
            if (txtLen > 2500) break;
            cur = cur.parentElement;
          }
          if (carte) {
            for (const l of String(carte.innerText || "").split(/\r?\n/).map(s => s.replace(/\u00a0/g, " ").replace(/\s+/g, " ").trim()).filter(Boolean)) {
              traiterLigne(l);
            }
            if (bioCandidates.length > 0) break;
          }
        }
      }
    }

    // Retire la catégorie de la bio au cas où elle aurait été vue avant d'être identifiée en ZoneA/B
    const catNormFinal = normaliser(categorie);
    const bioPropre = bioCandidates.filter((l) => {
      const ln = normaliser(l);
      if (catNormFinal && ln === catNormFinal) return false;
      if (extraireCategorieLigne(l, nomFbNorm)) return false;
      return true;
    });

    const bio = bioPropre.join(" / ").slice(0, 600);

    // Comptage léger des vidéos / reels visibles
    const idsVideos = new Set();
    for (const a of document.querySelectorAll('a[href*="/reel/"], a[href*="/videos/"]')) {
      const href = a.getAttribute("href") || "";
      let m = href.match(/\/reel\/(\d+)/i);
      if (m) { idsVideos.add("r:" + m[1]); continue; }
      m = href.match(/\/videos\/(?:[^/]+\/)?(\d+)/i);
      if (m) idsVideos.add("v:" + m[1]);
    }

    let debugInfo = "";
    if (!bio && debugBio) {
      const zA = zoneALignes.slice(0, 5).join(" | ");
      const zB = zoneBLignes.slice(0, 6).join(" | ");
      debugInfo = `H1='${nomFb}' | ZoneA=[${zA}] | Intro=[${zB}]`.slice(0, 350);
    }

    return {
      ok: true,
      status: "ok",
      nom_fb: nomFb,
      bio,
      categorie,
      nb_followers: nbFollowers,
      nb_videos: idsVideos.size,
      final_url: window.location.href,
      debug_info: debugInfo
    };
  } catch (err) {
    return {
      ok: false,
      status: "js_error",
      message: String(err && err.message ? err.message : err),
      final_url: window.location.href
    };
  }
}

async function executerCommandeFiltre(cmd) {
  if (!cmd || cmd.action !== "lire_bio") return;
  const token = cmd.token || "";
  const url = String(cmd.url || "").trim();
  const fermer = cmd.fermer_onglet !== false;
  const attenteMs = Math.max(500, Number(cmd.attente_chargement_ms || 2500));
  const debugBio = Boolean(cmd.debug_bio);

  if (!url) {
    await envoyerDoneFiltre(token, { ok: false, status: "bad_url", message: "URL vide" });
    return;
  }

  let tabId = null;
  try {
    const created = await chrome.tabs.create({ url, active: false });
    tabId = created ? created.id : null;
    if (tabId === null || tabId === undefined) {
      await envoyerDoneFiltre(token, { ok: false, status: "tab_error", message: "Impossible d'ouvrir l'onglet" });
      return;
    }

    for (let i = 0; i < 18; i++) {
      await new Promise((r) => setTimeout(r, 500));
      try {
        const t = await chrome.tabs.get(tabId);
        if (t && t.status === "complete") break;
      } catch {
        await envoyerDoneFiltre(token, { ok: false, status: "tab_closed", message: "Onglet fermé avant lecture" });
        return;
      }
    }

    logFiltre(`Lecture DOM tabId=${tabId}...`);

    const injected = await chrome.scripting.executeScript({
      target: { tabId },
      injectImmediately: true,
      func: scriptLireBioDansPage,
      args: [attenteMs, debugBio]
    });
    const res = injected && injected[0] && injected[0].result;
    if (res) {
      await envoyerDoneFiltre(token, res);
    } else {
      await envoyerDoneFiltre(token, { ok: false, status: "empty", message: "Retour vide lors de la lecture" });
    }
  } catch (e) {
    const errMsg = String(e && e.message ? e.message : e);
    if (!errMsg.includes("Frame with ID 0 was removed")) {
      logFiltre(`Erreur lire_bio : ${errMsg}`);
    }
    await envoyerDoneFiltre(token, { ok: false, status: "error", message: errMsg });
  } finally {
    if (fermer && tabId !== null && tabId !== undefined) {
      try {
        await chrome.tabs.remove(tabId);
      } catch {}
    }
  }
}

async function pollFiltre() {
  if (enCoursCmdFiltre) return;
  enCoursCmdFiltre = true;
  try {
    await identiteReady;
    const qs =
      `ext_id=${encodeURIComponent(monExtId)}` +
      `&profil_dir=${encodeURIComponent(monProfilDir)}` +
      `&profil=${encodeURIComponent(monProfil)}`;
    const resp = await fetch(`${ENDPOINT_FILTRE_CMD}?${qs}`, { method: "GET" });
    if (resp && resp.ok) {
      const data = await resp.json();
      if (data && data.cmd) {
        await executerCommandeFiltre(data.cmd);
      }
    }
  } catch {
  } finally {
    enCoursCmdFiltre = false;
  }
}

chrome.runtime.onMessage.addListener((msg, sender) => {
  if (!msg) return;
  if (msg.type === "bm_bascule_log") {
    logExt(msg.msg || "");
    return;
  }
  if (msg.type === "bm_mentions_log") {
    logMentions(msg.msg || "");
    return;
  }
  if (msg.type === "bm_bascule_clicked" && sender && sender.tab && sender.tab.id !== undefined) {
    const st = basculesEnCours.get(sender.tab.id);
    if (st && st.token === msg.token) {
      st.phase = "clicked";
      st.ts = Date.now();
      fetch(ENDPOINT_PAGES_CLICKED, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: msg.token })
      }).catch(() => {});
    }
    const stm = mentionsBasculesEnCours.get(sender.tab.id);
    if (stm && stm.token === msg.token) {
      stm.phase = "clicked";
      stm.ts = Date.now();
      fetch(ENDPOINT_MENTIONS_CLICKED, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: msg.token })
      }).catch(() => {});
    }
  }
});

// ================================================================================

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
    if (url.startsWith(ENDPOINT_PAGES_BIND)) {
      verifierEtLierBindPages(url, tab.id);
      return;
    }
    if (url.startsWith(ENDPOINT_MENTIONS_BIND)) {
      verifierEtLierBindMentions(url, tab.id);
      return;
    }
    if (url.startsWith(ENDPOINT_FILTRE_BIND)) {
      verifierEtLierBindFiltre(url, tab.id);
      return;
    }
    capturerBasculeToken(url, tab.id);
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
    if (info.url.startsWith(ENDPOINT_PAGES_BIND)) {
      verifierEtLierBindPages(info.url, tabId);
      return;
    }
    if (info.url.startsWith(ENDPOINT_MENTIONS_BIND)) {
      verifierEtLierBindMentions(info.url, tabId);
      return;
    }
    if (info.url.startsWith(ENDPOINT_FILTRE_BIND)) {
      verifierEtLierBindFiltre(info.url, tabId);
      return;
    }
    capturerBasculeToken(info.url, tabId);
    const prevUrl = dernierUrlParTab.get(tabId) || "";
    dernierUrlParTab.set(tabId, info.url);
    envoyerVideoRapide(info.url, tabId, tab ? tab.openerTabId : undefined, prevUrl);
  }
  if (info.status === "complete" && basculesEnCours.has(tabId)) {
    traiterBasculePourOnglet(tabId);
  }
  if (info.status === "complete" && mentionsBasculesEnCours.has(tabId)) {
    traiterBasculeMentionsPourOnglet(tabId);
  }
  if (info.status === "complete" && toastPersistants.has(tabId)) {
    reafficherToastSiEfface(tabId);
  }
  if (info.url || info.status === "loading" || info.status === "complete") {
    planifierEnvoi();
  }
});

chrome.tabs.onRemoved.addListener((tabId) => {
  basculesEnCours.delete(tabId);
  mentionsBasculesEnCours.delete(tabId);
  toastPersistants.delete(tabId);
  if (dernierTabMentionId === tabId) dernierTabMentionId = null;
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
setInterval(pollGererPages, 400);
setInterval(pollMentions, 500);
setInterval(pollFiltre, 600);
envoyerEtatExact();
pollGererPages();
pollMentions();
pollFiltre();

