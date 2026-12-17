import os
import re
import shutil
import sqlite3
import unicodedata
import liste_artistes

PAGE_CODE = liste_artistes.PAGE_CODE
nouveaux_artistes = liste_artistes.nouveaux_artistes
maj_sans_video = getattr(liste_artistes, "maj_sans_video", [])

DB_PATH = "bm.db"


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


def get_table_phrases_page(cur, page_code):
    cols_pages = [c[1] for c in cur.execute("PRAGMA table_info(pages)").fetchall()]
    if "table_phrases" not in cols_pages:
        return "phrases"
    row = cur.execute("SELECT table_phrases FROM pages WHERE page_code = ?", (page_code,)).fetchone()
    if row and row[0] and row[0].strip():
        return row[0].strip()
    return "phrases"


conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
a_surnom = "surnom" in cols
a_ecriture = "ecriture" in cols

if "plus_de_videos" not in cols:
    cur.execute("ALTER TABLE artistes ADD COLUMN plus_de_videos INTEGER DEFAULT 0")
    conn.commit()
    print("🧱 Colonne 'plus_de_videos' ajoutée à la table artistes.\n")
if "plus_de_photos" not in cols:
    cur.execute("ALTER TABLE artistes ADD COLUMN plus_de_photos INTEGER DEFAULT 0")
    conn.commit()
    print("🧱 Colonne 'plus_de_photos' ajoutée à la table artistes.\n")

cols_contenus = [c[1] for c in cur.execute("PRAGMA table_info(contenus)").fetchall()]
if "lien_contenu" not in cols_contenus:
    cur.execute("ALTER TABLE contenus ADD COLUMN lien_contenu TEXT DEFAULT ''")
    conn.commit()
    print("🧱 Colonne 'lien_contenu' ajoutée à la table contenus.\n")

if not cur.execute("SELECT 1 FROM pages WHERE page_code = ?", (PAGE_CODE,)).fetchone():
    conn.close()
    raise SystemExit(f"❌ La page '{PAGE_CODE}' n'existe pas. Lance d'abord ajouter-page.py.")

liens_ct_bd = {}  # cle_lien -> (contenu_id, artiste_id, fichier, lien_contenu)
for cid, art_id_ct, cfichier, clien in cur.execute(
    "SELECT id, artiste_id, COALESCE(fichier, ''), COALESCE(lien_contenu, '') FROM contenus"
).fetchall():
    if clien and clien.strip():
        liens_ct_bd[cle_lien_contenu(clien)] = (cid, art_id_ct, cfichier, clien)

