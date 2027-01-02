import hashlib
import mimetypes
import os
import random
import sqlite3
import time
from datetime import datetime
import requests

# ======================= CONFIG PHOTO DE PROFIL =======================
simulation = 0                   # 1 = affiche uniquement photo, marque/langue et cibles | 0 = change vraiment la photo
PAGE_A_CHANGER = "tm"          # code page utilisé quand publier_dans_toute_les_pages = 0
publier_dans_toute_les_pages = 1 # 1 = publie dans toutes les pages '= 1' de la marque + langue | 0 = uniquement PAGE_A_CHANGER
DOSSIER_IMAGES = r"C:\autres logiciels\image photoshop"

langue = "phrases"                  # ex: "phrases" (fr), "p_pt" (pt), "p_mg" (mg)
marque = "tm"                    # ex: "bm", "tm"
NOM_IMAGE = "tm-2027.jpg"

bloquer_doublon_photo = 1        # 1 = empêche de publier 2 fois la même photo sur la même page (SHA-256) | 0 = autorise toujours

DB_PATH = "bm.db"
VERSION = "v27.0"
FICHIER_PAGES_PARALLELE = "liste-pages-mode-parallele.txt"

utiliser_secours_url = 1         # 1 = si POST /picture refuse 'source' (erreur 100), tente upload non publié -> URL -> /picture
masquer_story_profil = 0         # 1 = ajoute suppress_stories=true (évite un post dans le fil si Meta l'accepte)

# Pause aléatoire entre plusieurs pages
PAUSE_ENTRE_PAGES_MIN = 3
PAUSE_ENTRE_PAGES_MAX = 7
# ======================================================================

EXTENSIONS_IMAGES = (".png", ".jpg", ".jpeg", ".webp", ".gif")
CODES_PERMISSIONS_OU_TOKEN = {10, 190, 200, 283, 368}


class MetaApiError(RuntimeError):
    def __init__(self, etape, status_code, error_obj):
        self.etape = etape
        self.status_code = status_code
        self.error_obj = error_obj if isinstance(error_obj, dict) else {"message": str(error_obj)}
        self.code = self.error_obj.get("code")
        self.subcode = self.error_obj.get("error_subcode")
        self.message = str(self.error_obj.get("message") or self.error_obj)
        super().__init__(f"{etape} (HTTP {status_code}) : {self.error_obj}")


def check_response(response, etape):
    try:
        result = response.json()
    except ValueError:
        raise RuntimeError(f"{etape} : réponse non JSON (HTTP {response.status_code}) : {response.text[:500]}")
    if not response.ok or (isinstance(result, dict) and "error" in result):
        err = result.get("error", result) if isinstance(result, dict) else result
        raise MetaApiError(etape, response.status_code, err)
    return result


def diagnostic_erreur(err):
    if isinstance(err, MetaApiError):
        code = err.code
        sub = err.subcode
        msg = err.message
    else:
        code, sub, msg = None, None, str(err)

    if code == 190:
        return "🔑 Token expiré ou invalide. Regénère l'access_token de cette page dans bm.db."
    if code in (10, 200, 283):
        if "pages_manage_metadata" in msg:
            return (
                "🔒 Permission 'pages_manage_metadata' manquante sur ce token.\n"
                "   Regénère le Page Access Token dans Graph API Explorer en ajoutant 'pages_manage_metadata',\n"
                "   puis mets à jour access_token dans bm.db."
            )
        return "🔒 Permission manquante sur le token (Meta exige généralement 'pages_manage_metadata' + rôle admin sur la page)."
    if code == 368 or sub == 1390008:
        return "🛑 Blocage temporaire Facebook (spam). Réessaie plus tard."
    if code == 100:
        return "⚠️ Paramètre ou format refusé par Meta (vérifie la taille/format de l'image ou le type de page)."
    return "ℹ️ Vérifie le message d'erreur Facebook ci-dessus."


