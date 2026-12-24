import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import tkinter as tk

# ======================= CONFIG =======================
PROFIL_CHROME = "profil 4"      # nom affiché (ex: "profil 4", "jeff") OU dossier ("Profile 4", "Default")
URL_DEMARRAGE = ""              # optionnel : ex "https://www.facebook.com/" (vide = page d'accueil Chrome)
MODE_POPUP = 0                  # 1 = popup Tkinter pour voir/changer de profil | 0 = lance direct et quitte
LANCER_AUTO_SI_FERME = 1        # 1 = au démarrage, lance PROFIL_CHROME s'il est fermé | 0 = attend ton clic
LARGEUR_POPUP = 420
CHROME_PATH = ""                # vide = détection auto de chrome.exe
# ======================================================

if len(sys.argv) > 1:
    PROFIL_CHROME = " ".join(sys.argv[1:]).strip()

USER_DATA_DIR = os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data")

_kernel32 = ctypes.windll.kernel32
_kernel32.CreateFileW.argtypes = [
    ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p,
    ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p,
]
_kernel32.CreateFileW.restype = ctypes.c_void_p
_kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
_kernel32.CloseHandle.restype = ctypes.c_bool
_kernel32.GetLastError.argtypes = []
_kernel32.GetLastError.restype = ctypes.c_uint

INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
OPEN_EXISTING = 3
FILE_ATTRIBUTE_NORMAL = 0x80
ERROR_SHARING_VIOLATION = 32


def trouver_chrome():
    if CHROME_PATH and os.path.isfile(CHROME_PATH):
        return CHROME_PATH
    w = shutil.which("chrome") or shutil.which("chrome.exe")
    if w:
        return w
    for c in (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    ):
        if c and os.path.isfile(c):
            return c
    try:
        import winreg
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for sub in (
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe",
                r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe",
            ):
                try:
                    with winreg.OpenKey(root, sub) as k:
                        val, _ = winreg.QueryValueEx(k, None)
                        if val and os.path.isfile(val):
                            return val
                except OSError:
                    continue
    except ImportError:
        pass
    return None


def lister_profils_chrome():
    """Retourne [(dossier, nom_affiche), ...] depuis Chrome Local State."""
    profils = []
    if not os.path.isdir(USER_DATA_DIR):
        return profils
    info_cache = {}
    local_state = os.path.join(USER_DATA_DIR, "Local State")
    if os.path.isfile(local_state):
        try:
            with open(local_state, "r", encoding="utf-8", errors="replace") as f:
                info_cache = json.load(f).get("profile", {}).get("info_cache", {}) or {}
        except Exception:
            info_cache = {}
    if info_cache:
        for dossier, meta in sorted(info_cache.items()):
            nom = str(meta.get("name", "")).strip() or dossier
            profils.append((dossier, nom))
    else:
        for ent in sorted(os.listdir(USER_DATA_DIR)):
            if os.path.isdir(os.path.join(USER_DATA_DIR, ent)) and (ent == "Default" or ent.startswith("Profile ")):
                profils.append((ent, ent))
    return profils


def resoudre_profil_chrome(cible, profils=None):
    """Accepte le nom affiché (ex: 'jeff', 'profil 4') OU le dossier ('Profile 4', 'Default')."""
    s = (cible or "").strip()
    if not s:
        return ""
    profils = profils if profils is not None else lister_profils_chrome()
    # 1. Priorité au nom affiché exact
    for dossier, nom in profils:
        if nom.lower() == s.lower():
            return dossier
    # 2. Nom de dossier exact
    for dossier, nom in profils:
        if dossier.lower() == s.lower():
            return dossier
    # 3. Conversion "profil N" -> "Profile N" si absent des noms affichés
    m = re.match(r"^profil\s+(\d+)$", s, re.IGNORECASE)
    if m:
        cand = f"Profile {m.group(1)}"
        for dossier, _ in profils:
            if dossier.lower() == cand.lower():
                return dossier
        return cand
    return s


def nom_affiche_profil(dossier, profils=None):
    profils = profils if profils is not None else lister_profils_chrome()
    for d, nom in profils:
        if d.lower() == dossier.lower():
            return f"{nom} ({d})" if nom.lower() != d.lower() else d
    return dossier or "Default"


def _command_lines_chrome():
    """Récupère les lignes de commande des processus principaux chrome.exe (sans sous-processus --type=)."""
    try:
        ps = (
            "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" "
            "| Where-Object { $_.CommandLine -notmatch '--type=' } "
            "| ForEach-Object { $_.CommandLine }"
        )
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps],
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            timeout=4,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return [l.strip() for l in out.splitlines() if l.strip()]
    except Exception:
        return []


