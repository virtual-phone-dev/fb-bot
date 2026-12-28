

import json
import os
import re
import sqlite3
import unicodedata
from http.server import BaseHTTPRequestHandler, HTTPServer

DB_PATH = "bm.db"
FICHIER_SORTIE = "liens-reels.txt"
TAILLE_LOT = 5
HOST = "127.0.0.1"
PORT = 8765

VERIFIER_BD = 1  # 1 = bloque les artistes déjà présents dans bm.db (lien OU nom) | 0 = non
INVISIBLES_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")



def nettoyer_chaine(texte):
    if not texte:
        return ""
    return INVISIBLES_RE.sub("", str(texte)).strip()


def normaliser_nom_affichage(nom):
    """Convertit les polices stylisées Facebook (ex: 𝐃𝐢𝐬𝐚𝐬𝐭𝐞𝐫 -> Disaster) en gardant casse et accents."""
    s = nettoyer_chaine(nom)
    if not s:
        return ""
    s = unicodedata.normalize("NFKC", s)
    return " ".join(s.split())


def enlever_accents(texte):
    if not texte:
        return ""
    nfkd = unicodedata.normalize("NFKD", texte)
    sans_acc = "".join(c for c in nfkd if not unicodedata.combining(c))
    for k, v in {"ø": "o", "Ø": "O", "œ": "oe", "Œ": "OE", "æ": "ae", "Æ": "AE", "ß": "ss"}.items():
        sans_acc = sans_acc.replace(k, v)
    return sans_acc


def normaliser_texte(texte):
    return unicodedata.normalize("NFKC", nettoyer_chaine(texte)).lower().strip()


def cle_profil(url):
    u = nettoyer_chaine(url)
    if not u:
        return None
    m = re.search(r"[?&]id=(\d+)", u)
    if m:
        return "id:" + m.group(1)
    m = re.search(r"(?:facebook|fb)\.com/people/[^/?#]+/(\d+)", u, re.IGNORECASE)
    if m:
        return "id:" + m.group(1)
    u_avec_proto = u if re.match(r"^https?://", u, re.IGNORECASE) else ("https://" + u.lstrip("/"))
    m = re.match(
        r"https?://(?:www\.|m\.|mobile\.|web\.|mbasic\.)?(?:facebook|fb)\.com/([^/?#]+)",
        u_avec_proto,
        re.IGNORECASE,
    )
    if m and m.group(1).lower() not in ("profile.php", "people", "reel", "reels", "videos", "watch", "photo", "photos"):
        return "u:" + m.group(1).lower()
    return u.rstrip("/").lower()


def est_ligne_entete_ou_sep(ligne):
    if not ligne:
        return True
    if ligne.startswith("#"):
        return True
    if re.match(r"^=+.*=+$", ligne) or re.match(r"^-{3,}$", ligne):
        return True
    if re.match(r"^\d+\s+artistes?$", ligne, re.IGNORECASE):
        return True
    return False


def charger_liens(chemin):
    """Lit liens-reels.txt (supporte ancien format URL seule et nouveau format nom + lien)."""
    artistes = []  # [(nom, url), ...]
    cles = set()
    if not os.path.isfile(chemin):
        return artistes, cles

    nom_en_attente = ""
    with open(chemin, "r", encoding="utf-8-sig", errors="replace") as f:
        for raw in f:
            l = nettoyer_chaine(raw)
            if est_ligne_entete_ou_sep(l):
                nom_en_attente = ""
                continue
            if l.lower().startswith("http"):
                k = cle_profil(l)
                if k not in cles:
                    cles.add(k)
                    artistes.append((normaliser_nom_affichage(nom_en_attente), l))
                nom_en_attente = ""
            else:
                nom_en_attente = l

    return artistes, cles


def sauver_liens(artistes, chemin):
    total = len(artistes)
    mot = "artiste" if total <= 1 else "artistes"
    lignes = [f"{total} {mot}"]

    for i, (nom, url) in enumerate(artistes):
        if i % TAILLE_LOT == 0:
            lot_num = (i // TAILLE_LOT) + 1
            debut = i + 1
            fin = min(i + TAILLE_LOT, total)
            if i > 0:
                lignes.append("")
                lignes.append("")
            else:
                lignes.append("")
            lignes.append(f"================ LOT {lot_num} ({debut} à {fin}) ================")

        if nom:
            lignes.append(nom)
        lignes.append(url)
        lignes.append("")

    contenu = "\n".join(lignes).rstrip() + "\n"
    tmp = chemin + ".tmp"
    with open(tmp, "wb") as f:
        f.write(contenu.replace("\n", "\r\n").encode("utf-8"))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, chemin)


