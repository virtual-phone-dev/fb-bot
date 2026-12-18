import re
import time
import sqlite3
import requests

DB_PATH = "bm.db"
VERSION = "v27.0"

# ======================= CONFIG =======================
PAGE_CODE = 0              # 0 = toutes les pages | ou ex: "bmfr", "bmbj"
FORCER_MAJ = 0             # 0 = uniquement ceux sans id_page_fb | 1 = re-vérifie tout le monde
UTILISER_GRAPH_API = 0     # 0 = passe direct par URL + Web Firefox (plus rapide) | 1 = tente aussi Graph API avant
FALLBACK_WEB = 1           # 1 = lit l'ID sur facebook.com avec les cookies Firefox | 0 = désactivé
UTILISER_FIREFOX = 1       # 1 = charge ta session Facebook depuis Firefox | 0 = sans cookies
PAUSE_SECONDES = 1.0       # pause entre 2 requêtes réseau (API / Web)
NB_RETRIES_RESEAU = 2      # nombre de réessais en cas de micro-coupure réseau / DNS
simulation = 0             # 1 = simulation (affiche sans écrire) | 0 = enregistre dans bm.db
# ======================================================

if FORCER_MAJ not in (0, 1):
    raise SystemExit("❌ 'FORCER_MAJ' doit valoir 0 ou 1.")
if FALLBACK_WEB not in (0, 1):
    raise SystemExit("❌ 'FALLBACK_WEB' doit valoir 0 ou 1.")
if simulation not in (0, 1):
    raise SystemExit("❌ 'simulation' doit valoir 0 ou 1.")

page_filtre = None if PAGE_CODE in (0, None, "", "0") else str(PAGE_CODE).strip()

SEGMENTS_NON_USERNAME = {
    "profile.php", "share", "reel", "reels", "watch", "groups",
    "events", "photo", "photos", "posts", "permalink.php", "story.php",
    "pages", "people", "p", "hashtag", "search", "login",
}


def charger_cookies_firefox(session):
    try:
        from yt_dlp.cookies import extract_cookies_from_browser
        jar = extract_cookies_from_browser("firefox")
        session.cookies.update(jar)
        c_user = None
        for c in jar:
            if c.name == "c_user" and "facebook" in (c.domain or "").lower():
                c_user = str(c.value).strip()
                break
        return True, c_user
    except Exception as e:
        print(f"⚠️ Impossible de charger les cookies Firefox : {e}\n")
        return False, None


def extraire_id_direct_url(url):
    if not url:
        return None
    u = url.strip()

    m = re.search(r"[?&]id=(\d{5,})", u)
    if m:
        return m.group(1)

    m = re.search(r"/people/[^/]+/(\d{5,})", u, re.IGNORECASE)
    if m:
        return m.group(1)

    m = re.search(r"/p/[^/?#]*-(\d{8,})(?:/|\?|#|$)", u, re.IGNORECASE)
    if m:
        return m.group(1)

    m = re.match(r"https?://(?:www\.|m\.|web\.|mbasic\.)?(?:facebook|fb)\.com/(\d{8,})(?:/|\?|#|$)", u, re.IGNORECASE)
    if m:
        return m.group(1)

    return None


def extraire_username_url(url):
    if not url:
        return None
    m = re.match(
        r"https?://(?:www\.|m\.|web\.|mbasic\.)?(?:facebook|fb)\.com/([^/?#]+)",
        url.strip(),
        re.IGNORECASE,
    )
    if not m:
        return None
    seg = m.group(1).strip()
    if seg.lower() in SEGMENTS_NON_USERNAME or seg.isdigit():
        return None
    return seg


def chercher_id_graph_api(session, username, token):
    if not token or token.startswith("COLLE_") or len(token) < 50:
        return None, "token invalide"
    url = f"https://graph.facebook.com/{VERSION}/{username}"
    try:
        r = session.get(url, params={"fields": "id,name", "access_token": token}, timeout=20)
        data = r.json()
        if r.ok and "id" in data and str(data["id"]).isdigit():
            return str(data["id"]), None
        err = data.get("error", {}).get("message", r.text[:150])
        return None, err
    except Exception as e:
        return None, str(e)


