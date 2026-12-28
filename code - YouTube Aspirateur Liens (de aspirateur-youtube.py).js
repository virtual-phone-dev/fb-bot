// ==UserScript==
// @name         YouTube Aspirateur Liens (de aspirateur-youtube.py)
// @namespace    http://tampermonkey.net/
// @version      1.0
// @description  Clic vidéo/Shorts -> aspire dans aspirateur-youtube.txt sans ouvrir | Shift+Clic = aspire + ouvre | Alt+Z = supprime le dernier
// @match        https://www.youtube.com/*
// @match        https://m.youtube.com/*
// @match        https://music.youtube.com/*
// @grant        GM_xmlhttpRequest
// @grant        unsafeWindow
// @connect      127.0.0.1
// @run-at       document-start
// ==/UserScript==

(function () {
    'use strict';

    // ======================= CONFIG =======================
    const SERVEUR = 'http://127.0.0.1:8768';
    const CLE_ACTIF = 'bm_aspirer_yt_actif';
    // ======================================================

    let actif = localStorage.getItem(CLE_ACTIF) !== '0';
    let totalLiens = null;
    let serveurOk = false;
    let dernierEnvoi = { id: '', ts: 0 };
    const elementsParId = new Map();

    const ID_RE = /^[A-Za-z0-9_-]{11}$/;

    function infosVideoYT(urlStr) {
        let u;
        try {
            u = new URL(urlStr, location.origin);
        } catch {
            return null;
        }
        const host = u.hostname.toLowerCase().replace(/^www\./, '');
        if (host === 'youtu.be') {
            const p0 = u.pathname.split('/').filter(Boolean)[0] || '';
            if (ID_RE.test(p0)) {
                return { id: p0, url: `https://www.youtube.com/watch?v=${p0}` };
            }
            return null;
        }
        if (host === 'youtube.com' || host === 'm.youtube.com' || host === 'music.youtube.com') {
            const p = u.pathname.replace(/\/+$/, '');
            const parts = p.split('/').filter(Boolean);
            if (p.toLowerCase() === '/watch') {
                const v = u.searchParams.get('v') || '';
                if (ID_RE.test(v)) {
                    return { id: v, url: `https://www.youtube.com/watch?v=${v}` };
                }
            }
            if (parts.length >= 2 && parts[0].toLowerCase() === 'shorts' && ID_RE.test(parts[1])) {
                return { id: parts[1], url: `https://www.youtube.com/shorts/${parts[1]}` };
            }
            if (parts.length >= 2 && parts[0].toLowerCase() === 'live' && ID_RE.test(parts[1])) {
                return { id: parts[1], url: `https://www.youtube.com/watch?v=${parts[1]}` };
            }
        }
        return null;
    }

    function extraireTitre(a) {
        if (!a) return '';
        const t = (a.getAttribute('title') || '').trim();
        if (t) return t;
        const txt = (a.innerText || '').trim().split('\n')[0].trim();
        if (txt && !/^\d+:\d+$/.test(txt)) return txt;
        const card = a.closest(
            'ytd-rich-item-renderer, ytd-video-renderer, ytd-compact-video-renderer, ' +
            'ytd-grid-video-renderer, ytd-playlist-video-renderer, ytd-reel-item-renderer, ' +
            'ytm-shorts-lockup-view-model, ytd-rich-grid-slim-media'
        );
        if (card) {
            const elT = card.querySelector('#video-title, h3 a, h3 span, .shortsLockupViewModelHostMetadataTitle span');
            if (elT) {
                const tt = (elT.getAttribute('title') || elT.innerText || '').trim().split('\n')[0].trim();
                if (tt) return tt;
            }
        }
        const aria = (a.getAttribute('aria-label') || '').trim();
        if (aria) return aria;
        return '';
    }

    function marquerElement(el, id, estPris) {
        if (!el) return;
        if (estPris) {
            el.style.opacity = '0.5';
            el.style.textDecoration = 'line-through';
            if (id) elementsParId.set(id, el);
        } else {
            el.style.opacity = '';
            el.style.textDecoration = '';
        }
    }

    const origOpen = unsafeWindow.open;

    function ouvrirVideoForce(url) {
        try {
            origOpen.call(unsafeWindow, url, '_blank', 'noopener');
        } catch {
            window.location.href = url;
        }
    }

    function envoyerLien(info, titre, elLien, ouvertForce = false) {
        const now = Date.now();
        if (dernierEnvoi.id === info.id && (now - dernierEnvoi.ts) < 350) return;
        dernierEnvoi = { id: info.id, ts: now };

        GM_xmlhttpRequest({
            method: 'POST',
            url: `${SERVEUR}/ajouter`,
            headers: { 'Content-Type': 'application/json' },
            data: JSON.stringify({ url: info.url, titre: titre || '', ouvert_force: Boolean(ouvertForce) }),
            onload: (resp) => {
                try {
                    const data = JSON.parse(resp.responseText || '{}');
                    if (data.ok) {
                        serveurOk = true;
                        totalLiens = data.total;
                        majBoutons();
                        const nomAff = (data.titre || titre || info.url).slice(0, 48);
                        if (data.ajoute) {
                            marquerElement(elLien, info.id, true);
                            const pref = ouvertForce ? '✅ (Ouvert) ' : '✅ ';
                            afficherToast(`${pref}#${data.total} ajouté : ${nomAff}`, '#16a34a', ouvertForce ? null : info.url);
                        } else {
                            afficherToast(`⚠️ Déjà aspiré (${data.total}) : ${nomAff}`, '#ca8a04', ouvertForce ? null : info.url);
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
                afficherToast('❌ Lance d\'abord : python aspirateur-youtube.py', '#dc2626', null);
            }
        });
    }

    function supprimerDernier() {
        GM_xmlhttpRequest({
            method: 'POST',
            url: `${SERVEUR}/supprimer_dernier`,
            headers: { 'Content-Type': 'application/json' },
            data: '{}',
            onload: (resp) => {
                try {
                    const data = JSON.parse(resp.responseText || '{}');
                    if (data.ok) {
                        serveurOk = true;
                        totalLiens = data.total;
                        majBoutons();
                        if (data.supprime && data.retire) {
                            const el = elementsParId.get(data.retire.id);
                            if (el) {
                                marquerElement(el, data.retire.id, false);
                                elementsParId.delete(data.retire.id);
                            }
                            const nomAff = (data.retire.titre || data.retire.url).slice(0, 46);
                            afficherToast(`🗑️ Supprimé : ${nomAff} (reste ${data.total})`, '#991b1b', null);
                        } else {
                            afficherToast('ℹ️ Aucun lien à supprimer', '#52525b', null);
                        }
                    }
                } catch {
                    afficherToast('❌ Erreur suppression', '#dc2626', null);
                }
            },
            onerror: () => {
                serveurOk = false;
                majBoutons();
                afficherToast('❌ Lance d\'abord : python aspirateur-youtube.py', '#dc2626', null);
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

    function trouverLienVideo(e) {
        if (!actif) return null;
        if (e.target && e.target.closest && e.target.closest('#bm-yt-bar, #bm-yt-toast, #masthead, ytd-masthead')) return null;
        const a = e.target && e.target.closest ? e.target.closest('a[href]') : null;
        if (!a) return null;
        const info = infosVideoYT(a.getAttribute('href') || '');
        if (!info) return null;
        return { a, info, titre: extraireTitre(a) };
    }

    unsafeWindow.open = function (url, target, features) {
        if (actif && typeof url === 'string' && url) {
            const info = infosVideoYT(url);
            if (info) {
                envoyerLien(info, '', null, false);
                return null;
            }
        }
        return origOpen.call(this, url, target, features);
    };

    function bloquerPreClic(e) {
        if (e.button !== 0 && e.button !== 1) return;
        if (e.shiftKey) return; // Shift+Clic = laisse ouvrir la vidéo (aspirée dans gererClic)
        const cible = trouverLienVideo(e);
        if (!cible) return;
        e.preventDefault();
        e.stopPropagation();
        e.stopImmediatePropagation();
    }

    function gererClic(e) {
        if (e.type === 'click' && e.button !== 0) return;
        if (e.type === 'auxclick' && e.button !== 1) return;
        const cible = trouverLienVideo(e);
        if (!cible) return;

        // Shift+Clic : aspire le lien ET laisse YouTube ouvrir la vidéo normalement
        if (e.shiftKey) {
            envoyerLien(cible.info, cible.titre, cible.a, true);
            return;
        }

        // Clic normal : aspire le lien SANS ouvrir la vidéo
        e.preventDefault();
        e.stopPropagation();
        e.stopImmediatePropagation();
        envoyerLien(cible.info, cible.titre, cible.a, false);
    }

    window.addEventListener('pointerdown', bloquerPreClic, true);
    window.addEventListener('mousedown', bloquerPreClic, true);
    window.addEventListener('mouseup', bloquerPreClic, true);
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
        if (!a || a.closest('#bm-yt-bar, #bm-yt-toast, #masthead, ytd-masthead')) return;
        if (!infosVideoYT(a.getAttribute('href') || '')) return;
        a.style.outline = '2px solid #22c55e';
        a.style.outlineOffset = '2px';
        dernierSurvol = a;
    }, true);

    // UI flottante en bas à gauche
    let btnToggle = null;
    let badgeTotal = null;
    let btnSuppr = null;
    let toastEl = null;
    let toastTimer = null;

    function afficherToast(msg, couleur, urlAOuvrir) {
        if (!document.body) return;
        if (!toastEl) {
            toastEl = document.createElement('div');
            toastEl.id = 'bm-yt-toast';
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
                maxWidth: '430px',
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

        if (urlAOuvrir) {
            const btnO = document.createElement('button');
            btnO.type = 'button';
            btnO.textContent = '↗️ Ouvrir';
            Object.assign(btnO.style, {
                padding: '3px 8px',
                border: '1px solid #fff',
                borderRadius: '8px',
                background: '#2563eb',
                color: '#fff',
                fontWeight: 'bold',
                fontSize: '11px',
                cursor: 'pointer',
                flexShrink: '0'
            });
            btnO.title = 'Ouvrir quand même la vidéo (le lien est déjà enregistré)';
            btnO.addEventListener('click', (e) => {
                e.preventDefault();
                e.stopPropagation();
                e.stopImmediatePropagation();
                ouvrirVideoForce(urlAOuvrir);
            });
            toastEl.appendChild(btnO);
        }

        toastEl.style.background = couleur;
        toastEl.style.display = 'flex';
        clearTimeout(toastTimer);
        toastTimer = setTimeout(() => {
            if (toastEl) toastEl.style.display = 'none';
        }, urlAOuvrir ? 4500 : 2500);
    }

    function majBoutons() {
        if (btnToggle) {
            btnToggle.textContent = actif ? '🎬 YT : ON' : '⏸️ YT : OFF';
            btnToggle.style.background = actif ? '#16a34a' : '#dc2626';
        }
        if (badgeTotal) {
            if (!serveurOk || totalLiens === null) {
                badgeTotal.textContent = 'serveur OFF';
                badgeTotal.style.background = '#52525b';
            } else {
                const mot = totalLiens <= 1 ? 'lien' : 'liens';
                badgeTotal.textContent = `${totalLiens} ${mot}`;
                badgeTotal.style.background = '#18181b';
            }
        }
        if (btnSuppr) {
            const vide = !serveurOk || !totalLiens;
            btnSuppr.style.opacity = vide ? '0.55' : '0.95';
        }
    }

    function basculerActif() {
        actif = !actif;
        localStorage.setItem(CLE_ACTIF, actif ? '1' : '0');
        majBoutons();
    }

    window.addEventListener('storage', (e) => {
        if (e.key === CLE_ACTIF) {
            actif = localStorage.getItem(CLE_ACTIF) !== '0';
            majBoutons();
        }
    });

    window.addEventListener('keydown', (e) => {
        if (e.altKey && !e.ctrlKey && !e.shiftKey && e.key.toLowerCase() === 'a') {
            e.preventDefault();
            basculerActif();
        } else if (e.altKey && !e.ctrlKey && !e.shiftKey && e.key.toLowerCase() === 'z') {
            e.preventDefault();
            supprimerDernier();
        }
    }, true);

    function ajouterUI() {
        if (!document.body) return;
        if (document.getElementById('bm-yt-bar')) {
            majBoutons();
            return;
        }
        const bar = document.createElement('div');
        bar.id = 'bm-yt-bar';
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
        btnToggle.title = 'Clic ou Alt+A : activer/désactiver | Shift+Clic : ouvrir + aspirer';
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
        badgeTotal.title = 'Nombre de liens enregistrés dans aspirateur-youtube.txt';

        btnSuppr = document.createElement('button');
        btnSuppr.type = 'button';
        btnSuppr.textContent = '↩ Suppr';
        btnSuppr.title = 'Supprimer le dernier lien aspiré (ou Alt+Z)';
        Object.assign(btnSuppr.style, { ...styleBase, background: '#991b1b' });
        btnSuppr.addEventListener('click', (e) => {
            e.preventDefault();
            e.stopPropagation();
            e.stopImmediatePropagation();
            supprimerDernier();
        });

        bar.appendChild(btnToggle);
        bar.appendChild(badgeTotal);
        bar.appendChild(btnSuppr);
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