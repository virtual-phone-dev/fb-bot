import glob
import os
import re
import sqlite3
import subprocess
import sys
import unicodedata

# ======================= CONFIG =======================
compter_artistes_par_fichier = 1   # 1 = classe tous les 'r *.txt' (moins d'artistes en haut) | 0 = mode normal sur FICHIER
FICHIER = "r bm.txt"               # ou lance : python compter-artiste.py "r bmmg2.txt"
FICHIER_SORTIE_RAFALES = "compter-rafales.txt"
OUVRIR_BLOC_NOTES = 1              # 1 = ouvre compter-rafales.txt dans le Bloc-notes | 0 = console uniquement
DB_PATH = "bm.db"
VERIFIER_BD = 1                    # 1 = signale si un artiste/lien existe déjà dans bm.db | 0 = non
VERIFIER_DISQUE = 0                # 1 = vérifie si les .mp4 existent déjà dans DOSSIER_NOUVEAUX | 0 = non
DOSSIER_NOUVEAUX = r"C:\autres logiciels\blue music\nouveaux"
MODELES_A_IGNORER = {"1.mp4", "2.mp4", "3.mp4"}   # bloc modèle ignoré partout dans le fichier
# ======================================================

if compter_artistes_par_fichier not in (0, 1):
    raise SystemExit("❌ 'compter_artistes_par_fichier' doit valoir 0 ou 1.")
if OUVRIR_BLOC_NOTES not in (0, 1):
    raise SystemExit("❌ 'OUVRIR_BLOC_NOTES' doit valoir 0 ou 1.")

if len(sys.argv) > 1:
    FICHIER = sys.argv[1]
    compter_artistes_par_fichier = 0

EXTENSIONS_OK = (".mp4", ".mov", ".avi", ".mkv", ".jpg", ".jpeg", ".png", ".webp")
MOTIF_SEPARATEUR = re.compile(r"(?m)^[ \t]*\*\*(?:[ \t]+[^\r\n]*)?[ \t]*$")
MOTIF_ENTETE_BILAN = re.compile(
    r"(?m)^[ \t]*\[\d+\s*contenu\(s\)\][ \t]*(.+?)[ \t]*\((?:ancien|nouveau)[ \t]*\|[^)\n]*\)(?:[ \t]+([^\r\n]*\S))?[ \t]*$"
)
MOTIF_ENTETE_ID_SURNOM = re.compile(
    r"(?m)^[ \t]*-?[ \t]*(.+?)[ \t]*\([ \t]*(?:(?:ancien|nouveau)[ \t]*\|[ \t]*)?id[ \t]*:[^|\n]+\|[ \t]*surnom[ \t]*:[^)\n]*\)(?:[ \t]+([^\r\n]*\S))?[ \t]*$"
)


def ouvrir_bloc_notes(chemin):
    if not os.path.isfile(chemin):
        return
    try:
        subprocess.Popen(["notepad.exe", chemin])
    except Exception:
        if hasattr(os, "startfile"):
            os.startfile(chemin)


def normaliser(texte):
    return unicodedata.normalize("NFKC", texte).lower().strip()


def cle_lien(url):
    if not url:
        return None
    m = re.search(r"[?&]id=(\d+)", url)
    if m:
        return "id:" + m.group(1)
    m = re.match(r"https?://(?:www\.|m\.|web\.)?(?:facebook|fb)\.com/([^/?#]+)", url.strip(), re.IGNORECASE)
    if m and m.group(1).lower() not in ("profile.php", "reel", "share", "watch", "videos", "photo", "photo.php"):
        return "u:" + m.group(1).lower()
    return None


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
    return any(x in u for x in ("/reel/", "/videos/", "/watch", "/photo", "/share/", "/posts/", "permalink.php", "story.php", "fb.watch"))


def est_lien_profil(ligne):
    return ligne.lower().startswith("http") and not est_lien_contenu(ligne)


