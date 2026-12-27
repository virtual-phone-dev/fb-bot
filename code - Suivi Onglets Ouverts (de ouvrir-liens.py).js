// ==UserScript==
// @name         Blue Music - Suivi Onglets Ouverts (ouvrir-liens.py)
// @namespace    http://tampermonkey.net/
// @version      1.6
// @description  Signale les onglets Facebook ouverts et fermés à ouvrir-liens.py (port 8767)
// @match        https://www.facebook.com/*
// @match        https://web.facebook.com/*
// @grant        GM_xmlhttpRequest
// @connect      127.0.0.1
// ==/UserScript==

(function () {
    "use strict";

    const ENDPOINT_HB = "http://127.0.0.1:8767/heartbeat";
    const ENDPOINT_FERME = "http://127.0.0.1:8767/ferme";
    const TAB_ID = Math.random().toString(36).slice(2) + "_" + Date.now();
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
        GM_xmlhttpRequest({
            method: "POST",
            url: ENDPOINT_FERME,
            headers: { "Content-Type": "application/json" },
            data: JSON.stringify({ tab_id: TAB_ID, url: window.location.href }),
            onerror: function () {}
        });
    }

    envoyerHeartbeat();
    setInterval(envoyerHeartbeat, 2000);
    document.addEventListener("visibilitychange", envoyerHeartbeat);
    window.addEventListener("pagehide", signalerFermeture);
    window.addEventListener("beforeunload", signalerFermeture);
})();