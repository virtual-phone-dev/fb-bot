import os
import time
import random
import sqlite3
import threading
import requests
from datetime import datetime, timedelta
from histo import enregistrer_publication

# ======================= CONFIG MUSIQUE =======================
# 0 = Nouveaux uniquement (ancien = 0, hors revenus), limités à 30 par jour
# 1 = Anciens uniquement  (ancien = 1)
# 2 = Tout le monde       (anciens, puis revenus, puis nouveaux limités à 30)
# 3 = Revenus uniquement  (ancien = 0 et revenu = 1), sans limite
ancien = 1
PAGE_A_PUBLIER = "bmga"            # None = toutes les pages (utilisé quand mode_parallele = 0)
mode_parallele = 1                 # 1 = utilise liste-pages-mode-parallele.txt | 0 = mode PAGE_A_PUBLIER
attendre_page_lente = 1            # 1 = attend la fin de pause pour finir les pages sautées | 0 = libère la console sans attendre

DB_PATH = "bm.db"
VERSION = "v27.0"
RAFALE_NOUVEAUX = 30               # nombre maximum de nouveaux publiés par jour
VERIFIER_CRENEAU_06H_14H = False   # Mets True pour bloquer en dehors de 06h00 - 14h00

# Fichier des pages actives (les pages à '= 1')
FICHIER_PAGES_PARALLELE = "liste-pages-mode-parallele.txt"

# Pause aléatoire entre chaque artiste (en secondes)
PAUSE_ENTRE_POSTS_MIN = 7
PAUSE_ENTRE_POSTS_MAX = 15

# Règles pour les pages listées dans robot-publier-pages-lente.txt
FICHIER_PAGES_LENTES = "robot-publier-pages-lente.txt"
nombre_posts_lente = 10            # nombre de posts avant pause longue (tu pourras mettre 5 ou 7)
pause_lente_min = 5                # pause longue minimum (en minutes, ex: 10)
pause_lente_max = 10               # pause longue maximum (en minutes, ex: 20)
page_par_page = 1                  # 1 = finit une page avant la suivante (saute si en pause, puis y revient) | 0 = tout en même temps (threads)

# ==============================================================

if ancien not in (0, 1, 2, 3):
    raise SystemExit(f"❌ Valeur invalide : ancien = {ancien} (mets 0, 1, 2 ou 3).")
if attendre_page_lente not in (0, 1):
    raise SystemExit("❌ 'attendre_page_lente' doit valoir 0 ou 1.")
if mode_parallele not in (0, 1):
    raise SystemExit("❌ 'mode_parallele' doit valoir 0 ou 1.")
if page_par_page not in (0, 1):
    raise SystemExit("❌ 'page_par_page' doit valoir 0 ou 1.")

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


def publier_video(session, page_id, token, video_path, description):
    url = f"https://graph-video.facebook.com/{VERSION}/{page_id}/videos"
    file_size = os.path.getsize(video_path)

    # 1. START
    start_res = session.post(
        url,
        data={"upload_phase": "start", "file_size": file_size, "access_token": token},
        timeout=60
    )
    start_data = check_response(start_res, "START VIDEO")
    upload_session_id = start_data["upload_session_id"]
    video_id = start_data.get("video_id")
    start_offset = int(start_data["start_offset"])
    end_offset = int(start_data["end_offset"])

    # 2. TRANSFER
    with open(video_path, "rb") as video:
        while start_offset < end_offset:
            video.seek(start_offset)
            chunk = video.read(end_offset - start_offset)
            transfer_res = session.post(
                url,
                data={
                    "upload_phase": "transfer",
                    "upload_session_id": upload_session_id,
                    "start_offset": start_offset,
                    "access_token": token
                },
                files={"video_file_chunk": ("chunk.bin", chunk, "application/octet-stream")},
                timeout=600
            )
            transfer_data = check_response(transfer_res, "TRANSFER VIDEO")
            start_offset = int(transfer_data["start_offset"])
            end_offset = int(transfer_data["end_offset"])

    # 3. FINISH
    finish_res = session.post(
        url,
        data={
            "upload_phase": "finish",
            "upload_session_id": upload_session_id,
            "description": description,
            "published": "true",
            "access_token": token
        },
        timeout=120
    )
    check_response(finish_res, "FINISH VIDEO")
    return video_id


