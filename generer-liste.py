

import os
import re
import sys
import json
import time
import shutil
import sqlite3
import subprocess
import unicodedata

try:
    import yt_dlp
except ImportError:
    yt_dlp = None

DB_PATH = "bm.db"
DOSSIER_NOUVEAUX = r"C:\autres logiciels\blue music\nouveaux"
DOSSIER_PHRASES = r"C:\autres logiciels\blue music\phrases"
DOSSIER_SORTIES = "sorties_chef"
FICHIER_NOTES = "liste.txt"
FICHIER_SORTIE = "liste_artistes.py"
FICHIER_CODES_PHRASES = "danse2.txt"
FICHIER_PAGES_PARALLELE = "liste-pages-mode-parallele.txt"
CACHE_TELECHARGEMENTS = ".cache_telechargements.json"

SUFFIXE_SORTIE = "-liste-artistes.txt"            # ex: sorties_chef\bmfr-liste-artistes.txt
SUFFIXE_RAPPORT = "-liste-artistes-rapport.txt"   # ex: sorties_chef\bmfr-liste-artistes-rapport.txt

EXTENSIONS_OK = (".mp4", ".mov", ".avi", ".mkv", ".jpg", ".jpeg", ".png")
MODELES_A_IGNORER = {"1.mp4", "2.mp4", "3.mp4"}

# ======================= MODE MULTI-PAGES / AUTRE LISTE =======================
multi_pages = 1                   # 1 = toutes les pages (= 1) dans liste-pages-mode-parallele.txt | 0 = une seule page
ouvrir_rapports = 1               # (multi_pages = 1) 1 = ouvre les *-rapport.txt dans Bloc-notes | 0 = non
ouvrir_seulement_problemes = 1    # (multi_pages = 1) 1 = ouvre uniquement les rapports avec problèmes | 0 = ouvre tous

mode_autres_liste = 1             # (multi_pages = 0) 1 = utilise 'autres_liste' | 0 = fonctionne normalement avec liste.txt
autres_liste = "r bmbj.txt"       # nom du fichier txt à lire quand multi_pages = 0 et mode_autres_liste = 1
PAGE_CODE = "bmbj"                # page par défaut (si multi_pages = 0) uniquement si l'artiste est tout nouveau

TELECHARGER_VIDEOS = 1            # 1 = télécharge automatiquement les vidéos manquantes | 0 = vérifie sans télécharger
PAUSE_TELECHARGEMENT = 2          # pause en secondes entre 2 téléchargements
NAVIGATEUR_COOKIES = "firefox"    # utilisé automatiquement si une vidéo Facebook demande une connexion
# ==============================================================================

if multi_pages not in (0, 1):
    raise SystemExit("❌ 'multi_pages' doit valoir 1 ou 0.")
if ouvrir_rapports not in (0, 1):
    raise SystemExit("❌ 'ouvrir_rapports' doit valoir 1 ou 0.")
if ouvrir_seulement_problemes not in (0, 1):
    raise SystemExit("❌ 'ouvrir_seulement_problemes' doit valoir 1 ou 0.")
if mode_autres_liste not in (0, 1):
    raise SystemExit("❌ 'mode_autres_liste' doit valoir 1 ou 0.")
if TELECHARGER_VIDEOS not in (0, 1):
    raise SystemExit("❌ 'TELECHARGER_VIDEOS' doit valoir 1 ou 0.")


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


def normaliser_texte(texte):
    return unicodedata.normalize("NFKC", texte).lower().strip()


def normaliser_code(code):
    sans_parentheses = re.sub(r"\([^)]*\)", " ", code)
    return " ".join(normaliser_texte(sans_parentheses).split())


def extraire_flags_etoiles(flags_str):
    if not flags_str:
        return 0, 0
    tokens = set(re.findall(r"[a-z0-9_]+", flags_str.lower()))
    pv = 1 if "pv" in tokens else 0
    pp = 1 if "pp" in tokens else 0
    return pv, pp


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


def est_lien_contenu(url):
    u = url.lower()
    return any(x in u for x in ("/reel/", "/videos/", "/watch", "/photo", "/share/", "/posts/", "permalink.php", "story.php"))


def est_ligne_media_ou_lien_ou_phrase(ligne):
    l_low = ligne.lower()
    return l_low.startswith("http") or l_low.endswith(EXTENSIONS_OK) or ligne.startswith("-")


def ouvrir_bloc_notes(chemin):
    try:
        subprocess.Popen(["notepad.exe", chemin])
    except Exception:
        if hasattr(os, "startfile"):
            os.startfile(chemin)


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


def trouver_ffmpeg():
    chemin = shutil.which("ffmpeg")
    if chemin:
        return chemin
    local_ffmpeg = os.path.abspath("ffmpeg.exe")
    if os.path.isfile(local_ffmpeg):
        return local_ffmpeg
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.isfile(exe):
            shutil.copy2(exe, local_ffmpeg)
            return local_ffmpeg
    except Exception:
        pass
    return None


def indexer_dossier_phrases(dossier_phrases):
    index = {}
    if not os.path.isdir(dossier_phrases):
        return index
    racine_abs = os.path.abspath(dossier_phrases)
    for root, _, files in os.walk(dossier_phrases):
        if os.path.abspath(root) == racine_abs:
            continue
        code_dossier = os.path.basename(root).strip()
        for fn in files:
            if fn.lower().endswith(EXTENSIONS_OK):
                index.setdefault(fn.lower(), []).append((os.path.join(root, fn), code_dossier))
    return index


def charger_codes_phrases(chemin):
    if not os.path.isfile(chemin):
        exemple = (
            "# Format : code1 = code2 = code3\n"
            "# Suivi des phrases commençant par '-'\n\n"
            "p mlj = mljp\n"
            "-Mettez les j'aimes pour l'artiste @\n"
            "-Des j'aimes svp pour l'artiste @\n\n"
            "p l mjpe\n"
            "-L'artiste @. Mettez les j'aimes pour elle\n"
            "-Des j'aimes svp pour l'artiste @\n\n"
            "dj svp\n"
            "-Des j'aimes svp pour l'artiste @\n"
            "-En face de vous, vous avez l'artiste @. Donnez la ses j'aimes\n\n"
            "l dl sj2\n"
            "-L'artiste @. Donnez lui ses j'aimes 🔥\n"
            "-Mettez les j'aimes pour l'artiste @ 🔥\n"
        )
        with open(chemin, "w", encoding="utf-8") as f:
            f.write(exemple)
        print(f"📝 {chemin} créé avec tes exemples de codes ! Complète-le avec tes autres codes.\n")

    banque = {}
    erreurs = []
    codes_courants = None
    phrases_courantes = []
    phrase_en_cours = None
    ignores_mod = {m.lower() for m in MODELES_A_IGNORER}

    def clore_phrase():
        nonlocal phrase_en_cours
        if phrase_en_cours is not None:
            txt = "\n".join(x for x in phrase_en_cours if x).strip()
            if txt:
                phrases_courantes.append(txt)
        phrase_en_cours = None

    def clore_bloc():
        nonlocal codes_courants, phrases_courantes
        clore_phrase()
        if codes_courants is not None:
            if not phrases_courantes:
                erreurs.append(f"Codes phrases {' = '.join(codes_courants)} sans aucune phrase - dans {chemin}.")
            else:
                for c in codes_courants:
                    cle = normaliser_code(c)
                    if cle in banque:
                        erreurs.append(f"Doublon de code phrase {c} dans {chemin}.")
                    else:
                        banque[cle] = list(phrases_courantes)
                    for idx_p, ph in enumerate(phrases_courantes, start=1):
                        if "@" not in ph:
                            erreurs.append(f"Code {c} (phrase #{idx_p}) dans {chemin} : @ manquant.")
        codes_courants = None
        phrases_courantes = []

    with open(chemin, "r", encoding="utf-8-sig") as f:
        for ligne_raw in f:
            l = ligne_raw.strip()
            if not l or l.startswith("#") or l.lower() in ignores_mod:
                continue
            if l.startswith("-"):
                if codes_courants is None:
                    erreurs.append(f"Phrase {l} trouvée avant tout code dans {chemin}.")
                    continue
                clore_phrase()
                phrase_en_cours = [l[1:].strip()]
            elif phrase_en_cours is not None and (l.startswith("🎶") or "@" in l):
                phrase_en_cours.append(l)
            else:
                clore_bloc()
                codes_courants = [x.strip() for x in l.split("=") if x.strip()]
                if not codes_courants:
                    codes_courants = None

    clore_bloc()
    return banque, erreurs


