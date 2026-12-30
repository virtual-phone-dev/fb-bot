import datetime
import os
import re
import shutil
import unicodedata

# ======================= CONFIG =======================
FICHIER_SOURCE = "r fr.txt"           # fichier source à équilibrer
seuil_nombre_dartistes = 6              # nb par cible ET minimum garanti dans la source (le surplus reste dans la source)
CIBLES = ["bmbj", "bm", "bmcg", "bmcd"]   # fichiers cibles : r bmbj.txt, r bm.txt, r tm.txt, r bmcd.txt

ECRASE_CIBLES = 0                       # 1 = ÉCRASE chaque cible avec les artistes déplacés | 0 = ajoute à la suite
PRENDRE_DEPUIS_FIN = 1                  # 1 = garde les 8+surplus du début et déplace la suite | 0 = garde la fin
PRENDRE_LOT_COMPLET_SEULEMENT = 1       # 1 = chaque cible prend exactement seuil_nombre_dartistes, sinon rien (reste à la source)
DEPLACER_SEULEMENT_AVEC_VIDEOS = 1      # 1 = ne compte/déplace que les artistes ayant au moins 1 vidéo | 0 = tous blocs **
IGNORER_DOUBLONS_CIBLE = 1              # 1 = évite les doublons (dans la cible si ECRASE_CIBLES=0, et entre cibles) | 0 = autorise
FAIRE_BACKUP = 1                        # 1 = sauvegarde les originaux dans backups_equilibrage/ avant modification
DOSSIER_BACKUP = "backups_equilibrage"
SIMULATION = 0                          # 1 = aperçu seul (aucune écriture) | 0 = déplace réellement
# ======================================================

EXTENSIONS_OK = (".mp4", ".mov", ".avi", ".mkv", ".jpg", ".jpeg", ".png")
MODELES_A_IGNORER = {"1.mp4", "2.mp4", "3.mp4"}
MOTIF_PROFIL_ID = re.compile(r"[?&]id=(\d+)")
MOTIF_SEPARATEUR_ETOILES = re.compile(r"(?m)^[ \t]*\*\*(?:[ \t]+[^\r\n]*)?[ \t]*\r?$")


def enlever_accents(texte):
    if not texte:
        return ""
    s = "".join(c for c in unicodedata.normalize("NFKD", texte) if not unicodedata.combining(c))
    for k, v in {"ø": "o", "Ø": "O", "œ": "oe", "Œ": "OE", "æ": "ae", "Æ": "AE", "ß": "ss"}.items():
        s = s.replace(k, v)
    return s


def normaliser_texte(texte):
    return unicodedata.normalize("NFKC", str(texte or "")).lower().strip()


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


def nom_fichier_rafale(cible):
    s = str(cible or "").strip()
    if not s:
        return ""
    if s.lower().endswith(".txt"):
        return s
    if s.lower().startswith("r "):
        return s + ".txt"
    return f"r {s}.txt"


def lire_fichier_brut(chemin):
    if not os.path.isfile(chemin):
        return "", False, "\r\n"
    with open(chemin, "rb") as fb:
        raw = fb.read()
    a_bom = raw.startswith(b"\xef\xbb\xbf")
    brut = (raw[3:] if a_bom else raw).decode("utf-8", errors="replace")
    nl = "\r\n" if "\r\n" in brut else "\n"
    return brut.replace("\r\n", "\n"), a_bom, nl


def ecrire_fichier_atomique(chemin, texte_lf, a_bom=False, nl="\r\n"):
    data = (b"\xef\xbb\xbf" if a_bom else b"") + texte_lf.replace("\n", nl).encode("utf-8")
    tmp = chemin + ".tmp"
    with open(tmp, "wb") as ft:
        ft.write(data)
        ft.flush()
    os.replace(tmp, chemin)


def analyser_bloc(brut_bloc):
    ignores = {m.lower() for m in MODELES_A_IGNORER}
    lignes = [l.strip() for l in brut_bloc.splitlines()]
    contenu = lignes[1:] if lignes else []
    idx_prem_vid = None
    nb_videos = 0
    for idx, l in enumerate(contenu):
        if not l or l.startswith(("#", "📊", "🔍", "📋")) or l.lower() in ignores:
            continue
        if est_lien_video(l) or l.lower().endswith(EXTENSIONS_OK):
            if idx_prem_vid is None:
                idx_prem_vid = idx
            nb_videos += 1
    idx_code_av = None
    if idx_prem_vid is not None:
        for j in range(idx_prem_vid - 1, -1, -1):
            if contenu[j]:
                if not contenu[j].lower().startswith("http"):
                    idx_code_av = j
                break
    nom, lien = "", ""
    limite = idx_prem_vid if idx_prem_vid is not None else len(contenu)
    for idx in range(limite):
        l = contenu[idx]
        if not l or l.startswith(("#", "📊", "🔍", "📋")) or l.lower() in ignores:
            continue
        if idx == idx_code_av and (nom or (idx > 0 and contenu[idx - 1] == "")):
            continue
        if l.lower().startswith("http"):
            if not lien:
                lien = l
        elif not nom:
            nom = l
    return {
        "brut": brut_bloc.strip("\n"),
        "nom": nom,
        "lien": lien,
        "cle_profil": cle_lien_profil(lien) if lien else None,
        "cle_nom": enlever_accents(normaliser_texte(nom)) if nom else "",
        "nb_videos": nb_videos,
    }