def publier_photo(session, page_id, token, image_path, description):
    url = f"https://graph.facebook.com/{VERSION}/{page_id}/photos"
    with open(image_path, "rb") as img:
        res = session.post(
            url,
            data={"caption": description, "published": "true", "access_token": token},
            files={"source": img},
            timeout=120
        )
    data = check_response(res, "PHOTO")
    return data.get("post_id") or data.get("id")


def choisir_contenu_et_phrase(cur, art_id, dernier_contenu_id, table_phrases):
    contenus = cur.execute("""
        SELECT * FROM contenus
        WHERE artiste_id = ?
    """, (art_id,)).fetchall()

    if not contenus:
        return None, None, ("aucun_contenu", None)

    valides = []
    fichier_manquant = None
    sans_phrase_id = None

    for ct in contenus:
        if not os.path.isfile(ct["fichier"]):
            fichier_manquant = ct["fichier"]
            continue
        phrases = cur.execute(f"""
            SELECT * FROM "{table_phrases}"
            WHERE id LIKE ?
            ORDER BY nb_fois_utilisee ASC
        """, (f"{ct['id']}-ph%",)).fetchall()
        if not phrases:
            sans_phrase_id = ct["id"]
            continue
        valides.append((ct, phrases))

    if not valides:
        if fichier_manquant:
            return None, None, ("fichier_introuvable", fichier_manquant)
        return None, None, ("aucune_phrase", sans_phrase_id)

    # Ne reprend JAMAIS la même vidéo que la dernière fois s'il y en a au moins une autre
    if dernier_contenu_id and len(valides) > 1:
        autres = [x for x in valides if x[0]["id"] != dernier_contenu_id]
        if autres:
            valides = autres

    # Prend aléatoirement une des vidéos les moins publiées
    min_pub = min(x[0]["nb_fois_publie"] for x in valides)
    candidats_ct = [x for x in valides if x[0]["nb_fois_publie"] == min_pub]
    ct_choisi, phrases_ct = random.choice(candidats_ct)

    # Prend aléatoirement une des phrases les moins utilisées de cette vidéo
    min_ph = min(p["nb_fois_utilisee"] for p in phrases_ct)
    candidats_ph = [p for p in phrases_ct if p["nb_fois_utilisee"] == min_ph]
    ph_choisie = random.choice(candidats_ph)

    return ct_choisi, ph_choisie, None


def libelle_mode(mode_ancien):
    if mode_ancien == 0:
        return "NOUVEAUX"
    if mode_ancien == 1:
        return "ANCIENS"
    if mode_ancien == 2:
        return "TOUS"
    return "REVENUS"