def get_table_phrases_page(cur, page_code):
    cols_pages = [c[1] for c in cur.execute("PRAGMA table_info(pages)").fetchall()]
    if "table_phrases" not in cols_pages:
        return "phrases"
    row = cur.execute("SELECT table_phrases FROM pages WHERE page_code = ?", (page_code,)).fetchone()
    if row and row[0] and row[0].strip():
        return row[0].strip()
    return "phrases"


def indexer_artistes_bd(cur):
    cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
    rows = cur.execute("SELECT * FROM artistes").fetchall()
    col_idx = {name: i for i, name in enumerate(cols)}

    counts_ct = dict(cur.execute("SELECT artiste_id, COUNT(*) FROM contenus GROUP BY artiste_id").fetchall())
    index_nom = {}
    index_ecriture = {}

    for r in rows:
        art_id = r[col_idx["id"]]
        art_nom = r[col_idx["nom"]]
        art_page = r[col_idx["page_code"]]
        nb_ct = counts_ct.get(art_id, 0)
        art_ec = str(r[col_idx["ecriture"]]) if "ecriture" in col_idx and r[col_idx["ecriture"]] else "0"
        art_ec2 = str(r[col_idx["ecriture2"]]) if "ecriture2" in col_idx and r[col_idx["ecriture2"]] else "0"
        art_ec3 = str(r[col_idx["ecriture3"]]) if "ecriture3" in col_idx and r[col_idx["ecriture3"]] else "0"

        info = (art_id, art_nom, art_page, nb_ct, art_ec, art_ec2, art_ec3)

        for c in ("id", "nom", "surnom"):
            if c in col_idx and r[col_idx[c]]:
                val = str(r[col_idx[c]])
                cle = normaliser_texte(val)
                cle_sa = enlever_accents(val).lower().strip()
                index_nom.setdefault(cle, []).append(info)
                if cle_sa != cle:
                    index_nom.setdefault(cle_sa, []).append(info)

        for val_e in (art_ec, art_ec2, art_ec3):
            if val_e and val_e.strip() not in ("", "0"):
                cle_e = normaliser_texte(val_e)
                cle_e_sa = enlever_accents(val_e).lower().strip()
                index_ecriture.setdefault(cle_e, []).append(info)
                if cle_e_sa != cle_e:
                    index_ecriture.setdefault(cle_e_sa, []).append(info)

    return index_nom, index_ecriture


def trouver_artiste_bd(nom, index_nom, index_ecriture, page_code_defaut):
    cle = normaliser_texte(nom)
    cle_sa = enlever_accents(nom).lower().strip()
    slug = re.sub(r"\s+", "-", cle)
    slug_sa = re.sub(r"\s+", "-", cle_sa)

    candidats = (
        index_nom.get(cle)
        or index_nom.get(cle_sa)
        or index_nom.get(slug)
        or index_nom.get(slug_sa)
        or index_ecriture.get(cle)
        or index_ecriture.get(cle_sa)
    )
    if not candidats:
        return None, None, None, 0, "0", "0", "0"
    tries = sorted(candidats, key=lambda x: (x[2] != page_code_defaut,))
    return tries[0]


def prochain_fichier_video(nom_base, dossier, fichiers_bd_set, reserves_run):
    propre = enlever_accents(nom_base).lower()
    propre = re.sub(r'[^a-z0-9_-]+', "", propre.replace(" ", "-")).strip("-_")
    if not propre:
        propre = "video"

    motif_num = re.compile(rf"^{re.escape(propre)}(\d*)\.(?:mp4|mov|avi|mkv)$", re.IGNORECASE)
    nums_pris = set()

    for chemin in set(fichiers_bd_set) | set(reserves_run):
        bn = os.path.basename(chemin).lower()
        m = motif_num.match(bn)
        if m:
            nums_pris.add(int(m.group(1)) if m.group(1) else 1)

    if os.path.isdir(dossier):
        for fn in os.listdir(dossier):
            m = motif_num.match(fn.lower())
            if m:
                nums_pris.add(int(m.group(1)) if m.group(1) else 1)

    n = (max(nums_pris) + 1) if nums_pris else 1
    while True:
        nom_f = f"{propre}{n}.mp4"
        chemin_cand = os.path.join(dossier, nom_f)
        if (
            chemin_cand.lower() not in fichiers_bd_set
            and chemin_cand.lower() not in reserves_run
            and not os.path.isfile(chemin_cand)
        ):
            reserves_run.add(chemin_cand.lower())
            return nom_f, chemin_cand
        n += 1


def verifier_deja_enregistre(cur, artiste_id_bd, chemin_fichier, phrases, lien_contenu, table_phrases, liens_ct_bd):
    ct = None
    if lien_contenu:
        cle_l = cle_lien_contenu(lien_contenu)
        if cle_l in liens_ct_bd:
            cid, cart_id_bd, cfichier_bd, clien_bd, art_nom_bd, art_page_bd = liens_ct_bd[cle_l]
            if artiste_id_bd is None or cart_id_bd != artiste_id_bd:
                return False, False, False, None, (cart_id_bd, cfichier_bd, art_nom_bd, art_page_bd)
            ct = (cid, cfichier_bd, clien_bd)

    if not ct and chemin_fichier:
        if artiste_id_bd:
            ct = cur.execute("""
                SELECT id, fichier, COALESCE(lien_contenu, '') FROM contenus
                WHERE artiste_id = ? AND LOWER(fichier) = LOWER(?)
            """, (artiste_id_bd, chemin_fichier)).fetchone()
        else:
            row_f = cur.execute("""
                SELECT c.id, c.artiste_id, c.fichier, COALESCE(c.lien_contenu, ''),
                       COALESCE(a.nom, c.artiste_id), COALESCE(a.page_code, '')
                FROM contenus c
                LEFT JOIN artistes a ON a.id = c.artiste_id
                WHERE LOWER(c.fichier) = LOWER(?)
            """, (chemin_fichier,)).fetchone()
            if row_f:
                return False, False, False, None, (row_f[1], row_f[2], row_f[4], row_f[5])

    if not ct:
        return False, False, False, None, None

    contenu_id, fichier_bd, lien_bd = ct
    lien_ajoute = False
    if lien_contenu and not lien_bd.strip():
        cur.execute("UPDATE contenus SET lien_contenu = ? WHERE id = ?", (lien_contenu, contenu_id))
        lien_ajoute = True

    phrases_bd = {
        r[0].strip() for r in cur.execute(f"""
            SELECT texte FROM "{table_phrases}" WHERE id LIKE ?
        """, (f"{contenu_id}-ph%",)).fetchall()
    }
    nouvelles_ph = [p for p in phrases if p.strip() not in phrases_bd]
    return True, (len(nouvelles_ph) > 0), lien_ajoute, fichier_bd, None


def besoin_authentification_ytdlp(err):
    msg = str(err).lower()
    return any(k in msg for k in (
        "age-restricted",
        "requires authentication",
        "--cookies",
        "login",
        "log in",
    ))


def telecharger_video_ytdlp(url, chemin_cible, ffmpeg_exe):
    if yt_dlp is None:
        raise RuntimeError("yt-dlp n'est pas installé (python -m pip install -U yt-dlp).")

    base_sans_ext = os.path.splitext(chemin_cible)[0]
    fmt = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best" if ffmpeg_exe else "best[ext=mp4]/best"
    opts = {
        "outtmpl": base_sans_ext + ".%(ext)s",
        "format": fmt,
        "noplaylist": True,
        "overwrites": True,
        "quiet": True,
        "no_warnings": True,
    }
    if ffmpeg_exe:
        opts["ffmpeg_location"] = os.path.dirname(ffmpeg_exe)
        opts["merge_output_format"] = "mp4"

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])
    except Exception as e1:
        if not besoin_authentification_ytdlp(e1) or not NAVIGATEUR_COOKIES:
            raise
        nav = NAVIGATEUR_COOKIES.strip().lower()
        print(f"   🔐 Vidéo soumise à authentification -> nouvel essai avec cookies {nav}...")
        cmd = [
            sys.executable, "-m", "yt_dlp",
            "--cookies-from-browser", nav,
            "--no-playlist",
            "--force-overwrites",
            "--quiet",
            "--no-warnings",
            "-f", fmt,
            "-o", base_sans_ext + ".%(ext)s",
        ]
        if ffmpeg_exe:
            cmd.extend(["--ffmpeg-location", os.path.dirname(ffmpeg_exe), "--merge-output-format", "mp4"])
        cmd.append(url)

        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            err_msg = (proc.stderr or proc.stdout or "Échec yt-dlp avec cookies").strip()
            raise RuntimeError(err_msg)

    if os.path.isfile(chemin_cible):
        return chemin_cible
    dossier = os.path.dirname(chemin_cible)
    prefix = os.path.basename(base_sans_ext).lower()
    for fn in os.listdir(dossier):
        if os.path.splitext(fn)[0].lower() == prefix:
            return os.path.join(dossier, fn)
    raise RuntimeError("Fichier introuvable après téléchargement.")


