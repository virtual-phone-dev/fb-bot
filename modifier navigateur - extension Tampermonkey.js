// ==UserScript==
// @name         Facebook Profils -> Onglet Reels Auto (Blue Music)
// @namespace    http://tampermonkey.net/
// @version      2.0
// @description  Redirige automatiquement les profils Facebook nouvellement ouverts vers /reels (ON/OFF + Alt+R + pages protégées)
// @match        https://www.facebook.com/*
// @match        https://web.facebook.com/*
// @match        https://m.facebook.com/*
// @grant        none
// @run-at       document-start
// ==/UserScript==

(function () {
    'use strict';

    // ======================= CONFIG =======================
    const CLE_ACTIF = 'bm_mentions_reels_actif';
    const CLE_EXCLUES = 'bm_mentions_reels_exclues';
    // Optionnel : tu peux aussi écrire tes propres pages ici (ex: ['mapage', '1000123456789'])
    const PAGES_EXCLUES_FIXES = [];
    // ======================================================

    let actif = localStorage.getItem(CLE_ACTIF) !== '0'; // ON par défaut

    const CHEMINS_EXCLUS = new Set([
        'reel', 'reels', 'videos', 'video.php', 'watch', 'photo', 'photo.php', 'photos',
        'posts', 'share', 'sharer.php', 'groups', 'events', 'pages', 'marketplace',
        'gaming', 'messages', 'notifications', 'settings', 'friends', 'bookmarks',
        'stories', 'hashtag', 'search', 'help', 'privacy', 'policies', 'ads', 'business',
        'l.php', 'permalink.php', 'story.php', 'dialog', 'login', 'logout', 'saved',
        'memories', 'feeds', 'professional_dashboard', 'composer', 'latest', 'ad_center',
        'insights', 'media', 'note.php', 'ajax', 'api', 'me', 'home.php', 'checkpoint',
        'recover', 'r.php', 'pg', 'browse', 'discover', 'fundraisers', 'live', 'about',
        'privacy_center', 'help_center', 'support', 'policies', 'legal', 'ajax'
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

        const path = u.pathname.replace(/\/+$/, '');
        const pathLow = path.toLowerCase();

        // profile.php?id=XXXX
        if (pathLow === '/profile.php') {
            const id = u.searchParams.get('id');
            if (!id || !/^\d+$/.test(id)) return null;
            const sk = (u.searchParams.get('sk') || '').toLowerCase();
            return {
                cle: 'id:' + id,
                id: id,
                estDejaReels: sk === 'reels_tab',
                autreOnglet: Boolean(sk && sk !== 'reels_tab'),
                urlReels: `${u.origin}/profile.php?id=${id}&sk=reels_tab`,
                urlObj: u
            };
        }

        // /people/Nom-Artiste/ID/
        const mPeople = path.match(/^\/people\/[^/]+\/(\d+)$/i);
        if (mPeople) {
            const id = mPeople[1];
            const sk = (u.searchParams.get('sk') || '').toLowerCase();
            return {
                cle: 'id:' + id,
                id: id,
                estDejaReels: sk === 'reels_tab',
                autreOnglet: Boolean(sk && sk !== 'reels_tab'),
                urlReels: `${u.origin}/profile.php?id=${id}&sk=reels_tab`,
                urlObj: u
            };
        }

        // /nom.artiste ou /nom.artiste/reels
        const parts = path.split('/').filter(Boolean);
        if (parts.length === 0) return null;
        const premier = parts[0].toLowerCase();
        if (CHEMINS_EXCLUS.has(premier)) return null;

        if (parts.length === 1) {
            const sk = (u.searchParams.get('sk') || '').toLowerCase();
            return {
                cle: 'u:' + premier,
                id: premier,
                estDejaReels: sk === 'reels_tab',
                autreOnglet: Boolean(sk && sk !== 'reels_tab'),
                urlReels: `${u.origin}/${parts[0]}/reels/`,
                urlObj: u
            };
        }

        if (parts.length === 2 && parts[1].toLowerCase() === 'reels') {
            return {
                cle: 'u:' + premier,
                id: premier,
                estDejaReels: true,
                autreOnglet: false,
                urlReels: `${u.origin}/${parts[0]}/reels/`,
                urlObj: u
            };
        }

        return null;
    }

    function estProtegee(info) {
        if (!info) return false;
        const exclues = lireExclues();
        return exclues.has(info.cle.toLowerCase()) || exclues.has(info.id.toLowerCase());
    }

    function verifierRedirection() {
        if (!actif) return;
        const info = infosProfil(location.href);
        if (!info) return;
        if (info.estDejaReels || info.autreOnglet) return;

        for (const p of PARAMS_EXCLUS) {
            if (info.urlObj.searchParams.has(p)) return;
        }

        if (estProtegee(info)) return;

        // Ne redirige qu'une seule fois par onglet (anti-boucle + tu peux revenir sur Publications ensuite)
        const cleSession = 'bm_redir_faite_' + info.cle;
        if (sessionStorage.getItem(cleSession) === '1') return;

        sessionStorage.setItem(cleSession, '1');
        location.replace(info.urlReels);
    }

    // EXÉCUTION IMMÉDIATE dès l'ouverture du nouvel onglet !
    verifierRedirection();

    // ===================== BOUTONS ON/OFF & PROTECTION =====================
    let btnToggle = null;
    let btnProteger = null;

    function majBoutons() {
        if (btnToggle) {
            btnToggle.textContent = actif ? '🎬 Reels : ON' : '⏸️ Reels : OFF';
            btnToggle.style.background = actif ? '#16a34a' : '#dc2626';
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
                btnProteger.title = prot
                    ? 'Cette page ne sera jamais redirigée vers Reels (clic pour retirer)'
                    : 'Protéger ta propre page (ex: sept/oct) pour ne pas la rediriger vers Reels';
            }
        }
    }

    function basculerActif() {
        actif = !actif;
        localStorage.setItem(CLE_ACTIF, actif ? '1' : '0');
        majBoutons();
    }

    function basculerProtectionPage() {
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

    // Sync ON/OFF entre tous les onglets Facebook
    window.addEventListener('storage', (e) => {
        if (e.key === CLE_ACTIF || e.key === CLE_EXCLUES) {
            actif = localStorage.getItem(CLE_ACTIF) !== '0';
            majBoutons();
        }
    });

    // Raccourci clavier : Alt + R
    window.addEventListener('keydown', (e) => {
        if (e.altKey && !e.ctrlKey && !e.shiftKey && e.key.toLowerCase() === 'r') {
            e.preventDefault();
            basculerActif();
        }
    }, true);

    function ajouterUI() {
        if (!document.body) return;
        if (document.getElementById('bm-reels-bar')) {
            majBoutons();
            return;
        }

        const bar = document.createElement('div');
        bar.id = 'bm-reels-bar';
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
            color: '#ffffff',
            fontFamily: 'Segoe UI, Arial, sans-serif',
            fontSize: '12px',
            fontWeight: 'bold',
            cursor: 'pointer',
            boxShadow: '0 3px 10px rgba(0,0,0,0.45)',
            opacity: '0.95'
        };

        btnToggle = document.createElement('button');
        btnToggle.type = 'button';
        btnToggle.title = 'Clic ou Alt+R : activer / désactiver la redirection auto vers /reels';
        Object.assign(btnToggle.style, styleBase);
        btnToggle.addEventListener('click', (e) => {
            e.preventDefault();
            e.stopPropagation();
            e.stopImmediatePropagation();
            basculerActif();
        });

        btnProteger = document.createElement('button');
        btnProteger.type = 'button';
        Object.assign(btnProteger.style, styleBase);
        btnProteger.addEventListener('click', (e) => {
            e.preventDefault();
            e.stopPropagation();
            e.stopImmediatePropagation();
            basculerProtectionPage();
        });

        bar.appendChild(btnToggle);
        bar.appendChild(btnProteger);
        document.body.appendChild(bar);
        majBoutons();
    }

    if (document.body) {
        ajouterUI();
    } else {
        document.addEventListener('DOMContentLoaded', ajouterUI, { once: true });
    }
    setInterval(ajouterUI, 2000);
})();