def traiter_page(
    page_code,
    aujourdhui,
    pages_lentes,
    est_parallele,
    resultats,
    sauter_si_pause=False,
    est_reprise=False,
    etiquette_position="",
    quitter_sur_368=None,
):
    if quitter_sur_368 is None:
        quitter_sur_368 = not est_parallele

    pref = page_code if est_parallele else ""
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    session = requests.Session()

    publies_session = 0
    fait = 0
    total = 0
    statut = "OK"
    a_reprendre = False
    pause_fin = None
    cle_resultat = page_code.lower()

    try:
        page = cur.execute("SELECT * FROM pages WHERE LOWER(page_code) = LOWER(?)", (page_code,)).fetchone()
        if not page:
            log_msg(f"⚠️ Page '{page_code}' introuvable dans la table 'pages'.", pref)
            statut = "introuvable"
            return {"page_code": page_code, "publies_tour": 0, "a_reprendre": False, "pause_fin": None}

        page_code = page["page_code"]
        cle_resultat = page_code.lower()
        pref = page_code if est_parallele else ""
        page_id = page["page_id"]
        token = page["access_token"]
        table_phrases = (
            page["table_phrases"].strip()
            if "table_phrases" in page.keys() and page["table_phrases"]
            else "phrases"
        )
        est_page_lente = page_code.lower() in pages_lentes

        tag_lente = " 🐢 [PAGE LENTE]" if est_page_lente else ""
        tag_reprise = "🔁 REPRISE " if est_reprise else "📄 "
        tag_pos = f"[{etiquette_position}] " if etiquette_position else ""
        log_msg(
            f"\n========================================================================\n"
            f"{tag_reprise}{tag_pos}PAGE : {page['nom_page']} ({page_code}) — {libelle_mode(ancien)} [table: {table_phrases}]{tag_lente}\n"
            f"========================================================================",
            pref
        )

        if not cur.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table_phrases,)).fetchone():
            log_msg(f"⚠️ Table de phrases '{table_phrases}' introuvable pour '{page_code}' — page ignorée.", pref)
            statut = "table_absente"
            return {"page_code": page_code, "publies_tour": 0, "a_reprendre": False, "pause_fin": None}

        if est_page_lente:
            log_msg(
                f"⚙️ Règles page lente : {nombre_posts_lente} posts max par salve, "
                f"puis pause forcée en BD de {pause_lente_min} à {pause_lente_max} min.",
                pref
            )

        if not token or token.startswith("COLLE_") or len(token) < 50:
            log_msg(f"⚠️ Token invalide ou manquant pour {page['nom_page']} — page ignorée.", pref)
            statut = "token_invalide"
            return {"page_code": page_code, "publies_tour": 0, "a_reprendre": False, "pause_fin": None}

        # Récupération de la liste d'artistes AVANT d'attendre une éventuelle pause
        # (évite d'attendre inutilement si la page n'a plus rien à publier aujourd'hui)
        if ancien == 0:
            filtre_mode = "AND ancien = 0 AND COALESCE(revenu, 0) = 0"
        elif ancien == 1:
            filtre_mode = "AND ancien = 1"
        elif ancien == 2:
            filtre_mode = ""
        elif ancien == 3:
            filtre_mode = "AND ancien = 0 AND revenu = 1"

        fait = cur.execute(
            f"SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = 1 {filtre_mode} AND mois = ?",
            (page_code, aujourdhui)
        ).fetchone()[0]

        artistes = cur.execute(f"""
            SELECT * FROM artistes
            WHERE page_code = ?
              AND serieux = 1
              {filtre_mode}
              AND (mois IS NULL OR mois != ?)
            ORDER BY ancien DESC, rowid ASC
        """, (page_code, aujourdhui)).fetchall()

        fideles_a_publier = [a for a in artistes if a["ancien"] == 1]
        revenus_a_publier = [a for a in artistes if a["ancien"] != 1 and a["revenu"] == 1]
        nouveaux_dispo = [a for a in artistes if a["ancien"] != 1 and not a["revenu"]]

        nouveaux_deja = cur.execute(
            "SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = 1 AND ancien = 0 AND COALESCE(revenu, 0) = 0 AND mois = ?",
            (page_code, aujourdhui)
        ).fetchone()[0]
        reste = max(0, RAFALE_NOUVEAUX - nouveaux_deja)

        if len(nouveaux_dispo) > reste:
            log_msg(f"{len(nouveaux_dispo)} nouveaux disponibles, limités à {reste} aujourd'hui (rafale de {RAFALE_NOUVEAUX}).", pref)

        artistes = fideles_a_publier + revenus_a_publier + nouveaux_dispo[:reste]

        total = fait + len(artistes)
        log_msg(f"📊 Progression ({libelle_mode(ancien)}, ancien={ancien}) : [{fait}/{total}]", pref)

        dt_pause = lire_pause_jusqua(page["pause_jusqua"])

        if not artistes:
            if dt_pause and dt_pause <= datetime.now():
                effacer_pause_bd(cur, conn, page_code)
            log_msg(f"✅ Rien à publier sur cette page aujourd'hui ({aujourdhui}).", pref)
            statut = "rien_a_publier"
            return {"page_code": page_code, "publies_tour": 0, "a_reprendre": False, "pause_fin": None}

        # Vérifie la pause forcée en BD avant de publier sur cette page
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
                return {"page_code": page_code, "publies_tour": 0, "a_reprendre": True, "pause_fin": dt_pause}
            elif attendre_page_lente == 0:
                log_msg(
                    f"🛑 Page '{page_code}' en PAUSE FORCÉE jusqu'à {dt_pause.strftime('%H:%M:%S')} "
                    f"(encore {mins}m {secs:02d}s). Console libérée !",
                    pref
                )
                statut = f"en_pause (jusqu'à {dt_pause.strftime('%H:%M:%S')})"
                return {"page_code": page_code, "publies_tour": 0, "a_reprendre": False, "pause_fin": dt_pause}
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

        publies_salve = 0

        for idx, art in enumerate(artistes):
            art_id = art["id"]
            art_nom = art["nom"]
            dernier_ct = art["dernier_contenu_id"] or ""

            contenu, phrase, err = choisir_contenu_et_phrase(cur, art_id, dernier_ct, table_phrases)
            if err:
                type_err, info = err
                if type_err == "aucun_contenu":
                    log_msg(f"⚠️ {art_nom} ({art_id}) : aucun contenu trouvé.", pref)
                elif type_err == "fichier_introuvable":
                    log_msg(f"❌ Fichier introuvable : {info}", pref)
                else:
                    log_msg(f"⚠️ {art_nom} ({info}) : aucune phrase trouvée dans '{table_phrases}'.", pref)
                continue

            fichier = contenu["fichier"]

            # Pause longue dès que la salve de nombre_posts_lente posts est atteinte
            if est_page_lente and publies_salve >= nombre_posts_lente:
                attente_sec = random.randint(pause_lente_min * 60, pause_lente_max * 60)
                dt_fin = enregistrer_pause_bd(cur, conn, page_code, attente_sec)
                mins, secs = divmod(attente_sec, 60)
                if sauter_si_pause:
                    log_msg(
                        f"\n☕ Salve de {publies_salve} posts terminée sur '{page_code}'. "
                        f"Pause enregistrée en BD : {mins}m {secs:02d}s (jusqu'à {dt_fin.strftime('%H:%M:%S')}). "
                        f"⏭️ On saute aux autres pages en attendant !",
                        pref
                    )
                    publies_salve = 0
                    statut = f"pause_salve (jusqu'à {dt_fin.strftime('%H:%M:%S')})"
                    a_reprendre = True
                    pause_fin = dt_fin
                    break
                elif attendre_page_lente == 0:
                    log_msg(
                        f"\n☕ Salve de {publies_salve} posts terminée sur '{page_code}'. "
                        f"Pause enregistrée en BD : {mins}m {secs:02d}s (bloqué jusqu'à {dt_fin.strftime('%H:%M:%S')}). "
                        f"Console libérée !",
                        pref
                    )
                    publies_salve = 0
                    statut = f"pause_salve (jusqu'à {dt_fin.strftime('%H:%M:%S')})"
                    break
                else:
                    log_msg(
                        f"\n☕ Salve de {publies_salve} posts terminée sur '{page_code}'. "
                        f"Pause longue de {mins}m {secs:02d}s (jusqu'à {dt_fin.strftime('%H:%M:%S')})...",
                        pref
                    )
                    time.sleep(attente_sec)
                    effacer_pause_bd(cur, conn, page_code)
                    publies_salve = 0

            texte_final = phrase["texte"].replace("@", f"@{art_nom}")
            log_msg(f"\n🚀 [{fait + 1}/{total}] Publication pour {art_nom} ({contenu['id']} / {phrase['id']})...", pref)

            try:
                ext = os.path.splitext(fichier)[1].lower()
                if ext in [".mp4", ".mov", ".avi", ".mkv"]:
                    post_id = publier_video(session, page_id, token, fichier, texte_final)
                else:
                    post_id = publier_photo(session, page_id, token, fichier, texte_final)

                with db_lock:
                    cur.execute(
                        "UPDATE artistes SET mois = ?, revenu = 0, dernier_contenu_id = ? WHERE id = ?",
                        (aujourdhui, contenu["id"], art_id),
                    )
                    cur.execute("UPDATE contenus SET nb_fois_publie = nb_fois_publie + 1 WHERE id = ?", (contenu["id"],))
                    cur.execute(
                        f'UPDATE "{table_phrases}" SET nb_fois_utilisee = nb_fois_utilisee + 1 WHERE id = ?',
                        (phrase["id"],),
                    )
                    conn.commit()
                    enregistrer_publication(art_id, art_nom, page_code, aujourdhui, contenu["id"])

                fait += 1
                publies_salve += 1
                publies_session += 1

                log_msg(f"[{fait}/{total}] ✅ SUCCÈS ! Publié sur Facebook (ID : {post_id}) — marqué fait pour le {aujourdhui}", pref)

                if idx < len(artistes) - 1 and not (est_page_lente and publies_salve >= nombre_posts_lente):
                    pause_sec = random.randint(PAUSE_ENTRE_POSTS_MIN, PAUSE_ENTRE_POSTS_MAX)
                    log_msg(f"⏳ Pause aléatoire de {pause_sec}s avant le prochain artiste...", pref)
                    time.sleep(pause_sec)

            except Exception as e:
                log_msg(f"❌ [{fait + 1}/{total}] Erreur lors de la publication de {art_nom} : {e}", pref)

                if "'code': 368" in str(e) or "1390008" in str(e):
                    if est_page_lente:
                        dt_fin = enregistrer_pause_bd(cur, conn, page_code, pause_lente_max * 60)
                        log_msg(f"🔒 Pause forcée enregistrée en BD jusqu'à {dt_fin.strftime('%H:%M:%S')}.", pref)
                    log_msg("🛑 Facebook a bloqué temporairement la page (spam). Arrêt sur cette page. Réessaie plus tard.", pref)
                    statut = "bloque_368"
                    a_reprendre = False
                    if quitter_sur_368:
                        raise SystemExit
                    return {"page_code": page_code, "publies_tour": publies_session, "a_reprendre": False, "pause_fin": None}

        # Pause forcée enregistrée en BD à la fin de la salve (page terminée pour cette session)
        if est_page_lente and publies_salve > 0:
            attente_sec = random.randint(pause_lente_min * 60, pause_lente_max * 60)
            dt_fin = enregistrer_pause_bd(cur, conn, page_code, attente_sec)
            mins, secs = divmod(attente_sec, 60)
            log_msg(
                f"\n🔒 Page '{page_code}' terminée ! Pause de fin enregistrée en BD : "
                f"{mins}m {secs:02d}s (bloqué jusqu'à {dt_fin.strftime('%H:%M:%S')}).",
                pref
            )

    finally:
        session.close()
        conn.close()
        with db_lock:
            ancien_res = resultats.get(cle_resultat)
            publies_cumules = (ancien_res["publies"] if ancien_res else 0) + publies_session
            resultats[cle_resultat] = {
                "page_code": page_code,
                "publies": publies_cumules,
                "fait": fait,
                "total": total,
                "statut": statut,
            }

    return {
        "page_code": page_code,
        "publies_tour": publies_session,
        "a_reprendre": a_reprendre,
        "pause_fin": pause_fin,
    }


