import os
import re
import sqlite3
import sys
import unicodedata

# ======================= CONFIG =======================
FICHIER = "r bm.txt"        # ou lance : python compter-artiste.py "r bmmg2.txt"
DB_PATH = "bm.db"
VERIFIER_BD = 1             # 1 = signale si un artiste/lien existe déjà dans bm.db | 0 = non
VERIFIER_DISQUE = 0         # 1 = vérifie si les .mp4 existent déjà dans DOSSIER_NOUVEAUX | 0 = non
DOSSIER_NOUVEAUX = r"C:\autres logiciels\blue music\nouveaux"
MODELES_A_IGNORER = {"1.mp4", "2.mp4", "3.mp4"}   # bloc modèle ignoré partout dans le fichier
# ======================================================

if len(sys.argv) > 1:
    FICHIER = sys.argv[1]

EXTENSIONS_OK = (".mp4", ".mov", ".avi", ".mkv", ".jpg", ".jpeg", ".png", ".webp")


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


def est_lien_contenu(url):
    u = url.lower()
    return any(x in u for x in ("/reel/", "/videos/", "/watch", "/photo", "/share/"))


def est_media_lien_ou_phrase(ligne):
    l_low = ligne.lower()
    return l_low.startswith("http") or l_low.endswith(EXTENSIONS_OK) or ligne.startswith("-")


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

lignes_non_vides = [l.strip() for l in texte_brut.splitlines() if l.strip()]
if not lignes_non_vides:
    raise SystemExit(f"⚠️ Le fichier '{FICHIER}' est vide (0 artiste).")

incoherences = []
if lignes_non_vides[0] != "**":
    incoherences.append("Le fichier ne commence pas par '**'.")

sections = re.split(r"(?m)^\s*\*\*\s*$", texte_brut)

artistes = []
noms_vus = {}
liens_vus = {}
fichiers_vus = {}

for idx, sec in enumerate(sections):
    lignes = [l.strip() for l in sec.splitlines() if l.strip()]
    if not lignes:
        continue

    if idx == 0 and lignes_non_vides[0] != "**":
        incoherences.append(f"Bloc avant le premier '**' ignoré (commence par '{lignes[0]}').")
        continue

    if est_media_lien_ou_phrase(lignes[0]):
        incoherences.append(f"Section #{idx} : nom d'artiste manquant après '**' (trouvé '{lignes[0]}').")
        continue

    entete = []
    pos = 0
    while pos < len(lignes) and not est_media_lien_ou_phrase(lignes[pos]):
        entete.append(re.sub(r"\s*--+\s*$", "", lignes[pos]).strip())
        pos += 1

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
    phrases_orphelines = False
    lignes_suspectes = []

    for i_rel, l in enumerate(lignes[pos:]):
        l_low = l.lower()
        suite = lignes[pos + i_rel + 1] if (pos + i_rel + 1) < len(lignes) else ""

        if l_low.startswith("http"):
            if phrase_courante is not None and video_courante is not None:
                video_courante["phrases"].append("\n".join(phrase_courante))
                phrase_courante = None

            if video_courante is None or (not est_lien_contenu(l) and cle_lien(l) is not None):
                if video_courante is not None:
                    incoherences.append(
                        f"'{nom}' : nouveau lien de profil trouvé après une vidéo ({l}) — oubli probable de '**' !"
                    )
                liens_profil.append(l)
            else:
                if not video_courante["lien_contenu"]:
                    video_courante["lien_contenu"] = l

        elif l_low.endswith(EXTENSIONS_OK):
            if phrase_courante is not None and video_courante is not None:
                video_courante["phrases"].append("\n".join(phrase_courante))
                phrase_courante = None
            if video_courante is not None:
                videos.append(video_courante)
            video_courante = {"nom_fichier": l, "phrases": [], "lien_contenu": ""}

        elif l.startswith("-"):
            if video_courante is None:
                phrases_orphelines = True
                continue
            if phrase_courante is not None:
                video_courante["phrases"].append("\n".join(phrase_courante))
            phrase_courante = [l[1:].strip()]

        else:
            if phrase_courante is not None:
                if suite.lower().startswith("http") and not est_lien_contenu(suite) and cle_lien(suite):
                    incoherences.append(
                        f"'{nom}' : '{l}' suivi d'un lien profil ({suite}) — oubli probable de '**' avant '{l}' !"
                    )
                else:
                    phrase_courante.append(l)
            else:
                lignes_suspectes.append(l)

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
        incoherences.append(f"'{nom}' : aucune vidéo (.mp4/.jpg) ajoutée.")

    for v in videos:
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
nb_complets = sum(1 for a in artistes if a["videos"] and all(v["phrases"] for v in a["videos"]))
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
    etat = "✅" if (nb_v > 0 and all(v["phrases"] for v in a["videos"])) else "⚠️"
    print(f"  {i:>2}. {etat} {a['nom']}{tag_ec} ({nb_v} vidéo(s), {nb_p} phrase(s))")

print(f"\n📄 Fichier : {FICHIER}")
print(f"🎬 Total vidéos/photos : {nb_videos}")
print(f"👥 Nombre d'artistes : {nb_total} ({nb_complets} complet(s), {nb_total - nb_complets} sans vidéo/phrase)")