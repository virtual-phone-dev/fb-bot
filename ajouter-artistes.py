import datetime
import os
import re
import shutil
import sqlite3
import unicodedata

DB_PATH = "bm.db"
DOSSIER_SORTIES = "sorties_chef"
FICHIER_PAGES_PARALLELE = "liste-pages-mode-parallele.txt"
SUFFIXE_SORTIE = "-liste-artistes.txt"            # ex: sorties_chef\bmfr-liste-artistes.txt
FICHIER_CLASSIQUE = "liste_artistes.py"           # utilisé si multi_pages = 0
DOSSIER_BACKUP_RAFALES = "backups_rafales"        # backup avant vidage (hors racine pour ne pas polluer r *.txt)

# ======================= CONFIG =======================
multi_pages = 1                       # 1 = traite les sorties_chef\{page}-liste-artistes.txt des pages (= 1) | 0 = liste_artistes.py
reset_nouveaux_avant_ajout = 1        # 1 = passe les anciens nouveaux (serieux=1, ancien=0) à serieux=0 avant d'ajouter les tout frais | 0 = non
vider_rafale_apres_ajout = 1          # 1 = vide r {page}.txt après ajout vérifié en BD (jamais si erreur ou incohérence) | 0 = non
backup_rafale_avant_vidage = 1        # 1 = sauvegarde une copie de r {page}.txt dans backups_rafales/ avant de le vider | 0 = non
bloquer_vidage_si_avertissement = 1   # 0 = bloque seulement si erreur / élément absent de bm.db | 1 = bloque aussi si conflit écriture / page diff / doublon
# ======================================================

if multi_pages not in (0, 1):
    raise SystemExit("❌ 'multi_pages' doit valoir 1 ou 0.")
if reset_nouveaux_avant_ajout not in (0, 1):
    raise SystemExit("❌ 'reset_nouveaux_avant_ajout' doit valoir 1 ou 0.")
if vider_rafale_apres_ajout not in (0, 1):
    raise SystemExit("❌ 'vider_rafale_apres_ajout' doit valoir 1 ou 0.")

EXTENSIONS_OK = (".mp4", ".mov", ".avi", ".mkv", ".jpg", ".jpeg", ".png")
MODELES_A_IGNORER = {"1.mp4", "2.mp4", "3.mp4"}
MOTIF_SEPARATEUR_ETOILES = re.compile(r"(?m)^[ \t]*\*\*(?:[ \t]+[^\r\n]*)?[ \t]*\r?$")
MOTIF_PROFIL_ID = re.compile(r"[?&]id=(\d+)")


def sans_guillemets(texte):
    """Retire les apostrophes entourant un nom/code/fichier (ex: 'smeef lkm' -> smeef lkm) sans casser l'écriture/d'artiste."""
    return re.sub(r"(?<!\w)'([^'\r\n]+)'(?!\w)", r"\1", texte)


def enlever_accents(texte):
    if not texte:
        return ""
    nfkd = unicodedata.normalize("NFKD", texte)
    sans_acc = "".join(c for c in nfkd if not unicodedata.combining(c))
    remplacements = {
        "ø": "o", "Ø": "O",
        "œ": "oe", "Œ": "OE",
        "æ": "ae", "Æ": "AE",
        "ß": "ss",
    }
    for k, v in remplacements.items():
        sans_acc = sans_acc.replace(k, v)
    return sans_acc


def nettoyer_id(texte):
    texte = enlever_accents(texte).lower().strip()
    texte = re.sub(r"[^a-z0-9_-]+", "-", texte.replace(" ", "-")).strip("-_")
    return texte or "artiste"


def cle_lien_contenu(url):
    if not url:
        return ""
    u = url.strip()
    m = re.search(r"/reel/(\d+)", u, re.IGNORECASE)
    if m:
        return f"reel:{m.group(1)}"
    m = re.search(r"/videos/(?:[^/]+/)?(\d+)", u, re.IGNORECASE)
    if m:
        return f"video:{m.group(1)}"
    m = re.search(r"[?&]v=([^&]+)", u, re.IGNORECASE)
    if m:
        return f"v:{m.group(1)}"
    return u.rstrip("/").lower()


def cle_lien_profil(url):
    if not url:
        return None
    m = MOTIF_PROFIL_ID.search(url)
    if m:
        return "id:" + m.group(1)
    m = re.match(r"https?://(?:www\.|m\.|web\.)?(?:facebook|fb)\.com/([^/?#]+)", url.strip(), re.IGNORECASE)
    if m and m.group(1).lower() != "profile.php":
        seg = m.group(1).lower()
        if seg not in {
            "reel", "reels", "watch", "videos", "video", "posts", "photo", "photos",
            "stories", "groups", "marketplace", "notifications", "messages", "friends",
            "bookmarks", "settings", "search", "gaming", "events", "pages", "saved",
            "memories", "login", "checkpoint", "help", "privacy", "policies", "home.php",
            "share", "permalink.php", "story.php", "video.php", "ads", "business",
        }:
            return "u:" + seg
    return None


def est_lien_video(url):
    u = url.strip().lower()
    if not u.startswith("http"):
        return False
    if re.search(r"/reel/\d+", u) or re.search(r"/videos/(?:[^/]+/)?\d+", u):
        return True
    return any(x in u for x in (
        "/watch", "/share/v", "/share/r", "fb.watch", "video.php", "/posts/",
        "permalink.php", "story.php", "youtu.be/", "youtube.com/watch",
        "youtube.com/shorts/", "tiktok.com/", "instagram.com/reel/",
    ))


def get_table_phrases_page(cur, page_code):
    cols_pages = [c[1] for c in cur.execute("PRAGMA table_info(pages)").fetchall()]
    if "table_phrases" not in cols_pages:
        return "phrases"
    row = cur.execute("SELECT table_phrases FROM pages WHERE page_code = ?", (page_code,)).fetchone()
    if row and row[0] and row[0].strip():
        return row[0].strip()
    return "phrases"


