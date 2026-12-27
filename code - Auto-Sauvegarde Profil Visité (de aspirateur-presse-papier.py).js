


// ==UserScript==
// @name         Blue Music - Auto-Sauvegarde Profil Visité & Clic Vidéo (de aspirateur-presse-papier.py)
// @namespace    http://tampermonkey.net/
// @version      1.8
// @description  Envoie /visite, /video, /onglet, /quitte, écoute /cmd et bloque l'ouverture des vidéos déjà dans bm.db ou r *.txt (Shift+Clic pour forcer)
// @match        https://www.facebook.com/*
// @match        https://web.facebook.com/*
// @grant        GM_xmlhttpRequest
// @grant        window.close
// @connect      127.0.0.1
// ==/UserScript==

(function () {
    "use strict";

    const ENDPOINT_VISITE = "http://127.0.0.1:8766/visite";
    const ENDPOINT_VIDEO = "http://127.0.0.1:8766/video";
    const ENDPOINT_ONGLET = "http://127.0.0.1:8766/onglet";
    const ENDPOINT_QUITTE = "http://127.0.0.1:8766/quitte";
    const ENDPOINT_CMD = "http://127.0.0.1:8766/cmd";
    const ENDPOINT_LIENS = "http://127.0.0.1:8766/liens_existants";
    const DELAI_INITIAL_MS = 450;
    const DELAI_RETRY_MS = 600;
    const MAX_ESSAIS = 12;

    const TAB_ID = Math.random().toString(36).slice(2) + "_" + Date.now();
    const URL_INITIALE = window.location.href;
    let ogTitleAutorise = true;

    const SEGMENTS_EXCLUS = new Set([
        "reel", "reels", "watch", "videos", "video", "posts", "photo", "photos",
        "stories", "groups", "marketplace", "notifications", "messages", "friends",
        "bookmarks", "settings", "search", "gaming", "events", "pages", "saved",
        "memories", "login", "checkpoint", "help", "privacy", "policies", "home.php",
        "share", "permalink.php", "story.php", "video.php", "ads", "business"
    ]);

    const NOMS_INTERDITS = new Set([
        "facebook", "notifications", "reels", "vidéos", "videos",
        "accueil", "menu", "amis", "ami(e)", "groupes", "marketplace",
        "paramètres", "rechercher", "messages", "message", "watch", "gaming",
        "créer", "nouvelle publication", "publications", "posts", "à propos",
        "about", "photos", "mentions", "followers", "suivre", "follow",
        "abonné", "abonné(e)", "suivi(e)", "s'abonner", "contacter",
        "ajouter", "j'aime", "aimer", "like", "plus", "more", "voir plus",
        "see more", "tout voir", "voir tout", "envoyer un message", "appeler",
        "itinéraire", "réserver", "acheter", "modifier le profil", "modifier",
        "tableau de bord professionnel", "watch, reels & videos",
        "connexion", "se connecter", "log in", "log into facebook",
        "chargement...", "loading..."
    ]);

    let timerEnvoi = null;
    let cleCourante = "";
    let nomEnvoye = false;
    let lienEnvoye = false;
    let nbEssais = 0;
    let dernierLienVideo = "";
    let dernierClicVideoTs = 0;

    // Cache local synchrone des vidéos déjà existantes (bm.db + tous les r *.txt + transit + session)
    let liensConnus = new Map();
    let versionLiens = -1;
    let bloquerExistantes = true;

    function nettoyerNom(txt) {
        return (txt || "")
            .replace(/[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]/g, "")
            .replace(/^\(\d+\+?\)\s*/, "")
            .replace(/^(?:Reels|Vidéos|Videos)\s+de\s+/i, "")
            .replace(/\s*[|\-–—•·]\s*Facebook.*$/i, "")
            .replace(/\s*[|\-–—•·]\s*(?:Reels|Vidéos|Videos|Photos|À propos|About)\s*$/i, "")
            .replace(/\s*(?:Compte vérifié|Compte certifié|Verified account|Verified)\s*$/i, "")
            .replace(/\s+/g, " ")
            .trim();
    }

    function nomValide(n) {
        if (!n || n.length > 120) return false;
        if (NOMS_INTERDITS.has(n.toLowerCase())) return false;
        if (/^[\d\s.,kmb+]+$/i.test(n)) return false;
        return true;
    }

    function cleLienContenu(url) {
        if (!url) return "";
        const u = url.trim();
        let m = u.match(/\/reel\/(\d+)/i);
        if (m) return "reel:" + m[1];
        m = u.match(/\/videos\/(?:[^/]+\/)?(\d+)/i);
        if (m) return "video:" + m[1];
        m = u.match(/[?&]v=([^&]+)/i);
        if (m) return "v:" + m[1];
        return u.replace(/\/+$/, "").toLowerCase();
    }

    function extraireProfilPropre(href) {
        let u;
        try {
            u = new URL(href);
        } catch {
            return null;
        }
        const path = u.pathname.replace(/\/+$/, "");

        if (path.toLowerCase() === "/profile.php") {
            const id = u.searchParams.get("id");
            if (!id || !/^\d+$/.test(id)) return null;
            return { cle: "id:" + id, url: `https://www.facebook.com/profile.php?id=${id}` };
        }

        const segs = path.split("/").filter(Boolean);
        if (segs.length === 0) return null;
        const premier = segs[0].toLowerCase();
        if (SEGMENTS_EXCLUS.has(premier)) return null;

        if (segs.length === 1 || (segs.length === 2 && /^(reels|reels_tab|videos|photos|about|followers|mentions)$/i.test(segs[1]))) {
            return { cle: "u:" + premier, url: `https://www.facebook.com/${segs[0]}` };
        }
        return null;
    }

    function extraireVideoPropre(rawHref) {
        if (!rawHref || rawHref.startsWith("#") || rawHref.startsWith("javascript:")) return null;
        let u;
        try {
            u = new URL(rawHref, window.location.href);
        } catch {
            return null;
        }
        const host = u.hostname.toLowerCase();
        if (!host.includes("facebook.com") && host !== "fb.watch") return null;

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

        if (/^\/watch$/i.test(path)) {
            const v = u.searchParams.get("v");
            return (v && /^\d+$/.test(v)) ? `https://www.facebook.com/watch/?v=${v}` : null;
        }
        if (/^\/video\.php$/i.test(path)) {
            const v = u.searchParams.get("v");
            return (v && /^\d+$/.test(v)) ? `https://www.facebook.com/video.php?v=${v}` : null;
        }

        m = path.match(/^\/share\/([rv])\/([^/?#]+)$/i);
        if (m) return `https://www.facebook.com/share/${m[1]}/${m[2]}`;

        return null;
    }

    function estVisible(el) {
        if (!el) return false;
        const r = el.getBoundingClientRect();
        return r.width > 2 && r.height > 2;
    }

    function lireTexteBouton(el) {
        let brut = (el.childNodes && el.childNodes.length > 0) ? (el.childNodes[0].textContent || "") : "";
        if (!brut.trim()) brut = el.innerText || el.textContent || "";
        return nettoyerNom(brut);
    }

    function extraireNomProfil() {
        for (const sel of ['div[role="main"] span[dir="auto"] div[role="button"]', 'span[dir="auto"] div[role="button"]']) {
            for (const el of document.querySelectorAll(sel)) {
                if (el.closest('[role="banner"], [role="navigation"], [aria-hidden="true"]') || !estVisible(el)) continue;
                const nom = lireTexteBouton(el);
                if (nomValide(nom)) return { nom, source: sel };
            }
        }
        for (const sel of ['div[role="main"] h1', 'div[role="main"] [role="heading"][aria-level="1"]', "h1", '[role="heading"][aria-level="1"]']) {
            for (const el of document.querySelectorAll(sel)) {
                if (el.closest('[role="banner"], [role="navigation"], [aria-hidden="true"]') || !estVisible(el)) continue;
                const nom = nettoyerNom(el.innerText || el.textContent);
                if (nomValide(nom)) return { nom, source: sel };
            }
        }
        const titre = nettoyerNom(document.title);
        if (nomValide(titre)) return { nom: titre, source: "document.title" };

        if (ogTitleAutorise) {
            const meta = document.querySelector('meta[property="og:title"]');
            const og = nettoyerNom(meta ? meta.getAttribute("content") : "");
            if (nomValide(og)) return { nom: og, source: "og:title" };
        }
        return { nom: "", source: "aucune" };
    }

    function afficherToast(texte, bg) {
        let box = document.getElementById("bm-auto-visite-toast");
        if (!box) {
            box = document.createElement("div");
            box.id = "bm-auto-visite-toast";
            box.style.cssText = [
                "position:fixed", "bottom:18px", "right:18px", "z-index:2147483647",
                "padding:10px 14px", "border-radius:8px", "color:#fff",
                "font-family:'Segoe UI',sans-serif", "font-size:13px", "font-weight:700",
                "box-shadow:0 6px 20px rgba(0,0,0,0.45)", "max-width:420px",
                "pointer-events:none", "transition:opacity 0.25s"
            ].join(";");
            document.body.appendChild(box);
        }
        box.style.background = bg;
        box.style.opacity = "1";
        box.textContent = texte;
        clearTimeout(box._t);
        box._t = setTimeout(() => { box.style.opacity = "0"; }, 4500);
    }

    function rafraichirLiensExistants() {
        GM_xmlhttpRequest({
            method: "GET",
            url: `${ENDPOINT_LIENS}?v=${versionLiens}`,
            onload: function (resp) {
                try {
                    const data = JSON.parse(resp.responseText || "{}");
                    if (!data.ok) return;
                    bloquerExistantes = Boolean(data.bloquer);
                    if (data.inchange) return;
                    versionLiens = Number(data.version || 0);
                    const nv = new Map();
                    const obj = data.liens || {};
                    for (const k of Object.keys(obj)) {
                        nv.set(k, obj[k]);
                    }
                    liensConnus = nv;
                } catch {}
            },
            onerror: function () {}
        });
    }

    function envoyerVisite(nom, source, url) {
        GM_xmlhttpRequest({
            method: "POST",
            url: ENDPOINT_VISITE,
            headers: { "Content-Type": "application/json" },
            data: JSON.stringify({ nom: nom, url: url, tab_id: TAB_ID }),
            onload: function (resp) {
                try {
                    const data = JSON.parse(resp.responseText || "{}");
                    if (!data.ok) return;
                    const tagNom = nom ? `(lu: ${nom})` : "(⚠️ NOM INTROUVABLE)";
                    if (data.pause) {
                        afficherToast("⏸️ Aspirateur en pause", "#52525b");
                    } else if (data.en_attente) {
                        afficherToast("⏳ En file d'attente", "#92400e");
                    } else if (data.deja_jamais) {
                        afficherToast(`🚫 DÉJÀ JAMAIS EN BD ${tagNom}`, "#991b1b");
                    } else if (data.existe_bd && data.existe_fichier) {
                        afficherToast(`⚠️ EN BD & FICHIER ${tagNom}`, "#b91c1c");
                    } else if (data.existe_bd) {
                        afficherToast(`⚠️ DÉJÀ EN BD (${data.page}, ${data.nb_videos}v) — sauvé ! ${tagNom}`, "#c2410c");
                    } else if (data.existe_fichier) {
                        afficherToast(`ℹ️ Déjà dans le fichier — bloc repris ${tagNom}`, "#1d4ed8");
                    } else if (data.saved) {
                        afficherToast(nom ? `💾 Sauvé : ${nom}` : "⚠️ Lien seul sauvé — nom introuvable", nom ? "#15803d" : "#a16207");
                    }
                } catch {}
            },
            onerror: function () {}
        });
    }

    function envoyerVideo(videoUrl, forcer) {
        const profil = extraireProfilPropre(window.location.href);
        const nom = profil ? extraireNomProfil().nom : "";
        GM_xmlhttpRequest({
            method: "POST",
            url: ENDPOINT_VIDEO,
            headers: { "Content-Type": "application/json" },
            data: JSON.stringify({
                url: videoUrl,
                profil_url: profil ? profil.url : "",
                nom: nom,
                tab_id: TAB_ID,
                forcer: Boolean(forcer)
            }),
            onload: function (resp) {
                try {
                    const data = JSON.parse(resp.responseText || "{}");
                    if (!data.ok) return;
                    if (data.pause) {
                        afficherToast("⏸️ Aspirateur en pause", "#52525b");
                    } else if (data.bloque) {
                        afficherToast(data.message || "🚫 Vidéo déjà enregistrée — bloquée !", "#991b1b");
                    } else if (data.deja_present) {
                        afficherToast(data.message || "⚠️ Lien vidéo déjà présent", "#b45309");
                    } else if (data.deja_active) {
                        afficherToast(data.message || "ℹ️ Vidéo déjà prête", "#1d4ed8");
                    } else if (data.remplacement_en_attente) {
                        afficherToast(data.message || "🔄 Remplacer l'ancienne ? Tape un code (sinon gardée)", "#1d4ed8");
                    } else if (data.remplace) {
                        afficherToast("🔄 Nouveau lien sauvé (ancien écrasé)", "#1d4ed8");
                    } else if (data.saved) {
                        afficherToast("💾 Lien vidéo sauvé — tape le code", "#15803d");
                    }
                    rafraichirLiensExistants();
                } catch {}
            },
            onerror: function () {}
        });
    }

    function signalerOngletActif() {
        if (document.visibilityState !== "visible") return;
        GM_xmlhttpRequest({
            method: "POST",
            url: ENDPOINT_ONGLET,
            headers: { "Content-Type": "application/json" },
            data: JSON.stringify({ url: window.location.href, tab_id: TAB_ID }),
            onload: function (resp) {
                try {
                    const data = JSON.parse(resp.responseText || "{}");
                    if (data.ok && (data.supprime || data.message)) {
                        afficherToast(data.message || "🧹 Lien sans code supprimé (nouvel onglet)", "#52525b");
                    }
                } catch {}
            },
            onerror: function () {}
        });
    }

    function signalerQuitteOnglet() {
        GM_xmlhttpRequest({
            method: "POST",
            url: ENDPOINT_QUITTE,
            headers: { "Content-Type": "application/json" },
            data: JSON.stringify({ url: window.location.href, tab_id: TAB_ID }),
            onload: function (resp) {
                try {
                    const data = JSON.parse(resp.responseText || "{}");
                    if (data.ok && data.fermer_onglet) {
                        window.close();
                    }
                } catch {}
            },
            onerror: function () {}
        });
    }

    function verifierCommandePython() {
        if (document.visibilityState !== "visible") return;
        const focus = document.hasFocus() ? 1 : 0;
        const qs = `?tab_id=${encodeURIComponent(TAB_ID)}&url=${encodeURIComponent(window.location.href)}&focus=${focus}`;
        GM_xmlhttpRequest({
            method: "GET",
            url: ENDPOINT_CMD + qs,
            onload: function (resp) {
                try {
                    const data = JSON.parse(resp.responseText || "{}");
                    if (data.ok && data.fermer_onglet) {
                        window.close();
                    }
                } catch {}
            },
            onerror: function () {}
        });
    }

    function bloquerSiExistante(e, videoUrl, estMousedownMilieu) {
        const cle = cleLienContenu(videoUrl);
        if (!bloquerExistantes || !cle || !liensConnus.has(cle)) return false;

        // Shift+Clic = forcer l'ouverture (dans un nouvel onglet pour éviter une nouvelle fenêtre Chrome)
        if (e.shiftKey) {
            if (!estMousedownMilieu) {
                if (e.type === "click") {
                    e.preventDefault();
                    e.stopPropagation();
                    e.stopImmediatePropagation();
                    window.open(videoUrl, "_blank");
                }
                console.log(`[BM-AUTO] Shift+Clic forcé -> ${videoUrl}`);
                envoyerVideo(videoUrl, true);
            }
            return true;
        }

        // Bloque instantanément l'ouverture de la vidéo déjà existante
        e.preventDefault();
        e.stopPropagation();
        e.stopImmediatePropagation();

        if (!estMousedownMilieu) {
            const now = Date.now();
            if (videoUrl !== dernierLienVideo || (now - dernierClicVideoTs) >= 900) {
                dernierLienVideo = videoUrl;
                dernierClicVideoTs = now;
                const raison = liensConnus.get(cle) || "déjà enregistrée";
                console.log(`[BM-AUTO] Vidéo BLOQUÉE (${raison}) -> ${videoUrl}`);
                afficherToast(`🚫 Déjà enregistrée — ouverture bloquée !\n${raison} (Shift+Clic pour forcer)`, "#991b1b");
            }
        }
        return true;
    }

    function onClicVideo(e) {
        if (e.type === "mousedown" && e.button !== 1) return;
        if (e.type === "click" && e.button !== 0) return;
        if (e.type === "auxclick" && e.button !== 1) return;
        const a = e.target && e.target.closest ? e.target.closest("a[href]") : null;
        if (!a || a.closest('[role="banner"]')) return;
        const videoUrl = extraireVideoPropre(a.getAttribute("href") || a.href);
        if (!videoUrl) return;

        // 1. Blocage synchrone instantané si déjà dans bm.db ou un r *.txt
        if (bloquerSiExistante(e, videoUrl, e.type === "mousedown")) return;
        if (e.type === "mousedown") return;

        // 2. Vidéo nouvelle -> envoi normal à Python
        const now = Date.now();
        if (videoUrl === dernierLienVideo && (now - dernierClicVideoTs) < 900) return;
        dernierLienVideo = videoUrl;
        dernierClicVideoTs = now;
        console.log(`[BM-AUTO] Clic vidéo -> ${videoUrl}`);
        envoyerVideo(videoUrl, false);
    }

    document.addEventListener("mousedown", onClicVideo, true);
    document.addEventListener("click", onClicVideo, true);
    document.addEventListener("auxclick", onClicVideo, true);

    function tenterCapture() {
        if (document.visibilityState !== "visible") return;
        const profil = extraireProfilPropre(window.location.href);
        if (!profil) return;
        if (profil.cle !== cleCourante) {
            cleCourante = profil.cle;
            nomEnvoye = false;
            lienEnvoye = false;
            nbEssais = 0;
        }
        if (nomEnvoye) return;
        nbEssais += 1;
        const { nom, source } = extraireNomProfil();
        if (nom) {
            console.log(`[BM-AUTO] OK essai #${nbEssais} (${source}) -> "${nom}" | ${profil.url}`);
            nomEnvoye = true;
            lienEnvoye = true;
            envoyerVisite(nom, source, profil.url);
            return;
        }
        if (!lienEnvoye && nbEssais >= 3) {
            lienEnvoye = true;
            envoyerVisite("", "aucune", profil.url);
        }
        if (nbEssais < MAX_ESSAIS) {
            clearTimeout(timerEnvoi);
            timerEnvoi = setTimeout(tenterCapture, DELAI_RETRY_MS);
        }
    }

    function planifier(resetEtat) {
        if (resetEtat) {
            cleCourante = "";
            nomEnvoye = false;
            lienEnvoye = false;
            nbEssais = 0;
        }
        if (document.visibilityState !== "visible") return;
        clearTimeout(timerEnvoi);
        timerEnvoi = setTimeout(tenterCapture, DELAI_INITIAL_MS);
    }

    rafraichirLiensExistants();
    signalerOngletActif();
    planifier(true);

    document.addEventListener("visibilitychange", () => {
        if (document.visibilityState === "visible") {
            rafraichirLiensExistants();
            signalerOngletActif();
            planifier(true);
        } else if (document.visibilityState === "hidden") {
            signalerQuitteOnglet();
        }
    });

    setInterval(verifierCommandePython, 400);
    setInterval(() => {
        if (document.visibilityState === "visible") {
            rafraichirLiensExistants();
        }
    }, 3000);

    let derniereUrl = window.location.href;
    setInterval(() => {
        if (window.location.href !== derniereUrl) {
            derniereUrl = window.location.href;
            if (window.location.href !== URL_INITIALE) {
                ogTitleAutorise = false;
            }
            planifier(true);
        }
    }, 500);
})();