def chercher_id_dans_html(html, ids_exclus):
    motifs = [
        r'fb://page/\?id=(\d{5,})',
        r'fb://profile/(\d{5,})',
        r'"pageID"\s*:\s*"(\d{5,})"',
        r'"delegate_page"\s*:\s*\{\s*"id"\s*:\s*"(\d{5,})"',
        r'"associated_page_id"\s*:\s*"(\d{5,})"',
        r'"profile_owner"\s*:\s*\{[^}]*"id"\s*:\s*"(\d{5,})"',
        r'"owning_profile"\s*:\s*\{[^}]*"id"\s*:\s*"(\d{5,})"',
        r'"profile_id"\s*:\s*"(\d{5,})"',
        r'"userVanity"\s*:\s*"[^"]+"\s*,\s*"userID"\s*:\s*"(\d{5,})"',
        r'"userID"\s*:\s*"(\d{5,})"',
        r'"entity_id"\s*:\s*"(\d{5,})"',
    ]
    for pat in motifs:
        for m in re.finditer(pat, html):
            cand = m.group(1)
            if cand not in ids_exclus:
                return cand
    return None


def requete_avec_retry(session, url, headers):
    derniere_err = None
    for essai in range(NB_RETRIES_RESEAU + 1):
        try:
            return session.get(url, headers=headers, allow_redirects=True, timeout=25)
        except requests.RequestException as e:
            derniere_err = e
            if essai < NB_RETRIES_RESEAU:
                time.sleep(3)
    raise derniere_err