def est_media_lien_ou_phrase(ligne):
    l_low = ligne.lower()
    return l_low.startswith("http") or l_low.endswith(EXTENSIONS_OK) or ligne.startswith("-")


def reorganiser_entete_lien_debut(lignes):
    """Si un bloc commence par lien_profil puis nom, replace lien_profil après le nom/écriture."""
    if (
        len(lignes) >= 2
        and est_lien_profil(lignes[0])
        and not est_media_lien_ou_phrase(lignes[1])
    ):
        lien_debut = lignes[0]
        pos_media = 1
        while pos_media < len(lignes) and not est_media_lien_ou_phrase(lignes[pos_media]):
            pos_media += 1
        entete_avant = lignes[1:pos_media]
        premier_media = lignes[pos_media] if pos_media < len(lignes) else ""
        if premier_media.lower().startswith("http") and est_lien_contenu(premier_media) and len(entete_avant) >= 2:
            return entete_avant[:-1] + [lien_debut] + entete_avant[-1:] + lignes[pos_media:]
        return entete_avant + [lien_debut] + lignes[pos_media:]
    return lignes


def remplacer_entete(m):
    nom = m.group(1).strip()
    suite = (m.group(2) or "").strip()
    entete = f"** {suite}" if suite else "**"
    return f"{entete}\n{nom}"


def analyser_rafale_resume(chemin):
    with open(chemin, "r", encoding="utf-8-sig") as f:
        texte = f.read()

    ignores = {m.lower() for m in MODELES_A_IGNORER}
    lignes_filtrees = []
    for l in texte.splitlines():
        ls = l.strip()
        if not ls:
            lignes_filtrees.append("")
            continue
        if ls.lower() in ignores:
            continue
        if ls.startswith(("📊", "🔍", "📋", "#")):
            continue
        if re.match(r"^-\s*Artistes avec\b.*:\s*\d+\s*$", ls, re.IGNORECASE):
            continue
        lignes_filtrees.append(l)

    texte_propre = "\n".join(lignes_filtrees)
    texte_propre = MOTIF_ENTETE_BILAN.sub(remplacer_entete, texte_propre)
    texte_propre = MOTIF_ENTETE_ID_SURNOM.sub(remplacer_entete, texte_propre)

    if not texte_propre.strip():
        return 0, []

    sections = MOTIF_SEPARATEUR.split(texte_propre)
    premiere_ligne = next((l.strip() for l in texte_propre.splitlines() if l.strip()), "")
    debut_sans_etoiles = not bool(MOTIF_SEPARATEUR.match(premiere_ligne))

    nb_artistes = 0
    remarques = []

    for idx, sec in enumerate(sections):
        lignes = [l.strip() for l in sec.splitlines() if l.strip()]
        if not lignes:
            continue

        if idx == 0 and debut_sans_etoiles:
            remarques.append(f"début sans '**' ({lignes[0][:30]})")
            continue

        if est_lien_profil(lignes[0]):
            pos_m = 1
            while pos_m < len(lignes) and not est_media_lien_ou_phrase(lignes[pos_m]):
                pos_m += 1
            # Si on a seulement [lien_profil, code_video, reel] sans nom d'artiste
            if pos_m < len(lignes) and est_lien_contenu(lignes[pos_m]) and (pos_m - 1) < 2:
                remarques.append(f"bloc #{idx} sans nom")
                continue

        lignes = reorganiser_entete_lien_debut(lignes)

        if est_media_lien_ou_phrase(lignes[0]):
            remarques.append(f"bloc #{idx} sans nom")
            continue

        nb_artistes += 1

    return nb_artistes, remarques


