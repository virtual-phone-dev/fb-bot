


// ==UserScript==
// @name         Blue Music - Auto-Sauvegarde Profil Visité
// @namespace    http://tampermonkey.net/
// @version      1.3
// @description  Envoie automatiquement Nom + Lien à aspirateur-presse-papier.py (port 8766) avec sélecteur Playwright
// @match        https://www.facebook.com/*
// @match        https://web.facebook.com/*
// @grant        GM_xmlhttpRequest
// @connect      127.0.0.1
// ==/UserScript==

(function () {
    "use strict";

    const ENDPOINT = "http://127.0.0.1:8766/visite";
    const DELAI_INITIAL_MS = 450;
    const DELAI_RETRY_MS = 600;
    const MAX_ESSAIS = 12;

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
        const low = n.toLowerCase();
        if (NOMS_INTERDITS.has(low)) return false;
        if (/^[\d\s.,kmb+]+$/i.test(n)) return false;
        return true;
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
            return {
                cle: "id:" + id,
                url: `https://www.facebook.com/profile.php?id=${id}`
            };
        }

        const segs = path.split("/").filter(Boolean);
        if (segs.length === 0) return null;
        const premier = segs[0].toLowerCase();
        if (SEGMENTS_EXCLUS.has(premier)) return null;

        if (segs.length === 1) {
            return {
                cle: "u:" + premier,
                url: `https://www.facebook.com/${segs[0]}`
            };
        }
        if (segs.length === 2 && /^(reels|reels_tab|videos|photos|about|followers|mentions)$/i.test(segs[1])) {
            return {
                cle: "u:" + premier,
                url: `https://www.facebook.com/${segs[0]}`
            };
        }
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
        // 1. Ton sélecteur Playwright exact (prioritaire)
        const selecteursPlaywright = [
            'div[role="main"] span[dir="auto"] div[role="button"]',
            'span[dir="auto"] div[role="button"]'
        ];
        for (const sel of selecteursPlaywright) {
            const els = document.querySelectorAll(sel);
            for (const el of els) {
                if (el.closest('[role="banner"], [role="navigation"], [aria-hidden="true"]')) continue;
                if (!estVisible(el)) continue;
                const nom = lireTexteBouton(el);
                if (nomValide(nom)) return { nom, source: sel };
            }
        }

        // 2. Secours : H1 / heading aria-level=1
        const selecteursTitres = [
            'div[role="main"] h1',
            'div[role="main"] [role="heading"][aria-level="1"]',
            "h1",
            '[role="heading"][aria-level="1"]'
        ];
        for (const sel of selecteursTitres) {
            const els = document.querySelectorAll(sel);
            for (const el of els) {
                if (el.closest('[role="banner"], [role="navigation"], [aria-hidden="true"]')) continue;
                if (!estVisible(el)) continue;
                const nom = nettoyerNom(el.innerText || el.textContent);
                if (nomValide(nom)) return { nom, source: sel };
            }
        }

        // 3. Secours : document.title
        const titre = nettoyerNom(document.title);
        if (nomValide(titre)) return { nom: titre, source: "document.title" };

        // 4. Secours : og:title (seulement si pas de navigation SPA)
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
                "position:fixed",
                "bottom:18px",
                "right:18px",
                "z-index:2147483647",
                "padding:10px 14px",
                "border-radius:8px",
                "color:#fff",
                "font-family:'Segoe UI',sans-serif",
                "font-size:13px",
                "font-weight:700",
                "box-shadow:0 6px 20px rgba(0,0,0,0.45)",
                "max-width:420px",
                "pointer-events:none",
                "transition:opacity 0.25s"
            ].join(";");
            document.body.appendChild(box);
        }
        box.style.background = bg;
        box.style.opacity = "1";
        box.textContent = texte;
        clearTimeout(box._t);
        box._t = setTimeout(() => {
            box.style.opacity = "0";
        }, 4500);
    }

    function envoyerPayload(nom, source, url) {
        GM_xmlhttpRequest({
            method: "POST",
            url: ENDPOINT,
            headers: { "Content-Type": "application/json" },
            data: JSON.stringify({ nom: nom, url: url }),
            onload: function (resp) {
                try {
                    const data = JSON.parse(resp.responseText || "{}");
                    if (!data.ok) return;
                    const tagNom = nom ? `(lu: ${nom})` : "(⚠️ NOM INTROUVABLE)";
                    if (data.pause) {
                        afficherToast("⏸️ Aspirateur en pause", "#52525b");
                    } else if (data.en_attente) {
                        afficherToast("⏳ En file d'attente (saisie vidéo)", "#92400e");
                    } else if (data.existe_bd && data.existe_fichier) {
                        afficherToast(`⚠️ EN BD & FICHIER ${tagNom}`, "#b91c1c");
                    } else if (data.existe_bd) {
                        afficherToast(`⚠️ DÉJÀ EN BD (${data.page}, ${data.nb_videos}v) — sauvé quand même ! ${tagNom}`, "#c2410c");
                    } else if (data.existe_fichier) {
                        afficherToast(`ℹ️ Déjà dans le fichier — bloc repris ${tagNom}`, "#1d4ed8");
                    } else if (data.saved) {
                        if (nom) {
                            afficherToast(`💾 Sauvé : ${nom}`, "#15803d");
                        } else {
                            afficherToast(`⚠️ Lien seul sauvé — nom introuvable`, "#a16207");
                        }
                    }
                } catch {}
            },
            onerror: function () {
            }
        });
    }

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
            envoyerPayload(nom, source, profil.url);
            return;
        }

        if (!lienEnvoye && nbEssais >= 3) {
            lienEnvoye = true;
            console.log("[BM-AUTO] Lien seul envoyé :", {
                url: profil.url,
                title: document.title,
                playwrightBtns: Array.from(document.querySelectorAll('span[dir="auto"] div[role="button"]')).slice(0, 8).map(lireTexteBouton),
                h1: Array.from(document.querySelectorAll("h1")).map(e => (e.innerText || e.textContent || "").trim())
            });
            envoyerPayload("", "aucune", profil.url);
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

    planifier(true);

    document.addEventListener("visibilitychange", () => {
        if (document.visibilityState === "visible") {
            planifier(true);
        }
    });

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