avertissements_page = []
avertissements_conflit_ecriture = []
ecritures_ajoutees_existants = []
doublons_liens_bloques = []
artistes_stats = {}
artistes_crees_session = set()
pv_pp_coches_session = {}  # artiste_id -> {"nom": ..., "pv": bool, "pp": bool}
deplacements_a_faire = []  # (nom_fichier, src_phrases, dst_nouveaux)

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

    # 1. Vérifie si l'artiste existe déjà en BD (on récupère aussi son écriture et pv/pp actuels)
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
        """, (artiste_id_base, nom.lower(), nom.lower(), PAGE_CODE)).fetchone()
    else:
        existant = cur.execute(f"""
            SELECT {champs_select} FROM artistes
            WHERE LOWER(id) = ? OR LOWER(nom) = ?
            ORDER BY (page_code = ?) DESC, rowid ASC
            LIMIT 1
        """, (artiste_id_base, nom.lower(), PAGE_CODE)).fetchone()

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

        if page_effective != PAGE_CODE and not est_nouvel_artiste:
            avertissements_page.append(f"{nom} est sur '{page_effective}' (pas '{PAGE_CODE}') : reste sur '{page_effective}'.")

        # ✍️ Ajout intelligent de l'écriture : uniquement si l'artiste n'en avait pas en BD !
        if a_ecriture and ecriture != "0":
            if ecriture_bd in ("0", ""):
                cur.execute("UPDATE artistes SET ecriture = ? WHERE id = ?", (ecriture, artiste_id))
                ecritures_ajoutees_existants.append(f"{nom} ({artiste_id}) : écriture enregistrée -> '{ecriture}'")
                ecriture_modifiee_ce_tour = True
            elif ecriture_bd.lower() != ecriture.lower():
                avertissements_conflit_ecriture.append(
                    f"{nom} ({artiste_id}) a déjà '{ecriture_bd}' en BD vs '{ecriture}' dans le fichier -> non écrasé !"
                )

        if lien_fb and not lien_fb_bd:
            cur.execute("UPDATE artistes SET lien_fb = ? WHERE id = ?", (lien_fb, artiste_id))
    else:
        artiste_id = artiste_id_base
        page_effective = PAGE_CODE
        est_nouvel_artiste = True
        artistes_crees_session.add(artiste_id)
        pv_bd = plus_de_videos
        pp_bd = plus_de_photos

        insert_cols = ["id", "page_code", "nom", "lien_fb", "serieux", "ancien", "plus_de_videos", "plus_de_photos"]
        insert_vals = [artiste_id, PAGE_CODE, nom, lien_fb, 1, 0, plus_de_videos, plus_de_photos]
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
        conn.close()
        raise SystemExit(f"❌ La table '{table_phrases}' (pour '{page_effective}') n'existe pas dans bm.db.")

    # 2. Gestion de la vidéo (vérification par lien_contenu d'abord, puis par fichier)
    cle_l = cle_lien_contenu(lien_contenu) if lien_contenu else ""
    video_par_lien = liens_ct_bd.get(cle_l) if cle_l else None

    doublon_autre_nom = False
    if video_par_lien:
        cid_l, art_id_l, fichier_l, lien_l = video_par_lien
        if art_id_l != artiste_id:
            doublons_liens_bloques.append(
                f"{nom} ({nom_fichier}) : ce lien vidéo appartient déjà à '{art_id_l}' ({os.path.basename(fichier_l)}) -> ignoré !"
            )
            continue
        video_deja = (cid_l, lien_l)
        if os.path.basename(fichier_l).lower() != nom_fichier.lower():
            doublon_autre_nom = True
            doublons_liens_bloques.append(
                f"{nom} ({nom_fichier}) : déjà en BD sous '{os.path.basename(fichier_l)}' -> doublon évité (non déplacé)."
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

    # Mise à jour de plus_de_videos / plus_de_photos pour un artiste existant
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

    # 3. Gestion des phrases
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

    # 4. Stocke les statistiques par artiste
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

# 5. Mises à jour pv / pp pour les artistes sans nouvelle vidéo dans le fichier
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
            "est_nouveau_artiste": False,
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
conn.close()

# 6. Déplacement des vidéos de 'phrases' vers 'nouveaux' une fois enregistrées en BD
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
        videos_deja_dans_nouveaux.append(f"{nom_f} (déjà présent dans 'nouveaux', original gardé dans 'phrases')")
        continue

    try:
        shutil.move(src, dst)
        videos_deplacees.append(f"{nom_f} -> déplacée vers 'nouveaux'")
    except Exception as e_mv:
        erreurs_deplacement.append(f"{nom_f} : échec déplacement ({src} -> {dst}) : {e_mv}")

# ============================ CLASSEMENT ET AFFICHAGE ============================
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
    tag_ecr = f" | ✍️ écriture ajoutée : '{s['ecriture_ajoutee']}'" if s["ecriture_ajoutee"] else ""

    tags_pvpp = []
    if s["plus_de_videos"] == 1:
        tags_pvpp.append("pv=1")
    if s["plus_de_photos"] == 1:
        tags_pvpp.append("pp=1")
    tag_pvpp = f" [{', '.join(tags_pvpp)}]" if tags_pvpp else ""

    if nb_v_add > 0:
        par_page[s["page"]] = par_page.get(s["page"], 0) + nb_v_add

    if s.get("est_nouveau_artiste"):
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
        print(f"   - {a}")
    print()

if avertissements_conflit_ecriture:
    print(f"🚨 CONFLITS D'ÉCRITURE NON ÉCRASÉS ({len(set(avertissements_conflit_ecriture))}) :")
    for c in sorted(set(avertissements_conflit_ecriture)):
        print(f"   - {c}")
    print()

if doublons_liens_bloques:
    print(f"🔗 DOUBLONS DE LIEN VIDÉO BLOQUÉS ({len(doublons_liens_bloques)}) :")
    for d in doublons_liens_bloques:
        print(f"   - {d}")
    print()

if ecritures_ajoutees_existants:
    print(f"✍️ ÉCRITURES AJOUTÉES AUX ARTISTES EXISTANTS ({len(ecritures_ajoutees_existants)}) :")
    for e in ecritures_ajoutees_existants:
        print(f"   + {e}")
    print()

if nouveaux_artistes_ajoutes:
    print(f"🆕 NOUVEAUX ARTISTES AJOUTÉS EN BD ({len(nouveaux_artistes_ajoutes)}) :")
    for l in nouveaux_artistes_ajoutes:
        print(f"   + {l}")
    print()

if artistes_recharges:
    print(f"🎬 ARTISTES EXISTANTS RECHARGÉS ({len(artistes_recharges)}) :")
    for l in artistes_recharges:
        print(f"   + {l}")
    print()

if videos_completees_seules:
    print(f"➕ COMPLÉTÉES (PHRASES / LIEN / ÉCRITURE) ({len(videos_completees_seules)}) :")
    for l in videos_completees_seules:
        print(f"   + {l}")
    print()

if liste_plus_videos:
    print(f"Artiste(s) qui n'a plus de videos ({len(liste_plus_videos)}) :")
    for l in liste_plus_videos:
        print(f"   - {l}")
    print()

if liste_plus_photos:
    print(f"Artiste(s) qui n'a plus de photos ({len(liste_plus_photos)}) :")
    for l in liste_plus_photos:
        print(f"   - {l}")
    print()

if liste_plus_photos_videos:
    print(f"Artiste(s) qui n'a plus de photos, plus de videos (pp pv) ({len(liste_plus_photos_videos)}) :")
    for l in liste_plus_photos_videos:
        print(f"   - {l}")
    print()

if videos_deplacees:
    print(f"📦 VIDÉOS DÉPLACÉES DE 'phrases' VERS 'nouveaux' ({len(videos_deplacees)}) :")
    for l in videos_deplacees:
        print(f"   + {l}")
    print()

if videos_deja_dans_nouveaux:
    print(f"⚠️ VIDÉOS DÉJÀ PRÉSENTES DANS 'nouveaux' ({len(videos_deja_dans_nouveaux)}) :")
    for l in videos_deja_dans_nouveaux:
        print(f"   - {l}")
    print()

if erreurs_deplacement:
    print(f"❌ ERREURS DE DÉPLACEMENT ({len(erreurs_deplacement)}) :")
    for l in erreurs_deplacement:
        print(f"   - {l}")
    print()

if deja_a_jour:
    print(f"⏭️ DÉJÀ ENREGISTRÉS EN BD (AUCUNE MODIF) ({len(deja_a_jour)}) :")
    for l in deja_a_jour:
        print(f"   - {l}")
    print()

# Bilan chiffré global
total_art_crees = len(nouveaux_artistes_ajoutes)
total_vids_ajoutees = sum(len(s["videos_ajoutees"]) for s in artistes_stats.values())
total_ph_ajoutees = sum(s["phrases_ajoutees"] for s in artistes_stats.values())
a_modifs_pvpp = bool(liste_plus_videos or liste_plus_photos or liste_plus_photos_videos)

if total_vids_ajoutees > 0 or total_ph_ajoutees > 0 or ecritures_ajoutees_existants or a_modifs_pvpp or videos_deplacees:
    details_pages = ", ".join(f"{nb} dans '{p}'" for p, nb in sorted(par_page.items())) if par_page else ""
    page_msg = f" ({details_pages})" if details_pages else ""
    info_ecr = f" | {len(ecritures_ajoutees_existants)} écriture(s) complétée(s)" if ecritures_ajoutees_existants else ""
    info_dep = f" | {len(videos_deplacees)} vidéo(s) déplacée(s)" if videos_deplacees else ""
    print(
        f"🎉 BILAN : {total_art_crees} nouvel artiste créé | "
        f"{total_vids_ajoutees} vidéo(s) ajoutée(s) | "
        f"{total_ph_ajoutees} phrase(s) enregistrée(s){info_ecr}{info_dep}{page_msg} !"
    )
else:
    print(f"🎉 BILAN : 0 modification (les {len(deja_a_jour)} artistes étaient déjà 100% à jour dans la BD).")