def fermer_phrase(phrase_courante, contenu_courant):
    if phrase_courante is not None and contenu_courant is not None:
        texte_complet = "\n".join(x for x in phrase_courante if x).strip()
        if texte_complet:
            contenu_courant["phrases"].append(texte_complet)
    return None


def analyser_pv_pp_bd(
    cur, a_pv_col, a_pp_col, artiste_id_bd, nom_effectif, nb_deja,
    pv_demande, pp_demande, nb_nouvelles_videos, fichier_sortie_nom,
    alertes_plus_de_videos, alertes_plus_de_photos, alertes_plus_de_photos_videos, alertes_incoherences
):
    sel_pv = "COALESCE(plus_de_videos, 0)" if a_pv_col else "0"
    sel_pp = "COALESCE(plus_de_photos, 0)" if a_pp_col else "0"
    row = cur.execute(f"SELECT {sel_pv}, {sel_pp} FROM artistes WHERE id = ?", (artiste_id_bd,)).fetchone()
    pv_bd, pp_bd = (int(row[0] or 0), int(row[1] or 0)) if row else (0, 0)

    pv_final = pv_bd
    pp_final = pp_bd
    reset_pv = False
    pv_a_cocher = False
    pp_a_cocher = False

    if pv_demande == 0 and pv_bd == 1:
        if nb_nouvelles_videos > 0:
            pv_final = 0
            reset_pv = True
            alertes_incoherences.append((
                nb_deja, nom_effectif,
                f"[{nb_deja} contenu(s)] {nom_effectif} ({artiste_id_bd}) : avait plus_de_videos=1 en BD mais +{nb_nouvelles_videos} nouvelle(s) vidéo(s) trouvée(s) -> sera repassé à plus_de_videos=0 par ajouter-artistes.py !"
            ))
    elif pv_demande == 1:
        if pv_bd == 1:
            pv_final = 1
            if nb_nouvelles_videos > 0:
                alertes_incoherences.append((
                    nb_deja, nom_effectif,
                    f"[{nb_deja} contenu(s)] {nom_effectif} ({artiste_id_bd}) : avait déjà plus_de_videos=1 en BD mais +{nb_nouvelles_videos} nouvelle(s) vidéo(s) ajoutée(s) (gardé à 1 car ** pv précisé)."
                ))
            else:
                alertes_incoherences.append((
                    nb_deja, nom_effectif,
                    f"[{nb_deja} contenu(s)] {nom_effectif} ({artiste_id_bd}) : ** pv indiqué alors que plus_de_videos=1 est déjà coché en BD (aucune nouvelle vidéo)."
                ))
        else:
            pv_final = 1
            pv_a_cocher = True

    if pp_demande == 1:
        if pp_bd == 1:
            pp_final = 1
            alertes_incoherences.append((
                nb_deja, nom_effectif,
                f"[{nb_deja} contenu(s)] {nom_effectif} ({artiste_id_bd}) : ** pp indiqué alors que plus_de_photos=1 est déjà coché en BD."
            ))
        else:
            pp_final = 1
            pp_a_cocher = True

    if pv_a_cocher and pp_a_cocher:
        alertes_plus_de_photos_videos.append((
            nb_deja, nom_effectif,
            f"[{nb_deja} contenu(s)] {nom_effectif} ({artiste_id_bd}) : plus_de_photos=1, plus_de_videos=1 -> prêt dans {fichier_sortie_nom}"
        ))
    elif pv_a_cocher:
        alertes_plus_de_videos.append((
            nb_deja, nom_effectif,
            f"[{nb_deja} contenu(s)] {nom_effectif} ({artiste_id_bd}) : plus_de_videos=1 -> prêt dans {fichier_sortie_nom}"
        ))
    elif pp_a_cocher:
        alertes_plus_de_photos.append((
            nb_deja, nom_effectif,
            f"[{nb_deja} contenu(s)] {nom_effectif} ({artiste_id_bd}) : plus_de_photos=1 -> prêt dans {fichier_sortie_nom}"
        ))

    return pv_final, pp_final, reset_pv, pv_a_cocher, pp_a_cocher


def remplacer_entete_bilan(m):
    nom_art = m.group(1).strip()
    suite = (m.group(2) or "").strip()
    entete_etoiles = f"** {suite}" if suite else "**"
    return f"{entete_etoiles}\n{nom_art}"