def lire_pages_actives(chemin):
    if not os.path.isfile(chemin):
        return None
    pages = []
    vues = set()
    with open(chemin, "r", encoding="utf-8-sig", errors="replace") as f:
        for raw in f:
            l = raw.strip()
            if not l or l.startswith("#"):
                continue
            m = re.match(r"^([a-z0-9_-]+)\s*=\s*([01])\s*$", l, re.IGNORECASE)
            if m:
                pg = m.group(1).strip()
                actif = int(m.group(2))
                if actif == 1 and pg.lower() not in vues:
                    vues.add(pg.lower())
                    pages.append(pg)
            else:
                pg = l.split()[0].strip()
                if pg and pg.lower() not in vues:
                    vues.add(pg.lower())
                    pages.append(pg)
    return pages


def charger_liste_depuis_fichier(chemin):
    with open(chemin, "r", encoding="utf-8-sig") as f:
        code = f.read()
    ns = {}
    exec(compile(code, chemin, "exec"), ns)
    pg = ns.get("PAGE_CODE", "")
    nv = ns.get("nouveaux_artistes", [])
    maj = ns.get("maj_sans_video", [])
    return pg, nv, maj


def trouver_fichier_rafale(page_code):
    cible_low = f"r {page_code}.txt".lower()
    if os.path.isdir("."):
        for fn in sorted(os.listdir(".")):
            if os.path.isfile(fn) and fn.lower() == cible_low:
                return fn
    if multi_pages == 0 and os.path.isfile("liste.txt"):
        return "liste.txt"
    return None


def analyser_blocs_rafale(chemin):
    """Extrait tous les blocs artistes et leurs vidéos depuis r {page}.txt."""
    if not chemin or not os.path.isfile(chemin):
        return []
    with open(chemin, "r", encoding="utf-8-sig", errors="replace") as f:
        texte = f.read().replace("\r\n", "\n")
    matches = list(MOTIF_SEPARATEUR_ETOILES.finditer(texte))
    ignores = {m.lower() for m in MODELES_A_IGNORER}
    blocs = []
    for i, m in enumerate(matches):
        fin = matches[i + 1].start() if (i + 1) < len(matches) else len(texte)
        lignes = [l.strip() for l in texte[m.end():fin].splitlines() if l.strip()]
        idx_prem_vid = None
        videos = []
        for idx, l in enumerate(lignes):
            if l.startswith(("#", "📊", "🔍", "📋")) or l.lower() in ignores:
                continue
            if est_lien_video(l) or l.lower().endswith(EXTENSIONS_OK):
                if idx_prem_vid is None:
                    idx_prem_vid = idx
                videos.append(l)
        idx_code_av = None
        if idx_prem_vid is not None:
            for j in range(idx_prem_vid - 1, -1, -1):
                if lignes[j]:
                    if not lignes[j].lower().startswith("http"):
                        idx_code_av = j
                    break
        nom, lien = "", ""
        limite = idx_prem_vid if idx_prem_vid is not None else len(lignes)
        for idx in range(limite):
            l = lignes[idx]
            if l.startswith(("#", "📊", "🔍", "📋")) or l.lower() in ignores:
                continue
            if idx == idx_code_av and (nom or (idx > 0 and lignes[idx - 1] == "")):
                continue
            if l.lower().startswith("http"):
                if not lien:
                    lien = l
            elif not nom:
                nom = l
        blocs.append({"nom": nom, "lien": lien, "videos": videos})
    return blocs


