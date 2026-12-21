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
PAGE_CODE = "bmfr"                 # Code de la page cible quand mode_parallele = 0 (ex: "bm", "bmfr", "bmcg"...)
PAUSE_ENTRE_POSTS = 15             # Pause de sécurité entre deux posts Aime ta star
VERIFIER_DATE_AUJOURDHUI = 1       # 1 = 1 seule fois par jour et par page | 0 = autorise à republier le même jour

# Sélection des pages (les pages à '= 1' dans liste-pages-mode-parallele.txt)
mode_parallele = 1                 # 1 = utilise liste-pages-mode-parallele.txt | 0 = page unique PAGE_CODE
page_par_page = 1                  # 1 = finit une page avant la suivante (saute si en pause, puis y revient) | 0 = tout en même temps (threads)
FICHIER_PAGES_PARALLELE = "liste-pages-mode-parallele.txt"

# Règles pour les pages listées dans robot-publier-pages-lente.txt
FICHIER_PAGES_LENTES = "robot-publier-pages-lente.txt"
pause_lente_min = 5                # pause longue minimum (en minutes)
pause_lente_max = 10               # pause longue maximum (en minutes)
attendre_page_lente = 1            # 0 = pas le temps d'attendre (libère la console) | 1 = attend la fin de la pause puis publie
# ==============================================================

if attendre_page_lente not in (0, 1):
    raise SystemExit("❌ 'attendre_page_lente' doit valoir 0 ou 1.")
if mode_parallele not in (0, 1):
    raise SystemExit("❌ 'mode_parallele' doit valoir 0 ou 1.")
if page_par_page not in (0, 1):
    raise SystemExit("❌ 'page_par_page' doit valoir 0 ou 1.")
if VERIFIER_DATE_AUJOURDHUI not in (0, 1):
    raise SystemExit("❌ 'VERIFIER_DATE_AUJOURDHUI' doit valoir 0 ou 1.")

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
        lignes = ["# Mets '= 1' pour publier sur la page, '= 0' pour ignorer\n"]
        for pc in toutes_pages:
            lignes.append(f"{pc} = 0")
        with open(chemin, "w", encoding="utf-8") as f:
            f.write("\n".join(lignes) + "\n")
        print(f"📝 '{chemin}' créé avec tes pages (= 0). Mets '= 1' sur celles à publier.")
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