def decouper_blocs(texte_lf):
    matches = list(MOTIF_SEPARATEUR_ETOILES.finditer(texte_lf))
    if not matches:
        return texte_lf, []
    entete = texte_lf[:matches[0].start()]
    blocs = []
    for i, m in enumerate(matches):
        debut = m.start()
        fin = matches[i + 1].start() if (i + 1) < len(matches) else len(texte_lf)
        info = analyser_bloc(texte_lf[debut:fin])
        info["pos"] = i
        blocs.append(info)
    return entete, blocs


def cles_existantes_fichier(chemin):
    texte_lf, _, _ = lire_fichier_brut(chemin)
    _, blocs = decouper_blocs(texte_lf)
    profils, noms = set(), set()
    for b in blocs:
        if b["cle_profil"]:
            profils.add(b["cle_profil"])
        if b["cle_nom"]:
            noms.add(b["cle_nom"])
    return profils, noms, len(blocs), sum(1 for b in blocs if b["nb_videos"] > 0)


def est_doublon(bloc, profils, noms):
    if bloc["cle_profil"] and bloc["cle_profil"] in profils:
        return True
    if bloc["cle_nom"] and bloc["cle_nom"] in noms:
        return True
    return False


def faire_backup_fichiers(chemins):
    if not chemins:
        return ""
    os.makedirs(DOSSIER_BACKUP, exist_ok=True)
    horodatage = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    sous_dossier = os.path.join(DOSSIER_BACKUP, horodatage)
    os.makedirs(sous_dossier, exist_ok=True)
    for ch in chemins:
        if os.path.isfile(ch):
            shutil.copy2(ch, os.path.join(sous_dossier, os.path.basename(ch)))
    return sous_dossier