def compter_tous_fichiers_rafales():
    fichiers = sorted(glob.glob("r *.txt"), key=lambda x: x.lower())
    if not fichiers:
        print("⚠️ Aucun fichier de rafale ('r *.txt') trouvé dans ce dossier.")
        return

    resultats = []
    for chemin in fichiers:
        try:
            nb_art, remarques = analyser_rafale_resume(chemin)
            resultats.append({
                "fichier": os.path.basename(chemin),
                "artistes": nb_art,
                "remarques": remarques,
            })
        except Exception as e:
            resultats.append({
                "fichier": os.path.basename(chemin),
                "artistes": -1,
                "remarques": [f"erreur lecture : {e}"],
            })

    resultats.sort(key=lambda x: (x["artistes"], x["fichier"].lower()))

    largeur_nom = max(len("Fichier"), max(len(r["fichier"]) for r in resultats))
    lignes_sortie = [
        f"📊 CLASSEMENT DES RAFALES ({len(resultats)} fichier(s) — moins d'artistes en haut)",
        "",
        f"{'#':>2} | {'Fichier':<{largeur_nom}} | {'Artistes':>8} | Remarques",
        "-" * (largeur_nom + 32),
    ]

    total_art = 0
    for i, r in enumerate(resultats, start=1):
        art_txt = str(r["artistes"]) if r["artistes"] >= 0 else "ERR"
        if r["artistes"] > 0:
            total_art += r["artistes"]
        rem = ", ".join(r["remarques"]) if r["remarques"] else ""
        lignes_sortie.append(f"{i:>2} | {r['fichier']:<{largeur_nom}} | {art_txt:>8} | {rem}")

    lignes_sortie.append("-" * (largeur_nom + 32))
    lignes_sortie.append(f"{'':>2} | {'TOTAL':<{largeur_nom}} | {total_art:>8} |")

    texte_complet = "\n".join(lignes_sortie) + "\n"
    print(texte_complet)

    with open(FICHIER_SORTIE_RAFALES, "w", encoding="utf-8") as f:
        f.write(texte_complet)

    if OUVRIR_BLOC_NOTES == 1:
        ouvrir_bloc_notes(FICHIER_SORTIE_RAFALES)


if compter_artistes_par_fichier == 1:
    compter_tous_fichiers_rafales()
    raise SystemExit(0)

# ======================= MODE NORMAL (1 SEUL FICHIER) =======================
try:
    with open(FICHIER, "r", encoding="utf-8-sig") as f:
        texte_brut = f.read()
except FileNotFoundError:
    raise SystemExit(f"❌ Fichier introuvable : '{FICHIER}'")

ignores_set = {m.lower() for m in MODELES_A_IGNORER}
texte_brut = "\n".join(
    l for l in texte_brut.splitlines()
    if l.strip().lower() not in ignores_set
)

texte_brut = MOTIF_ENTETE_BILAN.sub(remplacer_entete, texte_brut)
texte_brut = MOTIF_ENTETE_ID_SURNOM.sub(remplacer_entete, texte_brut)

lignes_non_vides = [l.strip() for l in texte_brut.splitlines() if l.strip()]
if not lignes_non_vides:
    raise SystemExit(f"⚠️ Le fichier '{FICHIER}' est vide (0 artiste).")

incoherences = []
debut_sans_etoiles = not bool(MOTIF_SEPARATEUR.match(lignes_non_vides[0]))
if debut_sans_etoiles:
    incoherences.append("Le fichier ne commence pas par '**'.")

sections = MOTIF_SEPARATEUR.split(texte_brut)

artistes = []
noms_vus = {}
liens_vus = {}
fichiers_vus = {}
liens_contenus_vus = {}