def verifier_et_vider_rafale(cur, a_surnom, page_code, nouveaux_artistes, res):
    """Vérifie que TOUT est cohérent et présent en BD avant de vider r {page}.txt."""
    chemin_raf = trouver_fichier_rafale(page_code)
    if not chemin_raf:
        return "absent", ""
    if os.path.getsize(chemin_raf) == 0:
        return "deja_vide", chemin_raf

    # 1. Vérifier qu'il n'y a eu aucune erreur pendant l'importation BD / déplacement
    raisons = []
    if res.get("status") != "ok":
        raisons.append("échec traitement page")
    if res.get("erreurs_table", 0) > 0:
        raisons.append(f"{res['erreurs_table']} erreur(s) de table_phrases")
    if res.get("erreurs_deplacement", 0) > 0:
        raisons.append(f"{res['erreurs_deplacement']} erreur(s) déplacement vidéo")
    if bloquer_vidage_si_avertissement == 1:
        if res.get("doublons_bloques", 0) > 0:
            raisons.append(f"{res['doublons_bloques']} doublon(s) bloqué(s)")
        if res.get("conflits_ecriture", 0) > 0:
            raisons.append(f"{res['conflits_ecriture']} conflit(s) d'écriture")
        if res.get("pages_differentes", 0) > 0:
            raisons.append(f"{res['pages_differentes']} page(s) différente(s)")

    if raisons:
        msg = ", ".join(raisons)
        print(f"🛡️ [RAFALE NON VIDÉE] {chemin_raf} conservé : {msg}")
        return "bloque", msg

    # 2. Index réel de bm.db après commit pour contrôle strict
    profils_bd, noms_bd, cles_vid_bd, fichiers_bd = set(), set(), set(), set()
    select_noms = "id, nom" + (", COALESCE(surnom, '')" if a_surnom else "") + ", COALESCE(lien_fb, '')"
    for row in cur.execute(f"SELECT {select_noms} FROM artistes").fetchall():
        aid, nom_r = row[0], row[1]
        surnom_r = row[2] if a_surnom else ""
        lien_r = row[3] if a_surnom else row[2]
        for val in (aid, nom_r, surnom_r):
            if val and str(val).strip():
                noms_bd.add(enlever_accents(str(val)).lower().strip())
                noms_bd.add(str(val).lower().strip())
        if lien_r:
            kp = cle_lien_profil(lien_r)
            if kp:
                profils_bd.add(kp)

    for cf, cl in cur.execute("SELECT COALESCE(fichier, ''), COALESCE(lien_contenu, '') FROM contenus").fetchall():
        if cf and cf.strip():
            fichiers_bd.add(os.path.basename(cf.strip()).lower())
        if cl and cl.strip():
            cles_vid_bd.add(cle_lien_contenu(cl.strip()))

    # 3. Vérifier que chaque entrée attendue depuis nouveaux_artistes est bien en BD
    manquants_import = []
    for art in nouveaux_artistes:
        nom_a = art["nom"].strip()
        fich_a = os.path.basename(art["fichier"].strip()).lower()
        lien_c = art.get("lien_contenu", "").strip()
        cle_c = cle_lien_contenu(lien_c) if lien_c else ""
        ok_vid = (cle_c and cle_c in cles_vid_bd) or (fich_a and fich_a in fichiers_bd)
        if not ok_vid:
            manquants_import.append(f"{nom_a} ({fich_a})")
    if manquants_import:
        msg = f"{len(manquants_import)} élément(s) absent(s) de bm.db après commit (ex: {manquants_import[0]})"
        print(f"🛡️ [RAFALE NON VIDÉE] {chemin_raf} conservé : {msg}")
        return "bloque", msg

    # 4. Vérifier que r {page}.txt ne contient pas d'artistes/vidéos non encore importés (ex: ajoutés après generer-liste.py)
    blocs_raf = analyser_blocs_rafale(chemin_raf)
    manquants_raf = []
    for b in blocs_raf:
        nom_b, lien_b, vids_b = b["nom"], b["lien"], b["videos"]
        if not vids_b:
            continue
        kp_b = cle_lien_profil(lien_b) if lien_b else None
        kn_b = enlever_accents(nom_b).lower().strip() if nom_b else ""
        id_b = nettoyer_id(nom_b) if nom_b else ""
        art_ok = bool(
            (kp_b and kp_b in profils_bd)
            or (kn_b and kn_b in noms_bd)
            or (id_b and id_b in noms_bd)
        )
        if not art_ok:
            manquants_raf.append(f"artiste absent BD : {nom_b or lien_b}")
            continue
        for v in vids_b:
            if est_lien_video(v):
                if cle_lien_contenu(v) not in cles_vid_bd:
                    manquants_raf.append(f"vidéo absente BD ({nom_b or lien_b}) : {v}")
            elif os.path.basename(v).lower() not in fichiers_bd:
                manquants_raf.append(f"média absent BD ({nom_b or lien_b}) : {v}")

    if manquants_raf:
        msg = f"{len(manquants_raf)} élément(s) de {chemin_raf} non encore en BD (ex: {sans_guillemets(manquants_raf[0])})"
        print(f"🛡️ [RAFALE NON VIDÉE] {chemin_raf} conservé : {msg}")
        return "bloque", msg

    # 5. Tout est cohérent -> backup optionnel puis vidage atomique de r {page}.txt
    try:
        if backup_rafale_avant_vidage == 1:
            os.makedirs(DOSSIER_BACKUP_RAFALES, exist_ok=True)
            horodatage = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            sous_bak = os.path.join(DOSSIER_BACKUP_RAFALES, horodatage)
            os.makedirs(sous_bak, exist_ok=True)
            shutil.copy2(chemin_raf, os.path.join(sous_bak, os.path.basename(chemin_raf)))

        tmp = chemin_raf + ".tmp"
        with open(tmp, "wb") as ft:
            ft.write(b"")
            ft.flush()
        os.replace(tmp, chemin_raf)
        nb_art_raf = sum(1 for b in blocs_raf if b["videos"])
        nb_vid_raf = sum(len(b["videos"]) for b in blocs_raf)
        print(f"🧹 [RAFALE VIDÉE] {chemin_raf} vidé avec succès (vérifié en BD : {nb_art_raf} artiste(s), {nb_vid_raf} vidéo(s)).")
        return "videe", chemin_raf
    except Exception as e_vid:
        msg = f"erreur vidage {chemin_raf} : {e_vid}"
        print(f"❌ [RAFALE NON VIDÉE] {msg}")
        return "erreur", msg