def traiter_une_page(
    page_cible, fichier_source, fichier_sortie, fichier_rapport,
    conn, cur, a_pv_col, a_pp_col,
    banque_codes, index_dossier_phrases, index_nom_bd, index_ecriture_bd,
    fichiers_bd_set, liens_ct_bd, cache_dl, reserves_noms_run, liens_reels_vus_run,
    ffmpeg_exe, afficher_console_detail=True
):
    table_phrases_defaut = get_table_phrases_page(cur, page_cible)
    if not cur.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table_phrases_defaut,)).fetchone():
        raise SystemExit(f"❌ La table {table_phrases_defaut} (pour {page_cible}) n'existe pas dans bm.db.")

    with open(fichier_source, "r", encoding="utf-8-sig") as f:
        texte_brut = f.read()

    ignores_set = {m.lower() for m in MODELES_A_IGNORER}
    texte_brut = "\n".join(
        l for l in texte_brut.splitlines()
        if l.strip().lower() not in ignores_set
    )

    texte_brut = re.sub(r"(?m)^[ \t]*(?:📊|🔍|📋).*$", "", texte_brut)
    texte_brut = re.sub(r"(?m)^[ \t]*-[ \t]*Artistes avec .*:[ \t]*\d+[ \t]*$", "", texte_brut)

    MOTIF_ENTETE_BILAN = re.compile(
        r"(?m)^[ \t]*\[\d+\s*contenu\(s\)\][ \t]*(.+?)[ \t]*\((?:ancien|nouveau)[ \t]*\|[^)\n]*\)(?:[ \t]+([^\r\n]*\S))?[ \t]*$"
    )
    texte_brut = MOTIF_ENTETE_BILAN.sub(remplacer_entete_bilan, texte_brut)

    MOTIF_ENTETE_ID_SURNOM = re.compile(
        r"(?m)^[ \t]*-?[ \t]*(.+?)[ \t]*\([ \t]*(?:(?:ancien|nouveau)[ \t]*\|[ \t]*)?id[ \t]*:[^|\n]+\|[ \t]*surnom[ \t]*:[^)\n]*\)(?:[ \t]+([^\r\n]*\S))?[ \t]*$"
    )
    texte_brut = MOTIF_ENTETE_ID_SURNOM.sub(remplacer_entete_bilan, texte_brut)

    MOTIF_SEPARATEUR = re.compile(r"(?m)^[ \t]*\*\*([ \t]+[^\r\n]*)?[ \t]*$")
    matches_sep = list(MOTIF_SEPARATEUR.finditer(texte_brut))
    sections_avec_flags = []
    if matches_sep:
        avant = texte_brut[:matches_sep[0].start()]
        if avant.strip():
            sections_avec_flags.append((True, "", avant))
        for i_m, m in enumerate(matches_sep):
            flags_str = (m.group(1) or "").strip()
            fin = matches_sep[i_m + 1].start() if (i_m + 1) < len(matches_sep) else len(texte_brut)
            sections_avec_flags.append((False, flags_str, texte_brut[m.end():fin]))
    elif texte_brut.strip():
        sections_avec_flags.append((True, "", texte_brut))

    blocs_valides = []
    maj_sans_video = []
    alertes_incoherences = []
    alertes_nouveaux_sans_lien = []
    alertes_codes_inconnus = []
    alertes_sans_video = []
    alertes_sans_phrase = []
    alertes_conflits_ecriture = []
    alertes_ecritures_nouvelles = []
    alertes_plus_de_videos = []
    alertes_plus_de_photos = []
    alertes_plus_de_photos_videos = []
    alertes_liens_autre_artiste = []

    # ===================== PHASE 1 : ANALYSE & VALIDATION =====================
    for idx, (est_debut_sans_etoiles, flags_str, sec) in enumerate(sections_avec_flags):
        lignes = [l.strip() for l in sec.splitlines() if l.strip()]
        if not lignes:
            continue

        if est_debut_sans_etoiles:
            nom_suspect = re.sub(r"\s*--+\s*$", "", lignes[0]).strip()
            _, _, _, nb_deja, *_ = trouver_artiste_bd(nom_suspect, index_nom_bd, index_ecriture_bd, page_cible)
            alertes_incoherences.append((
                nb_deja, nom_suspect,
                f"{nom_suspect} : ** manquant au début, bloc ignoré."
            ))
            continue

        plus_de_videos, plus_de_photos = extraire_flags_etoiles(flags_str)

        if (
            len(lignes) >= 2
            and lignes[0].lower().startswith("http")
            and not est_lien_contenu(lignes[0])
            and not est_ligne_media_ou_lien_ou_phrase(lignes[1])
        ):
            lien_debut = lignes[0]
            pos_media = 1
            while pos_media < len(lignes) and not est_ligne_media_ou_lien_ou_phrase(lignes[pos_media]):
                pos_media += 1
            entete_avant = lignes[1:pos_media]
            premier_media_tmp = lignes[pos_media] if pos_media < len(lignes) else ""
            if premier_media_tmp.lower().startswith("http") and est_lien_contenu(premier_media_tmp) and len(entete_avant) >= 2:
                lignes = entete_avant[:-1] + [lien_debut] + entete_avant[-1:] + lignes[pos_media:]
            else:
                lignes = entete_avant + [lien_debut] + lignes[pos_media:]

        if est_ligne_media_ou_lien_ou_phrase(lignes[0]):
            alertes_incoherences.append((
                -1, "",
                f"SECTION #{idx} : nom d'artiste manquant après ** (trouvé {lignes[0]})."
            ))
            continue

        entete = []
        pos = 0
        while pos < len(lignes) and not est_ligne_media_ou_lien_ou_phrase(lignes[pos]):
            entete.append(re.sub(r"\s*--+\s*$", "", lignes[pos]).strip())
            pos += 1

        premier_media = lignes[pos] if pos < len(lignes) else ""
        code_initial_avant_reel = None

        if premier_media.lower().startswith("http") and est_lien_contenu(premier_media):
            if len(entete) < 2:
                alertes_incoherences.append((
                    -1, entete[0] if entete else "",
                    f"{entete[0] if entete else '?'} : code phrase ou nom manquant avant le lien vidéo {premier_media}."
                ))
                continue
            code_initial_avant_reel = entete[-1]
            entete = entete[:-1]

        if len(entete) >= 3:
            alertes_incoherences.append((
                -1, entete[0],
                f"{entete[0]} : trop de lignes ({', '.join(entete)}) avant {premier_media} "
                f"(si {entete[-1]} est un code phrase, {premier_media} est un lien de profil, pas un lien vidéo /reel/ !)."
            ))
            continue

        if len(entete) == 2:
            ecriture_brute = entete[0].strip()
            nom_lu = entete[1].strip()
            nom_nettoye = enlever_accents(nom_lu).lower().strip()
            ecriture = ecriture_brute
        else:
            nom_lu = entete[0].strip()
            nom_nettoye = enlever_accents(nom_lu).lower().strip()
            ecriture = nom_lu if nom_lu != nom_nettoye else "0"

        nom_final = nom_nettoye

        artiste_id_bd, nom_bd, page_bd, nb_deja, art_ec_bd, art_ec2_bd, art_ec3_bd = trouver_artiste_bd(
            nom_final, index_nom_bd, index_ecriture_bd, page_cible
        )
        nom_effectif = nom_bd if nom_bd else nom_final
        page_effective = page_bd if page_bd else page_cible
        table_phrases_art = get_table_phrases_page(cur, page_effective)

        if not cur.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table_phrases_art,)).fetchone():
            alertes_incoherences.append((
                nb_deja, nom_effectif,
                f"{nom_effectif} : la table {table_phrases_art} (pour {page_effective}) n'existe pas dans bm.db -> bloc ignoré."
            ))
            continue

        if artiste_id_bd is not None and ecriture != "0":
            ecritures_actuelles_bd = [
                x.strip() for x in (art_ec_bd, art_ec2_bd, art_ec3_bd)
                if x and x.strip() not in ("", "0")
            ]
            norm_nouvelle = normaliser_texte(ecriture)
            deja_dans_bd = any(normaliser_texte(x) == norm_nouvelle for x in ecritures_actuelles_bd)

            if not deja_dans_bd:
                if not ecritures_actuelles_bd:
                    pris_par_autre = [
                        r for r in index_ecriture_bd.get(norm_nouvelle, [])
                        if r[0] != artiste_id_bd
                    ]
                    if pris_par_autre:
                        autre_nom = pris_par_autre[0][1]
                        alertes_conflits_ecriture.append((
                            nb_deja, nom_effectif,
                            f"{nom_effectif} : l'écriture proposée {ecriture} appartient déjà à {autre_nom} en BD ! Rien n'est modifié."
                        ))
                        ecriture = "0"
                    else:
                        alertes_ecritures_nouvelles.append((
                            nb_deja, nom_effectif,
                            f"{nom_effectif} ({artiste_id_bd}) : n'avait pas d'écriture en BD -> nouvelle écriture enregistrée : {ecriture}"
                        ))
                else:
                    alertes_conflits_ecriture.append((
                        nb_deja, nom_effectif,
                        f"{nom_effectif} ({artiste_id_bd}) a déjà l'écriture {ecritures_actuelles_bd[0]} en BD vs {ecriture} dans le fichier. Par sécurité, rien n'est écrasé !"
                    ))
                    ecriture = "0"

        lien_fb = ""
        contenu_courant = None
        phrase_courante = None
        code_en_attente = code_initial_avant_reel
        contenus_artiste = []
        incoherence_detectee = None

        reste_lignes = lignes[pos:]
        for i_rel, l in enumerate(reste_lignes):
            l_low = l.lower()

            if l_low.startswith("http"):
                phrase_courante = fermer_phrase(phrase_courante, contenu_courant)

                if est_lien_contenu(l):
                    if code_en_attente is not None:
                        if contenu_courant is not None:
                            contenus_artiste.append(contenu_courant)
                        cle_code = normaliser_code(code_en_attente)
                        phrases_du_code = banque_codes.get(cle_code)
                        if not phrases_du_code:
                            alertes_codes_inconnus.append((
                                nb_deja, nom_effectif,
                                f"{nom_effectif} : code phrase inconnu {code_en_attente} (absent de {FICHIER_CODES_PHRASES})."
                            ))
                            phrases_du_code = []
                        contenu_courant = {
                            "mode": "auto_code",
                            "code": code_en_attente,
                            "nom_fichier": "",
                            "fichier": "",
                            "fichier_source_phrases": "",
                            "phrases": list(phrases_du_code),
                            "lien_contenu": l,
                        }
                        code_en_attente = None
                    elif contenu_courant is not None and not contenu_courant["lien_contenu"]:
                        contenu_courant["lien_contenu"] = l
                    else:
                        incoherence_detectee = f"lien vidéo {l} sans code de phrase ni fichier .mp4 au-dessus"
                        break
                else:
                    if code_en_attente is not None:
                        incoherence_detectee = f"code phrase {code_en_attente} suivi d'un lien de PROFIL {l} (pas un lien vidéo /reel/)"
                        break
                    if contenu_courant is None:
                        if not lien_fb:
                            lien_fb = l
                    else:
                        incoherence_detectee = f"nouveau lien de profil {l} après une vidéo (oubli probable de **)"
                        break

            elif l_low.endswith(EXTENSIONS_OK):
                if code_en_attente is not None:
                    incoherence_detectee = f"ligne {code_en_attente} inattendue avant {l}"
                    break
                phrase_courante = fermer_phrase(phrase_courante, contenu_courant)
                if contenu_courant is not None:
                    contenus_artiste.append(contenu_courant)
                contenu_courant = {
                    "mode": "manuel",
                    "code": "",
                    "nom_fichier": l,
                    "fichier": os.path.join(DOSSIER_NOUVEAUX, l),
                    "fichier_source_phrases": "",
                    "phrases": [],
                    "lien_contenu": "",
                }

            elif l.startswith("-"):
                if code_en_attente is not None or contenu_courant is None:
                    incoherence_detectee = f"phrase {l} trouvée avant toute vidéo"
                    break
                phrase_courante = fermer_phrase(phrase_courante, contenu_courant)
                phrase_courante = [l[1:].strip()]

            else:
                suite = reste_lignes[i_rel + 1] if (i_rel + 1) < len(reste_lignes) else ""
                if suite.lower().startswith("http"):
                    phrase_courante = fermer_phrase(phrase_courante, contenu_courant)
                    if est_lien_contenu(suite):
                        code_en_attente = l
                    else:
                        incoherence_detectee = f"code {l} suivi d'un lien de PROFIL {suite} (au lieu d'un lien vidéo /reel/)"
                        break
                elif phrase_courante is not None:
                    phrase_courante.append(l)
                else:
                    incoherence_detectee = f"ligne non reconnue {l} (oubli probable de ** ou lien manquant en dessous)"
                    break

        if code_en_attente is not None and not incoherence_detectee:
            incoherence_detectee = f"code phrase {code_en_attente} sans lien vidéo en dessous"

        if incoherence_detectee:
            alertes_incoherences.append((
                nb_deja, nom_effectif,
                f"[{nb_deja} contenu(s)] {nom_effectif} : {incoherence_detectee} -> bloc ignoré."
            ))
            continue

        phrase_courante = fermer_phrase(phrase_courante, contenu_courant)
        if contenu_courant is not None:
            contenus_artiste.append(contenu_courant)

        if artiste_id_bd is None and not lien_fb:
            alertes_nouveaux_sans_lien.append((
                0, nom_effectif,
                f"{nom_effectif} : NOUVEL artiste sans lien de page Facebook -> NON enregistré."
            ))
            continue

        if not contenus_artiste:
            alertes_incoherences.append((
                nb_deja, nom_effectif,
                f"[{nb_deja} contenu(s)] {nom_effectif} : aucune vidéo trouvée -> artiste ignoré."
            ))
            continue

        blocs_valides.append({
            "nom": nom_effectif,
            "nom_lu": nom_lu,
            "artiste_id_bd": artiste_id_bd,
            "page_effective": page_effective,
            "table_phrases_art": table_phrases_art,
            "nb_deja": nb_deja,
            "ecriture": ecriture,
            "lien_fb": lien_fb,
            "plus_de_videos": plus_de_videos,
            "plus_de_photos": plus_de_photos,
            "contenus": contenus_artiste,
        })

    # ===================== PHASE 2 : NOMS VIDÉOS, BD & TÉLÉCHARGEMENTS =====================
    entrees_finales = []
    artistes_nouveaux = []
    artistes_existants = []
    alertes_deja_enregistres = []
    alertes_absents = []
    alertes_echecs_dl = []

    nb_dl_effectues = 0
    nb_a_deplacer_phrases = 0

    for bloc in blocs_valides:
        nom = bloc["nom"]
        artiste_id_bd = bloc["artiste_id_bd"]
        page_effective = bloc["page_effective"]
        table_phrases_art = bloc["table_phrases_art"]
        nb_deja = bloc["nb_deja"]

        videos_valides = 0
        nb_nouvelles_videos = 0
        codes_utilises = []
        entrees_bloc = []

        for ct in bloc["contenus"]:
            if ct["mode"] == "manuel" and not ct["phrases"]:
                correspondances = index_dossier_phrases.get(ct["nom_fichier"].lower(), [])
                if len(correspondances) > 1:
                    dossiers_trouves = ", ".join(d for _, d in correspondances)
                    alertes_incoherences.append((
                        nb_deja, nom,
                        f"[{nb_deja} contenu(s)] {nom} : {ct['nom_fichier']} trouvée dans plusieurs dossiers de phrases ({dossiers_trouves}) -> ignorée."
                    ))
                    continue
                elif len(correspondances) == 1:
                    chemin_phrases, code_dossier = correspondances[0]
                    ct["code"] = code_dossier
                    phrases_du_code = banque_codes.get(normaliser_code(code_dossier))
                    if not phrases_du_code:
                        alertes_codes_inconnus.append((
                            nb_deja, nom,
                            f"{nom} ({ct['nom_fichier']}) : dossier phrase inconnu {code_dossier} (absent de {FICHIER_CODES_PHRASES})."
                        ))
                        continue
                    ct["phrases"] = list(phrases_du_code)
                    ct["fichier_source_phrases"] = chemin_phrases
                    if not os.path.isfile(ct["fichier"]):
                        nb_a_deplacer_phrases += 1

            if not ct["phrases"]:
                if ct["mode"] == "manuel":
                    telechargee_sans_phrase = False
                    if not os.path.isfile(ct["fichier"]):
                        if TELECHARGER_VIDEOS == 1 and ct["lien_contenu"]:
                            if nb_dl_effectues > 0 and PAUSE_TELECHARGEMENT > 0:
                                time.sleep(PAUSE_TELECHARGEMENT)
                            print(f"⬇️ [{page_cible}] Téléchargement (oubliée) : {nom} -> {ct['nom_fichier']} ...")
                            try:
                                chemin_reel = telecharger_video_ytdlp(ct["lien_contenu"], ct["fichier"], ffmpeg_exe)
                                ct["fichier"] = chemin_reel
                                ct["nom_fichier"] = os.path.basename(chemin_reel)
                                cache_dl[cle_lien_contenu(ct["lien_contenu"])] = chemin_reel
                                nb_dl_effectues += 1
                                telechargee_sans_phrase = True
                                taille_mo = os.path.getsize(chemin_reel) / (1024 * 1024)
                                print(f"   ✅ Téléchargée dans nouveaux ({taille_mo:.2f} Mo)")
                            except Exception as e_dl:
                                alertes_echecs_dl.append((
                                    nb_deja, nom,
                                    f"{nom} ({ct['nom_fichier']}) : échec téléchargement ({ct['lien_contenu']}) -> {e_dl}"
                                ))
                                print(f"   ❌ Échec téléchargement : {e_dl}")
                        else:
                            alertes_absents.append((
                                nb_deja, nom,
                                f"[{nb_deja} contenu(s)] {nom} : fichier {ct['nom_fichier']} absent dans phrases et nouveaux."
                            ))

                    if telechargee_sans_phrase:
                        alertes_sans_phrase.append((
                            nb_deja, nom,
                            f"[{nb_deja} contenu(s)] {nom} : {ct['nom_fichier']} téléchargée dans nouveaux, mais ignorée car AUCUNE phrase - et absente de phrases."
                        ))
                    else:
                        alertes_sans_phrase.append((
                            nb_deja, nom,
                            f"[{nb_deja} contenu(s)] {nom} : vidéo {ct['nom_fichier']} ignorée (AUCUNE phrase - et absente de phrases)."
                        ))
                continue

            code_affiche = ct["code"] if ct["code"] else (ct["nom_fichier"] or "?")

            if ct["lien_contenu"]:
                cle_l = cle_lien_contenu(ct["lien_contenu"])
                if cle_l in liens_reels_vus_run:
                    autre_nom_run, autre_page_run = liens_reels_vus_run[cle_l]
                    if autre_page_run == page_cible:
                        info_ou = f"plus haut dans ce fichier sous {autre_nom_run}"
                    else:
                        info_ou = f"dans la page {autre_page_run} (r {autre_page_run}.txt) sous {autre_nom_run}"
                    alertes_liens_autre_artiste.append((
                        nb_deja, nom,
                        f"le lien vidéo que tu as mis sous {nom} est déjà présent {info_ou}\n\n"
                        f"    lien existe deja\n\n"
                        f"    {nom}\n"
                        f"    {code_affiche}\n"
                        f"    {ct['lien_contenu']}"
                    ))
                    continue
                liens_reels_vus_run[cle_l] = (nom, page_cible)

            deja_en_bd, a_nouvelles_phrases, lien_ajoute, fichier_existant_bd, conflit_autre = verifier_deja_enregistre(
                cur, artiste_id_bd, ct["fichier"], ct["phrases"], ct["lien_contenu"], table_phrases_art, liens_ct_bd
            )

            if conflit_autre:
                cart_id_bd, cfichier_bd, art_nom_bd, art_page_bd = conflit_autre
                nom_fichier_court = os.path.basename(cfichier_bd) if cfichier_bd else "?"
                info_page = f", page : {art_page_bd}" if art_page_bd else ""
                lien_txt = ct["lien_contenu"] if ct["lien_contenu"] else "(sans lien)"
                alertes_liens_autre_artiste.append((
                    nb_deja, nom,
                    f"le lien vidéo que tu as mis sous {nom} existe déjà dans la bd sur {nom_fichier_court}"
                    f" (artiste : {art_nom_bd}{info_page})\n\n"
                    f"    lien existe deja\n\n"
                    f"    {nom}\n"
                    f"    {code_affiche}\n"
                    f"    {lien_txt}"
                ))
                continue

            if ct["mode"] == "auto_code":
                if deja_en_bd and fichier_existant_bd:
                    ct["fichier"] = fichier_existant_bd
                    ct["nom_fichier"] = os.path.basename(fichier_existant_bd)
                else:
                    cle_l = cle_lien_contenu(ct["lien_contenu"])
                    cached = cache_dl.get(cle_l, "")
                    if cached and os.path.isfile(cached) and cached.lower() not in fichiers_bd_set:
                        ct["fichier"] = cached
                        ct["nom_fichier"] = os.path.basename(cached)
                        reserves_noms_run.add(cached.lower())
                    else:
                        nom_f, chemin_f = prochain_fichier_video(nom, DOSSIER_NOUVEAUX, fichiers_bd_set, reserves_noms_run)
                        ct["nom_fichier"] = nom_f
                        ct["fichier"] = chemin_f

            presente_en_phrases = bool(ct.get("fichier_source_phrases") and os.path.isfile(ct["fichier_source_phrases"]))
            if not os.path.isfile(ct["fichier"]) and not presente_en_phrases:
                if TELECHARGER_VIDEOS == 1 and ct["lien_contenu"]:
                    if nb_dl_effectues > 0 and PAUSE_TELECHARGEMENT > 0:
                        time.sleep(PAUSE_TELECHARGEMENT)
                    print(f"⬇️ [{page_cible}] Téléchargement : {nom} -> {ct['nom_fichier']} ...")
                    try:
                        chemin_reel = telecharger_video_ytdlp(ct["lien_contenu"], ct["fichier"], ffmpeg_exe)
                        ct["fichier"] = chemin_reel
                        ct["nom_fichier"] = os.path.basename(chemin_reel)
                        cache_dl[cle_lien_contenu(ct["lien_contenu"])] = chemin_reel
                        nb_dl_effectues += 1
                        taille_mo = os.path.getsize(chemin_reel) / (1024 * 1024)
                        print(f"   ✅ Téléchargé ({taille_mo:.2f} Mo)")
                    except Exception as e_dl:
                        alertes_echecs_dl.append((
                            nb_deja, nom,
                            f"{nom} ({ct['nom_fichier']}) : échec téléchargement ({ct['lien_contenu']}) -> {e_dl}"
                        ))
                        print(f"   ❌ Échec téléchargement : {e_dl}")
                        continue
                else:
                    alertes_absents.append((
                        nb_deja, nom,
                        f"[{nb_deja} contenu(s)] {nom} : fichier {ct['nom_fichier']} absent dans nouveaux."
                    ))

            if deja_en_bd:
                details = []
                if a_nouvelles_phrases:
                    details.append("nouvelles phrases détectées")
                if lien_ajoute:
                    details.append("lien_contenu ajouté en BD")
                suffixe = f" ({', '.join(details)})" if details else ""
                nom_f_court = os.path.basename(ct["nom_fichier"])
                info_lien = f"\n    code : {code_affiche}\n    lien : {ct['lien_contenu']}" if ct["lien_contenu"] else f"\n    code : {code_affiche}"
                alertes_deja_enregistres.append((
                    nb_deja, nom,
                    f"[{nb_deja} contenu(s) au total en BD] {nom} ({page_effective} -> {table_phrases_art}) : "
                    f"{nom_f_court} existe déjà en BD{suffixe}.{info_lien}"
                ))
            else:
                nb_nouvelles_videos += 1

            entrees_bloc.append({
                "nom": nom,
                "ecriture": bloc["ecriture"],
                "lien_fb": bloc["lien_fb"],
                "fichier": ct["fichier"],
                "fichier_source_phrases": ct.get("fichier_source_phrases", ""),
                "lien_contenu": ct["lien_contenu"],
                "plus_de_videos": bloc["plus_de_videos"],
                "plus_de_photos": bloc["plus_de_photos"],
                "phrases": ct["phrases"],
            })
            if ct["code"]:
                codes_utilises.append(ct["code"])
            videos_valides += 1

        if videos_valides == 0:
            alertes_incoherences.append((
                nb_deja, nom,
                f"[{nb_deja} contenu(s)] {nom} : aucune vidéo valide/prête -> artiste ignoré."
            ))
            continue

        pv_final = bloc["plus_de_videos"]
        pp_final = bloc["plus_de_photos"]
        reset_pv = False

        if artiste_id_bd is not None:
            pv_final, pp_final, reset_pv, _, _ = analyser_pv_pp_bd(
                cur, a_pv_col, a_pp_col, artiste_id_bd, nom, nb_deja,
                bloc["plus_de_videos"], bloc["plus_de_photos"], nb_nouvelles_videos, fichier_sortie,
                alertes_plus_de_videos, alertes_plus_de_photos, alertes_plus_de_photos_videos, alertes_incoherences
            )
            for item in entrees_bloc:
                item["plus_de_videos"] = pv_final
                item["plus_de_photos"] = pp_final
        else:
            if pv_final == 1 and pp_final == 1:
                alertes_plus_de_photos_videos.append((
                    0, nom,
                    f"{nom} (nouveau) : plus_de_photos=1, plus_de_videos=1 -> prêt dans {fichier_sortie}"
                ))
            elif pv_final == 1:
                alertes_plus_de_videos.append((
                    0, nom,
                    f"{nom} (nouveau) : plus_de_videos=1 -> prêt dans {fichier_sortie}"
                ))
            elif pp_final == 1:
                alertes_plus_de_photos.append((
                    0, nom,
                    f"{nom} (nouveau) : plus_de_photos=1 -> prêt dans {fichier_sortie}"
                ))

        entrees_finales.extend(entrees_bloc)

        tag_ecriture = f" [écriture: {bloc['ecriture']}]" if bloc["ecriture"] != "0" else ""
        tags_flags = []
        if reset_pv:
            tags_flags.append("pv=1->0")
        elif pv_final == 1:
            tags_flags.append("pv=1")
        if pp_final == 1:
            tags_flags.append("pp=1")
        tag_pvpp = f" [{', '.join(tags_flags)}]" if tags_flags else ""
        tag_page = f" [{page_effective} -> {table_phrases_art}]"
        tag_codes = f" (codes : {', '.join(codes_utilises)})" if codes_utilises else ""
        ligne_info = f"  - {nom}{tag_ecriture}{tag_pvpp}{tag_page} -> +{videos_valides} vidéo(s) prête(s){tag_codes}"

        if nb_deja > 0:
            artistes_existants.append((nom, nb_deja, page_effective, f"  - [{nb_deja} contenu(s) en BD] {nom}{tag_ecriture}{tag_pvpp}{tag_page} -> +{videos_valides} vidéo(s) prête(s){tag_codes}"))
        else:
            artistes_nouveaux.append((nom, ligne_info))

    if nb_dl_effectues > 0:
        with open(CACHE_TELECHARGEMENTS, "w", encoding="utf-8") as f:
            json.dump(cache_dl, f, ensure_ascii=False, indent=2)

    conn.commit()

    # Écriture du fichier de sortie de la page
    dossier_s = os.path.dirname(fichier_sortie)
    if dossier_s:
        os.makedirs(dossier_s, exist_ok=True)

    lignes_py = [
        f'PAGE_CODE = "{page_cible}"\n',
        "nouveaux_artistes = ["
    ]
    for item in entrees_finales:
        lignes_py.append("    {")
        lignes_py.append(f'        "nom": {json.dumps(item["nom"], ensure_ascii=False)},')
        lignes_py.append(f'        "ecriture": {json.dumps(item["ecriture"], ensure_ascii=False)},')
        lignes_py.append(f'        "lien_fb": {json.dumps(item["lien_fb"], ensure_ascii=False)},')
        lignes_py.append(f'        "fichier": r"{item["fichier"]}",')
        if item["fichier_source_phrases"]:
            lignes_py.append(f'        "fichier_source_phrases": r"{item["fichier_source_phrases"]}",')
        lignes_py.append(f'        "lien_contenu": {json.dumps(item["lien_contenu"], ensure_ascii=False)},')
        lignes_py.append(f'        "plus_de_videos": {item["plus_de_videos"]},')
        lignes_py.append(f'        "plus_de_photos": {item["plus_de_photos"]},')
        lignes_py.append(f'        "phrases": {json.dumps(item["phrases"], ensure_ascii=False)}')
        lignes_py.append("    },")
    lignes_py.append("]\n")

    lignes_py.append("maj_sans_video = [")
    for item in maj_sans_video:
        lignes_py.append("    {")
        lignes_py.append(f'        "artiste_id": {json.dumps(item["artiste_id"], ensure_ascii=False)},')
        lignes_py.append(f'        "nom": {json.dumps(item["nom"], ensure_ascii=False)},')
        lignes_py.append(f'        "plus_de_videos": {item["plus_de_videos"]},')
        lignes_py.append(f'        "plus_de_photos": {item["plus_de_photos"]},')
        lignes_py.append("    },")
    lignes_py.append("]\n")

    with open(fichier_sortie, "w", encoding="utf-8") as f:
        f.write("\n".join(lignes_py))

    # Construction du rapport détaillé de la page (sans apostrophes autour des noms/codes/fichiers)
    rapport_lignes = [f"📄 RAPPORT PAGE : {page_cible} | Source : {fichier_source} | Sortie : {fichier_sortie}"]

    def ajouter_categorie(titre, liste):
        if liste:
            liste.sort(key=lambda x: (x[0], x[1].lower()))
            rapport_lignes.append(f"\n=== {titre} ({len(liste)}) ===")
            for _, _, msg in liste:
                rapport_lignes.append(f"  - {msg}")

    if artistes_existants:
        rapport_lignes.append(f"\n=== 👤 ARTISTES DÉJÀ EN BD (À RECHARGER) ({len(artistes_existants)}) ===")
        for _, _, _, ligne in sorted(artistes_existants, key=lambda x: x[0].lower()):
            rapport_lignes.append(ligne)

    if artistes_nouveaux:
        rapport_lignes.append(f"\n=== 🆕 NOUVEAUX ARTISTES (JAMAIS EN BD) ({len(artistes_nouveaux)}) ===")
        for _, ligne in sorted(artistes_nouveaux, key=lambda x: x[0].lower()):
            rapport_lignes.append(ligne)

    ajouter_categorie("Artiste(s) qui n'a plus de videos", alertes_plus_de_videos)
    ajouter_categorie("Artiste(s) qui n'a plus de photos", alertes_plus_de_photos)
    ajouter_categorie("Artiste(s) qui n'a plus de photos, plus de videos (pp pv)", alertes_plus_de_photos_videos)
    ajouter_categorie("✍️ NOUVELLES ÉCRITURES À ENREGISTRER", alertes_ecritures_nouvelles)
    ajouter_categorie("🚨 CONFLITS D'ÉCRITURE (NON MODIFIÉS PAR SÉCURITÉ)", alertes_conflits_ecriture)
    ajouter_categorie("🚫 NOUVEAUX SANS LIEN DE PAGE (NON ENREGISTRÉS)", alertes_nouveaux_sans_lien)
    ajouter_categorie("🔑 CODES PHRASES INCONNUS", alertes_codes_inconnus)
    ajouter_categorie("🔗 LIEN EXISTE DÉJÀ EN BD (AUTRE ARTISTE / DOUBLON)", alertes_liens_autre_artiste)
    ajouter_categorie("🚫 INCOHÉRENCES / BLOCS IGNORÉS", alertes_incoherences)
    ajouter_categorie("❌ ÉCHECS DE TÉLÉCHARGEMENT", alertes_echecs_dl)
    ajouter_categorie("⏭️ DÉJÀ ENREGISTRÉS EN BD", alertes_deja_enregistres)
    ajouter_categorie("🎬 ARTISTES SANS AUCUNE VIDÉO", alertes_sans_video)
    ajouter_categorie("⚠️ VIDÉOS IGNORÉES (SANS PHRASE -)", alertes_sans_phrase)
    ajouter_categorie("📁 FICHIERS ABSENTS SUR LE DISQUE", alertes_absents)

    rapport_lignes.append("\n=== 📊 GRANDES LIGNES (RÉSUMÉ PAR CAS) ===")
    if artistes_existants:
        details_ex = ", ".join(f"{nom} ({nb} en BD, page={p})" for nom, nb, p, _ in sorted(artistes_existants, key=lambda x: x[0].lower()))
        rapport_lignes.append(f"  👤 Artistes DÉJÀ en BD ({len(artistes_existants)})  : {details_ex}")
    else:
        rapport_lignes.append("  👤 Artistes DÉJÀ en BD (0)       : aucun (100% nouveaux)")

    rapport_lignes.append(f"  🆕 Nouveaux artistes ({len(artistes_nouveaux)})        : {len(entrees_finales)} vidéo(s) prêtes au total")
    rapport_lignes.append(f"  ⬇️ Vidéos téléchargées           : {nb_dl_effectues}")
    rapport_lignes.append(f"  📦 Trouvées dans phrases (à déplacer par ajouter-artistes) : {nb_a_deplacer_phrases}")

    if alertes_plus_de_videos:
        noms_pv = ", ".join(nom for _, nom, _ in sorted(alertes_plus_de_videos, key=lambda x: x[1].lower()))
        rapport_lignes.append(f"  Artiste(s) qui n'a plus de videos ({len(alertes_plus_de_videos)}) : {noms_pv}")
    else:
        rapport_lignes.append("  Artiste(s) qui n'a plus de videos     : 0")

    if alertes_plus_de_photos:
        noms_pp = ", ".join(nom for _, nom, _ in sorted(alertes_plus_de_photos, key=lambda x: x[1].lower()))
        rapport_lignes.append(f"  Artiste(s) qui n'a plus de photos ({len(alertes_plus_de_photos)}) : {noms_pp}")
    else:
        rapport_lignes.append("  Artiste(s) qui n'a plus de photos     : 0")

    if alertes_plus_de_photos_videos:
        noms_pppv = ", ".join(nom for _, nom, _ in sorted(alertes_plus_de_photos_videos, key=lambda x: x[1].lower()))
        rapport_lignes.append(f"  Artiste(s) qui n'a plus de photos, plus de videos (pp pv) ({len(alertes_plus_de_photos_videos)}) : {noms_pppv}")
    else:
        rapport_lignes.append("  Artiste(s) qui n'a plus de photos, plus de videos (pp pv) : 0")

    rapport_lignes.append(f"  ✍️ Écritures à compléter         : {len(alertes_ecritures_nouvelles)}")
    rapport_lignes.append(f"  🚨 Conflits écriture (bloqués)   : {len(alertes_conflits_ecriture)}")
    rapport_lignes.append(f"  🚫 Nouveaux sans lien (bloqués)  : {len(alertes_nouveaux_sans_lien)}")
    rapport_lignes.append(f"  🔑 Codes phrases inconnus        : {len(alertes_codes_inconnus)}")

    if alertes_liens_autre_artiste:
        noms_liens = ", ".join(nom for _, nom, _ in sorted(alertes_liens_autre_artiste, key=lambda x: x[1].lower()))
        rapport_lignes.append(f"  🔗 Liens existants (bloqués) ({len(alertes_liens_autre_artiste)}) : {noms_liens}")
    else:
        rapport_lignes.append("  🔗 Liens existants (bloqués)     : 0")

    if alertes_incoherences:
        rapport_lignes.append(f"  🚫 Incohérences ({len(alertes_incoherences)})           : à vérifier dans la liste ci-dessus !")
    else:
        rapport_lignes.append("  🚫 Incohérences                  : 0")

    if alertes_deja_enregistres:
        vids_deja = ", ".join(f"{nom}" for _, nom, _ in alertes_deja_enregistres)
        rapport_lignes.append(f"  ⏭️ Vidéos déjà en BD ({len(alertes_deja_enregistres)})    : {vids_deja}")
    else:
        rapport_lignes.append("  ⏭️ Vidéos déjà en BD             : 0")

    rapport_lignes.append(f"  📁 Fichiers absents sur disque   : {len(alertes_absents)}")
    rapport_lignes.append(f"\n📄 Fichier : {fichier_source} | Page par défaut (si nouveau) : {page_cible} ({table_phrases_defaut})")
    rapport_lignes.append(f"📚 Codes phrases : {FICHIER_CODES_PHRASES} | Dossier phrases : {DOSSIER_PHRASES} ({len(index_dossier_phrases)} fichier(s) indexé(s))")
    rapport_lignes.append(f"✅ Terminé : {len(entrees_finales)} vidéo(s) prêtes dans {fichier_sortie} (lance ensuite ajouter-artistes.py)")

    texte_rapport = sans_guillemets("\n".join(rapport_lignes))
    if fichier_rapport:
        dossier_r = os.path.dirname(fichier_rapport)
        if dossier_r:
            os.makedirs(dossier_r, exist_ok=True)
        with open(fichier_rapport, "w", encoding="utf-8") as f:
            f.write(texte_rapport)

    if afficher_console_detail:
        print(texte_rapport)

    nb_problemes = (
        len(alertes_incoherences)
        + len(alertes_codes_inconnus)
        + len(alertes_conflits_ecriture)
        + len(alertes_nouveaux_sans_lien)
        + len(alertes_liens_autre_artiste)
        + len(alertes_echecs_dl)
        + len(alertes_sans_phrase)
        + len(alertes_absents)
    )

    return {
        "page": page_cible,
        "status": "ok",
        "fichier_source": fichier_source,
        "fichier_sortie": fichier_sortie,
        "fichier_rapport": fichier_rapport,
        "nb_artistes": len(artistes_existants) + len(artistes_nouveaux),
        "nb_existants": len(artistes_existants),
        "nb_nouveaux": len(artistes_nouveaux),
        "nb_videos": len(entrees_finales),
        "nb_dl": nb_dl_effectues,
        "nb_problemes": nb_problemes,
        "nb_incoherences": len(alertes_incoherences),
        "nb_codes_inconnus": len(alertes_codes_inconnus),
        "nb_liens_bloques": len(alertes_liens_autre_artiste),
        "nb_conflits_ecriture": len(alertes_conflits_ecriture),
        "nb_sans_lien": len(alertes_nouveaux_sans_lien),
        "nb_echecs_dl": len(alertes_echecs_dl),
    }