def _fichier_verrouille_windows(chemin):
    """Retourne True si un autre processus (Chrome) tient le fichier ouvert, sans le modifier."""
    if not os.path.isfile(chemin):
        return False
    h = _kernel32.CreateFileW(chemin, GENERIC_READ | GENERIC_WRITE, 0, None, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, None)
    if h == INVALID_HANDLE_VALUE or not h:
        return _kernel32.GetLastError() == ERROR_SHARING_VIOLATION
    _kernel32.CloseHandle(h)
    return False


def profil_est_ouvert(dossier, cmdlines=None):
    """Vérifie si ce profil Chrome est déjà ouvert (ligne de commande OU verrou de fichier profil)."""
    if not dossier:
        return False
    if cmdlines is None:
        cmdlines = _command_lines_chrome()

    d_low = dossier.lower()
    for cmd in cmdlines:
        cl = cmd.lower()
        if f'--profile-directory="{d_low}"' in cl or f"--profile-directory={d_low}" in cl:
            return True

    # Secours : si le profil a été ouvert manuellement depuis le sélecteur Chrome (sans flag CLI)
    profil_dir = os.path.join(USER_DATA_DIR, dossier)
    for rel in (
        os.path.join("Network", "Cookies"),
        "Cookies",
        "History",
        "Web Data",
        os.path.join("Extension State", "LOCK"),
    ):
        if _fichier_verrouille_windows(os.path.join(profil_dir, rel)):
            return True
    return False


def lancer_profil(chrome_exe, dossier, forcer=False, url=""):
    """Lance le profil Chrome. Retourne (etat: 'lance'|'deja_ouvert'|'erreur', message)."""
    if not chrome_exe:
        return "erreur", "❌ Google Chrome introuvable (renseigne CHROME_PATH)."
    if not dossier:
        return "erreur", "❌ Aucun profil spécifié."

    if not forcer and profil_est_ouvert(dossier):
        return "deja_ouvert", f"🟢 '{nom_affiche_profil(dossier)}' est déjà ouvert !"

    cmd = [chrome_exe, f"--profile-directory={dossier}"]
    if url.strip():
        cmd.append(url.strip())
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return "lance", f"🚀 '{nom_affiche_profil(dossier)}' lancé !"
    except Exception as e:
        return "erreur", f"❌ Erreur lancement : {e}"


class LancerChromeApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Lancer Profil Chrome — Blue Music")
        self.root.configure(bg="#18181b")
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)

        self.chrome_exe = trouver_chrome()
        self.profils = lister_profils_chrome()
        self.dossier_actif = resoudre_profil_chrome(PROFIL_CHROME, self.profils)
        self.etats = {}
        self.var_profil = tk.StringVar(value=PROFIL_CHROME)
        self.var_url = tk.StringVar(value=URL_DEMARRAGE)
        self.msg_statut = "Prêt"
        self.coul_statut = "#d4d4d8"

        if LANCER_AUTO_SI_FERME == 1 and self.dossier_actif:
            etat, msg = lancer_profil(self.chrome_exe, self.dossier_actif, forcer=False, url=URL_DEMARRAGE)
            self.msg_statut = msg
            self.coul_statut = "#86efac" if etat in ("lance", "deja_ouvert") else "#fca5a5"
            print(msg)

        self._construire_ui()
        self.actualiser_etats()
        self._placer()

    def _placer(self):
        self.root.update_idletasks()
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        h = min(self.root.winfo_reqheight(), max(220, sh - 120))
        self.root.geometry(f"{LARGEUR_POPUP}x{h}+{max(10, (sw - LARGEUR_POPUP) // 2)}+{max(10, (sh - h) // 2)}")

    def actualiser_etats(self):
        self.profils = lister_profils_chrome()
        cmdlines = _command_lines_chrome()
        self.etats = {d: profil_est_ouvert(d, cmdlines) for d, _ in self.profils}

        self.listbox.delete(0, tk.END)
        idx_sel = None
        for i, (dossier, nom) in enumerate(self.profils):
            icone = "🟢 Ouvert" if self.etats.get(dossier) else "⚫ Fermé "
            self.listbox.insert(tk.END, f"{icone}  |  {nom}  ({dossier})")
            if self.dossier_actif and dossier.lower() == self.dossier_actif.lower():
                idx_sel = i

        self.listbox.config(height=max(4, min(10, len(self.profils) or 4)))
        if idx_sel is not None:
            self.listbox.selection_set(idx_sel)
            self.listbox.see(idx_sel)

        self.lbl_statut.config(text=self.msg_statut, fg=self.coul_statut)
        self._placer()

    def _sur_selection(self, _=None):
        sel = self.listbox.curselection()
        if sel and 0 <= sel[0] < len(self.profils):
            dossier, nom = self.profils[sel[0]]
            self.dossier_actif = dossier
            self.var_profil.set(nom if nom.lower() != dossier.lower() else dossier)

    def _action_lancer(self, forcer=False):
        cible = self.var_profil.get().strip() or self.dossier_actif
        dossier = resoudre_profil_chrome(cible, self.profils)
        self.dossier_actif = dossier
        etat, msg = lancer_profil(self.chrome_exe, dossier, forcer=forcer, url=self.var_url.get())
        self.msg_statut = msg
        self.coul_statut = "#86efac" if etat == "lance" else ("#fde047" if etat == "deja_ouvert" else "#fca5a5")
        print(msg)
        self.root.after(400 if etat == "lance" else 0, self.actualiser_etats)

    def _construire_ui(self):
        ft = tk.Frame(self.root, bg="#18181b")
        ft.pack(fill="x", padx=12, pady=(10, 4))
        tk.Label(ft, text="👤 Profils Chrome :", bg="#18181b", fg="#93c5fd", font=("Segoe UI", 10, "bold"), anchor="w").pack(side="left")
        tk.Button(ft, text="🔄 Actualiser", command=self.actualiser_etats, bg="#2563eb", fg="white", relief="flat", padx=8, pady=2, font=("Segoe UI", 8, "bold")).pack(side="right")

        self.listbox = tk.Listbox(
            self.root, bg="#27272a", fg="#f4f4f5", selectbackground="#0f766e",
            font=("Segoe UI", 9, "bold"), relief="flat", height=6, activestyle="none",
        )
        self.listbox.pack(fill="x", padx=12, pady=(0, 6))
        self.listbox.bind("<<ListboxSelect>>", self._sur_selection)
        self.listbox.bind("<Double-Button-1>", lambda e: (self._sur_selection(), self._action_lancer(forcer=False)))

        tk.Label(self.root, text="Profil (nom affiché ex: jeff, profil 4 ou dossier) :", bg="#18181b", fg="#a1a1aa", font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", padx=12)
        ep = tk.Entry(self.root, textvariable=self.var_profil, bg="#27272a", fg="white", insertbackground="white", relief="flat", font=("Segoe UI", 10, "bold"))
        ep.pack(fill="x", padx=12, pady=(2, 6), ipady=3)
        ep.bind("<Return>", lambda e: self._action_lancer(forcer=False))
        ep.bind("<KP_Enter>", lambda e: self._action_lancer(forcer=False))

        tk.Label(self.root, text="URL de démarrage (optionnel) :", bg="#18181b", fg="#a1a1aa", font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", padx=12)
        eu = tk.Entry(self.root, textvariable=self.var_url, bg="#27272a", fg="white", insertbackground="white", relief="flat", font=("Segoe UI", 9))
        eu.pack(fill="x", padx=12, pady=(2, 6), ipady=2)

        self.lbl_statut = tk.Label(self.root, text=self.msg_statut, bg="#18181b", fg=self.coul_statut, font=("Segoe UI", 9, "bold"), anchor="w", wraplength=LARGEUR_POPUP - 24, justify="left")
        self.lbl_statut.pack(fill="x", padx=12, pady=(0, 6))

        fb = tk.Frame(self.root, bg="#18181b")
        fb.pack(fill="x", padx=12, pady=(0, 10))
        tk.Button(fb, text="🚀 Lancer (si fermé)", command=lambda: self._action_lancer(forcer=False), bg="#16a34a", fg="white", relief="flat", padx=10, pady=5, font=("Segoe UI", 9, "bold")).pack(side="left", fill="x", expand=True, padx=(0, 6))
        tk.Button(fb, text="📂 Ouvrir quand même", command=lambda: self._action_lancer(forcer=True), bg="#3f3f46", fg="white", relief="flat", padx=10, pady=5, font=("Segoe UI", 9, "bold")).pack(side="left")

    def lancer(self):
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            self.root.destroy()


def main():
    if MODE_POPUP == 1:
        LancerChromeApp().lancer()
        return

    chrome_exe = trouver_chrome()
    profils = lister_profils_chrome()
    dossier = resoudre_profil_chrome(PROFIL_CHROME, profils)
    print("👤 Profils Chrome détectés :")
    for d, n in profils:
        etat = "Ouvert" if profil_est_ouvert(d) else "Fermé"
        marque = "  <-- CIBLE" if dossier and d.lower() == dossier.lower() else ""
        print(f"   - {d} -> '{n}' [{etat}]{marque}")
    _, msg = lancer_profil(chrome_exe, dossier, forcer=False, url=URL_DEMARRAGE)
    print(msg)


if __name__ == "__main__":
    main()