def afficher_bilan(titre, pages_cibles, resultats):
    print(f"\n=== 📊 {titre} ===")
    for pc in pages_cibles:
        info = resultats.get(pc.lower())
        if info:
            print(
                f"  - {info['page_code']} : +{info['publies']} publié(s) | "
                f"[{info['fait']}/{info['total']}] | statut : {info['statut']}"
            )


def executer_page_par_page(pages_cibles, aujourdhui, pages_lentes):
    print(
        f"📋 MODE PAGE PAR PAGE ACTIVÉ ({libelle_mode(ancien)}, ancien={ancien}) "
        f"-> Ordre : {', '.join(pages_cibles)}"
    )
    file_attente = list(pages_cibles)
    pauses_en_cours = {}  # cle lowercase -> datetime fin de pause
    resultats = {}
    premier_passage = True

    while file_attente:
        a_reprendre_tour = []
        nb_tour = len(file_attente)

        for idx, pc in enumerate(file_attente, start=1):
            etiquette = f"{idx}/{nb_tour}" if nb_tour > 1 else ""
            res = traiter_page(
                pc,
                aujourdhui,
                pages_lentes,
                est_parallele=False,
                resultats=resultats,
                sauter_si_pause=True,
                est_reprise=(not premier_passage),
                etiquette_position=etiquette,
                quitter_sur_368=False,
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

    afficher_bilan(f"BILAN PAGE PAR PAGE ({libelle_mode(ancien)})", pages_cibles, resultats)
    print(f"\n🏁 Cycle page par page terminé sur {', '.join(pages_cibles)} ")


def lancer_robot():
    maintenant = datetime.now()
    aujourdhui = maintenant.strftime("%d-%m-%Y")

    if VERIFIER_CRENEAU_06H_14H and not (6 <= maintenant.hour < 14):
        print(f"⏸️ Hors créneau 06h00 - 14h00 (il est {maintenant.hour}h). Arrêt.")
        return

    pages_lentes = charger_pages_lentes(FICHIER_PAGES_LENTES)

    # Préparation unique des colonnes BD avant de lancer les traitements
    conn_init = sqlite3.connect(DB_PATH, timeout=30)
    cur_init = conn_init.cursor()

    cols_artistes = [c[1] for c in cur_init.execute("PRAGMA table_info(artistes)").fetchall()]
    if "dernier_contenu_id" not in cols_artistes:
        cur_init.execute("ALTER TABLE artistes ADD COLUMN dernier_contenu_id TEXT DEFAULT ''")
        conn_init.commit()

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

        if page_par_page == 1:
            executer_page_par_page(pages_cibles, aujourdhui, pages_lentes)
            return

        # Ancien mode tout en même temps (threads) quand page_par_page = 0
        print(f"⚡ MODE PARALLÈLE ACTIVÉ (ancien={ancien}) -> Pages lancées ensemble : {', '.join(pages_cibles)}")
        resultats = {}
        threads = []

        for pc in pages_cibles:
            t = threading.Thread(
                target=traiter_page,
                args=(pc, aujourdhui, pages_lentes, True, resultats),
                name=f"bot-{pc}",
            )
            threads.append(t)
            t.start()
            time.sleep(0.2)

        for t in threads:
            t.join()

        afficher_bilan("BILAN MODE PARALLÈLE", pages_cibles, resultats)
        print(f"\n🏁 Cycle parallèle terminé sur {', '.join(pages_cibles)} ")
        return

    # Mode normal (PAGE_A_PUBLIER ou toutes les pages)
    if PAGE_A_PUBLIER:
        pages_cibles = [r[0] for r in cur_init.execute("SELECT page_code FROM pages WHERE page_code = ?", (PAGE_A_PUBLIER,)).fetchall()]
    else:
        pages_cibles = [r[0] for r in cur_init.execute("SELECT page_code FROM pages").fetchall()]
    conn_init.close()

    if not pages_cibles:
        print("⚠️ Aucune page trouvée dans la table 'pages'.")
        return

    if len(pages_cibles) > 1 and page_par_page == 1:
        executer_page_par_page(pages_cibles, aujourdhui, pages_lentes)
        return

    resultats = {}
    for pc in pages_cibles:
        traiter_page(pc, aujourdhui, pages_lentes, False, resultats)

    cible_str = f" sur {PAGE_A_PUBLIER}" if PAGE_A_PUBLIER else f" sur {', '.join(pages_cibles)}"
    print(f"\n🏁 Cycle de publication terminé{cible_str} ")


if __name__ == "__main__":
    lancer_robot()