def main():
    seuil = max(1, int(seuil_nombre_dartistes))
    src = nom_fichier_rafale(FICHIER_SOURCE)
    if not os.path.isfile(src):
        print(f"❌ Fichier source introuvable : {src}")
        return

    texte_src, bom_src, nl_src = lire_fichier_brut(src)
    entete_src, blocs_src = decouper_blocs(texte_src)
    eligibles = [b for b in blocs_src if (b["nb_videos"] > 0 or DEPLACER_SEULEMENT_AVEC_VIDEOS == 0)]

    print("=" * 60)
    print(f"📂 Source : {src} ({len(eligibles)} artiste(s) éligible(s) / {len(blocs_src)} bloc(s))")
    print(f"🎯 Seuil : {seuil} par cible | Min garanti dans {src} : {seuil} | Cibles : {'ÉCRASER' if ECRASE_CIBLES == 1 else 'AJOUTER'}")
    print(f"⚙️ Mode : {'SIMULATION (aucun fichier modifié)' if SIMULATION == 1 else 'RÉEL (déplacement)'}")
    print("=" * 60)

    if len(eligibles) <= seuil:
        print(f"ℹ️ Rien à déplacer : {src} a {len(eligibles)} artiste(s) (<= {seuil}).")
        return

    # Réserve obligatoirement `seuil` artistes dans la source ; le reste forme le pool disponible
    if PRENDRE_DEPUIS_FIN == 1:
        pool = list(eligibles[seuil:])
    else:
        pool = list(eligibles[:len(eligibles) - seuil])

    positions_deplacees = set()
    profils_deplaces_run, noms_deplaces_run = set(), set()
    plan = []

    for item in CIBLES:
        if isinstance(item, (tuple, list)):
            cible_brute, quota = item[0], int(item[1])
        else:
            cible_brute, quota = item, seuil
        if quota <= 0:
            continue
        fn_cible = nom_fichier_rafale(cible_brute)
        if not fn_cible or fn_cible.lower() == os.path.basename(src).lower():
            print(f"⚠️ Cible ignorée (identique à la source ou vide) : {cible_brute}")
            continue

        profils_ex, noms_ex, _, nb_avant = cles_existantes_fichier(fn_cible)
        # Si ECRASE_CIBLES = 1, on ne bloque pas sur l'ancien contenu (qui va être écrasé),
        # on évite juste les doublons à l'intérieur du lot déplacé.
        profils_c = set(profils_deplaces_run) if ECRASE_CIBLES == 1 else (profils_ex | profils_deplaces_run)
        noms_c = set(noms_deplaces_run) if ECRASE_CIBLES == 1 else (noms_ex | noms_deplaces_run)

        choisis = []
        sautes_doublons = 0
        candidats_restants = []

        for b in pool:
            if len(choisis) < quota:
                if IGNORER_DOUBLONS_CIBLE == 1 and est_doublon(b, profils_c, noms_c):
                    sautes_doublons += 1
                    candidats_restants.append(b)
                    continue
                choisis.append(b)
                if b["cle_profil"]:
                    profils_c.add(b["cle_profil"])
                if b["cle_nom"]:
                    noms_c.add(b["cle_nom"])
            else:
                candidats_restants.append(b)

        if PRENDRE_LOT_COMPLET_SEULEMENT == 1 and len(choisis) < quota:
            plan.append((fn_cible, quota, [], nb_avant, sautes_doublons, len(choisis)))
            continue

        for b in choisis:
            positions_deplacees.add(b["pos"])
            if b["cle_profil"]:
                profils_deplaces_run.add(b["cle_profil"])
            if b["cle_nom"]:
                noms_deplaces_run.add(b["cle_nom"])
        pool = candidats_restants
        plan.append((fn_cible, quota, choisis, nb_avant, sautes_doublons, len(choisis)))

    total_deplaces = len(positions_deplacees)
    blocs_restants_src = [b for b in blocs_src if b["pos"] not in positions_deplacees]
    eligibles_restants = sum(1 for b in blocs_restants_src if (b["nb_videos"] > 0 or DEPLACER_SEULEMENT_AVEC_VIDEOS == 0))

    print("\n📊 RÉCAPITULATIF :")
    print(f"  • {src:<14} : {len(eligibles)} → {eligibles_restants} artiste(s) (-{total_deplaces})")
    for fn_cible, quota, choisis, nb_avant, sautes, nb_dispo in plan:
        info_dup = f" | {sautes} doublon(s) évité(s)" if sautes else ""
        if not choisis and PRENDRE_LOT_COMPLET_SEULEMENT == 1 and nb_dispo < quota:
            print(f"  • {fn_cible:<14} : {nb_avant} → {nb_avant} (inchangé : seulement {nb_dispo}/{quota} dispo){info_dup}")
        elif ECRASE_CIBLES == 1:
            print(f"  • {fn_cible:<14} : {nb_avant} → {len(choisis)} artiste(s) (écrasé){info_dup}")
        else:
            print(f"  • {fn_cible:<14} : {nb_avant} → {nb_avant + len(choisis)} artiste(s) (+{len(choisis)}){info_dup}")

    for fn_cible, _, choisis, _, _, _ in plan:
        if choisis:
            noms_aff = ", ".join((b["nom"] or b["lien"] or f"bloc#{b['pos']}") for b in choisis)
            print(f"\n➡️ Vers {fn_cible} ({len(choisis)}) : {noms_aff}")

    if SIMULATION == 1:
        print("\n🟡 SIMULATION = 1 : aucun fichier n'a été modifié.")
        return

    if total_deplaces == 0:
        print("\nℹ️ Aucun artiste à déplacer.")
        return

    if FAIRE_BACKUP == 1:
        a_sauver = [src] + [fn for fn, _, ch, _, _, _ in plan if ch and os.path.isfile(fn)]
        dossier_bak = faire_backup_fichiers(a_sauver)
        print(f"\n🛟 Backup créé dans : {dossier_bak}")

    # 1. Écriture des fichiers cibles (écrase si ECRASE_CIBLES=1, sinon ajoute à la suite)
    for fn_cible, _, choisis, _, _, _ in plan:
        if not choisis:
            continue
        texte_c, bom_c, nl_c = lire_fichier_brut(fn_cible)
        corps_ajout = "\n\n\n".join(b["brut"] for b in choisis)
        if ECRASE_CIBLES == 1 or not texte_c.strip():
            nouveau_c = corps_ajout + "\n"
        else:
            nouveau_c = texte_c.rstrip("\n") + "\n\n\n" + corps_ajout + "\n"
        ecrire_fichier_atomique(fn_cible, nouveau_c, a_bom=bom_c, nl=nl_c)

    # 2. Réécriture de la source sans les blocs déplacés
    entete_clean = entete_src.rstrip("\n")
    corps_src = "\n\n\n".join(b["brut"] for b in blocs_restants_src)
    if entete_clean and corps_src:
        nouveau_src = entete_clean + "\n\n\n" + corps_src + "\n"
    elif corps_src:
        nouveau_src = corps_src + "\n"
    elif entete_clean:
        nouveau_src = entete_clean + "\n"
    else:
        nouveau_src = ""
    ecrire_fichier_atomique(src, nouveau_src, a_bom=bom_src, nl=nl_src)

    print(f"\n✅ Équilibrage terminé avec succès ! ({total_deplaces} artiste(s) déplacé(s))")


if __name__ == "__main__":
    main()