def chercher_id_web(session, url_fb, username=None, ids_moi=None):
    ids_exclus = set(ids_moi or set())
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) Gecko/20100101 Firefox/128.0",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
        "Sec-Fetch-Mode": "navigate",
    }
    try:
        r = requete_avec_retry(session, url_fb, headers)
        id_redir = extraire_id_direct_url(r.url)
        if id_redir and id_redir not in ids_exclus:
            return id_redir, None

        html = r.text
        for pat_moi in (r'"USER_ID"\s*:\s*"(\d{5,})"', r'"ACCOUNT_ID"\s*:\s*"(\d{5,})"'):
            for m in re.finditer(pat_moi, html):
                ids_exclus.add(m.group(1))

        trouve = chercher_id_dans_html(html, ids_exclus)
        if trouve:
            return trouve, None

        # Secours mbasic si www n'a pas exposé l'ID
        if username:
            r_mb = requete_avec_retry(session, f"https://mbasic.facebook.com/{username}", headers)
            id_mb_redir = extraire_id_direct_url(r_mb.url)
            if id_mb_redir and id_mb_redir not in ids_exclus:
                return id_mb_redir, None
            trouve_mb = chercher_id_dans_html(r_mb.text, ids_exclus)
            if trouve_mb:
                return trouve_mb, None
            for pat_mb in (r'owner_id=(\d{5,})', r'profile\.php\?id=(\d{5,})'):
                for m in re.finditer(pat_mb, r_mb.text):
                    if m.group(1) not in ids_exclus:
                        return m.group(1), None

        if "login" in r.url.lower():
            return None, "Redirigé vers login Facebook (vérifie la connexion Firefox)"
        return None, "ID introuvable dans la page web"
    except Exception as e:
        return None, str(e)


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
    if "id_page_fb" not in cols:
        if simulation == 0:
            cur.execute("ALTER TABLE artistes ADD COLUMN id_page_fb TEXT DEFAULT ''")
            conn.commit()
        print("🧱 Colonne 'id_page_fb' ajoutée à la table artistes.\n")

    a_jamais = "jamais" in cols
    tokens_pages = {
        r["page_code"].lower(): r["access_token"]
        for r in cur.execute("SELECT page_code, access_token FROM pages").fetchall()
    }
    token_secours = next((t for t in tokens_pages.values() if t and len(t) >= 50), "")

    clauses = []
    params = []
    if a_jamais:
        clauses.append("COALESCE(jamais, 0) = 0")
    if page_filtre:
        clauses.append("LOWER(page_code) = LOWER(?)")
        params.append(page_filtre)

    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    artistes = cur.execute(f"SELECT * FROM artistes {where_sql} ORDER BY page_code ASC, nom ASC", params).fetchall()

    session = requests.Session()
    ids_moi = set()
    if FALLBACK_WEB == 1 and UTILISER_FIREFOX == 1:
        ok_ff, c_user = charger_cookies_firefox(session)
        if ok_ff:
            if c_user:
                ids_moi.add(c_user)
            print(f"🦊 Cookies Firefox chargés (compte connecté : {c_user or 'ok'})\n")

    deja_presents = 0
    sans_lien = []
    ok_url = []
    ok_api = []
    ok_web = []
    echecs = []

    try:
        for art in artistes:
            art_id = art["id"]
            nom = art["nom"]
            pcode = art["page_code"]
            lien_fb = (art["lien_fb"] or "").strip() if "lien_fb" in cols else ""
            id_actuel = (art["id_page_fb"] or "").strip() if "id_page_fb" in cols else ""

            if id_actuel and FORCER_MAJ == 0:
                deja_presents += 1
                continue

            if not lien_fb:
                sans_lien.append(f"{nom} ({art_id}) [{pcode}]")
                continue

            # 1. ID déjà présent dans l'URL
            fb_id = extraire_id_direct_url(lien_fb)
            methode = "URL"

            # 2. Sinon via Graph API (optionnel) et/ou Web Firefox
            err_detail = None
            if not fb_id:
                username = extraire_username_url(lien_fb)
                if UTILISER_GRAPH_API == 1 and username:
                    token = tokens_pages.get(pcode.lower(), "") or token_secours
                    fb_id, err_api = chercher_id_graph_api(session, username, token)
                    if fb_id:
                        methode = "API"
                    else:
                        err_detail = err_api

                if not fb_id and FALLBACK_WEB == 1:
                    url_web = f"https://www.facebook.com/{username}" if username else lien_fb
                    fb_id, err_web = chercher_id_web(session, url_web, username=username, ids_moi=ids_moi)
                    if fb_id:
                        methode = "WEB"
                    elif err_web:
                        err_detail = f"{err_detail} | web: {err_web}" if err_detail else err_web

                if PAUSE_SECONDES > 0:
                    time.sleep(PAUSE_SECONDES)

            if fb_id:
                if simulation == 0:
                    cur.execute("UPDATE artistes SET id_page_fb = ? WHERE id = ?", (fb_id, art_id))
                    conn.commit()
                msg = f"{nom} ({art_id}) [{pcode}] -> {fb_id}"
                if methode == "URL":
                    ok_url.append(msg)
                elif methode == "API":
                    ok_api.append(msg)
                else:
                    ok_web.append(msg)
                print(f"✅ [{methode}] {msg}")
            else:
                msg_err = f"{nom} ({art_id}) [{pcode}] : {lien_fb} -> {err_detail or 'ID introuvable'}"
                echecs.append(msg_err)
                print(f"❌ {msg_err}")

    finally:
        session.close()
        conn.close()

    print("\n=== 📊 BILAN EXTRACTION id_page_fb ===")
    print(f"  🔗 Extraits depuis l'URL  : {len(ok_url)}")
    print(f"  🌐 Extraits via Graph API : {len(ok_api)}")
    print(f"  🕸️ Extraits via Web       : {len(ok_web)}")
    print(f"  ⏭️ Déjà en BD (ignorés)   : {deja_presents}")
    print(f"  ⚠️ Sans lien_fb           : {len(sans_lien)}")
    print(f"  ❌ Échecs                 : {len(echecs)}")

    if sans_lien:
        print(f"\n⚠️ ARTISTES SANS lien_fb ({len(sans_lien)}) :")
        for s in sans_lien:
            print(f"  - {s}")

    if echecs:
        print(f"\n❌ ÉCHECS À VÉRIFIER ({len(echecs)}) :")
        for e in echecs:
            print(f"  - {e}")


if __name__ == "__main__":
    main()