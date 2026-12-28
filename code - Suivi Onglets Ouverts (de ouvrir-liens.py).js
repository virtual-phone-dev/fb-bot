// ==UserScript==
// @name         Blue Music - Suivi Onglets Ouverts (ouvrir-liens.py)
// @namespace    http://tampermonkey.net/
// @version      1.8
// @description  Signale les onglets Facebook ouverts et fermés à ouvrir-liens.py (port 8767) avec TAB_ID unique anti-clonage + sendBeacon
// @match        https://www.facebook.com/*
// @match        https://web.facebook.com/*
// @match        https://m.facebook.com/*
// @grant        GM_xmlhttpRequest
// @connect      127.0.0.1
// ==/UserScript==

(function () {
    "use strict";

    const ENDPOINT_HB = "http://127.0.0.1:8767/heartbeat";
    const ENDPOINT_FERME = "http://127.0.0.1:8767/ferme";
    const CLE_TAB_ID = "bm_ol_tab_id";

    function nouveauTabId() {
        return Math.random().toString(36).slice(2) + "_" + Date.now() + "_" + Math.floor(Math.random() * 100000);
    }

    function obtenirTypeNavigation() {
        try {
            const entries = performance.getEntriesByType("navigation");
            if (entries && entries.length > 0 && entries[0].type) {
                return entries[0].type;
            }
        } catch {}
        return "navigate";
    }

    // Ne réutilise sessionStorage QUE sur reload / back_forward.
    // Sur un nouvel onglet (clic molette / Ctrl+Clic / target="_blank"), Chrome clone sessionStorage :
    // il faut donc TOUJOURS générer un nouveau TAB_ID unique !
    let TAB_ID = "";
    try {
        const navType = obtenirTypeNavigation();
        if (navType === "reload" || navType === "back_forward") {
            TAB_ID = sessionStorage.getItem(CLE_TAB_ID) || "";
        }
        if (!TAB_ID) {
            TAB_ID = nouveauTabId();
        }
        sessionStorage.setItem(CLE_TAB_ID, TAB_ID);
    } catch {
        TAB_ID = nouveauTabId();
    }

    let fermeEnvoye = false;

    function envoyerHeartbeat() {
        if (fermeEnvoye) return;
        GM_xmlhttpRequest({
            method: "POST",
            url: ENDPOINT_HB,
            headers: { "Content-Type": "application/json" },
            data: JSON.stringify({
                tab_id: TAB_ID,
                url: window.location.href,
                visible: document.visibilityState === "visible"
            }),
            onerror: function () {}
        });
    }

    function signalerFermeture() {
        if (fermeEnvoye) return;
        fermeEnvoye = true;
        const payload = JSON.stringify({
            tab_id: TAB_ID,
            url: window.location.href
        });
        let beaconOk = false;
        try {
            if (navigator.sendBeacon) {
                const blob = new Blob([payload], { type: "text/plain;charset=UTF-8" });
                beaconOk = navigator.sendBeacon(ENDPOINT_FERME, blob);
            }
        } catch {}
        if (!beaconOk) {
            GM_xmlhttpRequest({
                method: "POST",
                url: ENDPOINT_FERME,
                headers: { "Content-Type": "application/json" },
                data: payload,
                onerror: function () {}
            });
        }
    }

    envoyerHeartbeat();
    setInterval(envoyerHeartbeat, 2000);
    document.addEventListener("visibilitychange", envoyerHeartbeat);
    window.addEventListener("focus", envoyerHeartbeat);
    window.addEventListener("pageshow", function () {
        fermeEnvoye = false;
        envoyerHeartbeat();
    });
    window.addEventListener("pagehide", signalerFermeture);
    window.addEventListener("beforeunload", signalerFermeture);
})();