for idx, sec in enumerate(sections):
    lignes = [l.strip() for l in sec.splitlines() if l.strip()]
    if not lignes:
        continue

    if idx == 0 and debut_sans_etoiles:
        incoherences.append(f"Bloc avant le premier '**' ignoré (commence par '{lignes[0]}').")
        continue

    lignes = reorganiser_entete_lien_debut(lignes)

    if est_media_lien_ou_phrase(lignes[0]):
        incoherences.append(f"Section #{idx} : nom d'artiste manquant après '**' (trouvé '{lignes[0]}').")
        continue

    entete = []
    pos = 0
    while pos < len(lignes) and not est_media_lien_ou_phrase(lignes[pos]):
        entete.append(re.sub(r"\s*--+\s*$", "", lignes[pos]).strip())
        pos += 1

    premier_media = lignes[pos] if pos < len(lignes) else ""
    code_initial_avant_reel = None
    if premier_media.lower().startswith("http") and est_lien_contenu(premier_media):
        if len(entete) < 2:
            incoherences.append(
                f"'{entete[0] if entete else '?'}' : code phrase ou nom manquant avant le lien vidéo '{premier_media}'."
            )
            continue
        code_initial_avant_reel = entete[-1]
        entete = entete[:-1]

    if len(entete) > 2:
        incoherences.append(
            f"Trop de lignes d'en-tête ({len(entete)}) autour de '{entete[0]}' : {entete} (oubli probable de '**')."
        )
        ecriture, nom = entete[0], entete[1]
    elif len(entete) == 2:
        ecriture, nom = entete[0], entete[1]
    else:
        ecriture, nom = "0", entete[0]

    liens_profil = []
    videos = []
    video_courante = None
    phrase_courante = None
    code_en_attente = code_initial_avant_reel
    phrases_orphelines = False
    lignes_suspectes = []

    for i_rel, l in enumerate(lignes[pos:]):
        l_low = l.lower()
        suite = lignes[pos + i_rel + 1] if (pos + i_rel + 1) < len(lignes) else ""

        if l_low.startswith("http"):
            if phrase_courante is not None and video_courante is not None:
                video_courante["phrases"].append("\n".join(phrase_courante))
                phrase_courante = None

            if est_lien_contenu(l):
                if code_en_attente is not None:
                    if video_courante is not None:
                        videos.append(video_courante)
                    video_courante = {
                        "mode": "auto_code",
                        "nom_fichier": "",
                        "code": code_en_attente,
                        "phrases": [],
                        "lien_contenu": l,
                    }
                    code_en_attente = None
                elif video_courante is not None and not video_courante["lien_contenu"]:
                    video_courante["lien_contenu"] = l
                else:
                    incoherences.append(f"'{nom}' : lien vidéo '{l}' sans code ni fichier au-dessus.")
            else:
                if code_en_attente is not None:
                    incoherences.append(
                        f"'{nom}' : code '{code_en_attente}' suivi d'un lien de profil ({l}) — oubli probable de '**' !"
                    )
                    code_en_attente = None
                if video_courante is not None:
                    incoherences.append(
                        f"'{nom}' : nouveau lien de profil trouvé après une vidéo ({l}) — oubli probable de '**' !"
                    )
                liens_profil.append(l)

        elif l_low.endswith(EXTENSIONS_OK):
            if code_en_attente is not None:
                incoherences.append(f"'{nom}' : ligne '{code_en_attente}' inattendue avant '{l}'.")
                code_en_attente = None
            if phrase_courante is not None and video_courante is not None:
                video_courante["phrases"].append("\n".join(phrase_courante))
                phrase_courante = None
            if video_courante is not None:
                videos.append(video_courante)
            video_courante = {
                "mode": "manuel",
                "nom_fichier": l,
                "code": "",
                "phrases": [],
                "lien_contenu": "",
            }

        elif l.startswith("-"):
            if code_en_attente is not None or video_courante is None:
                phrases_orphelines = True
                continue
            if phrase_courante is not None:
                video_courante["phrases"].append("\n".join(phrase_courante))
            phrase_courante = [l[1:].strip()]

        else:
            if suite.lower().startswith("http"):
                if phrase_courante is not None and video_courante is not None:
                    video_courante["phrases"].append("\n".join(phrase_courante))
                    phrase_courante = None
                if est_lien_contenu(suite):
                    code_en_attente = l
                else:
                    incoherences.append(
                        f"'{nom}' : '{l}' suivi d'un lien profil ({suite}) — oubli probable de '**' avant '{l}' !"
                    )
            elif phrase_courante is not None:
                phrase_courante.append(l)
            else:
                lignes_suspectes.append(l)

    if code_en_attente is not None:
        incoherences.append(f"'{nom}' : code '{code_en_attente}' sans lien vidéo en dessous.")
    if phrase_courante is not None and video_courante is not None:
        video_courante["phrases"].append("\n".join(phrase_courante))
    if video_courante is not None:
        videos.append(video_courante)

    if len(liens_profil) > 1:
        incoherences.append(f"'{nom}' : {len(liens_profil)} liens de profil trouvés (oubli probable de '**').")
    if phrases_orphelines:
        incoherences.append(f"'{nom}' : phrase '-' trouvée avant toute vidéo.")
    if lignes_suspectes:
        incoherences.append(f"'{nom}' : ligne(s) non reconnue(s) : {lignes_suspectes}")

    lien_fb = liens_profil[0] if liens_profil else ""
    if not lien_fb:
        incoherences.append(f"'{nom}' : aucun lien Facebook trouvé.")
    if not videos:
        incoherences.append(f"'{nom}' : aucune vidéo (.mp4/.jpg ou code + /reel/) ajoutée.")

    for v in videos:
        if v["mode"] == "manuel":
            if not v["phrases"]:
                incoherences.append(f"'{nom}' : vidéo '{v['nom_fichier']}' sans aucune phrase '-'.")
            else:
                for idx_ph, ph in enumerate(v["phrases"], start=1):
                    if "@" not in ph:
                        incoherences.append(f"'{nom}' ({v['nom_fichier']}, phrase #{idx_ph}) : '@' manquant.")

            cle_f = normaliser(v["nom_fichier"])
            if cle_f in fichiers_vus:
                incoherences.append(f"Fichier '{v['nom_fichier']}' utilisé en double : '{fichiers_vus[cle_f]}' et '{nom}'.")
            else:
                fichiers_vus[cle_f] = nom

            if VERIFIER_DISQUE == 1:
                chemin = os.path.join(DOSSIER_NOUVEAUX, v["nom_fichier"])
                if not os.path.isfile(chemin):
                    incoherences.append(f"'{nom}' : fichier absent du disque ({v['nom_fichier']}).")

        if v["lien_contenu"]:
            clc = cle_lien_contenu(v["lien_contenu"])
            if clc in liens_contenus_vus:
                incoherences.append(f"Lien vidéo en double : '{liens_contenus_vus[clc]}' et '{nom}' ({v['lien_contenu']}).")
            else:
                liens_contenus_vus[clc] = nom

    cle_n = normaliser(nom)
    if cle_n in noms_vus:
        incoherences.append(f"Doublon dans le fichier : '{nom}' apparaît plusieurs fois.")
    else:
        noms_vus[cle_n] = nom

    kl = cle_lien(lien_fb)
    if kl:
        if kl in liens_vus:
            incoherences.append(f"Même lien Facebook mis pour '{liens_vus[kl]}' ET '{nom}'.")
        else:
            liens_vus[kl] = nom

    artistes.append({
        "nom": nom,
        "ecriture": ecriture,
        "lien_fb": lien_fb,
        "videos": videos,
    })

