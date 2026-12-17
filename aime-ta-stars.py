import os
import time
import random
import sqlite3
import threading
import requests
from datetime import datetime, timedelta

# Enregistrement de l'historique dans histo.db
try:
    from histo import enregistrer_aime_ta_star
except ImportError:
    enregistrer_aime_ta_star = None

DB_PATH = "bm.db"
VERSION = "v27.0"
PAGE_CODE = "bmfr"           # Code de la page cible quand mode_parallele = 0 (ex: "bm", "bmfr", "bmcg"...)
PAUSE_ENTRE_POSTS = 15       # Pause de sécurité entre deux posts Aime ta star

# Mode parallèle (publie en même temps sur toutes les pages à '= 1' dans liste-pages-mode-parallele.txt)
mode_parallele = 1           # 1 = mode parallèle activé | 0 = page unique PAGE_CODE
FICHIER_PAGES_PARALLELE = "liste-pages-mode-parallele.txt"

# Règles pour les pages listées dans robot-publier-pages-lente.txt
FICHIER_PAGES_LENTES = "robot-publier-pages-lente.txt"
pause_lente_min = 5          # pause longue minimum (en minutes)
pause_lente_max = 10         # pause longue maximum (en minutes)
attendre_page_lente = 0      # 0 = pas le temps d'attendre (libère la console) | 1 = attend la fin de la pause puis publie
# ==============================================================

if attendre_page_lente not in (0, 1):
    raise SystemExit("❌ 'attendre_page_lente' doit valoir 0 ou 1.")
if mode_parallele not in (0, 1):
    raise SystemExit("❌ 'mode_parallele' doit valoir 0 ou 1.")

db_lock = threading.Lock()
print_lock = threading.Lock()


def log_msg(msg, prefixe=""):
    with print_lock:
        if prefixe:
            for ligne in str(msg).splitlines() or [""]:
                print(f"[{prefixe}] {ligne}" if ligne else "")
        else:
            print(msg)


def charger_pages_lentes(chemin):
    if not os.path.isfile(chemin):
        return set()
    pages = set()
    with open(chemin, "r", encoding="utf-8-sig") as f:
        for ligne in f:
            ligne = ligne.split("#", 1)[0].strip()
            if not ligne:
                continue
            for morceau in ligne.split(","):
                code = morceau.strip().lower()
                if code:
                    pages.add(code)
    return pages


def charger_pages_paralleles(chemin, cur):
    toutes_pages = [r[0] for r in cur.execute("SELECT page_code FROM pages ORDER BY rowid ASC").fetchall()]
    if not os.path.isfile(chemin):
        lignes = ["# Mets '= 1' pour publier en parallèle sur la page, '= 0' pour ignorer\n"]
        for pc in toutes_pages:
            lignes.append(f"{pc} = 0")
        with open(chemin, "w", encoding="utf-8") as f:
            f.write("\n".join(lignes) + "\n")
        print(f"📝 '{chemin}' créé avec tes pages (= 0). Mets '= 1' sur celles à lancer en parallèle.")
        return []

    pages_actives = []
    with open(chemin, "r", encoding="utf-8-sig") as f:
        for num_ligne, raw in enumerate(f, start=1):
            ligne = raw.split("#", 1)[0].strip()
            if not ligne:
                continue
            if "=" not in ligne:
                print(f"⚠️ Ligne ignorée dans '{chemin}' (#{num_ligne}) : '{ligne}' (format attendu : page = 1 ou 0)")
                continue
            gauche, droite = ligne.split("=", 1)
            code = gauche.strip().lower()
            val = droite.strip()
            if val not in ("0", "1"):
                print(f"⚠️ Valeur invalide dans '{chemin}' (#{num_ligne}) : '{ligne}' (mets 1 ou 0)")
                continue
            if val == "1" and code and code not in pages_actives:
                pages_actives.append(code)
    return pages_actives


