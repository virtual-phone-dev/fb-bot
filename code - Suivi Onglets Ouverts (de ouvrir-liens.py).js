// ==UserScript==
// @name         Blue Music - Suivi Onglets Ouverts (ouvrir-liens.py)
// @namespace    http://tampermonkey.net/
// @version      1.4
// @description  Signale les onglets Facebook ouverts/fermés à ouvrir-liens.py (port 8767) et ouvre rapidement EN ARRIÈRE-PLAN
// @match        https://www.facebook.com/*
// @match        https://web.facebook.com/*
// @grant        GM_xmlhttpRequest
// @grant        GM_openInTab
// @connect      127.0.0.1
// ==/UserScript==

(function () {
    "use strict";

    const ENDPOINT_HB = "http://127.0.0.1:8767/heartbeat";
    const ENDPOINT_FERME = "http://127.0.0.1:8767/ferme";
    const TAB_ID = Math.random().toString(36).slice(2) + "_" + Date.now();
    let fermeEnvoye = false;
    let timerHb = null;

    function envoyerHeartbeat() {
        if (fermeEnvoye) return;
        GM_xmlhttpRequest({
            method: "POST",
            url: ENDPOINT_HB,
            headers: { "Content-Type": "application/json" },
            data: JSON.stringify({
                tab_id: TAB_ID,
                url: window.location.href,
                visible: document.visibilityState === "visible",
                cap_bg: true
            }),
            onload: function (resp) {
                try {
                    const data = JSON.parse(resp.responseText || "{}");
                    if (data.ok && Array.isArray(data.ouvrir_fond)) {
                        for (const u of data.ouvrir_fond) {
                            if (u) {
                                console.log(`[BM-SUIVI] Ouverture arrière-plan -> ${u}`);
                                GM_openInTab(u, { active: false, insert: false });
                            }
                        }
                    }
                } catch {}
            },
            onerror: function () {}
        });
    }

    function replanifier() {
        clearInterval(timerHb);
        const delai = document.visibilityState === "visible" ? 500 : 5000;
        timerHb = setInterval(envoyerHeartbeat, delai);
    }

    function signalerFermeture() {
        if (fermeEnvoye) return;
        fermeEnvoye = true;
        clearInterval(timerHb);
        GM_xmlhttpRequest({
            method: "POST",
            url: ENDPOINT_FERME,
            headers: { "Content-Type": "application/json" },
            data: JSON.stringify({
                tab_id: TAB_ID,
                url: window.location.href
            }),
            onerror: function () {}
        });
    }

    envoyerHeartbeat();
    replanifier();
    document.addEventListener("visibilitychange", () => {
        envoyerHeartbeat();
        replanifier();
    });
    window.addEventListener("pagehide", signalerFermeture);
    window.addEventListener("beforeunload", signalerFermeture);
})();