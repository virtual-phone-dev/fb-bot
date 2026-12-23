import json
import os
import re
from http.server import BaseHTTPRequestHandler, HTTPServer

FICHIER_SORTIE = "liens-reels.txt"
HOST = "127.0.0.1"
PORT = 8765


def cle_profil(url):
    if not url:
        return None
    m = re.search(r"[?&]id=(\d+)", url)
    if m:
        return "id:" + m.group(1)
    m = re.match(r"https?://(?:www\.|m\.|web\.)?(?:facebook|fb)\.com/([^/?#]+)", url.strip(), re.IGNORECASE)
    if m and m.group(1).lower() not in ("profile.php", "people", "reel", "reels", "videos", "watch", "photo", "photos"):
        return "u:" + m.group(1).lower()
    return url.strip().rstrip("/").lower()


def charger_liens(chemin):
    liens = []
    cles = set()
    if not os.path.isfile(chemin):
        return liens, cles
    with open(chemin, "r", encoding="utf-8-sig", errors="replace") as f:
        for raw in f:
            l = raw.strip()
            if not l.lower().startswith("http"):
                continue
            k = cle_profil(l)
            if k not in cles:
                cles.add(k)
                liens.append(l)
    return liens, cles


def sauver_liens(liens, chemin):
    total = len(liens)
    mot = "artiste" if total <= 1 else "artistes"
    contenu = f"{total} {mot}\n\n" + ("\n".join(liens) + "\n" if liens else "")
    tmp = chemin + ".tmp"
    with open(tmp, "wb") as f:
        f.write(contenu.replace("\n", "\r\n").encode("utf-8"))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, chemin)


liens_sauves, cles_sauvees = charger_liens(FICHIER_SORTIE)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # console propre

    def _repondre_json(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()

    def do_GET(self):
        global liens_sauves, cles_sauvees
        if self.path.startswith("/statut"):
            liens_sauves, cles_sauvees = charger_liens(FICHIER_SORTIE)
            self._repondre_json(200, {"ok": True, "total": len(liens_sauves), "fichier": FICHIER_SORTIE})
            return
        self._repondre_json(404, {"ok": False})

    def do_POST(self):
        global liens_sauves, cles_sauvees
        if self.path == "/ajouter":
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            try:
                data = json.loads(raw)
            except Exception:
                self._repondre_json(400, {"ok": False, "erreur": "JSON invalide"})
                return

            url = str(data.get("url") or "").strip()
            nom = str(data.get("nom") or "").strip()
            if not url.lower().startswith("http"):
                self._repondre_json(400, {"ok": False, "erreur": "URL invalide"})
                return

            # Recharge le fichier au cas où tu l'aurais modifié à la main
            liens_sauves, cles_sauvees = charger_liens(FICHIER_SORTIE)
            k = cle_profil(url)
            if k in cles_sauvees:
                print(f"⚠️ Déjà enregistré : {nom + ' -> ' if nom else ''}{url}")
                self._repondre_json(200, {"ok": True, "ajoute": False, "total": len(liens_sauves), "url": url})
                return

            cles_sauvees.add(k)
            liens_sauves.append(url)
            sauver_liens(liens_sauves, FICHIER_SORTIE)
            total = len(liens_sauves)
            print(f"✅ [#{total}] {nom + ' -> ' if nom else ''}{url}")
            self._repondre_json(200, {"ok": True, "ajoute": True, "total": total, "url": url})
            return

        self._repondre_json(404, {"ok": False})


if __name__ == "__main__":
    print(f"📡 Serveur aspirateur liens ACTIF sur http://{HOST}:{PORT}")
    print(f"📄 Fichier : {os.path.abspath(FICHIER_SORTIE)} ({len(liens_sauves)} artiste(s) déjà dedans)")
    print("👉 Laisse cette console ouverte et clique les noms d'artistes sur Facebook !\n")
    try:
        HTTPServer((HOST, PORT), Handler).serve_forever()
    except KeyboardInterrupt:
        print(f"\n⏹️ Arrêté. Total dans '{FICHIER_SORTIE}' : {len(liens_sauves)} artiste(s).")