def lire_pause_jusqua(val):
    if not val or not str(val).strip():
        return None
    txt = str(val).strip()
    for fmt in ("%d-%m-%Y à %H:%M:%S", "%d-%m-%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(txt, fmt)
        except ValueError:
            continue
    return None


def enregistrer_pause_bd(cur, conn, page_code, secondes):
    dt_fin = datetime.now() + timedelta(seconds=secondes)
    with db_lock:
        cur.execute(
            "UPDATE pages SET pause_jusqua = ? WHERE page_code = ?",
            (dt_fin.strftime("%d-%m-%Y à %H:%M:%S"), page_code)
        )
        conn.commit()
    return dt_fin


def effacer_pause_bd(cur, conn, page_code):
    with db_lock:
        cur.execute("UPDATE pages SET pause_jusqua = '' WHERE page_code = ?", (page_code,))
        conn.commit()


def check_response(response, etape):
    try:
        result = response.json()
    except ValueError:
        raise Exception(f"{etape} : réponse non JSON : {response.text[:500]}")
    if not response.ok or "error" in result:
        raise Exception(f"{etape} : {result}")
    return result


def publier_multi_photos(session, page_id, token, liste_photos, legende):
    """
    1. Upload chaque photo avec published='false' pour obtenir son ID.
    2. Publie le post unique contenant toutes les photos attachées + la légende.
    """
    attached_media = []
    url_photos = f"https://graph.facebook.com/{VERSION}/{page_id}/photos"

    for i, chemin in enumerate(liste_photos, start=1):
        with open(chemin, "rb") as img:
            res = session.post(
                url_photos,
                data={"published": "false", "access_token": token},
                files={"source": img},
                timeout=120
            )
        data = check_response(res, f"UPLOAD PHOTO {i}")
        media_id = data["id"]
        attached_media.append((f"attached_media[{i-1}]", f'{{"media_fbid":"{media_id}"}}'))

    url_feed = f"https://graph.facebook.com/{VERSION}/{page_id}/feed"
    payload = [
        ("message", legende),
        ("access_token", token)
    ] + attached_media

    res_feed = session.post(url_feed, data=payload, timeout=120)
    data_feed = check_response(res_feed, "PUBLICATION CARROUSEL")
    return data_feed.get("id")


def calculer_tailles_groupes(n, max_taille=10, min_taille=5):
    """
    Calcule les tailles exactes de chaque post :
    - 29 -> [10, 10, 9]
    - 22 -> [10, 7, 5]
    """
    if n <= max_taille:
        return [n]
    nb_blocs = (n + max_taille - 1) // max_taille
    reste = n % max_taille
    if 0 < reste < min_taille and nb_blocs >= 2:
        tailles = [max_taille] * (nb_blocs - 2)
        deux_derniers_total = n - sum(tailles)
        tailles.append(deux_derniers_total - min_taille)
        tailles.append(min_taille)
        return tailles
    return [min(max_taille, n - i) for i in range(0, n, max_taille)]


def construire_groupes_hommes_puis_femmes(hommes, femmes):
    """
    Place les hommes en premier, et regroupe toutes les femmes dans les derniers posts.
    Ex (22 artistes =) :
    - 2 femmes -> [10H] | [7H] | [3H + 2F]
    - 7 femmes -> [10H] | [5H + 2F] | [5F]
    """
    total = len(hommes) + len(femmes)
    tailles = calculer_tailles_groupes(total, max_taille=10, min_taille=5)

    ordre_global = list(hommes) + list(femmes)

    groupes = []
    index = 0
    for t in tailles:
        groupes.append(ordre_global[index:index + t])
        index += t
    return groupes


def traiter_page_stars(page_code, aujourdhui, pages_lentes, est_parallele, resultats):
    pref = page_code if est_parallele else ""
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    session = requests.Session()

    publies_session = 0
    nb_artistes_total = 0
    nb_posts_prevus = 0
    statut = "OK"

    try:
        page = cur.execute("SELECT * FROM pages WHERE LOWER(page_code) = LOWER(?)", (page_code,)).fetchone()
        if not page:
            log_msg(f"❌ Page '{page_code}' introuvable dans la table 'pages'.", pref)
            statut = "introuvable"
            return

        page_code = page["page_code"]
        pref = page_code if est_parallele else ""
        page_id = page["page_id"]
        token = page["access_token"]
        if not token or token.startswith("COLLE_") or len(token) < 50:
            log_msg(f"⚠️ Token invalide pour {page['nom_page']}.", pref)
            statut = "token_invalide"
            return

        est_page_lente = page_code.lower() in pages_lentes

        # Vérifie la pause forcée en BD avant de publier Aime ta star
        dt_pause = lire_pause_jusqua(page["pause_jusqua"])
        if dt_pause and dt_pause > datetime.now():
            reste_sec = int((dt_pause - datetime.now()).total_seconds()) + 1
            mins, secs = divmod(reste_sec, 60)
            if attendre_page_lente == 0:
                log_msg(
                    f"🛑 Page '{page_code}' en PAUSE FORCÉE jusqu'à {dt_pause.strftime('%H:%M:%S')} "
                    f"(encore {mins}m {secs:02d}s). Console libérée !",
                    pref
                )
                statut = f"en_pause (jusqu'à {dt_pause.strftime('%H:%M:%S')})"
                return
            else:
                log_msg(
                    f"⏳ Page '{page_code}' en pause forcée jusqu'à {dt_pause.strftime('%H:%M:%S')} "
                    f"— attente automatique de {mins}m {secs:02d}s...",
                    pref
                )
                time.sleep(reste_sec)
                effacer_pause_bd(cur, conn, page_code)
        elif dt_pause:
            effacer_pause_bd(cur, conn, page_code)

        # 1. Récupérer les anciens fidèles (serieux = 1 et ancien = 1) dans un ordre varié
        artistes = cur.execute("""
            SELECT * FROM artistes
            WHERE page_code = ? AND serieux = 1 AND ancien = 1
            ORDER BY RANDOM()
        """, (page_code,)).fetchall()

        hommes = []
        femmes = []

        for art in artistes:
            photos = cur.execute("""
                SELECT * FROM photos_stars
                WHERE artiste_id = ?
            """, (art["id"],)).fetchall()

            photos_valides = [p for p in photos if p["fichier"] and os.path.isfile(p["fichier"])]

            if photos_valides:
                derniere_photo = str(art["derniere_photo_id"] or "")

                # 🚫 Exclut formellement la photo d'hier si l'artiste en a au moins 2 valides
                if derniere_photo and len(photos_valides) > 1:
                    autres = [p for p in photos_valides if str(p["id"]) != derniere_photo]
                    if autres:
                        photos_valides = autres

                # 🎲 Sélection très aléatoire parmi les photos les moins utilisées restantes
                min_use = min(p["nb_fois_utilisee"] for p in photos_valides)
                candidats = [p for p in photos_valides if p["nb_fois_utilisee"] == min_use]
                photo = random.choice(candidats)

                item = {
                    "artiste_id": art["id"],
                    "artiste_nom": art["nom"],
                    "photo_id": photo["id"],
                    "fichier": photo["fichier"],
                    "femme": art["femme"] or 0
                }
                if item["femme"] == 1:
                    femmes.append(item)
                else:
                    hommes.append(item)

        nb_artistes_total = len(hommes) + len(femmes)
        if nb_artistes_total < 2:
            log_msg(f"⚠️ Pas assez de photos dans 'photos_stars' ({nb_artistes_total} trouvée(s)).", pref)
            statut = "pas_assez_photos"
            return

        # 2. Construire les groupes (hommes d'abord, femmes regroupées à la fin)
        groupes = construire_groupes_hommes_puis_femmes(hommes, femmes)
        nb_posts_prevus = len(groupes)
        tailles = [len(g) for g in groupes]
        log_msg(f"🏆 {nb_artistes_total} artistes ({len(hommes)}H, {len(femmes)}F) -> {nb_posts_prevus} post(s) {tailles} sur {page['nom_page']} !", pref)

        bloque_368 = False

        for idx, groupe in enumerate(groupes, start=1):
            # Mettre les femmes en premier dans le post (photos 1, 2... + noms en haut de la légende)
            groupe = sorted(groupe, key=lambda item: item["femme"], reverse=True)

            tags = [f"@{item['artiste_nom']}" for item in groupe]
            lignes_tags = [
                " 🎶 ".join(tags[i:i + 5]) + " 🎶"
                for i in range(0, len(tags), 5)
            ]
            legende = "Aime ta star ❤️❤️❤️\n\n" + "\n".join(lignes_tags)

            fichiers = [item["fichier"] for item in groupe]
            nb_f = sum(1 for item in groupe if item["femme"] == 1)
            nb_h = len(groupe) - nb_f
            log_msg(f"\n🚀 [{idx}/{len(groupes)}] Publication Aime ta star ({nb_h}H, {nb_f}F)...\n{legende}", pref)

            try:
                post_id = publier_multi_photos(session, page_id, token, fichiers, legende)

                with db_lock:
                    for item in groupe:
                        cur.execute(
                            "UPDATE photos_stars SET nb_fois_utilisee = nb_fois_utilisee + 1 WHERE id = ?",
                            (item["photo_id"],)
                        )
                        cur.execute(
                            "UPDATE artistes SET derniere_photo_id = ? WHERE id = ?",
                            (str(item["photo_id"]), item["artiste_id"])
                        )
                    conn.commit()

                    if enregistrer_aime_ta_star:
                        participants = [(it["artiste_id"], it["artiste_nom"]) for it in groupe]
                        enregistrer_aime_ta_star(page_code, aujourdhui, 1, participants)

                publies_session += 1
                log_msg(f"✅ SUCCÈS ! Post Aime ta star publié (ID : {post_id})", pref)
                if idx < len(groupes):
                    log_msg(f"⏳ Pause de {PAUSE_ENTRE_POSTS}s avant le groupe suivant...", pref)
                    time.sleep(PAUSE_ENTRE_POSTS)

            except Exception as e:
                log_msg(f"❌ Erreur sur le groupe {idx} : {e}", pref)
                if "'code': 368" in str(e) or "1390008" in str(e):
                    if est_page_lente:
                        dt_fin = enregistrer_pause_bd(cur, conn, page_code, pause_lente_max * 60)
                        log_msg(f"🔒 Pause forcée enregistrée en BD jusqu'à {dt_fin.strftime('%H:%M:%S')}.", pref)
                    log_msg("🛑 Limite temporaire Facebook (code 368). Arrêt sur cette page.", pref)
                    bloque_368 = True
                    statut = "bloque_368"
                    break

        if est_page_lente and publies_session > 0 and not bloque_368:
            attente_sec = random.randint(pause_lente_min * 60, pause_lente_max * 60)
            dt_fin = enregistrer_pause_bd(cur, conn, page_code, attente_sec)
            mins, secs = divmod(attente_sec, 60)
            log_msg(
                f"\n🔒 Pause de fin enregistrée en BD pour '{page_code}' : "
                f"{mins}m {secs:02d}s (bloqué jusqu'à {dt_fin.strftime('%H:%M:%S')}) — console libérée !",
                pref
            )

    finally:
        session.close()
        conn.close()
        with db_lock:
            resultats[page_code] = {
                "publies": publies_session,
                "prevus": nb_posts_prevus,
                "artistes": nb_artistes_total,
                "statut": statut,
            }


def lancer_aime_ta_star():
    maintenant = datetime.now()
    aujourdhui = maintenant.strftime("%d-%m-%Y")
    pages_lentes = charger_pages_lentes(FICHIER_PAGES_LENTES)

    conn_init = sqlite3.connect(DB_PATH, timeout=30)
    cur_init = conn_init.cursor()

    # Ajoute la colonne derniere_photo_id dans artistes si elle n'existe pas encore
    cols_artistes = [c[1] for c in cur_init.execute("PRAGMA table_info(artistes)").fetchall()]
    if "derniere_photo_id" not in cols_artistes:
        cur_init.execute("ALTER TABLE artistes ADD COLUMN derniere_photo_id TEXT DEFAULT ''")
        conn_init.commit()

    # Ajoute la colonne pause_jusqua dans pages si elle n'existe pas encore
    cols_pages = [c[1] for c in cur_init.execute("PRAGMA table_info(pages)").fetchall()]
    if "pause_jusqua" not in cols_pages:
        cur_init.execute("ALTER TABLE pages ADD COLUMN pause_jusqua TEXT DEFAULT ''")
        conn_init.commit()

    if mode_parallele == 1:
        pages_cibles = charger_pages_paralleles(FICHIER_PAGES_PARALLELE, cur_init)
        conn_init.close()

        if not pages_cibles:
            print(f"⚠️ Aucune page avec '= 1' dans '{FICHIER_PAGES_PARALLELE}'.")
            return

        print(f"⚡ MODE PARALLÈLE AIME TA STAR ACTIVÉ -> Pages lancées ensemble : {', '.join(pages_cibles)}")
        resultats = {}
        threads = []

        for pc in pages_cibles:
            t = threading.Thread(
                target=traiter_page_stars,
                args=(pc, aujourdhui, pages_lentes, True, resultats),
                name=f"stars-{pc}",
            )
            threads.append(t)
            t.start()
            time.sleep(0.2)

        for t in threads:
            t.join()

        print("\n=== 📊 BILAN AIME TA STAR (MODE PARALLÈLE) ===")
        for pc in pages_cibles:
            info = resultats.get(pc)
            if not info:
                for k, v in resultats.items():
                    if k.lower() == pc.lower():
                        info = v
                        break
            if info:
                print(
                    f"  - {pc} : {info['publies']}/{info['prevus']} post(s) publié(s) | "
                    f"{info['artistes']} artiste(s) | statut : {info['statut']}"
                )
        print(f"\n🏁 Cycle Aime ta star parallèle terminé sur {', '.join(pages_cibles)} !")
        return

    conn_init.close()
    resultats = {}
    traiter_page_stars(PAGE_CODE, aujourdhui, pages_lentes, False, resultats)
    print(f"\n🏁 Cycle Aime ta star terminé sur {PAGE_CODE} !")


if __name__ == "__main__":
    lancer_aime_ta_star()