# Vérification détaillée dans bm.db
deja_en_bd = []
if VERIFIER_BD == 1 and os.path.isfile(DB_PATH):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]

    index_par_nom = {}
    index_par_id = {}
    index_par_surnom = {}
    index_par_lien = {}

    for r in cur.execute("SELECT * FROM artistes").fetchall():
        info = f"{r['nom']} ({r['id']}, page={r['page_code']}, serieux={r['serieux']}, ancien={r['ancien']})"
        if "id" in cols and r["id"]:
            index_par_id.setdefault(normaliser(r["id"]), []).append(info)
        if "nom" in cols and r["nom"]:
            index_par_nom.setdefault(normaliser(r["nom"]), []).append(info)
        if "surnom" in cols and r["surnom"]:
            index_par_surnom.setdefault(normaliser(r["surnom"]), []).append(info)
        if "lien_fb" in cols and r["lien_fb"]:
            kl = cle_lien(r["lien_fb"])
            if kl:
                index_par_lien.setdefault(kl, []).append((info, r["lien_fb"]))
    conn.close()

    for a in artistes:
        cn = normaliser(a["nom"])
        slug = re.sub(r"\s+", "-", cn)
        raisons = []

        if cn in index_par_nom:
            raisons.append(f"par nom: {', '.join(dict.fromkeys(index_par_nom[cn]))}")
        elif slug in index_par_id or cn in index_par_id:
            trouves = index_par_id.get(slug) or index_par_id.get(cn)
            raisons.append(f"par id: {', '.join(dict.fromkeys(trouves))}")
        elif cn in index_par_surnom:
            raisons.append(f"par surnom: {', '.join(dict.fromkeys(index_par_surnom[cn]))}")

        if a["lien_fb"]:
            kl = cle_lien(a["lien_fb"])
            if kl and kl in index_par_lien:
                infos = [f"{inf} [lien BD: {l_bd}]" for inf, l_bd in index_par_lien[kl]]
                raisons.append(f"par lien Facebook ({kl}): {', '.join(dict.fromkeys(infos))}")

        if raisons:
            deja_en_bd.append(f"'{a['nom']}' -> {' | '.join(raisons)}")

