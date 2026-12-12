import subprocess

# ======================= CONFIG =======================
FORCER = 1   # 1 = ferme tout immédiatement | 0 = fermeture douce (demande si un fichier n'est pas enregistré)
# ======================================================


def compter_bloc_notes():
    res = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq notepad.exe", "/NH"],
        capture_output=True,
        text=True,
        errors="replace",
    )
    return sum(1 for l in res.stdout.splitlines() if "notepad.exe" in l.lower())


nb_avant = compter_bloc_notes()

if nb_avant == 0:
    print("ℹ️ Aucune fenêtre Bloc-notes Windows ouverte.")
else:
    cmd = ["taskkill", "/IM", "notepad.exe"]
    if FORCER == 1:
        cmd.insert(1, "/F")

    res = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    nb_apres = compter_bloc_notes()
    fermes = max(0, nb_avant - nb_apres)

    if res.returncode == 0 or nb_apres == 0:
        print(f"✅ {nb_avant} fenêtre(s)/processus Bloc-notes fermé(s) !")
    else:
        print(f"⚠️ {fermes} fermé(s), {nb_apres} encore ouvert(s) (enregistre ou mets FORCER = 1).")