_cache_bd = {
    "signature": None,
    "index_profil": {},
    "index_nom": {},
    "index_ecriture": {},
}


def signature_bd():
    sig = []
    for p in (DB_PATH, DB_PATH + "-wal"):
        if os.path.isfile(p):
            st = os.stat(p)
            sig.append((p, st.st_mtime_ns, st.st_size))
        else:
            sig.append((p, 0, 0))
    return tuple(sig)


def charger_index_bd():
    if VERIFIER_BD != 1 or not os.path.isfile(DB_PATH):
        return _cache_bd["index_profil"], _cache_bd["index_nom"], _cache_bd["index_ecriture"]

    try:
        sig = signature_bd()
    except OSError:
        return _cache_bd["index_profil"], _cache_bd["index_nom"], _cache_bd["index_ecriture"]

    if _cache_bd["signature"] == sig:
        return _cache_bd["index_profil"], _cache_bd["index_nom"], _cache_bd["index_ecriture"]

    index_profil = {}
    index_nom = {}
    index_ecriture = {}

    try:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
        col_idx = {name: i for i, name in enumerate(cols)}

        for r in cur.execute("SELECT * FROM artistes").fetchall():
            art_id = r[col_idx["id"]]
            art_nom = r[col_idx["nom"]]
            art_page = r[col_idx["page_code"]]
            art_lien = nettoyer_chaine(r[col_idx["lien_fb"]]) if "lien_fb" in col_idx and r[col_idx["lien_fb"]] else ""
            info = (art_id, art_nom, art_page, art_lien)

            kp = cle_profil(art_lien)
            if kp:
                index_profil.setdefault(kp, []).append(info)

            for c in ("id", "nom", "surnom"):
                if c in col_idx and r[col_idx[c]]:
                    val = str(r[col_idx[c]])
                    cle = normaliser_texte(val)
                    cle_sa = enlever_accents(cle)
                    slug = re.sub(r"\s+", "-", cle)
                    slug_sa = re.sub(r"\s+", "-", cle_sa)
                    for k in (cle, cle_sa, slug, slug_sa):
                        if k:
                            index_nom.setdefault(k, []).append(info)

            for c in ("ecriture", "ecriture2", "ecriture3"):
                if c in col_idx and r[col_idx[c]] and str(r[col_idx[c]]).strip() not in ("", "0"):
                    val_e = str(r[col_idx[c]])
                    cle_e = normaliser_texte(val_e)
                    cle_e_sa = enlever_accents(cle_e)
                    for k in (cle_e, cle_e_sa):
                        if k:
                            index_ecriture.setdefault(k, []).append(info)

        conn.close()
        _cache_bd["signature"] = sig
        _cache_bd["index_profil"] = index_profil
        _cache_bd["index_nom"] = index_nom
        _cache_bd["index_ecriture"] = index_ecriture
    except Exception as e:
        print(f"⚠️ Erreur lecture {DB_PATH} : {e}")

    return _cache_bd["index_profil"], _cache_bd["index_nom"], _cache_bd["index_ecriture"]


def trouver_en_bd(url, nom, forcer_nom=False):
    if VERIFIER_BD != 1:
        return None
    index_profil, index_nom, index_ecriture = charger_index_bd()

    # 1. PRIORITÉ ABSOLUE : correspondance exacte par LIEN PROFIL (toujours bloquée)
    kp = cle_profil(url)
    if kp and kp in index_profil:
        return (index_profil[kp][0], "lien", kp)

    # 2. Option A : vérification stricte par NOM / ÉCRITURE (sauf si forcée manuellement)
    if nom and not forcer_nom:
        cle = normaliser_texte(nom)
        cle_sa = enlever_accents(cle)
        slug = re.sub(r"\s+", "-", cle)
        slug_sa = re.sub(r"\s+", "-", cle_sa)

        for source, motifs, par in (
            (index_nom, (cle, cle_sa, slug, slug_sa), "nom"),
            (index_ecriture, (cle, cle_sa), "écriture"),
        ):
            for k in motifs:
                if k in source:
                    info = source[k][0]
                    return (info, par, cle_profil(info[3]))

    return None


