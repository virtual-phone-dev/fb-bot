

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
const mentionsBasculesEnCours = new Map();
const derniersBindsMentions = new Map();
let enCoursCmdMentions = false;
let dernierTabMentionId = null;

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

// v5 : support nom_mention (suppression auto des mots superflus en fin de mention via Backspace)
async function scriptPreparerMentionDansPage(cfg) {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const normaliser = (txt) =>
    String(txt || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/\u00a0/g, " ")
      .replace(/\s+/g, " ")
      .trim()
      .toLowerCase();

  const logM = (m) => {
    try {
      chrome.runtime.sendMessage({ type: "bm_mentions_log", msg: String(m || "") });
    } catch {}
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

  const trouverNomMentionPourCible = (nom) => {
    const nn = normaliser(nom);
    for (const item of variantesBd) {
      if (normaliser(item.nom) === nn || item.vn === nn) {
        return { id: item.id, nom_mention: item.nom_mention };
      }
    }
    return { id: null, nom_mention: "" };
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
      texteBrut: `@${nomExtrait}`,
      variantes: [nomExtrait],
      source: "@brut"
    };
  };

  const trouverBoutonActionsPost = (zone) => {
    let cur = zone;
    for (let depth = 0; depth < 16 && cur && cur !== document.body; depth++) {
      const btnPrecis = cur.querySelector(
        '[aria-label*="Actions pour cette publication" i], ' +
        '[aria-label*="Actions sur cette publication" i], ' +
        '[aria-label*="Actions pour ce post" i], ' +
        '[aria-label*="Actions for this post" i], ' +
        '[aria-label*="Plus d\'options" i], ' +
        '[aria-label*="More options" i]'
      );
      if (btnPrecis && estVisible(btnPrecis)) {
        return { card: cur, btn: btnPrecis, label: btnPrecis.getAttribute("aria-label") || "" };
      }
      const isPostCard = cur.hasAttribute("aria-posinset") ||
        cur.getAttribute("role") === "article" ||
        String(cur.getAttribute("data-pagelet") || "").startsWith("FeedUnit");
      if (isPostCard) {
        const menus = Array.from(cur.querySelectorAll('[aria-haspopup="menu"][role="button"]')).filter(estVisible);
        if (menus.length > 0) {
          return { card: cur, btn: menus[0], label: menus[0].getAttribute("aria-label") || "(menu)" };
        }
      }
      cur = cur.parentElement;
    }
    return null;
  };

  // Raccourcit la mention bleue en supprimant les mots superflus à la fin via Backspace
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
    const dernierMotNorm = normaliser(motsPleins[motsPleins.length - 1]);

    // Trouve le nœud texte contenant la fin de la mention bleue
    const walker = document.createTreeWalker(textbox, NodeFilter.SHOW_TEXT, null);
    let node;
    let cibleNode = null;
    let cibleEnd = -1;
    while ((node = walker.nextNode())) {
      const v = (node.nodeValue || "").replace(/\u00a0/g, " ");
      const idx = normaliser(v).lastIndexOf(dernierMotNorm);
      if (idx !== -1) {
        cibleNode = node;
        // Utilise la position approximative sur la chaîne d'origine (même longueur après trim)
        const rawIdx = v.toLowerCase().lastIndexOf(motsPleins[motsPleins.length - 1].toLowerCase());
        cibleEnd = (rawIdx !== -1) ? rawIdx + motsPleins[motsPleins.length - 1].length : v.length;
      }
    }

    if (!cibleNode || cibleEnd < 0) {
      logM("⚠️ Fin de la mention introuvable dans l'éditeur pour raccourcir.");
      return { ok: false, skipped: false, reason: "end_node_not_found" };
    }

    textbox.focus();
    const r = document.createRange();
    r.setStart(cibleNode, cibleEnd);
    r.setEnd(cibleNode, cibleEnd);
    const sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(r);
    await sleep(150);

    for (let k = 0; k < nbMotsAEnlever; k++) {
      const avant = (textbox.innerText || "").replace(/\u00a0/g, " ").trim();
      textbox.dispatchEvent(new KeyboardEvent("keydown", {
        key: "Backspace", code: "Backspace", keyCode: 8, which: 8, bubbles: true, cancelable: true
      }));
      textbox.dispatchEvent(new KeyboardEvent("keyup", {
        key: "Backspace", code: "Backspace", keyCode: 8, which: 8, bubbles: true
      }));
      await sleep(250);
      let apres = (textbox.innerText || "").replace(/\u00a0/g, " ").trim();
      if (apres === avant) {
        // Fallback si Lexical n'a pas réagi au keydown Backspace seul
        document.execCommand("delete", false, null);
        await sleep(250);
        apres = (textbox.innerText || "").replace(/\u00a0/g, " ").trim();
      }
      logM(`  Backspace #${k + 1} : ${JSON.stringify(apres.slice(0, 140))}`);
      const delta = avant.length - apres.length;
      if (delta === 0) {
        logM("⚠️ Backspace n'a rien supprimé dans Lexical — arrêt du raccourcissement.");
        return { ok: false, skipped: false, reason: "backspace_no_effect" };
      }
      if (delta === 1) {
        logM("⚠️ Backspace n'a retiré qu'1 lettre au lieu du mot entier — arrêt par sécurité (ne valide pas !).");
        return { ok: false, skipped: false, reason: "deleted_single_char" };
      }
    }

    return { ok: true, skipped: false };
  };

  const zonesDejaDepliees = new WeakSet();
  const zonesDejaLoguees = new WeakSet();
  let trouve = null;

  for (let scrollTry = 0; scrollTry < 15; scrollTry++) {
    const nbArticles = document.querySelectorAll('[role="article"]').length;
    const nbPos = document.querySelectorAll('[aria-posinset]').length;
    const msgNodes = Array.from(document.querySelectorAll('[data-ad-preview="message"], [data-ad-comet-preview="message"]'));
    logM(`Scan #${scrollTry + 1} (scrollY=${Math.round(window.scrollY)}) : articles=${nbArticles}, posinset=${nbPos}, messages=${msgNodes.length}`);

    const zones = msgNodes.length > 0
      ? msgNodes
      : Array.from(document.querySelectorAll('[aria-posinset] [dir="auto"], [role="article"] [dir="auto"]'));

    for (const zone of zones) {
      if (!estVisible(zone)) continue;
      if (zone.closest('div[role="dialog"]')) continue;
      if (zone.closest('form')) continue;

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
          const infoBd = trouverNomMentionPourCible(cibleForcee);
          matchInfo = {
            artiste_id: infoBd.id,
            cible: cibleForcee,
            nom_mention: infoBd.nom_mention,
            texteBrut,
            variantes: [cibleForcee],
            source: "manuel"
          };
        }
      } else if (texteSansLiens.includes("@")) {
        matchInfo = extraireArtisteApresAt(texteSansLiens);
      }

      if (!matchInfo) continue;

      const foundBtn = trouverBoutonActionsPost(zone);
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
    window.scrollBy(0, 1000);
    await sleep(1000);
  }

  if (!trouve) {
    const msg = "Aucun post avec @ brut non-tagué trouvé (15 scrolls effectués).";
    afficherToast(`⚠️ ${msg}`, "#7c2d12", "#ffedd5");
    logM(msg);
    return { ok: false, status: "no_post", message: msg };
  }

  logM(`Post sélectionné (${trouve.source}) → cible='${trouve.cible}' | nom_mention='${trouve.nom_mention || "(aucun)"}' | btn='${trouve.btnLabel}'`);
  logM(`Extrait : ${trouve.extrait}`);
  trouve.zone.scrollIntoView({ block: "center" });
  await sleep(500);

  trouve.btnActions.click();

  let menuOuvert = null;
  let btnModifier = null;
  for (let i = 0; i < 12; i++) {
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
      if (btnModifier || items.length > 0) break;
    }
  }

  if (!btnModifier) {
    if (menuOuvert) {
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    }
    const msg = menuOuvert
      ? "Option 'Modifier la publication' absente du menu '...' ouvert."
      : "Menu '...' ne s'est pas ouvert après le clic.";
    logM(msg);
    return { ok: false, status: "no_edit_btn", message: msg };
  }

  const labelModif = (btnModifier.innerText || "").replace(/\s+/g, " ").trim().slice(0, 50);
  logM(`Clic strict dans [role="menu"] sur : '${labelModif}'`);
  btnModifier.click();

  let textbox = null;
  let dialog = null;
  for (let i = 0; i < 25; i++) {
    await sleep(300);
    const dlgs = Array.from(document.querySelectorAll('div[role="dialog"]')).filter(estVisible);
    for (const d of dlgs) {
      const tb = d.querySelector('div[role="textbox"][contenteditable="true"]');
      if (tb && estVisible(tb)) {
        dialog = d;
        textbox = tb;
        break;
      }
    }
    if (textbox) break;
  }

  if (!textbox || !dialog) {
    const nbDlgs = document.querySelectorAll('div[role="dialog"]').length;
    const nbTbs = document.querySelectorAll('[contenteditable="true"]').length;
    const msg = `Zone d'édition introuvable dans la modale (dialogs=${nbDlgs}, contenteditable=${nbTbs}).`;
    logM(msg);
    return { ok: false, status: "no_textbox", message: msg };
  }

  const texteOriginal = (textbox.innerText || "").replace(/\u00a0/g, " ").trim();
  logM(`Texte original dans l'éditeur : ${JSON.stringify(texteOriginal.slice(0, 220))}`);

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

  let options = [];
  for (let i = 0; i < 16; i++) {
    await sleep(300);
    const bl = detecterBlocus();
    if (bl) return { ok: false, status: "blocked", message: bl };
    const found = Array.from(
      document.querySelectorAll('[role="listbox"] [role="option"], ul[role="listbox"] li, div[role="option"]')
    ).filter(estVisible);
    if (found.length > 0) {
      options = found;
      break;
    }
  }

  if (options.length === 0) {
    const msg = "Menu @ NON ouvert via execCommand seul. Rien enregistré.";
    logM(`⚠️ ${msg}`);
    afficherToast("⚠️ Menu @ non ouvert — rien n'a été enregistré", "#7c2d12", "#ffedd5");
    return { ok: false, status: "no_suggestions", message: msg, artiste_id: trouve.artiste_id, cible: trouve.cible, nom_mention: trouve.nom_mention };
  }

  const listeLogs = options.slice(0, 8).map((o, idx) => `${idx + 1}. ${(o.innerText || "").replace(/\s+/g, " ").trim().slice(0, 70)}`);
  logM(`Suggestions @ trouvées (${options.length}) : ${listeLogs.join(" | ")}`);

  const ciblesNorm = new Set(
    [trouve.cible, ...(trouve.variantes || [])].filter(Boolean).map(normaliser)
  );
  const exacts = [];
  const starts = [];
  for (const opt of options) {
    const premiere = normaliser(String(opt.innerText || "").split("\n")[0] || "");
    if (ciblesNorm.has(premiere)) exacts.push(opt);
    else if (Array.from(ciblesNorm).some(c => premiere.startsWith(c))) starts.push(opt);
  }

  let choix = null;
  if (exacts.length === 1) {
    choix = exacts[0];
  } else if (exacts.length > 1) {
    const msg = `Ambiguïté : ${exacts.length} suggestions exactes pour '${trouve.cible}'. Rien enregistré !`;
    logM(`⚠️ ${msg}`);
    afficherToast(`⚠️ Homonymes détectés (${exacts.length}) — vérifie !`, "#7c2d12", "#ffedd5");
    return { ok: false, status: "ambiguous", message: msg, suggestions: listeLogs, artiste_id: trouve.artiste_id, cible: trouve.cible, nom_mention: trouve.nom_mention };
  } else if (starts.length === 1) {
    choix = starts[0];
  } else {
    const msg = `Aucune correspondance exacte unique pour '${trouve.cible}'. Rien enregistré !`;
    logM(`⚠️ ${msg}`);
    afficherToast(`⚠️ Aucune suggestion exacte — rien enregistré`, "#7c2d12", "#ffedd5");
    return { ok: false, status: "no_exact_match", message: msg, suggestions: listeLogs, artiste_id: trouve.artiste_id, cible: trouve.cible, nom_mention: trouve.nom_mention };
  }

  const choixPremierNom = String(choix.innerText || "").split("\n")[0].trim();
  const choixTxt = (choix.innerText || "").replace(/\s+/g, " ").trim().slice(0, 70);
  logM(`Sélection suggestion : '${choixTxt}' → clic complet (SANS enregistrer)...`);

  choix.scrollIntoView({ block: "nearest" });
  choix.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, cancelable: true }));
  choix.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, cancelable: true }));
  choix.dispatchEvent(new PointerEvent("pointerup", { bubbles: true, cancelable: true }));
  choix.dispatchEvent(new MouseEvent("mouseup", { bubbles: true, cancelable: true }));
  choix.click();
  await sleep(900);

  // Si un nom_mention plus court est configuré en BD (ex: "Sarah Choisy" pour "Sarah Choisy Chanteuse")
  let trimInfo = "";
  if (trouve.nom_mention) {
    const resTrim = await raccourcirMentionSiNecessaire(textbox, choixPremierNom, trouve.nom_mention);
    if (!resTrim.skipped) {
      trimInfo = resTrim.ok
        ? ` | raccourci → '${trouve.nom_mention}'`
        : ` | ⚠ raccourcissement stoppé (${resTrim.reason})`;
    }
  }

  const texteApres = (textbox.innerText || "").replace(/\u00a0/g, " ").trim();
  const encoreAtBrut = extraireTexteBrutSansLiens(textbox).includes("@");
  logM(`Vérif éditeur après clic : texte=${JSON.stringify(texteApres.slice(0, 220))} | encore_@brut=${encoreAtBrut}${trimInfo}`);

  afficherToast(`👀 Mention insérée (${trouve.nom_mention || trouve.cible}) — VÉRIFIE puis valide !`, "#14532d", "#86efac");
  return {
    ok: true,
    status: "ready_to_validate",
    message: `Mention '${choixTxt}' insérée${trimInfo} (encore_@brut=${encoreAtBrut}). Vérifie puis valide.`,
    suggestions: listeLogs,
    extrait: trouve.extrait,
    artiste_id: trouve.artiste_id,
    cible: trouve.cible,
    nom_mention: trouve.nom_mention,
    nom_facebook: choixPremierNom
  };
}

async function scriptValiderOuAnnulerEdit(mode) {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const normaliser = (txt) =>
    String(txt || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/\s+/g, " ").trim().toLowerCase();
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
          await sleep(2200);
          return { ok: true, status: "saved", message: "Enregistré ! Vérifie que le nom est bien bleu et cliquable sur le post." };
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
    try {
      const injected = await chrome.scripting.executeScript({
        target: { tabId },
        injectImmediately: true,
        func: scriptPreparerMentionDansPage,
        args: [cmd]
      });
      const res = injected && injected[0] && injected[0].result;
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
      await envoyerDoneMentions(token, "prepare_mention", false, "error", String(e));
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
        args: [mode]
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
envoyerEtatExact();
pollGererPages();
pollMentions();
