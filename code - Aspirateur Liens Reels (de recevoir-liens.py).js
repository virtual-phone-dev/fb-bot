




// ==UserScript==
// @name         Facebook Aspirateur Liens Reels (Blue Music)
// @namespace    http://tampermonkey.net/
// @version      3.2
// @description  Clique sur un artiste -> enregistre son lien /reels dans liens-reels.txt avec blocage strict + bouton Forcer
// @match        https://www.facebook.com/*
// @match        https://web.facebook.com/*
// @match        https://m.facebook.com/*
// @grant        GM_xmlhttpRequest
// @grant        unsafeWindow
// @connect      127.0.0.1
// @run-at       document-start
// ==/UserScript==

(function () {
    'use strict';

    // ======================= CONFIG =======================
    const SERVEUR = 'http://127.0.0.1:8765';
    const CLE_ACTIF = 'bm_aspirer_liens_actif';
    const CLE_EXCLUES = 'bm_mentions_reels_exclues';
    const PAGES_EXCLUES_FIXES = []; // ex: ['mapage', '1000123456789']
    // ======================================================

    let actif = localStorage.getItem(CLE_ACTIF) !== '0';
    let totalLiens = null;
    let serveurOk = false;

    const CHEMINS_EXCLUS = new Set([
        'reel', 'reels', 'videos', 'video.php', 'watch', 'photo', 'photo.php', 'photos',
        'posts', 'share', 'sharer.php', 'groups', 'events', 'pages', 'marketplace',
        'gaming', 'messages', 'notifications', 'settings', 'friends', 'bookmarks',
        'stories', 'hashtag', 'search', 'help', 'privacy', 'policies', 'ads', 'business',
        'l.php', 'permalink.php', 'story.php', 'dialog', 'login', 'logout', 'saved',
        'memories', 'feeds', 'professional_dashboard', 'composer', 'latest', 'ad_center',
        'insights', 'media', 'note.php', 'ajax', 'api', 'me', 'home.php', 'checkpoint',
        'recover', 'r.php', 'pg', 'browse', 'discover', 'fundraisers', 'live', 'about',
        'privacy_center', 'help_center', 'support', 'legal'
    ]);

    const PARAMS_EXCLUS = ['fbid', 'story_fbid', 'comment_id', 'reply_comment_id', 'v', 'set', 'multi_permalinks'];

    function lireExclues() {
        const set = new Set(PAGES_EXCLUES_FIXES.map(x => String(x).toLowerCase().trim()).filter(Boolean));
        try {
            const arr = JSON.parse(localStorage.getItem(CLE_EXCLUES) || '[]');
            if (Array.isArray(arr)) {
                for (const item of arr) set.add(String(item).toLowerCase());
            }
        } catch {}
        return set;
    }

    function sauverExclues(set) {
        localStorage.setItem(CLE_EXCLUES, JSON.stringify([...set]));
    }

    function infosProfil(urlStr) {
        let u;
        try {
            u = new URL(urlStr, location.origin);
        } catch {
            return null;
        }
        if (!/(^|\.)facebook\.com$/i.test(u.hostname)) return null;

        for (const p of PARAMS_EXCLUS) {
            if (u.searchParams.has(p)) return null;
        }

        const path = u.pathname.replace(/\/+$/, '');
        const pathLow = path.toLowerCase();

        if (pathLow === '/profile.php') {
            const id = u.searchParams.get('id');
            if (!id || !/^\d+$/.test(id)) return null;
            const sk = (u.searchParams.get('sk') || '').toLowerCase();
            if (sk && sk !== 'reels_tab' && sk !== 'grid') return null;
            return { cle: 'id:' + id, id, urlReels: `https://www.facebook.com/profile.php?id=${id}&sk=reels_tab` };
        }

        const mPeople = path.match(/^\/people\/[^/]+\/(\d+)$/i);
        if (mPeople) {
            const id = mPeople[1];
            return { cle: 'id:' + id, id, urlReels: `https://www.facebook.com/profile.php?id=${id}&sk=reels_tab` };
        }

        const parts = path.split('/').filter(Boolean);
        if (parts.length === 0) return null;
        const premier = parts[0].toLowerCase();
        if (CHEMINS_EXCLUS.has(premier)) return null;

        if (parts.length === 1) {
            const sk = (u.searchParams.get('sk') || '').toLowerCase();
            if (sk && sk !== 'reels_tab') return null;
            return { cle: 'u:' + premier, id: premier, urlReels: `https://www.facebook.com/${parts[0]}/reels/` };
        }

        if (parts.length === 2 && parts[1].toLowerCase() === 'reels') {
            return { cle: 'u:' + premier, id: premier, urlReels: `https://www.facebook.com/${parts[0]}/reels/` };
        }

        return null;
    }

    function estProtegee(info) {
        if (!info) return false;
        const exclues = lireExclues();
        return exclues.has(info.cle.toLowerCase()) || exclues.has(info.id.toLowerCase());
    }

    function estPageCourante(info) {
        const cur = infosProfil(location.href);
        return Boolean(cur && info && cur.cle === info.cle);
    }

    function envoyerLien(urlReels, nom, elLien, forcer = false) {
        GM_xmlhttpRequest({
            method: 'POST',
            url: `${SERVEUR}/ajouter`,
            headers: { 'Content-Type': 'application/json' },
            data: JSON.stringify({ url: urlReels, nom: nom || '', forcer: Boolean(forcer) }),
            onload: (resp) => {
                try {
                    const data = JSON.parse(resp.responseText || '{}');
                    if (data.ok) {
                        serveurOk = true;
                        totalLiens = data.total;
                        majBoutons();
                        if (data.ajoute) {
                            const nomAff = data.nom || nom || urlReels;
                            afficherToast(`✅ ${data.total} artiste(s) — ajouté : ${nomAff}`, '#16a34a', null);
                            if (elLien) {
                                elLien.style.opacity = '0.55';
                                elLien.style.textDecoration = 'line-through';
                            }
                        } else if (data.peut_forcer) {
                            afficherToast(
                                `🚨 ${data.detail} (${data.total})`,
                                '#ea580c',
                                { url: urlReels, nom: nom || '', elLien }
                            );
                        } else {
                            const coul = (data.raison === 'bd_lien' || data.raison === 'bd') ? '#2563eb' : '#ca8a04';
                            afficherToast(`⚠️ ${data.detail || 'Déjà dans la liste'} (${data.total})`, coul, null);
                        }
                    } else {
                        afficherToast(`❌ Erreur : ${data.erreur || 'inconnue'}`, '#dc2626', null);
                    }
                } catch {
                    afficherToast('❌ Réponse serveur invalide', '#dc2626', null);
                }
            },
            onerror: () => {
                serveurOk = false;
                majBoutons();
                afficherToast('❌ Lance d\'abord : python recevoir-liens.py', '#dc2626', null);
            }
        });
    }

    function majStatutServeur() {
        GM_xmlhttpRequest({
            method: 'GET',
            url: `${SERVEUR}/statut`,
            onload: (resp) => {
                try {
                    const data = JSON.parse(resp.responseText || '{}');
                    if (data.ok) {
                        serveurOk = true;
                        totalLiens = data.total;
                        majBoutons();
                    }
                } catch {}
            },
            onerror: () => {
                serveurOk = false;
                majBoutons();
            }
        });
    }

    const origOpen = unsafeWindow.open;
    unsafeWindow.open = function (url, target, features) {
        if (actif && typeof url === 'string' && url) {
            const info = infosProfil(url);
            if (info && !estProtegee(info) && !estPageCourante(info)) {
                envoyerLien(info.urlReels, '', null, false);
                return null;
            }
        }
        return origOpen.call(this, url, target, features);
    };

    function gererClic(e) {
        if (!actif) return;
        if (e.type === 'click' && e.button !== 0) return;
        if (e.type === 'auxclick' && e.button !== 1) return;
        if (e.shiftKey && !e.ctrlKey) return; // Shift+Clic = ouvrir normalement
        if (e.target && e.target.closest && e.target.closest('#bm-aspirer-bar, #bm-aspirer-toast')) return;

        const a = e.target && e.target.closest ? e.target.closest('a[href]') : null;
        if (!a) return;
        if (a.closest('[role="banner"], [role="navigation"], [role="tablist"]')) return;

        const nom = (a.innerText || '').trim().split('\n')[0];
        if (!nom) return;

        const info = infosProfil(a.getAttribute('href') || '');
        if (!info || estProtegee(info) || estPageCourante(info)) return;

        e.preventDefault();
        e.stopPropagation();
        e.stopImmediatePropagation();

        const forcer = Boolean(e.ctrlKey && e.shiftKey);
        envoyerLien(info.urlReels, nom, a, forcer);
    }

    window.addEventListener('click', gererClic, true);
    window.addEventListener('auxclick', gererClic, true);

    let dernierSurvol = null;
    window.addEventListener('mouseover', (e) => {
        if (dernierSurvol) {
            dernierSurvol.style.outline = '';
            dernierSurvol = null;
        }
        if (!actif) return;
        const a = e.target && e.target.closest ? e.target.closest('a[href]') : null;
        if (!a || a.closest('#bm-aspirer-bar, #bm-aspirer-toast, [role="banner"], [role="navigation"], [role="tablist"]')) return;
        if (!(a.innerText || '').trim()) return;
        const info = infosProfil(a.getAttribute('href') || '');
        if (!info || estProtegee(info) || estPageCourante(info)) return;
        a.style.outline = '2px solid #22c55e';
        a.style.outlineOffset = '2px';
        dernierSurvol = a;
    }, true);

    // UI : [🎬 Reels : ON] [17 artistes] [🔓 Garder] + Toast avec bouton [➕ Forcer]
    let btnToggle = null;
    let badgeTotal = null;
    let btnProteger = null;
    let toastEl = null;
    let toastTimer = null;

    function afficherToast(msg, couleur, actionForce) {
        if (!document.body) return;
        if (!toastEl) {
            toastEl = document.createElement('div');
            toastEl.id = 'bm-aspirer-toast';
            Object.assign(toastEl.style, {
                position: 'fixed',
                bottom: '60px',
                left: '16px',
                zIndex: '2147483647',
                padding: '8px 12px',
                borderRadius: '10px',
                color: '#fff',
                fontFamily: 'Segoe UI, Arial, sans-serif',
                fontSize: '12px',
                fontWeight: 'bold',
                boxShadow: '0 3px 10px rgba(0,0,0,0.45)',
                maxWidth: '400px',
                wordBreak: 'break-word',
                display: 'flex',
                alignItems: 'center',
                gap: '8px'
            });
            document.body.appendChild(toastEl);
        }

        toastEl.innerHTML = '';
        const span = document.createElement('span');
        span.textContent = msg;
        toastEl.appendChild(span);

        if (actionForce) {
            const btnF = document.createElement('button');
            btnF.type = 'button';
            btnF.textContent = '➕ Forcer';
            Object.assign(btnF.style, {
                padding: '3px 8px',
                border: '1px solid #fff',
                borderRadius: '8px',
                background: '#16a34a',
                color: '#fff',
                fontWeight: 'bold',
                fontSize: '11px',
                cursor: 'pointer',
                flexShrink: '0'
            });
            btnF.title = 'Ajouter quand même si c\'est un autre artiste que celui de la BD';
            btnF.addEventListener('click', (e) => {
                e.preventDefault();
                e.stopPropagation();
                e.stopImmediatePropagation();
                envoyerLien(actionForce.url, actionForce.nom, actionForce.elLien, true);
            });
            toastEl.appendChild(btnF);
        }

        toastEl.style.background = couleur;
        toastEl.style.display = 'flex';
        clearTimeout(toastTimer);
        toastTimer = setTimeout(() => {
            if (toastEl) toastEl.style.display = 'none';
        }, actionForce ? 7000 : 2600);
    }

    function majBoutons() {
        if (btnToggle) {
            btnToggle.textContent = actif ? '🎬 Reels : ON' : '⏸️ Reels : OFF';
            btnToggle.style.background = actif ? '#16a34a' : '#dc2626';
        }
        if (badgeTotal) {
            if (!serveurOk || totalLiens === null) {
                badgeTotal.textContent = 'serveur OFF';
                badgeTotal.style.background = '#52525b';
            } else {
                const mot = totalLiens <= 1 ? 'artiste' : 'artistes';
                badgeTotal.textContent = `${totalLiens} ${mot}`;
                badgeTotal.style.background = '#18181b';
            }
        }
        if (btnProteger) {
            const info = infosProfil(location.href);
            if (!info) {
                btnProteger.style.display = 'none';
            } else {
                btnProteger.style.display = 'inline-block';
                const prot = estProtegee(info);
                btnProteger.textContent = prot ? '🔒 Protégée' : '🔓 Garder';
                btnProteger.style.background = prot ? '#2563eb' : '#3f3f46';
            }
        }
    }

    function basculerActif() {
        actif = !actif;
        localStorage.setItem(CLE_ACTIF, actif ? '1' : '0');
        majBoutons();
    }

    function basculerProtection() {
        const info = infosProfil(location.href);
        if (!info) return;
        const exclues = lireExclues();
        const cle = info.cle.toLowerCase();
        if (exclues.has(cle) || exclues.has(info.id.toLowerCase())) {
            exclues.delete(cle);
            exclues.delete(info.id.toLowerCase());
        } else {
            exclues.add(cle);
        }
        sauverExclues(exclues);
        majBoutons();
    }

    window.addEventListener('storage', (e) => {
        if (e.key === CLE_ACTIF || e.key === CLE_EXCLUES) {
            actif = localStorage.getItem(CLE_ACTIF) !== '0';
            majBoutons();
        }
    });

    window.addEventListener('keydown', (e) => {
        if (e.altKey && !e.ctrlKey && !e.shiftKey && e.key.toLowerCase() === 'a') {
            e.preventDefault();
            basculerActif();
        }
    }, true);

    function ajouterUI() {
        if (!document.body) return;
        if (document.getElementById('bm-aspirer-bar')) {
            majBoutons();
            return;
        }
        const bar = document.createElement('div');
        bar.id = 'bm-aspirer-bar';
        Object.assign(bar.style, {
            position: 'fixed',
            bottom: '16px',
            left: '16px',
            zIndex: '2147483647',
            display: 'flex',
            gap: '6px',
            alignItems: 'center'
        });

        const styleBase = {
            padding: '7px 12px',
            border: '2px solid rgba(255,255,255,0.22)',
            borderRadius: '20px',
            color: '#fff',
            fontFamily: 'Segoe UI, Arial, sans-serif',
            fontSize: '12px',
            fontWeight: 'bold',
            cursor: 'pointer',
            boxShadow: '0 3px 10px rgba(0,0,0,0.45)',
            opacity: '0.95'
        };

        btnToggle = document.createElement('button');
        btnToggle.type = 'button';
        btnToggle.title = 'Clic ou Alt+A : activer/désactiver | Shift+Clic : ouvrir normalement | Ctrl+Shift+Clic : forcer';
        Object.assign(btnToggle.style, styleBase);
        btnToggle.addEventListener('click', (e) => {
            e.preventDefault();
            e.stopPropagation();
            e.stopImmediatePropagation();
            basculerActif();
        });

        badgeTotal = document.createElement('span');
        Object.assign(badgeTotal.style, {
            ...styleBase,
            cursor: 'default',
            color: '#fde047'
        });
        badgeTotal.title = 'Nombre total d\'artistes enregistrés dans liens-reels.txt (en temps réel)';

        btnProteger = document.createElement('button');
        btnProteger.type = 'button';
        btnProteger.title = 'Protéger cette page (ta propre page sept/oct)';
        Object.assign(btnProteger.style, styleBase);
        btnProteger.addEventListener('click', (e) => {
            e.preventDefault();
            e.stopPropagation();
            e.stopImmediatePropagation();
            basculerProtection();
        });

        bar.appendChild(btnToggle);
        bar.appendChild(badgeTotal);
        bar.appendChild(btnProteger);
        document.body.appendChild(bar);
        majBoutons();
        majStatutServeur();
    }

    if (document.body) {
        ajouterUI();
    } else {
        document.addEventListener('DOMContentLoaded', ajouterUI, { once: true });
    }
    setInterval(() => {
        ajouterUI();
        majStatutServeur();
    }, 2000);
})();