liens_sauves, cles_sauvees = charger_liens(FICHIER_SORTIE)
charger_index_bd()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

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

            url = nettoyer_chaine(data.get("url") or "")
            nom = normaliser_nom_affichage(data.get("nom") or "")
            forcer = bool(data.get("forcer", False))

            if not url.lower().startswith("http"):
                self._repondre_json(400, {"ok": False, "erreur": "URL invalide"})
                return

            liens_sauves, cles_sauvees = charger_liens(FICHIER_SORTIE)
            kp_clique = cle_profil(url)

            # 1. Vérification dans bm.db (lien en priorité, puis nom si non forcé)
            match_bd = trouver_en_bd(url, nom, forcer_nom=forcer)
            if match_bd:
                (art_id, art_nom, art_page, art_lien), par, kp_bd = match_bd
                if par == "lien":
                    detail = f"Déjà en BD [{art_page}] (lien) : {art_nom}"
                    print(f"🗄️ Refusé (déjà en BD par lien) : {art_nom} ({art_id}) [{art_page}] -> {url}")
                    peut_forcer = False
                    raison = "bd_lien"
                else:
                    detail = f"Même nom en BD [{art_page}] : {art_nom}"
                    print(
                        f"🚨 BLOQUÉ (même {par} en BD — vérifie les 2 liens ; clique '➕ Forcer' si autre personne) :\n"
                        f"   Artiste BD  : {art_nom} ({art_id}) [{art_page}]\n"
                        f"   Lien BD     : {art_lien or '(aucun)'}\n"
                        f"   Lien cliqué : {url}"
                    )
                    peut_forcer = True
                    raison = "bd_nom"

                self._repondre_json(200, {
                    "ok": True,
                    "ajoute": False,
                    "raison": raison,
                    "peut_forcer": peut_forcer,
                    "detail": detail,
                    "total": len(liens_sauves),
                    "url": url,
                    "nom": nom,
                })
                return

            # 2. Vérification dans liens-reels.txt (par lien profil)
            if kp_clique in cles_sauvees:
                detail = f"Déjà dans {FICHIER_SORTIE}"
                print(f"⚠️ Déjà dans le fichier : {nom + ' -> ' if nom else ''}{url}")
                self._repondre_json(200, {
                    "ok": True,
                    "ajoute": False,
                    "raison": "fichier",
                    "peut_forcer": False,
                    "detail": detail,
                    "total": len(liens_sauves),
                    "url": url,
                    "nom": nom,
                })
                return

            cles_sauvees.add(kp_clique)
            liens_sauves.append((nom, url))
            sauver_liens(liens_sauves, FICHIER_SORTIE)
            total = len(liens_sauves)
            tag_force = " (FORCÉ)" if forcer else ""
            print(f"✅ [#{total}]{tag_force} {nom + ' -> ' if nom else ''}{url}")
            self._repondre_json(200, {
                "ok": True,
                "ajoute": True,
                "raison": "ok",
                "total": total,
                "url": url,
                "nom": nom,
            })
            return

        self._repondre_json(404, {"ok": False})


if __name__ == "__main__":
    nb_bd = len(_cache_bd["index_profil"]) if VERIFIER_BD == 1 else 0
    print(f"📡 Serveur aspirateur liens ACTIF sur http://{HOST}:{PORT}")
    print(f"📄 Fichier : {os.path.abspath(FICHIER_SORTIE)} ({len(liens_sauves)} artiste(s) déjà dedans)")
    print(f"🗄️ BD : {os.path.abspath(DB_PATH)} ({nb_bd} profil(s) indexé(s))")
    print("👉 Laisse cette console ouverte et clique les noms d'artistes sur Facebook !\n")
    try:
        HTTPServer((HOST, PORT), Handler).serve_forever()
    except KeyboardInterrupt:
        print(f"\n⏹️ Arrêté. Total dans {FICHIER_SORTIE} : {len(liens_sauves)} artiste(s).")