# ===================== INITIALISATION GLOBALE =====================
os.makedirs(DOSSIER_SORTIES, exist_ok=True)
banque_codes, erreurs_codes = charger_codes_phrases(FICHIER_CODES_PHRASES)
index_dossier_phrases = indexer_dossier_phrases(DOSSIER_PHRASES)

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

cols_contenus = [c[1] for c in cur.execute("PRAGMA table_info(contenus)").fetchall()]
if "lien_contenu" not in cols_contenus:
    cur.execute("ALTER TABLE contenus ADD COLUMN lien_contenu TEXT DEFAULT ''")
    conn.commit()

cols_artistes = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
a_pv_col = "plus_de_videos" in cols_artistes
a_pp_col = "plus_de_photos" in cols_artistes

os.makedirs(DOSSIER_NOUVEAUX, exist_ok=True)
index_nom_bd, index_ecriture_bd = indexer_artistes_bd(cur)

fichiers_bd_set = set()
liens_ct_bd = {}
for cid, cart_id, cfichier, clien, cart_nom, cart_page in cur.execute("""
    SELECT c.id, c.artiste_id, c.fichier, COALESCE(c.lien_contenu, ''),
           COALESCE(a.nom, c.artiste_id), COALESCE(a.page_code, '')
    FROM contenus c
    LEFT JOIN artistes a ON a.id = c.artiste_id
""").fetchall():
    if cfichier:
        fichiers_bd_set.add(cfichier.lower())
    if clien:
        liens_ct_bd[cle_lien_contenu(clien)] = (cid, cart_id, cfichier, clien, cart_nom, cart_page)