def traiter_ajout_page(conn, cur, cols, a_surnom, a_ecriture, liens_ct_bd, page_code, nouveaux_artistes, maj_sans_video):
    if not cur.execute("SELECT 1 FROM pages WHERE page_code = ?", (page_code,)).fetchone():
        print(f"❌ La page {page_code} n'existe pas dans la table pages. Lance d'abord ajouter-page.py.")
        return {
            "page": page_code,
            "status": "erreur",
            "nouveaux_retires": 0,
            "art_crees": 0,
            "vids_ajoutees": 0,
            "ph_ajoutees": 0,
            "ecr_ajoutees": 0,
            "vids_deplacees": 0,
            "deja_a_jour": 0,
            "doublons_bloques": 0,
            "erreurs_table": 1,
            "erreurs_deplacement": 0,
            "conflits_ecriture": 0,
            "pages_differentes": 0,
        }

    # 0. Avant d'ajouter les nouveaux tout frais, passe les anciens nouveaux (serieux=1, ancien=0) de CETTE page à serieux=0, ancien=0
    anciens_nouveaux_retires = []
    if reset_nouveaux_avant_ajout == 1 and nouveaux_artistes:
        a_des_tout_frais = False
        for art_check in nouveaux_artistes:
            nom_chk = art_check["nom"].strip()
            id_chk = nettoyer_id(nom_chk)
            if a_surnom:
                ex_chk = cur.execute(
                    "SELECT 1 FROM artistes WHERE LOWER(id) = ? OR LOWER(nom) = ? OR LOWER(surnom) = ? LIMIT 1",
                    (id_chk, nom_chk.lower(), nom_chk.lower()),
                ).fetchone()
            else:
                ex_chk = cur.execute(
                    "SELECT 1 FROM artistes WHERE LOWER(id) = ? OR LOWER(nom) = ? LIMIT 1",
                    (id_chk, nom_chk.lower()),
                ).fetchone()
            if not ex_chk:
                a_des_tout_frais = True
                break

        if a_des_tout_frais:
            cibles_reset = cur.execute(
                "SELECT id, nom FROM artistes WHERE page_code = ? AND serieux = 1 AND ancien = 0 ORDER BY rowid ASC",
                (page_code,),
            ).fetchall()
            if cibles_reset:
                cur.execute(
                    "UPDATE artistes SET serieux = 0, ancien = 0 WHERE page_code = ? AND serieux = 1 AND ancien = 0",
                    (page_code,),
                )
                anciens_nouveaux_retires = [f"{nom_r} ({id_r})" for id_r, nom_r in cibles_reset]
                print(f"🔄 {len(anciens_nouveaux_retires)} ancien(s) nouveau(x) (serieux=1, ancien=0) passés en pas sérieux sur {page_code} :")
                for ligne_r in anciens_nouveaux_retires:
                    print(f"   - {sans_guillemets(ligne_r)}")
                print()
            else:
                print(f"ℹ️ Aucun ancien nouveau (serieux=1, ancien=0) à retirer sur {page_code}.\n")
        else:
            print(f"ℹ️ Aucun nouvel artiste inédit dans cette liste : les nouveaux actifs (serieux=1, ancien=0) de {page_code} ne sont pas modifiés.\n")

    avertissements_page = []
    avertissements_conflit_ecriture = []
    ecritures_ajoutees_existants = []
    doublons_liens_bloques = []
    erreurs_table_phrases = 0
    artistes_stats = {}
    artistes_crees_session = set()
    pv_pp_coches_session = {}
    deplacements_a_faire = []

    for art in nouveaux_artistes:
        nom = art["nom"].strip()
        ecriture = art.get("ecriture", "0").strip() or "0"
        lien_fb = art.get("lien_fb", "").strip()
        fichier = art["fichier"].strip()
        fichier_source_phrases = art.get("fichier_source_phrases", "").strip()
        lien_contenu = art.get("lien_contenu", "").strip()
        plus_de_videos = int(art.get("plus_de_videos", 0) or 0)
        plus_de_photos = int(art.get("plus_de_photos", 0) or 0)
        nom_fichier = os.path.basename(fichier)
        artiste_id_base = nettoyer_id(nom)

        champs_select = (
            "id, page_code, COALESCE(lien_fb, ''), "
            + ("COALESCE(ecriture, '0')" if a_ecriture else "'0'")
            + ", COALESCE(plus_de_videos, 0), COALESCE(plus_de_photos, 0)"
        )

        if a_surnom:
            existant = cur.execute(f"""
                SELECT {champs_select} FROM artistes
                WHERE LOWER(id) = ? OR LOWER(nom) = ? OR LOWER(surnom) = ?
                ORDER BY (page_code = ?) DESC, rowid ASC
                LIMIT 1
            """, (artiste_id_base, nom.lower(), nom.lower(), page_code)).fetchone()
        else:
            existant = cur.execute(f"""
                SELECT {champs_select} FROM artistes
                WHERE LOWER(id) = ? OR LOWER(nom) = ?
                ORDER BY (page_code = ?) DESC, rowid ASC
                LIMIT 1
            """, (artiste_id_base, nom.lower(), page_code)).fetchone()

        ecriture_modifiee_ce_tour = False
        pv_pp_modifies_ce_tour = []
        pv_bd = 0
        pp_bd = 0

        if existant:
            artiste_id = existant[0]
            page_effective = existant[1]
            lien_fb_bd = existant[2].strip()
            ecriture_bd = existant[3].strip() if a_ecriture else "0"
            pv_bd = int(existant[4] or 0)
            pp_bd = int(existant[5] or 0)
            est_nouvel_artiste = (artiste_id in artistes_crees_session)

            if page_effective != page_code and not est_nouvel_artiste:
                avertissements_page.append(f"{nom} est sur {page_effective} (pas {page_code}) : reste sur {page_effective}.")

            if a_ecriture and ecriture != "0":
                if ecriture_bd in ("0", ""):
                    cur.execute("UPDATE artistes SET ecriture = ? WHERE id = ?", (ecriture, artiste_id))
                    ecritures_ajoutees_existants.append(f"{nom} ({artiste_id}) : écriture enregistrée -> {ecriture}")
                    ecriture_modifiee_ce_tour = True
                elif ecriture_bd.lower() != ecriture.lower():
                    avertissements_conflit_ecriture.append(
                        f"{nom} ({artiste_id}) a déjà {ecriture_bd} en BD vs {ecriture} dans le fichier -> non écrasé !"
                    )

            if lien_fb and not lien_fb_bd:
                cur.execute("UPDATE artistes SET lien_fb = ? WHERE id = ?", (lien_fb, artiste_id))
        else:
            artiste_id = artiste_id_base
            page_effective = page_code
            est_nouvel_artiste = True
            artistes_crees_session.add(artiste_id)
            pv_bd = plus_de_videos
            pp_bd = plus_de_photos

            insert_cols = ["id", "page_code", "nom", "lien_fb", "serieux", "ancien", "plus_de_videos", "plus_de_photos"]
            insert_vals = [artiste_id, page_code, nom, lien_fb, 1, 0, plus_de_videos, plus_de_photos]
            if a_surnom:
                insert_cols.append("surnom")
                insert_vals.append(nom)
            if a_ecriture:
                insert_cols.append("ecriture")
                insert_vals.append(ecriture)

            placeholders = ", ".join("?" for _ in insert_cols)
            cur.execute(
                f"INSERT INTO artistes ({', '.join(insert_cols)}) VALUES ({placeholders})",
                insert_vals,
            )

            if plus_de_videos == 1 or plus_de_photos == 1:
                pv_pp_coches_session[artiste_id] = {
                    "nom": nom,
                    "pv": (plus_de_videos == 1),
                    "pp": (plus_de_photos == 1),
                }

        table_phrases = get_table_phrases_page(cur, page_effective)
        if not cur.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table_phrases,)).fetchone():
            print(f"❌ La table {table_phrases} (pour {page_effective}) n'existe pas dans bm.db -> vidéo {nom_fichier} ignorée.")
            erreurs_table_phrases += 1
            continue

        cle_l = cle_lien_contenu(lien_contenu) if lien_contenu else ""
        video_par_lien = liens_ct_bd.get(cle_l) if cle_l else None

        doublon_autre_nom = False
        if video_par_lien:
            cid_l, art_id_l, fichier_l, lien_l = video_par_lien
            if art_id_l != artiste_id:
                doublons_liens_bloques.append(
                    f"{nom} ({nom_fichier}) : ce lien vidéo appartient déjà à {art_id_l} ({os.path.basename(fichier_l)}) -> ignoré !"
                )
                continue
            video_deja = (cid_l, lien_l)
            if os.path.basename(fichier_l).lower() != nom_fichier.lower():
                doublon_autre_nom = True
                doublons_liens_bloques.append(
                    f"{nom} ({nom_fichier}) : déjà en BD sous {os.path.basename(fichier_l)} -> doublon évité (non déplacé)."
                )
        else:
            video_deja = cur.execute("""
                SELECT id, COALESCE(lien_contenu, '') FROM contenus
                WHERE artiste_id = ? AND LOWER(fichier) = LOWER(?)
            """, (artiste_id, fichier)).fetchone()

        lien_mis_a_jour = False
        if video_deja:
            contenu_id, lien_bd = video_deja
            nouvelle_video = False
            if lien_contenu and not lien_bd.strip():
                cur.execute("UPDATE contenus SET lien_contenu = ? WHERE id = ?", (lien_contenu, contenu_id))
                lien_mis_a_jour = True
                liens_ct_bd[cle_l] = (contenu_id, artiste_id, fichier, lien_contenu)
        else:
            nb_ct = cur.execute("SELECT COUNT(*) FROM contenus WHERE artiste_id = ?", (artiste_id,)).fetchone()[0]
            n = nb_ct + 1
            while cur.execute("SELECT 1 FROM contenus WHERE id = ?", (f"{artiste_id}-ct{n}",)).fetchone():
                n += 1
            contenu_id = f"{artiste_id}-ct{n}"

            cur.execute("""
                INSERT INTO contenus (id, artiste_id, fichier, nb_fois_publie, lien_contenu)
                VALUES (?, ?, ?, 0, ?)
            """, (contenu_id, artiste_id, fichier, lien_contenu))
            nouvelle_video = True
            if cle_l:
                liens_ct_bd[cle_l] = (contenu_id, artiste_id, fichier, lien_contenu)

        if fichier_source_phrases and not doublon_autre_nom:
            deplacements_a_faire.append((nom_fichier, fichier_source_phrases, fichier))

        if existant and not est_nouvel_artiste:
            if plus_de_videos == 1 and pv_bd != 1:
                cur.execute("UPDATE artistes SET plus_de_videos = 1 WHERE id = ?", (artiste_id,))
                pv_bd = 1
                pv_pp_modifies_ce_tour.append("pv=1")
                info_c = pv_pp_coches_session.setdefault(artiste_id, {"nom": nom, "pv": False, "pp": False})
                info_c["pv"] = True
            elif "plus_de_videos" in art and plus_de_videos == 0 and pv_bd == 1 and nouvelle_video:
                cur.execute("UPDATE artistes SET plus_de_videos = 0 WHERE id = ?", (artiste_id,))
                pv_bd = 0
                pv_pp_modifies_ce_tour.append("pv=0")

            if plus_de_photos == 1 and pp_bd != 1:
                cur.execute("UPDATE artistes SET plus_de_photos = 1 WHERE id = ?", (artiste_id,))
                pp_bd = 1
                pv_pp_modifies_ce_tour.append("pp=1")
                info_c = pv_pp_coches_session.setdefault(artiste_id, {"nom": nom, "pv": False, "pp": False})
                info_c["pp"] = True

        liste_phrases = art.get("phrases") or ([art["phrase"]] if art.get("phrase") else [])
        nb_ph_existantes = cur.execute(
            f'SELECT COUNT(*) FROM "{table_phrases}" WHERE id LIKE ?',
            (f"{contenu_id}-ph%",),
        ).fetchone()[0]

        ajoutees_ph = 0
        for texte_ph in liste_phrases:
            ph_deja = cur.execute(
                f'SELECT 1 FROM "{table_phrases}" WHERE id LIKE ? AND texte = ?',
                (f"{contenu_id}-ph%", texte_ph),
            ).fetchone()

            if ph_deja:
                continue

            n = nb_ph_existantes + 1
            while cur.execute(f'SELECT 1 FROM "{table_phrases}" WHERE id = ?', (f"{contenu_id}-ph{n}",)).fetchone():
                n += 1
            phrase_id = f"{contenu_id}-ph{n}"
            nb_ph_existantes += 1

            cur.execute(
                f'INSERT INTO "{table_phrases}" (id, texte, nb_fois_utilisee) VALUES (?, ?, 0)',
                (phrase_id, texte_ph),
            )
            ajoutees_ph += 1

        total_contenus_art = cur.execute("SELECT COUNT(*) FROM contenus WHERE artiste_id = ?", (artiste_id,)).fetchone()[0]

        if artiste_id not in artistes_stats:
            artistes_stats[artiste_id] = {
                "nom": nom,
                "id": artiste_id,
                "page": page_effective,
                "table_phrases": table_phrases,
                "est_nouvel_artiste": est_nouvel_artiste,
                "total_contenus_bd": total_contenus_art,
                "ecriture_ajoutee": ecriture if ecriture_modifiee_ce_tour else None,
                "plus_de_videos": pv_bd,
                "plus_de_photos": pp_bd,
                "pv_pp_modifies": list(pv_pp_modifies_ce_tour),
                "videos_ajoutees": [],
                "videos_maj": [],
                "videos_deja": [],
                "phrases_ajoutees": 0,
            }

        stat = artistes_stats[artiste_id]
        stat["total_contenus_bd"] = total_contenus_art
        stat["phrases_ajoutees"] += ajoutees_ph
        stat["plus_de_videos"] = pv_bd
        stat["plus_de_photos"] = pp_bd
        for tag in pv_pp_modifies_ce_tour:
            if tag not in stat["pv_pp_modifies"]:
                stat["pv_pp_modifies"].append(tag)
        if ecriture_modifiee_ce_tour:
            stat["ecriture_ajoutee"] = ecriture

        if nouvelle_video:
            stat["videos_ajoutees"].append(nom_fichier)
        elif ajoutees_ph > 0 or lien_mis_a_jour:
            stat["videos_maj"].append(nom_fichier)
        else:
            stat["videos_deja"].append(nom_fichier)

    for maj in maj_sans_video:
        art_id_maj = maj["artiste_id"]
        nom_maj = maj["nom"]
        pv_dem = int(maj.get("plus_de_videos", 0) or 0)
        pp_dem = int(maj.get("plus_de_photos", 0) or 0)

        row = cur.execute(
            "SELECT id, page_code, COALESCE(plus_de_videos, 0), COALESCE(plus_de_photos, 0) FROM artistes WHERE id = ?",
            (art_id_maj,)
        ).fetchone()
        if not row:
            continue

        artiste_id, page_effective, pv_bd, pp_bd = row
        pv_bd = int(pv_bd or 0)
        pp_bd = int(pp_bd or 0)
        modifs = []

        if pv_dem == 1 and pv_bd != 1:
            cur.execute("UPDATE artistes SET plus_de_videos = 1 WHERE id = ?", (artiste_id,))
            pv_bd = 1
            modifs.append("pv=1")
            info_c = pv_pp_coches_session.setdefault(artiste_id, {"nom": nom_maj, "pv": False, "pp": False})
            info_c["pv"] = True

        if pp_dem == 1 and pp_bd != 1:
            cur.execute("UPDATE artistes SET plus_de_photos = 1 WHERE id = ?", (artiste_id,))
            pp_bd = 1
            modifs.append("pp=1")
            info_c = pv_pp_coches_session.setdefault(artiste_id, {"nom": nom_maj, "pv": False, "pp": False})
            info_c["pp"] = True

        if modifs and artiste_id not in artistes_stats:
            table_phrases = get_table_phrases_page(cur, page_effective)
            total_contenus_art = cur.execute("SELECT COUNT(*) FROM contenus WHERE artiste_id = ?", (artiste_id,)).fetchone()[0]
            artistes_stats[artiste_id] = {
                "nom": nom_maj,
                "id": artiste_id,
                "page": page_effective,
                "table_phrases": table_phrases,
                "est_nouvel_artiste": False,
                "total_contenus_bd": total_contenus_art,
                "ecriture_ajoutee": None,
                "plus_de_videos": pv_bd,
                "plus_de_photos": pp_bd,
                "pv_pp_modifies": modifs,
                "videos_ajoutees": [],
                "videos_maj": [],
                "videos_deja": [],
                "phrases_ajoutees": 0,
            }

    conn.commit()

    # Déplacement des vidéos de phrases vers nouveaux une fois enregistrées en BD
    videos_deplacees = []
    videos_deja_dans_nouveaux = []
    erreurs_deplacement = []
    vus_src = set()

    for nom_f, src, dst in deplacements_a_faire:
        cle_src = os.path.abspath(src).lower()
        if cle_src in vus_src:
            continue
        vus_src.add(cle_src)

        if not os.path.isfile(src):
            continue

        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.abspath(src).lower() == os.path.abspath(dst).lower():
            continue

        if os.path.isfile(dst):
            videos_deja_dans_nouveaux.append(f"{nom_f} (déjà présent dans nouveaux, original gardé dans phrases)")
            continue

        try:
            shutil.move(src, dst)
            videos_deplacees.append(f"{nom_f} -> déplacée vers nouveaux")
        except Exception as e_mv:
            erreurs_deplacement.append(f"{nom_f} : échec déplacement ({src} -> {dst}) : {e_mv}")

    # Classement & affichage
    nouveaux_artistes_ajoutes = []
    artistes_recharges = []
    videos_completees_seules = []
    deja_a_jour = []
    par_page = {}

    for art_id, s in artistes_stats.items():
        nb_v_add = len(s["videos_ajoutees"])
        nb_ph_add = s["phrases_ajoutees"]
        nb_v_maj = len(s["videos_maj"])
        page_info = f"[{s['page']} -> {s['table_phrases']}]"
        tag_ecr = f" | ✍️ écriture ajoutée : {s['ecriture_ajoutee']}" if s["ecriture_ajoutee"] else ""

        tags_pvpp = []
        if s["plus_de_videos"] == 1:
            tags_pvpp.append("pv=1")
        if s["plus_de_photos"] == 1:
            tags_pvpp.append("pp=1")
        tag_pvpp = f" [{', '.join(tags_pvpp)}]" if tags_pvpp else ""

        if nb_v_add > 0:
            par_page[s["page"]] = par_page.get(s["page"], 0) + nb_v_add

        if s.get("est_nouvel_artiste"):
            nouveaux_artistes_ajoutes.append(
                f"{s['nom']} ({art_id}) {page_info}{tag_pvpp} : artiste ajouté + {nb_v_add} vidéo(s) ajoutée(s) + {nb_ph_add} phrase(s) | Total BD: {s['total_contenus_bd']}"
            )
        elif nb_v_add > 0:
            artistes_recharges.append(
                f"{s['nom']} ({art_id}) {page_info}{tag_pvpp} : +{nb_v_add} nouvelle(s) vidéo(s) ajoutée(s) + {nb_ph_add} phrase(s){tag_ecr} | Total BD: {s['total_contenus_bd']}"
            )
        elif nb_v_maj > 0 or s.get("ecriture_ajoutee") or s.get("pv_pp_modifies"):
            videos_completees_seules.append(
                f"{s['nom']} ({art_id}) {page_info}{tag_pvpp} : {nb_v_maj} vidéo(s) complétée(s) (+{nb_ph_add} phrase(s)){tag_ecr} | Total BD: {s['total_contenus_bd']}"
            )
        else:
            deja_a_jour.append(
                f"{s['nom']} ({art_id}) {page_info}{tag_pvpp} ({len(s['videos_deja'])} vidéo(s)) | Total BD: {s['total_contenus_bd']}"
            )

    liste_plus_videos = []
    liste_plus_photos = []
    liste_plus_photos_videos = []
    for art_id, info_c in sorted(pv_pp_coches_session.items(), key=lambda x: x[1]["nom"].lower()):
        if info_c["pv"] and info_c["pp"]:
            liste_plus_photos_videos.append(f"{info_c['nom']} ({art_id})")
        elif info_c["pv"]:
            liste_plus_videos.append(f"{info_c['nom']} ({art_id})")
        elif info_c["pp"]:
            liste_plus_photos.append(f"{info_c['nom']} ({art_id})")

    if avertissements_page:
        print(f"⚠️ PAGES DIFFÉRENTES ({len(set(avertissements_page))}) :")
        for a in sorted(set(avertissements_page)):
            print(f"   - {sans_guillemets(a)}")
        print()

    if avertissements_conflit_ecriture:
        print(f"🚨 CONFLITS D'ÉCRITURE NON ÉCRASÉS ({len(set(avertissements_conflit_ecriture))}) :")
        for c in sorted(set(avertissements_conflit_ecriture)):
            print(f"   - {sans_guillemets(c)}")
        print()

    if doublons_liens_bloques:
        print(f"🔗 DOUBLONS DE LIEN VIDÉO BLOQUÉS ({len(doublons_liens_bloques)}) :")
        for d in doublons_liens_bloques:
            print(f"   - {sans_guillemets(d)}")
        print()

    if ecritures_ajoutees_existants:
        print(f"✍️ ÉCRITURES AJOUTÉES AUX ARTISTES EXISTANTS ({len(ecritures_ajoutees_existants)}) :")
        for e in ecritures_ajoutees_existants:
            print(f"   + {sans_guillemets(e)}")
        print()

    if nouveaux_artistes_ajoutes:
        print(f"🆕 NOUVEAUX ARTISTES AJOUTÉS EN BD ({len(nouveaux_artistes_ajoutes)}) :")
        for l in nouveaux_artistes_ajoutes:
            print(f"   + {sans_guillemets(l)}")
        print()

    if artistes_recharges:
        print(f"🎬 ARTISTES EXISTANTS RECHARGÉS ({len(artistes_recharges)}) :")
        for l in artistes_recharges:
            print(f"   + {sans_guillemets(l)}")
        print()

    if videos_completees_seules:
        print(f"➕ COMPLÉTÉES (PHRASES / LIEN / ÉCRITURE) ({len(videos_completees_seules)}) :")
        for l in videos_completees_seules:
            print(f"   + {sans_guillemets(l)}")
        print()

    if liste_plus_videos:
        print(f"Artiste(s) qui n'a plus de videos ({len(liste_plus_videos)}) :")
        for l in liste_plus_videos:
            print(f"   - {sans_guillemets(l)}")
        print()

    if liste_plus_photos:
        print(f"Artiste(s) qui n'a plus de photos ({len(liste_plus_photos)}) :")
        for l in liste_plus_photos:
            print(f"   - {sans_guillemets(l)}")
        print()

    if liste_plus_photos_videos:
        print(f"Artiste(s) qui n'a plus de photos, plus de videos (pp pv) ({len(liste_plus_photos_videos)}) :")
        for l in liste_plus_photos_videos:
            print(f"   - {sans_guillemets(l)}")
        print()

    if videos_deplacees:
        print(f"📦 VIDÉOS DÉPLACÉES DE phrases VERS nouveaux ({len(videos_deplacees)}) :")
        for l in videos_deplacees:
            print(f"   + {sans_guillemets(l)}")
        print()

    if videos_deja_dans_nouveaux:
        print(f"⚠️ VIDÉOS DÉJÀ PRÉSENTES DANS nouveaux ({len(videos_deja_dans_nouveaux)}) :")
        for l in videos_deja_dans_nouveaux:
            print(f"   - {sans_guillemets(l)}")
        print()

    if erreurs_deplacement:
        print(f"❌ ERREURS DE DÉPLACEMENT ({len(erreurs_deplacement)}) :")
        for l in erreurs_deplacement:
            print(f"   - {sans_guillemets(l)}")
        print()

    if deja_a_jour:
        print(f"⏭️ DÉJÀ ENREGISTRÉS EN BD (AUCUNE MODIF) ({len(deja_a_jour)}) :")
        for l in deja_a_jour:
            print(f"   - {sans_guillemets(l)}")
        print()

    total_art_crees = len(nouveaux_artistes_ajoutes)
    total_vids_ajoutees = sum(len(s["videos_ajoutees"]) for s in artistes_stats.values())
    total_ph_ajoutees = sum(s["phrases_ajoutees"] for s in artistes_stats.values())
    nb_retires = len(anciens_nouveaux_retires)
    a_modifs_pvpp = bool(liste_plus_videos or liste_plus_photos or liste_plus_photos_videos)

    if total_vids_ajoutees > 0 or total_ph_ajoutees > 0 or ecritures_ajoutees_existants or a_modifs_pvpp or videos_deplacees or nb_retires > 0:
        details_pages = ", ".join(f"{nb} dans {p}" for p, nb in sorted(par_page.items())) if par_page else ""
        page_msg = f" ({details_pages})" if details_pages else ""
        info_ret = f" | {nb_retires} ancien(s) nouveau(x) passés à serieux=0" if nb_retires else ""
        info_ecr = f" | {len(ecritures_ajoutees_existants)} écriture(s) complétée(s)" if ecritures_ajoutees_existants else ""
        info_dep = f" | {len(videos_deplacees)} vidéo(s) déplacée(s)" if videos_deplacees else ""
        print(
            f"🎉 BILAN [{page_code}] : {total_art_crees} nouvel artiste créé | "
            f"{total_vids_ajoutees} vidéo(s) ajoutée(s) | "
            f"{total_ph_ajoutees} phrase(s) enregistrée(s){info_ret}{info_ecr}{info_dep}{page_msg} !"
        )
    else:
        print(f"🎉 BILAN [{page_code}] : 0 modification (les {len(deja_a_jour)} artistes étaient déjà 100% à jour dans la BD).")

    res = {
        "page": page_code,
        "status": "ok",
        "nouveaux_retires": nb_retires,
        "art_crees": total_art_crees,
        "vids_ajoutees": total_vids_ajoutees,
        "ph_ajoutees": total_ph_ajoutees,
        "ecr_ajoutees": len(ecritures_ajoutees_existants),
        "vids_deplacees": len(videos_deplacees),
        "deja_a_jour": len(deja_a_jour),
        "doublons_bloques": len(doublons_liens_bloques),
        "erreurs_table": erreurs_table_phrases,
        "erreurs_deplacement": len(erreurs_deplacement),
        "conflits_ecriture": len(set(avertissements_conflit_ecriture)),
        "pages_differentes": len(set(avertissements_page)),
        "rafale_statut": "non_demande",
        "rafale_detail": "",
    }

    if vider_rafale_apres_ajout == 1:
        st_raf, det_raf = verifier_et_vider_rafale(cur, a_surnom, page_code, nouveaux_artistes, res)
        res["rafale_statut"] = st_raf
        res["rafale_detail"] = det_raf

    return res


