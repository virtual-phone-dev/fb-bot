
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
ancien = 0

DB_PATH = "bm.db"
VERSION = "v27.0"
RAFALE_NOUVEAUX = 30               # nombre maximum de nouveaux publiés par jour
VERIFIER_CRENEAU_06H_14H = False   # Mets True pour bloquer en dehors de 06h00 - 14h00
PAGE_A_PUBLIER = "tmcg"            # None = toutes les pages (utilisé quand mode_parallele = 0)
attendre_page_lente = 1            # 0 = pas le temps d'attendre (libère la console) | 1 = attend la fin de la pause puis publie

# Mode parallèle (publie en même temps sur toutes les pages à '= 1' dans liste-pages-mode-parallele.txt)
mode_parallele = 0                # 1 = mode parallèle activé | 0 = fonctionnement normal
FICHIER_PAGES_PARALLELE = "liste-pages-mode-parallele.txt"

# Pause aléatoire entre chaque artiste (en secondes)
PAUSE_ENTRE_POSTS_MIN = 7
PAUSE_ENTRE_POSTS_MAX = 15

# Règles pour les pages listées dans robot-publier-pages-lente.txt
FICHIER_PAGES_LENTES = "robot-publier-pages-lente.txt"
nombre_posts_lente = 10            # nombre de posts avant pause longue (tu pourras mettre 5 ou 7)
pause_lente_min = 5                # pause longue minimum (en minutes, ex: 10)
pause_lente_max = 10               # pause longue maximum (en minutes, ex: 20)
# ==============================================================

if ancien not in (0, 1, 2, 3):
    raise SystemExit(f"❌ Valeur invalide : ancien = {ancien} (mets 0, 1, 2 ou 3).")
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


def traiter_page(page_code, aujourdhui, pages_lentes, est_parallele, resultats):
    pref = page_code if est_parallele else ""
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    session = requests.Session()

    publies_session = 0
    fait = 0
    total = 0
    statut = "OK"

    try:
        page = cur.execute("SELECT * FROM pages WHERE LOWER(page_code) = LOWER(?)", (page_code,)).fetchone()
        if not page:
            log_msg(f"⚠️ Page '{page_code}' introuvable dans la table 'pages'.", pref)
            statut = "introuvable"
            return

        page_code = page["page_code"]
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
        log_msg(f"\n================ PAGE : {page['nom_page']} ({page_code}) [table: {table_phrases}]{tag_lente} ================", pref)

        if not cur.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table_phrases,)).fetchone():
            log_msg(f"⚠️ Table de phrases '{table_phrases}' introuvable pour '{page_code}' — page ignorée.", pref)
            statut = "table_absente"
            return

        if est_page_lente:
            log_msg(
                f"⚙️ Règles page lente : {nombre_posts_lente} posts max par salve, "
                f"puis pause forcée en BD de {pause_lente_min} à {pause_lente_max} min "
                f"(aussi après les nouveaux et après les anciens).",
                pref
            )

        if not token or token.startswith("COLLE_") or len(token) < 50:
            log_msg(f"⚠️ Token invalide ou manquant pour {page['nom_page']} — page ignorée.", pref)
            statut = "token_invalide"
            return

        # Vérifie la pause forcée en BD avant de publier sur cette page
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
        log_msg(f"📊 Progression de départ (ancien={ancien}) : [{fait}/{total}]", pref)

        if not artistes:
            log_msg(f"✅ Rien à publier sur cette page aujourd'hui ({aujourdhui}).", pref)
            statut = "rien_a_publier"
            return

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
                if attendre_page_lente == 0:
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

                log_msg(f"[{fait}/{total}]\n✅ SUCCÈS ! Publié sur Facebook (ID : {post_id}) — marqué fait pour le {aujourdhui}", pref)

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
                    if not est_parallele:
                        raise SystemExit
                    return

        # Pause forcée enregistrée en BD à la fin de la salve (après nouveaux, anciens, etc.)
        if est_page_lente and publies_salve > 0:
            attente_sec = random.randint(pause_lente_min * 60, pause_lente_max * 60)
            dt_fin = enregistrer_pause_bd(cur, conn, page_code, attente_sec)
            mins, secs = divmod(attente_sec, 60)
            log_msg(
                f"\n🔒 Pause de fin de salve enregistrée en BD pour '{page_code}' : "
                f"{mins}m {secs:02d}s (bloqué jusqu'à {dt_fin.strftime('%H:%M:%S')}) — console libérée !",
                pref
            )

    finally:
        session.close()
        conn.close()
        with db_lock:
            resultats[page_code] = {
                "publies": publies_session,
                "fait": fait,
                "total": total,
                "statut": statut,
            }


def lancer_robot():
    maintenant = datetime.now()
    aujourdhui = maintenant.strftime("%d-%m-%Y")

    if VERIFIER_CRENEAU_06H_14H and not (6 <= maintenant.hour < 14):
        print(f"⏸️ Hors créneau 06h00 - 14h00 (il est {maintenant.hour}h). Arrêt.")
        return

    pages_lentes = charger_pages_lentes(FICHIER_PAGES_LENTES)

    # Préparation unique des colonnes BD avant de lancer les threads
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

        print("\n=== 📊 BILAN MODE PARALLÈLE ===")
        for pc in pages_cibles:
            info = resultats.get(pc)
            if not info:
                for k, v in resultats.items():
                    if k.lower() == pc.lower():
                        info = v
                        break
            if info:
                print(
                    f"  - {pc} : +{info['publies']} publié(s) | "
                    f"[{info['fait']}/{info['total']}] | statut : {info['statut']}"
                )
        print(f"\n🏁 Cycle parallèle terminé sur {', '.join(pages_cibles)} ")
        return

    # Mode normal (séquentiel)
    if PAGE_A_PUBLIER:
        pages_cibles = [r[0] for r in cur_init.execute("SELECT page_code FROM pages WHERE page_code = ?", (PAGE_A_PUBLIER,)).fetchall()]
    else:
        pages_cibles = [r[0] for r in cur_init.execute("SELECT page_code FROM pages").fetchall()]
    conn_init.close()

    if not pages_cibles:
        print("⚠️ Aucune page trouvée dans la table 'pages'.")
        return

    resultats = {}
    for pc in pages_cibles:
        traiter_page(pc, aujourdhui, pages_lentes, False, resultats)

    if PAGE_A_PUBLIER:
        cible_str = f" sur {PAGE_A_PUBLIER}"
    elif pages_cibles:
        cible_str = f" sur {', '.join(pages_cibles)}"
    else:
        cible_str = ""
    print(f"\n🏁 Cycle de publication terminé{cible_str} ")


if __name__ == "__main__":
    lancer_robot()