cache_dl = {}
if os.path.isfile(CACHE_TELECHARGEMENTS):
    try:
        with open(CACHE_TELECHARGEMENTS, "r", encoding="utf-8") as f:
            cache_dl = json.load(f)
    except Exception:
        cache_dl = {}

ffmpeg_exe = trouver_ffmpeg() if TELECHARGER_VIDEOS == 1 else None
reserves_noms_run = set()
liens_reels_vus_run = {}

if erreurs_codes:
    print(f"⚠️ {len(erreurs_codes)} erreur(s) dans {FICHIER_CODES_PHRASES} :")
    for err in erreurs_codes:
        print(f"  - {sans_guillemets(err)}")
    print()

# ===================== EXÉCUTION =====================
if multi_pages == 1:
    pages_bd = [r[0] for r in cur.execute("SELECT page_code FROM pages").fetchall()]
    map_pages_bd = {p.lower(): p for p in pages_bd}

    pages_fichier = lire_pages_actives(FICHIER_PAGES_PARALLELE)
    if pages_fichier is None:
        conn.close()
        raise SystemExit(f"❌ Fichier introuvable : {FICHIER_PAGES_PARALLELE}")
    if not pages_fichier:
        conn.close()
        raise SystemExit(f"ℹ️ Aucune page activée (= 1) dans {FICHIER_PAGES_PARALLELE}.")

    pages_a_traiter = []
    for p in pages_fichier:
        if p.lower() in map_pages_bd:
            pages_a_traiter.append(map_pages_bd[p.lower()])
        else:
            print(f"⚠️ Page {p} (dans {FICHIER_PAGES_PARALLELE}) absente de la table pages -> ignorée.")
    if not pages_a_traiter:
        conn.close()
        raise SystemExit(f"❌ Aucune page valide trouvée dans {FICHIER_PAGES_PARALLELE}.")

    print(f"🚀 MODE MULTI-PAGES — {len(pages_a_traiter)} page(s) : {', '.join(pages_a_traiter)}")
    print(f"📁 Dossier de sortie : {DOSSIER_SORTIES}\n")
    bilans = []
    rapports_a_ouvrir = []

    for idx_pg, pg in enumerate(pages_a_traiter, start=1):
        f_source = f"r {pg}.txt"
        f_sortie = os.path.join(DOSSIER_SORTIES, f"{pg}{SUFFIXE_SORTIE}")
        f_rapport = os.path.join(DOSSIER_SORTIES, f"{pg}{SUFFIXE_RAPPORT}")

        if not os.path.isfile(f_source) or os.path.getsize(f_source) == 0:
            print(f"⏭️ [{idx_pg}/{len(pages_a_traiter)}] {pg} : {f_source} absent ou vide (ignoré).")
            bilans.append({"page": pg, "status": "skip", "fichier_source": f_source})
            continue

        print(f"🔄 [{idx_pg}/{len(pages_a_traiter)}] Traitement de {pg} ({f_source} -> {f_sortie})...")
        res = traiter_une_page(
            pg, f_source, f_sortie, f_rapport,
            conn, cur, a_pv_col, a_pp_col,
            banque_codes, index_dossier_phrases, index_nom_bd, index_ecriture_bd,
            fichiers_bd_set, liens_ct_bd, cache_dl, reserves_noms_run, liens_reels_vus_run,
            ffmpeg_exe, afficher_console_detail=False
        )
        bilans.append(res)

        if res["nb_problemes"] > 0:
            print(f"   ⚠️ {res['nb_artistes']} artiste(s), {res['nb_videos']} vidéo(s) prête(s) | {res['nb_problemes']} problème(s) -> {f_rapport}")
        else:
            print(f"   ✅ {res['nb_artistes']} artiste(s), {res['nb_videos']} vidéo(s) prête(s) | 0 problème -> {f_sortie}")

        if ouvrir_rapports == 1 and (ouvrir_seulement_problemes == 0 or res["nb_problemes"] > 0):
            rapports_a_ouvrir.append(f_rapport)

    conn.close()

    total_videos = sum(b.get("nb_videos", 0) for b in bilans if b["status"] == "ok")
    total_dl = sum(b.get("nb_dl", 0) for b in bilans if b["status"] == "ok")
    total_prob = sum(b.get("nb_problemes", 0) for b in bilans if b["status"] == "ok")

    print("\n" + "=" * 65)
    print(f"📊 BILAN GLOBAL — {len(pages_a_traiter)} page(s) (sorties dans {DOSSIER_SORTIES}) :\n")
    for b in bilans:
        if b["status"] == "skip":
            print(f"  - {b['page']:<6} : ⏭️ {b['fichier_source']} absent/vide (ignoré)")
        else:
            details_p = []
            if b["nb_incoherences"]:
                details_p.append(f"{b['nb_incoherences']} incoh.")
            if b["nb_codes_inconnus"]:
                details_p.append(f"{b['nb_codes_inconnus']} code inconnu")
            if b["nb_liens_bloques"]:
                details_p.append(f"{b['nb_liens_bloques']} lien doublon")
            if b["nb_conflits_ecriture"]:
                details_p.append(f"{b['nb_conflits_ecriture']} conflit écriture")
            if b["nb_sans_lien"]:
                details_p.append(f"{b['nb_sans_lien']} sans lien")
            if b["nb_echecs_dl"]:
                details_p.append(f"{b['nb_echecs_dl']} échec DL")
            txt_p = f"⚠️ {b['nb_problemes']} problème(s) ({', '.join(details_p)})" if b["nb_problemes"] > 0 else "✅ 0 problème"
            print(
                f"  - {b['page']:<6} : {b['nb_artistes']} artiste(s) | {b['nb_videos']} vidéo(s) prête(s) | {txt_p} -> {b['fichier_rapport']}"
            )
    print("-" * 65)
    print(f"🏁 TOTAL : {total_videos} vidéo(s) prête(s) | {total_dl} téléchargée(s) | {total_prob} problème(s) à vérifier")
    if erreurs_codes:
        print(f"⚠️ Erreurs dans {FICHIER_CODES_PHRASES} : {len(erreurs_codes)}")

    for ch in rapports_a_ouvrir:
        ouvrir_bloc_notes(ch)

else:
    fichier_source = autres_liste.strip() if mode_autres_liste == 1 else FICHIER_NOTES
    if not fichier_source:
        conn.close()
        raise SystemExit("❌ Le nom du fichier dans autres_liste est vide.")
    if not os.path.isfile(fichier_source):
        conn.close()
        raise SystemExit(f"❌ Fichier introuvable : {fichier_source}")

    f_rapport = os.path.join(DOSSIER_SORTIES, f"{PAGE_CODE}{SUFFIXE_RAPPORT}")
    traiter_une_page(
        PAGE_CODE, fichier_source, FICHIER_SORTIE, f_rapport,
        conn, cur, a_pv_col, a_pp_col,
        banque_codes, index_dossier_phrases, index_nom_bd, index_ecriture_bd,
        fichiers_bd_set, liens_ct_bd, cache_dl, reserves_noms_run, liens_reels_vus_run,
        ffmpeg_exe, afficher_console_detail=True
    )
    conn.close()