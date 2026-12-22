import argparse
import os
import re
import sqlite3

DB_PATH = "bm.db"
FICHIER_PAGES_PARALLELE = "liste-pages-mode-parallele.txt"

# ======================= CONFIG =======================
multi_pages = 1         # 1 = toutes les pages (= 1) dans liste-pages-mode-parallele.txt | 0 = uniquement page_code
page_code = "bmbj"      # page concernée si multi_pages = 0
ancien = 2              # 1 = anciens (serieux=1, ancien=1) | 0 = nouveaux (serieux=1, ancien=0) | 2 = tous (anciens + nouveaux)
simulation = 0          # 1 = simulation (sans modifier la BD) | 0 = pas de simulation (modifie la BD)
limite_fideles = 50     # seuil pour l'affichage du compteur de fidèles
# ======================================================

parser = argparse.ArgumentParser(add_help=False)
parser.add_argument("--page")
parser.add_argument("--ancien", type=int)
parser.add_argument("--simulation", type=int)
parser.add_argument("--multi-pages", type=int)
args, _ = parser.parse_known_args()

if args.page:
    page_code = args.page
if args.ancien is not None:
    ancien = args.ancien
if args.simulation is not None:
    simulation = args.simulation
if args.multi_pages is not None:
    multi_pages = args.multi_pages
elif args.page:
    multi_pages = 0

if multi_pages not in (0, 1):
    raise SystemExit("❌ 'multi_pages' doit valoir 1 ou 0.")
if ancien not in (0, 1, 2):
    raise SystemExit("❌ 'ancien' doit valoir 1 (anciens), 0 (nouveaux) ou 2 (tous).")
if simulation not in (0, 1):
    raise SystemExit("❌ 'simulation' doit valoir 1 (simulation) ou 0 (pas de simulation).")


def assurer_colonnes_likes(cur, conn):
    cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
    modif = False
    if "likes" not in cols:
        cur.execute("ALTER TABLE artistes ADD COLUMN likes INTEGER DEFAULT 0")
        cur.execute("UPDATE artistes SET likes = 2 WHERE serieux = 1 AND ancien = 1")
        modif = True
    if "dernier_like_date" not in cols:
        cur.execute("ALTER TABLE artistes ADD COLUMN dernier_like_date TEXT DEFAULT ''")
        modif = True
    if modif:
        conn.commit()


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


conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

assurer_colonnes_likes(cur, conn)

pages_bd = [r[0] for r in cur.execute("SELECT page_code FROM pages").fetchall()]
map_pages_bd = {p.lower(): p for p in pages_bd}

if multi_pages == 1:
    pages_fichier = lire_pages_actives(FICHIER_PAGES_PARALLELE)
    if pages_fichier is None:
        conn.close()
        raise SystemExit(f"❌ Fichier introuvable : '{FICHIER_PAGES_PARALLELE}'")
    if not pages_fichier:
        conn.close()
        raise SystemExit(f"ℹ️ Aucune page activée (= 1) dans '{FICHIER_PAGES_PARALLELE}'.")
    pages_a_traiter = []
    for p in pages_fichier:
        if p.lower() in map_pages_bd:
            pages_a_traiter.append(map_pages_bd[p.lower()])
        else:
            print(f"⚠️ Page '{p}' (dans {FICHIER_PAGES_PARALLELE}) absente de la table pages -> ignorée.")
    if not pages_a_traiter:
        conn.close()
        raise SystemExit(f"❌ Aucune page valide trouvée dans '{FICHIER_PAGES_PARALLELE}'.")
else:
    if page_code.lower() not in map_pages_bd:
        conn.close()
        raise SystemExit(f"❌ La page '{page_code}' n'existe pas dans la table pages.")
    pages_a_traiter = [map_pages_bd[page_code.lower()]]

if ancien == 2:
    etiquette = "nouveaux et anciens"
    info_cible = "serieux=1, anciens + nouveaux"
elif ancien == 1:
    etiquette = "anciens (fidèles)"
    info_cible = "serieux=1, ancien=1"
else:
    etiquette = "nouveaux"
    info_cible = "serieux=1, ancien=0"

bilan_pages = []