def calculer_hash_image(chemin):
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        while True:
            bloc = f.read(65536)
            if not bloc:
                break
            h.update(bloc)
    return h.hexdigest()


def table_historique_existe(conn):
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'historique_photos_profil' LIMIT 1"
    ).fetchone()
    return row is not None


def preparer_table_historique(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS historique_photos_profil (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            page_code TEXT NOT NULL,
            image_hash TEXT NOT NULL,
            nom_image TEXT DEFAULT '',
            date_pub TEXT DEFAULT '',
            UNIQUE(page_code, image_hash)
        )
    """)
    conn.commit()


def photo_deja_publiee(conn, page_code, image_hash):
    if not image_hash or not table_historique_existe(conn):
        return None
    row = conn.execute(
        "SELECT nom_image, date_pub FROM historique_photos_profil "
        "WHERE LOWER(page_code) = LOWER(?) AND image_hash = ? LIMIT 1",
        (page_code, image_hash),
    ).fetchone()
    if not row:
        return None
    return (row["nom_image"] or "?", row["date_pub"] or "?")


def enregistrer_photo_publiee(conn, page_code, image_hash, nom_image):
    date_pub = datetime.now().strftime("%d-%m-%Y à %H:%M:%S")
    conn.execute(
        "INSERT OR IGNORE INTO historique_photos_profil (page_code, image_hash, nom_image, date_pub) "
        "VALUES (?, ?, ?, ?)",
        (page_code.lower(), image_hash, nom_image, date_pub),
    )
    conn.commit()


def charger_pages_paralleles(chemin):
    if not os.path.isfile(chemin):
        print(f"⚠️ Fichier '{chemin}' introuvable.")
        return []
    pages_actives = []
    with open(chemin, "r", encoding="utf-8-sig") as f:
        for raw in f:
            ligne = raw.split("#", 1)[0].strip()
            if not ligne or "=" not in ligne:
                continue
            gauche, droite = ligne.split("=", 1)
            code = gauche.strip().lower()
            val = droite.strip()
            if val == "1" and code and code not in pages_actives:
                pages_actives.append(code)
    return pages_actives


def filtrer_pages_marque_langue(conn, codes_actifs, filtre_marque, filtre_langue):
    mrq = (filtre_marque or "").strip().lower()
    lng = (filtre_langue or "").strip().lower()
    cur = conn.cursor()
    cols = [c[1] for c in cur.execute("PRAGMA table_info(pages)").fetchall()]
    a_col_table = "table_phrases" in cols

    selection = []
    ignorees = []
    for pc in codes_actifs:
        page = cur.execute(
            "SELECT * FROM pages WHERE LOWER(page_code) = LOWER(?)",
            (pc,),
        ).fetchone()
        if not page:
            ignorees.append((pc, "introuvable dans bm.db"))
            continue

        code_reel = str(page["page_code"] or "").strip()
        tbl = (
            str(page["table_phrases"] or "").strip() or "phrases"
            if a_col_table
            else "phrases"
        )
        if not code_reel.lower().startswith(mrq):
            ignorees.append((code_reel, f"marque ≠ '{mrq}'"))
            continue
        if tbl.lower() != lng:
            ignorees.append((code_reel, f"langue '{tbl}' ≠ '{lng}'"))
            continue
        selection.append(code_reel)
    return selection, ignorees


def separer_deja_publiees(conn, pages_cibles, image_hash):
    """Sépare les pages à publier de celles déjà enregistrées dans historique_photos_profil."""
    if bloquer_doublon_photo != 1 or not image_hash:
        return list(pages_cibles), []
    a_publier = []
    deja_publiees = []
    for pc in pages_cibles:
        if photo_deja_publiee(conn, pc, image_hash):
            deja_publiees.append(pc)
        else:
            a_publier.append(pc)
    return a_publier, deja_publiees


def obtenir_mime_image(chemin):
    mime, _ = mimetypes.guess_type(chemin)
    if mime and mime.startswith("image/"):
        return mime
    ext = os.path.splitext(chemin)[1].lower()
    if ext in (".jpg", ".jpeg"):
        return "image/jpeg"
    if ext == ".webp":
        return "image/webp"
    if ext == ".gif":
        return "image/gif"
    return "image/png"


def verifier_infos_page(session, page_id, token):
    url = f"https://graph.facebook.com/{VERSION}/{page_id}"
    res = session.get(
        url,
        params={"fields": "id,name", "access_token": token},
        timeout=30,
    )
    return check_response(res, "VERIF PAGE")


def changer_photo_profil_direct(session, page_id, token, image_path):
    url = f"https://graph.facebook.com/{VERSION}/{page_id}/picture"
    mime = obtenir_mime_image(image_path)
    data = {"access_token": token}
    if masquer_story_profil == 1:
        data["suppress_stories"] = "true"

    with open(image_path, "rb") as img:
        res = session.post(
            url,
            data=data,
            files={"source": (os.path.basename(image_path), img, mime)},
            timeout=120,
        )
    return check_response(res, "PHOTO PROFIL (DIRECT /picture)")


def changer_photo_profil_secours_url(session, page_id, token, image_path):
    """Fallback : upload non publié -> récupère l'URL CDN Facebook -> POST /picture avec picture=URL."""
    mime = obtenir_mime_image(image_path)
    photo_id = None

    # 1. Upload non publié dans /photos
    url_photos = f"https://graph.facebook.com/{VERSION}/{page_id}/photos"
    with open(image_path, "rb") as img:
        res_up = session.post(
            url_photos,
            data={"published": "false", "access_token": token},
            files={"source": (os.path.basename(image_path), img, mime)},
            timeout=120,
        )
    data_up = check_response(res_up, "SECOURS 1/3 (UPLOAD PRIVE)")
    photo_id = data_up.get("id")
    if not photo_id:
        raise RuntimeError(f"SECOURS 1/3 : aucun id retourné : {data_up}")

    try:
        # 2. Récupère l'URL haute résolution hébergée par Facebook
        res_info = session.get(
            f"https://graph.facebook.com/{VERSION}/{photo_id}",
            params={"fields": "images", "access_token": token},
            timeout=30,
        )
        data_info = check_response(res_info, "SECOURS 2/3 (URL PHOTO)")
        images = data_info.get("images") or []
        if not images or not images[0].get("source"):
            raise RuntimeError(f"SECOURS 2/3 : URL introuvable dans la réponse : {data_info}")
        image_url = images[0]["source"]

        # 3. Applique comme photo de profil via picture=URL
        data_pic = {"picture": image_url, "access_token": token}
        if masquer_story_profil == 1:
            data_pic["suppress_stories"] = "true"
        res_pic = session.post(
            f"https://graph.facebook.com/{VERSION}/{page_id}/picture",
            data=data_pic,
            timeout=120,
        )
        return check_response(res_pic, "SECOURS 3/3 (/picture URL)")
    except Exception:
        # Nettoyage best-effort de la photo non publiée en cas d'échec
        try:
            session.delete(
                f"https://graph.facebook.com/{VERSION}/{photo_id}",
                params={"access_token": token},
                timeout=30,
            )
        except Exception:
            pass
        raise


def traiter_page(conn, session, page_code, image_path, image_hash):
    """Retourne 'ok', 'doublon' ou 'erreur'."""
    cur = conn.cursor()
    page = cur.execute(
        "SELECT * FROM pages WHERE LOWER(page_code) = LOWER(?)",
        (page_code,),
    ).fetchone()
    if not page:
        print(f"⚠️ Page '{page_code}' introuvable dans la table 'pages' de '{DB_PATH}'.")
        return "erreur"

    code_reel = page["page_code"]
    nom_page = page["nom_page"]
    page_id = str(page["page_id"] or "").strip()
    token = str(page["access_token"] or "").strip()
    nom_fichier = os.path.basename(image_path)

    print("\n========================================================================")
    print(f"🖼️  PAGE : {nom_page} ({code_reel}) | ID : {page_id}")
    print("========================================================================")

    # Vérification anti-doublon AVANT tout appel API Facebook
    if bloquer_doublon_photo == 1:
        deja = photo_deja_publiee(conn, code_reel, image_hash)
        if deja:
            anc_nom, anc_date = deja
            print(f"⏭️  DÉJÀ PUBLIÉE sur '{code_reel}' le {anc_date} ('{anc_nom}') — ignorée !")
            return "doublon"

    if not page_id or not token or token.startswith("COLLE_") or len(token) < 50:
        print(f"⚠️ page_id ou token invalide pour '{nom_page}' — page ignorée.")
        return "erreur"

    try:
        infos = verifier_infos_page(session, page_id, token)
        print(f"✅ Connexion API OK : {infos.get('name', nom_page)} (id={infos.get('id', page_id)})")
    except Exception as e:
        print(f"❌ Impossible de vérifier la page '{code_reel}' : {e}")
        print(f"   {diagnostic_erreur(e)}")
        return "erreur"

    print(f"📤 Envoi de '{nom_fichier}' vers /{page_id}/picture...")
    try:
        res = changer_photo_profil_direct(session, page_id, token, image_path)
        enregistrer_photo_publiee(conn, code_reel, image_hash, nom_fichier)
        print(f"✅ SUCCÈS (méthode directe) ! Réponse Facebook : {res}")
        return "ok"
    except Exception as e_direct:
        print(f"❌ Échec méthode directe : {e_direct}")
        est_err_param = (
            isinstance(e_direct, MetaApiError)
            and e_direct.code not in CODES_PERMISSIONS_OU_TOKEN
            and (
                e_direct.code == 100
                or "picture" in e_direct.message.lower()
                or "source" in e_direct.message.lower()
            )
        )
        if utiliser_secours_url == 1 and est_err_param:
            print("🔁 Tentative automatique par méthode de secours (upload non publié → URL → /picture)...")
            try:
                res2 = changer_photo_profil_secours_url(session, page_id, token, image_path)
                enregistrer_photo_publiee(conn, code_reel, image_hash, nom_fichier)
                print(f"✅ SUCCÈS (méthode de secours URL) ! Réponse Facebook : {res2}")
                return "ok"
            except Exception as e_secours:
                print(f"❌ Échec méthode de secours : {e_secours}")
                print(f"   {diagnostic_erreur(e_secours)}")
                return "erreur"

        print(f"   {diagnostic_erreur(e_direct)}")
        return "erreur"


def main():
    for nom_var, val in (
        ("simulation", simulation),
        ("publier_dans_toute_les_pages", publier_dans_toute_les_pages),
        ("bloquer_doublon_photo", bloquer_doublon_photo),
    ):
        if val not in (0, 1):
            raise SystemExit(f"❌ '{nom_var}' doit valoir 0 ou 1.")

    if not os.path.isfile(DB_PATH):
        print(f"❌ Base de données introuvable : {DB_PATH}")
        return

    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row

    # === MODE SIMULATION : affiche uniquement photo, marque/langue et les cibles ===
    if simulation == 1:
        try:
            image_path = os.path.join(DOSSIER_IMAGES, NOM_IMAGE)
            existe_img = os.path.isfile(image_path)
            etat_img = "" if existe_img else " (⚠️ introuvable)"
            print(f"🖼️  Photo  : {NOM_IMAGE}{etat_img}")
            print(f"🏷️  Marque : {marque} | Langue : {langue}")

            if publier_dans_toute_les_pages == 1:
                if not (marque or "").strip() or not (langue or "").strip():
                    print("⚠️ 'marque' et 'langue' sont obligatoires.")
                    return
                codes_actifs = charger_pages_paralleles(FICHIER_PAGES_PARALLELE)
                if not codes_actifs:
                    print("🎯 Cibles (0)")
                    return
                pages_cibles, _ = filtrer_pages_marque_langue(conn, codes_actifs, marque, langue)
            else:
                cible = (PAGE_A_CHANGER or "").strip()
                pages_cibles = [cible] if cible else []

            image_hash = calculer_hash_image(image_path) if existe_img else ""
            a_publier, _ = separer_deja_publiees(conn, pages_cibles, image_hash)

            if a_publier:
                print(f"🎯 Cibles ({len(a_publier)}) : {', '.join(a_publier)}")
            else:
                print("🎯 Cibles (0)")
        finally:
            conn.close()
        return

    image_path = os.path.join(DOSSIER_IMAGES, NOM_IMAGE)
    if not os.path.isfile(image_path):
        conn.close()
        print(f"❌ Image introuvable : {image_path}")
        return
    ext = os.path.splitext(image_path)[1].lower()
    if ext not in EXTENSIONS_IMAGES:
        conn.close()
        print(f"❌ Format non supporté ({ext}). Formats acceptés : {', '.join(EXTENSIONS_IMAGES)}")
        return

    taille_ko = os.path.getsize(image_path) / 1024
    image_hash = calculer_hash_image(image_path)
    print(f"🖼️  Image : {image_path} ({taille_ko:.1f} Ko | sha256: {image_hash[:12]}...)")
    print(f"🌐 API Graph : {VERSION} | Anti-doublon : {'OUI' if bloquer_doublon_photo == 1 else 'NON'}")

    preparer_table_historique(conn)
    session = requests.Session()
    ok = 0
    doublons = 0
    ko = 0

    try:
        if publier_dans_toute_les_pages == 1:
            if not (marque or "").strip() or not (langue or "").strip():
                print("⚠️ 'marque' et 'langue' sont obligatoires quand publier_dans_toute_les_pages = 1.")
                return
            codes_actifs = charger_pages_paralleles(FICHIER_PAGES_PARALLELE)
            if not codes_actifs:
                print(f"⚠️ Aucune page avec '= 1' dans '{FICHIER_PAGES_PARALLELE}'.")
                return
            pages_cibles, _ = filtrer_pages_marque_langue(conn, codes_actifs, marque, langue)
            print(f"📂 Source : {FICHIER_PAGES_PARALLELE} | filtre marque='{marque}' | langue='{langue}'")
            if not pages_cibles:
                print(f"⚠️ Aucune page active de '{FICHIER_PAGES_PARALLELE}' ne correspond à marque='{marque}' + langue='{langue}'.")
                return
        else:
            cible = (PAGE_A_CHANGER or "").strip()
            if not cible:
                print("⚠️ PAGE_A_CHANGER est vide.")
                return
            pages_cibles = [cible]

        a_publier, deja_publiees = separer_deja_publiees(conn, pages_cibles, image_hash)
        doublons = len(deja_publiees)

        if not a_publier:
            print("✅ Aucune nouvelle page à publier.")
        else:
            print(f"📋 Pages cibles ({len(a_publier)}) : {', '.join(a_publier)}")
            for idx, pc in enumerate(a_publier):
                statut = traiter_page(conn, session, pc, image_path, image_hash)
                if statut == "ok":
                    ok += 1
                elif statut == "doublon":
                    doublons += 1
                else:
                    ko += 1
                if idx < len(a_publier) - 1 and statut != "doublon":
                    pause_sec = random.randint(PAUSE_ENTRE_PAGES_MIN, PAUSE_ENTRE_PAGES_MAX)
                    print(f"⏳ Pause de {pause_sec}s avant la page suivante...")
                    time.sleep(pause_sec)
    finally:
        session.close()
        conn.close()

    print("\n=== 📊 BILAN PHOTO DE PROFIL ===")
    print(f"  ✅ Réussies      : {ok}")
    print(f"  ⏭️ Déjà publiées : {doublons}")
    print(f"  ❌ Échouées      : {ko}")


if __name__ == "__main__":
    main()