def traiter_page_stars(
    page_code,
    aujourdhui,
    pages_lentes,
    est_parallele,
    resultats,
    sauter_si_pause=False,
    est_reprise=False,
    etiquette_position="",
):
    pref = page_code if est_parallele else ""
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    session = requests.Session()

    publies_session = 0
    nb_artistes_total = 0
    nb_posts_prevus = 0
    statut = "OK"
    a_reprendre = False
    pause_fin = None
    cle_resultat = page_code.lower()

    try:
        page = cur.execute("SELECT * FROM pages WHERE LOWER(page_code) = LOWER(?)", (page_code,)).fetchone()
        if not page:
            log_msg(f"❌ Page '{page_code}' introuvable dans la table 'pages'.", pref)
            statut = "introuvable"
            return {"page_code": page_code, "a_reprendre": False, "pause_fin": None}

        page_code = page["page_code"]
        cle_resultat = page_code.lower()
        pref = page_code if est_parallele else ""
        page_id = page["page_id"]
        token = page["access_token"]
        est_page_lente = page_code.lower() in pages_lentes

        tag_lente = " 🐢 [PAGE LENTE]" if est_page_lente else ""
        tag_reprise = "🔁 REPRISE " if est_reprise else "🏆 "
        tag_pos = f"[{etiquette_position}] " if etiquette_position else ""
        log_msg(
            f"\n========================================================================\n"
            f"{tag_reprise}{tag_pos}PAGE : {page['nom_page']} ({page_code}) — AIME TA STAR{tag_lente}\n"
            f"========================================================================",
            pref
        )

        if not token or token.startswith("COLLE_") or len(token) < 50:
            log_msg(f"⚠️ Token invalide pour {page['nom_page']}.", pref)
            statut = "token_invalide"
            return {"page_code": page_code, "a_reprendre": False, "pause_fin": None}

        # Vérifie si Aime ta star a déjà été publié aujourd'hui sur cette page
        dernier_stars = (
            (page["date_du_post_aime_ta_star"] or "").strip()
            if "date_du_post_aime_ta_star" in page.keys()
            else ""
        )
        if VERIFIER_DATE_AUJOURDHUI == 1 and dernier_stars == aujourdhui:
            log_msg(f"✅ Aime ta star déjà publié aujourd'hui ({aujourdhui}) sur '{page_code}' — ignorée !", pref)
            statut = "deja_publie_aujourdhui"
            return {"page_code": page_code, "a_reprendre": False, "pause_fin": None}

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
        dt_pause = lire_pause_jusqua(page["pause_jusqua"])

        if nb_artistes_total < 2:
            if dt_pause and dt_pause <= datetime.now():
                effacer_pause_bd(cur, conn, page_code)
            log_msg(f"⚠️ Pas assez de photos dans 'photos_stars' ({nb_artistes_total} trouvée(s)).", pref)
            statut = "pas_assez_photos"
            return {"page_code": page_code, "a_reprendre": False, "pause_fin": None}

        # 2. Construire les groupes (hommes d'abord, femmes regroupées à la fin)
        groupes = construire_groupes_hommes_puis_femmes(hommes, femmes)
        nb_posts_prevus = len(groupes)
        tailles = [len(g) for g in groupes]

        # Vérifie la pause forcée en BD avant de publier Aime ta star
        if dt_pause and dt_pause > datetime.now():
            reste_sec = int((dt_pause - datetime.now()).total_seconds()) + 1
            mins, secs = divmod(reste_sec, 60)
            if sauter_si_pause:
                log_msg(
                    f"⏭️ Page '{page_code}' en PAUSE jusqu'à {dt_pause.strftime('%H:%M:%S')} "
                    f"(encore {mins}m {secs:02d}s) — on saute d'abord pour faire les autres pages !",
                    pref
                )
                statut = f"en_pause (jusqu'à {dt_pause.strftime('%H:%M:%S')})"
                a_reprendre = True
                pause_fin = dt_pause
                return {"page_code": page_code, "a_reprendre": True, "pause_fin": dt_pause}
            elif attendre_page_lente == 0:
                log_msg(
                    f"🛑 Page '{page_code}' en PAUSE FORCÉE jusqu'à {dt_pause.strftime('%H:%M:%S')} "
                    f"(encore {mins}m {secs:02d}s). Console libérée !",
                    pref
                )
                statut = f"en_pause (jusqu'à {dt_pause.strftime('%H:%M:%S')})"
                return {"page_code": page_code, "a_reprendre": False, "pause_fin": dt_pause}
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
                        try:
                            enregistrer_aime_ta_star(page_code, aujourdhui, 1, participants)
                        except Exception as e_histo:
                            log_msg(f"⚠️ Post publié, mais erreur histo.db (groupe {idx}) : {e_histo}", pref)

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

        if publies_session == nb_posts_prevus and not bloque_368:
            with db_lock:
                cur.execute(
                    "UPDATE pages SET date_du_post_aime_ta_star = ? WHERE page_code = ?",
                    (aujourdhui, page_code)
                )
                conn.commit()
            log_msg(f"📅 '{page_code}' marquée faite en Aime ta star pour le {aujourdhui}.", pref)
        elif publies_session > 0 and not bloque_368:
            log_msg(
                f"⚠️ Publication partielle ({publies_session}/{nb_posts_prevus}) — date du {aujourdhui} non verrouillée.",
                pref
            )

        if est_page_lente and publies_session > 0 and not bloque_368:
            attente_sec = random.randint(pause_lente_min * 60, pause_lente_max * 60)
            dt_fin = enregistrer_pause_bd(cur, conn, page_code, attente_sec)
            mins, secs = divmod(attente_sec, 60)
            log_msg(
                f"\n🔒 Pause de fin enregistrée en BD pour '{page_code}' : "
                f"{mins}m {secs:02d}s (bloqué jusqu'à {dt_fin.strftime('%H:%M:%S')}).",
                pref
            )

    finally:
        session.close()
        conn.close()
        with db_lock:
            resultats[cle_resultat] = {
                "page_code": page_code,
                "publies": publies_session,
                "prevus": nb_posts_prevus,
                "artistes": nb_artistes_total,
                "statut": statut,
            }

    return {
        "page_code": page_code,
        "a_reprendre": a_reprendre,
        "pause_fin": pause_fin,
    }


def afficher_bilan_stars(titre, pages_cibles, resultats):
    print(f"\n=== 📊 {titre} ===")
    for pc in pages_cibles:
        info = resultats.get(pc.lower())
        if info:
            print(
                f"  - {info['page_code']} : {info['publies']}/{info['prevus']} post(s) publié(s) | "
                f"{info['artistes']} artiste(s) | statut : {info['statut']}"
            )