for idx_pg, pg in enumerate(pages_a_traiter, start=1):
    if ancien == 2:
        filtre_ancien = ""
        params = (pg,)
    else:
        filtre_ancien = "AND ancien = ?"
        params = (pg, ancien)

    cibles = cur.execute(f"""
        SELECT id, nom, ancien FROM artistes
        WHERE page_code = ? AND serieux = 1 {filtre_ancien}
        ORDER BY ancien DESC, rowid ASC
    """, params).fetchall()

    nb_fideles_avant = cur.execute(
        "SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = 1 AND ancien = 1",
        (pg,),
    ).fetchone()[0]

    if multi_pages == 1:
        print("=" * 60)
        print(f"📄 [{idx_pg}/{len(pages_a_traiter)}] {'🧪 SIMULATION - ' if simulation else ''}Page : {pg} | Cible : {etiquette} ({info_cible})")
    else:
        print(f"{'🧪 SIMULATION - ' if simulation else ''}Page : {pg} | Cible : {etiquette} ({info_cible})")

    print(f"👥 Fidèles actuels : {nb_fideles_avant}/{limite_fideles}\n")

    if not cibles:
        print(f"ℹ️ Aucun artiste ({info_cible}) sur '{pg}'.")
        bilan_pages.append((pg, 0, 0, 0, nb_fideles_avant, nb_fideles_avant))
        if multi_pages == 1:
            print()
        continue

    print(f"🔄 {len(cibles)} {etiquette} à passer en pas sérieux (serieux=0, ancien=0) :\n")
    nb_anc_cibles = 0
    nb_nouv_cibles = 0
    for i, (art_id, nom, anc) in enumerate(cibles, start=1):
        if anc == 1:
            nb_anc_cibles += 1
        else:
            nb_nouv_cibles += 1
        tag = f" [{'ancien' if anc == 1 else 'nouveau'}]" if ancien == 2 else ""
        print(f"   {i}. {nom} ({art_id}){tag}")

    if not simulation:
        cur.execute(f"""
            UPDATE artistes
            SET serieux = 0, ancien = 0
            WHERE page_code = ? AND serieux = 1 {filtre_ancien}
        """, params)

    if simulation:
        nb_fideles_apres = 0 if ancien in (1, 2) else nb_fideles_avant
    else:
        nb_fideles_apres = cur.execute(
            "SELECT COUNT(*) FROM artistes WHERE page_code = ? AND serieux = 1 AND ancien = 1",
            (pg,),
        ).fetchone()[0]

    print(f"\n🎉 {len(cibles)} artiste(s) {'qui seraient passés' if simulation else 'passés'} en pas sérieux (serieux=0, ancien=0).")
    print(f"👥 Fidèles sur '{pg}' : {nb_fideles_apres}/{limite_fideles}")
    if multi_pages == 1:
        print()

    bilan_pages.append((pg, len(cibles), nb_anc_cibles, nb_nouv_cibles, nb_fideles_avant, nb_fideles_apres))

if not simulation:
    conn.commit()

conn.close()

if multi_pages == 1:
    total_passes = sum(x[1] for x in bilan_pages)
    total_anc = sum(x[2] for x in bilan_pages)
    total_nouv = sum(x[3] for x in bilan_pages)
    total_fid_avant = sum(x[4] for x in bilan_pages)
    total_fid_apres = sum(x[5] for x in bilan_pages)

    print("=" * 60)
    print(f"📊 BILAN FINAL {'(SIMULATION) ' if simulation else ''}— {len(pages_a_traiter)} page(s) traitée(s) ({info_cible}) :\n")
    for pg, nb_tot, nb_a, nb_n, fid_av, fid_ap in bilan_pages:
        if ancien == 2:
            detail = f" ({nb_a} ancien(s), {nb_n} nouveau(x))"
        else:
            detail = ""
        print(f"  - {pg:<6} : {nb_tot} artiste(s){detail} | Fidèles : {fid_av} -> {fid_ap}/{limite_fideles}")

    print("-" * 60)
    if ancien == 2:
        print(f"🏁 TOTAL : {total_passes} artiste(s) {'qui seraient passés' if simulation else 'passés'} en pas sérieux ({total_anc} ancien(s), {total_nouv} nouveau(x))")
    else:
        print(f"🏁 TOTAL : {total_passes} artiste(s) {'qui seraient passés' if simulation else 'passés'} en pas sérieux")
    print(f"👥 TOTAL Fidèles : {total_fid_avant} -> {total_fid_apres}")