# ===================== INITIALISATION =====================
conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
a_surnom = "surnom" in cols
a_ecriture = "ecriture" in cols

if "plus_de_videos" not in cols:
    cur.execute("ALTER TABLE artistes ADD COLUMN plus_de_videos INTEGER DEFAULT 0")
    conn.commit()
    print("🧱 Colonne plus_de_videos ajoutée à la table artistes.\n")
if "plus_de_photos" not in cols:
    cur.execute("ALTER TABLE artistes ADD COLUMN plus_de_photos INTEGER DEFAULT 0")
    conn.commit()
    print("🧱 Colonne plus_de_photos ajoutée à la table artistes.\n")

cols_contenus = [c[1] for c in cur.execute("PRAGMA table_info(contenus)").fetchall()]
if "lien_contenu" not in cols_contenus:
    cur.execute("ALTER TABLE contenus ADD COLUMN lien_contenu TEXT DEFAULT ''")
    conn.commit()
    print("🧱 Colonne lien_contenu ajoutée à la table contenus.\n")

liens_ct_bd = {}
for cid, art_id_ct, cfichier, clien in cur.execute(
    "SELECT id, artiste_id, COALESCE(fichier, ''), COALESCE(lien_contenu, '') FROM contenus"
).fetchall():
    if clien and clien.strip():
        liens_ct_bd[cle_lien_contenu(clien)] = (cid, art_id_ct, cfichier, clien)