def executer_page_par_page_stars(pages_cibles, aujourdhui, pages_lentes):
    print(f"📋 MODE PAGE PAR PAGE AIME TA STAR ACTIVÉ -> Ordre : {', '.join(pages_cibles)}")
    file_attente = list(pages_cibles)
    pauses_en_cours = {}  # cle lowercase -> datetime fin de pause
    resultats = {}
    premier_passage = True

    while file_attente:
        a_reprendre_tour = []
        nb_tour = len(file_attente)

        for idx, pc in enumerate(file_attente, start=1):
            etiquette = f"{idx}/{nb_tour}" if nb_tour > 1 else ""
            res = traiter_page_stars(
                pc,
                aujourdhui,
                pages_lentes,
                est_parallele=False,
                resultats=resultats,
                sauter_si_pause=True,
                est_reprise=(not premier_passage),
                etiquette_position=etiquette,
            )
            cle = pc.lower()
            if res["a_reprendre"]:
                a_reprendre_tour.append(pc)
                if res["pause_fin"]:
                    pauses_en_cours[cle] = res["pause_fin"]
            else:
                pauses_en_cours.pop(cle, None)

        premier_passage = False
        file_attente = a_reprendre_tour

        if not file_attente:
            break

        # S'il y a au moins une page dont la pause est déjà finie, on la reprend tout de suite
        maintenant_loop = datetime.now()
        pretes = [
            pc for pc in file_attente
            if pauses_en_cours.get(pc.lower()) is None or pauses_en_cours[pc.lower()] <= maintenant_loop
        ]
        if pretes:
            file_attente = pretes + [pc for pc in file_attente if pc not in pretes]
            continue

        # Toutes les pages restantes sont encore en pause
        if attendre_page_lente == 0:
            print(
                f"\n🛑 Pages encore en pause ({', '.join(file_attente)}) et attendre_page_lente = 0 "
                f"— console libérée !"
            )
            break

        pc_bientot = min(file_attente, key=lambda p: pauses_en_cours[p.lower()])
        dt_fin = pauses_en_cours[pc_bientot.lower()]
        reste_sec = max(1, int((dt_fin - datetime.now()).total_seconds()) + 1)
        mins, secs = divmod(reste_sec, 60)
        autres = [p for p in file_attente if p != pc_bientot]
        info_autres = f" (restent aussi en pause : {', '.join(autres)})" if autres else ""

        print(
            f"\n⏳ Toutes les autres pages sont traitées !\n"
            f"   Attente de {mins}m {secs:02d}s pour reprendre '{pc_bientot}' "
            f"(fin de pause à {dt_fin.strftime('%H:%M:%S')}){info_autres}..."
        )
        time.sleep(reste_sec)
        file_attente = [pc_bientot] + autres

    afficher_bilan_stars("BILAN AIME TA STAR (PAGE PAR PAGE)", pages_cibles, resultats)
    print(f"\n🏁 Cycle Aime ta star page par page terminé sur {', '.join(pages_cibles)} !")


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

    # Ajoute les colonnes pause_jusqua et date_du_post_aime_ta_star dans pages si elles n'existent pas encore
    cols_pages = [c[1] for c in cur_init.execute("PRAGMA table_info(pages)").fetchall()]
    modif_pages = False
    if "pause_jusqua" not in cols_pages:
        cur_init.execute("ALTER TABLE pages ADD COLUMN pause_jusqua TEXT DEFAULT ''")
        modif_pages = True
    if "date_du_post_aime_ta_star" not in cols_pages:
        cur_init.execute("ALTER TABLE pages ADD COLUMN date_du_post_aime_ta_star TEXT DEFAULT ''")
        modif_pages = True
    if modif_pages:
        conn_init.commit()

    if mode_parallele == 1:
        pages_cibles = charger_pages_paralleles(FICHIER_PAGES_PARALLELE, cur_init)
        conn_init.close()

        if not pages_cibles:
            print(f"⚠️ Aucune page avec '= 1' dans '{FICHIER_PAGES_PARALLELE}'.")
            return

        if page_par_page == 1:
            executer_page_par_page_stars(pages_cibles, aujourdhui, pages_lentes)
            return

        # Ancien mode tout en même temps (threads) quand page_par_page = 0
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

        afficher_bilan_stars("BILAN AIME TA STAR (MODE PARALLÈLE)", pages_cibles, resultats)
        print(f"\n🏁 Cycle Aime ta star parallèle terminé sur {', '.join(pages_cibles)} !")
        return

    conn_init.close()
    resultats = {}
    traiter_page_stars(PAGE_CODE, aujourdhui, pages_lentes, False, resultats)
    print(f"\n🏁 Cycle Aime ta star terminé sur {PAGE_CODE} !")


if __name__ == "__main__":
    lancer_aime_ta_star()