# ============================ AFFICHAGE ============================
nb_total = len(artistes)
nb_complets = sum(
    1 for a in artistes
    if a["videos"] and all((v["mode"] == "auto_code" and v["code"] and v["lien_contenu"]) or v["phrases"] for v in a["videos"])
)
nb_videos = sum(len(a["videos"]) for a in artistes)

if incoherences:
    print(f"🚨 INCOHÉRENCES / À COMPLÉTER ({len(incoherences)}) :")
    for inc in dict.fromkeys(incoherences):
        print(f"   - {inc}")
else:
    print("✨ Aucune incohérence détectée !")

if deja_en_bd:
    print(f"\n📌 DÉJÀ PRÉSENTS DANS bm.db ({len(deja_en_bd)}) :")
    for d in deja_en_bd:
        print(f"   - {d}")

print(f"\n👥 LISTE DES ARTISTES ({nb_total}) :")
for i, a in enumerate(artistes, start=1):
    tag_ec = f" [écriture: {a['ecriture']}]" if a["ecriture"] != "0" else ""
    nb_v = len(a["videos"])
    nb_p = sum(len(v["phrases"]) for v in a["videos"])
    codes = [v["code"] for v in a["videos"] if v.get("code")]
    complet = nb_v > 0 and all((v["mode"] == "auto_code" and v["code"] and v["lien_contenu"]) or v["phrases"] for v in a["videos"])
    etat = "✅" if complet else "⚠️"
    if codes and nb_p == 0:
        detail = f"{nb_v} vidéo(s), codes : {', '.join(codes)}"
    elif codes:
        detail = f"{nb_v} vidéo(s), {nb_p} phrase(s), codes : {', '.join(codes)}"
    else:
        detail = f"{nb_v} vidéo(s), {nb_p} phrase(s)"
    print(f"  {i:>2}. {etat} {a['nom']}{tag_ec} ({detail})")

print(f"\n📄 Fichier : {FICHIER}")
print(f"🎬 Total vidéos/photos : {nb_videos}")
print(f"👥 Nombre d'artistes : {nb_total} ({nb_complets} complet(s), {nb_total - nb_complets} incomplet(s))")