# ===================== EXÉCUTION =====================
if multi_pages == 1:
    pages_actives = lire_pages_actives(FICHIER_PAGES_PARALLELE)
    if pages_actives is None:
        conn.close()
        raise SystemExit(f"❌ Fichier introuvable : {FICHIER_PAGES_PARALLELE}")
    if not pages_actives:
        conn.close()
        raise SystemExit(f"ℹ️ Aucune page activée (= 1) dans {FICHIER_PAGES_PARALLELE}.")

    print(f"🚀 MODE MULTI-PAGES — {len(pages_actives)} page(s) : {', '.join(pages_actives)}\n")
    bilans = []

    for idx_pg, pg in enumerate(pages_actives, start=1):
        chemin = os.path.join(DOSSIER_SORTIES, f"{pg}{SUFFIXE_SORTIE}")
        if not os.path.isfile(chemin) or os.path.getsize(chemin) == 0:
            print(f"⏭️ [{idx_pg}/{len(pages_actives)}] {pg} : {chemin} absent ou vide (ignoré).\n")
            bilans.append({"page": pg, "status": "skip", "fichier": chemin})
            continue

        print("=" * 65)
        print(f"📄 [{idx_pg}/{len(pages_actives)}] Page : {pg} | Fichier : {chemin}\n")
        try:
            pg_lue, nouveaux_art, maj_sv = charger_liste_depuis_fichier(chemin)
        except Exception as e_load:
            print(f"❌ Erreur lecture '{chemin}' : {e_load} (rafale NON vidée).\n")
            bilans.append({"page": pg, "status": "erreur", "rafale_statut": "bloque", "rafale_detail": str(e_load)})
            continue

        page_eff = pg_lue or pg
        try:
            res = traiter_ajout_page(
                conn, cur, cols, a_surnom, a_ecriture, liens_ct_bd,
                page_eff, nouveaux_art, maj_sv
            )
        except Exception as e_tr:
            try:
                conn.rollback()
            except Exception:
                pass
            print(f"❌ Erreur SQL/traitement sur {page_eff} : {e_tr} (rafale NON vidée).\n")
            res = {"page": page_eff, "status": "erreur", "rafale_statut": "bloque", "rafale_detail": str(e_tr)}
        bilans.append(res)
        print()

    conn.close()

    tot_ret = sum(b.get("nouveaux_retires", 0) for b in bilans if b["status"] == "ok")
    tot_art = sum(b.get("art_crees", 0) for b in bilans if b["status"] == "ok")
    tot_v = sum(b.get("vids_ajoutees", 0) for b in bilans if b["status"] == "ok")
    tot_ph = sum(b.get("ph_ajoutees", 0) for b in bilans if b["status"] == "ok")
    tot_ecr = sum(b.get("ecr_ajoutees", 0) for b in bilans if b["status"] == "ok")
    tot_dep = sum(b.get("vids_deplacees", 0) for b in bilans if b["status"] == "ok")
    tot_doub = sum(b.get("doublons_bloques", 0) for b in bilans if b["status"] == "ok")
    tot_raf_videes = sum(1 for b in bilans if b.get("rafale_statut") == "videe")
    tot_raf_bloquees = sum(1 for b in bilans if b.get("rafale_statut") in ("bloque", "erreur"))

    print("=" * 65)
    print(f"📊 BILAN FINAL MULTI-PAGES ({len(pages_actives)} page(s)) :\n")
    for b in bilans:
        if b["status"] == "skip":
            print(f"  - {b['page']:<6} : ⏭️ {b['fichier']} absent/vide (ignoré)")
        elif b["status"] == "erreur":
            print(f"  - {b['page']:<6} : ❌ erreur (rafale non vidée)")
        else:
            tag_raf = ""
            if b.get("rafale_statut") == "videe":
                tag_raf = f" | 🧹 {b['rafale_detail']} vidé"
            elif b.get("rafale_statut") in ("bloque", "erreur"):
                tag_raf = f" | 🛡️ rafale NON vidée ({b['rafale_detail']})"
            print(
                f"  - {b['page']:<6} : {b['nouveaux_retires']} retiré(s) | +{b['art_crees']} nouvel artiste | "
                f"+{b['vids_ajoutees']} vidéo(s) | +{b['ph_ajoutees']} phrase(s) | "
                f"{b['deja_a_jour']} déjà à jour{tag_raf}"
            )
    print("-" * 65)
    info_raf = ""
    if vider_rafale_apres_ajout == 1:
        info_raf = f" | {tot_raf_videes} rafale(s) vidée(s)" + (f" | ⚠️ {tot_raf_bloquees} bloquée(s)" if tot_raf_bloquees else "")
    print(
        f"🏁 TOTAL : {tot_ret} ancien(s) nouveau(x) retiré(s) | {tot_art} nouvel(s) artiste(s) | "
        f"{tot_v} vidéo(s) ajoutée(s) | {tot_ph} phrase(s) | {tot_ecr} écriture(s) | "
        f"{tot_dep} déplacée(s) | {tot_doub} doublon(s) bloqué(s){info_raf}"
    )

else:
    if not os.path.isfile(FICHIER_CLASSIQUE):
        conn.close()
        raise SystemExit(f"❌ Fichier introuvable : {FICHIER_CLASSIQUE}")
    page_eff, nouveaux_art, maj_sv = charger_liste_depuis_fichier(FICHIER_CLASSIQUE)
    traiter_ajout_page(
        conn, cur, cols, a_surnom, a_ecriture, liens_ct_bd,
        page_eff, nouveaux_art, maj_sv
    )
    conn.close()