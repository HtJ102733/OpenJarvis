#!/usr/bin/env python3
"""Rangement — moteur de tri de dossiers (aucune dépendance externe).

Principes de sécurité :
  * rien n'est jamais supprimé : les fichiers sont seulement déplacés ;
  * chaque rangement est précédé d'un aperçu (plan) ;
  * chaque rangement est enregistré dans un journal et peut être annulé ;
  * les fichiers cachés, les dossiers déjà existants et les fichiers en
    cours de téléchargement sont ignorés.

Utilisation en ligne de commande :
    python3 organizer.py ~/Downloads              # affiche l'aperçu
    python3 organizer.py ~/Downloads --apply      # range pour de vrai
    python3 organizer.py --undo                   # annule le dernier rangement
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import time
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

APP_DIR = Path.home() / ".rangement"
HISTORY_DIR = APP_DIR / "historique"

# --------------------------------------------------------------------------
# Catégories
# --------------------------------------------------------------------------

CATEGORIES: dict[str, set[str]] = {
    "Images": {
        "jpg", "jpeg", "png", "gif", "heic", "heif", "webp", "bmp", "tif",
        "tiff", "svg", "raw", "cr2", "nef", "arw", "dng", "ico",
    },
    "PDF": {"pdf"},
    "Documents": {
        "doc", "docx", "odt", "rtf", "txt", "md", "pages", "tex", "epub",
        "mobi",
    },
    "Tableurs": {"xls", "xlsx", "ods", "csv", "numbers", "tsv"},
    "Présentations": {"ppt", "pptx", "odp", "key"},
    "Vidéos": {"mp4", "mov", "avi", "mkv", "m4v", "wmv", "webm", "flv"},
    "Musique": {"mp3", "wav", "aac", "flac", "m4a", "ogg", "aiff", "wma"},
    "Archives": {"zip", "rar", "7z", "tar", "gz", "tgz", "bz2", "xz"},
    "Installateurs": {"dmg", "pkg", "mpkg", "app", "exe", "msi"},
    "Code": {
        "py", "js", "ts", "html", "css", "json", "xml", "yaml", "yml", "sh",
        "java", "c", "cpp", "h", "swift", "rb", "go", "rs", "php", "sql",
        "ipynb",
    },
    "Polices": {"ttf", "otf", "woff", "woff2"},
    "Contacts et agendas": {"vcf", "ics"},
}
EXT_TO_CATEGORY = {e: c for c, exts in CATEGORIES.items() for e in exts}

SCREENSHOT_RE = re.compile(
    r"^(capture d.écran|screenshot|screen shot|capture)", re.IGNORECASE
)
# Fichiers à ne jamais toucher.
IGNORED_NAMES = {".DS_Store", "Icon\r", "desktop.ini", "Thumbs.db"}
IGNORED_SUFFIXES = {".crdownload", ".download", ".part", ".tmp"}

DUPLICATES_FOLDER = "Doublons"
OTHER_FOLDER = "Divers"


@dataclass
class Move:
    src: str
    dst: str
    reason: str


@dataclass
class Plan:
    root: str
    moves: list[Move] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    ai_used: bool = False
    ai_error: str | None = None

    def summary(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for m in self.moves:
            rel = Path(m.dst).relative_to(self.root)
            top = rel.parts[0] if len(rel.parts) > 1 else "."
            counts[top] = counts.get(top, 0) + 1
        return dict(sorted(counts.items(), key=lambda kv: -kv[1]))

    def to_dict(self) -> dict:
        return {
            "root": self.root,
            "moves": [asdict(m) for m in self.moves],
            "skipped": self.skipped,
            "summary": self.summary(),
            "ai_used": self.ai_used,
            "ai_error": self.ai_error,
        }


# --------------------------------------------------------------------------
# Analyse
# --------------------------------------------------------------------------


def _is_ignored(p: Path) -> bool:
    return (
        p.name.startswith(".")
        or p.name in IGNORED_NAMES
        or p.suffix.lower() in IGNORED_SUFFIXES
    )


def _extension(p: Path) -> str:
    return p.suffix.lower().lstrip(".")


def classify(p: Path) -> str:
    """Retourne le nom du dossier de destination pour un fichier."""
    ext = _extension(p)
    if SCREENSHOT_RE.match(p.name) and ext in CATEGORIES["Images"] | {"mov"}:
        return "Captures d'écran"
    return EXT_TO_CATEGORY.get(ext, OTHER_FOLDER)


def _file_hash(p: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while block := f.read(chunk):
            h.update(block)
    return h.hexdigest()


def _date_folder(p: Path, mode: str) -> str | None:
    if mode == "none":
        return None
    st = p.stat()
    ts = getattr(st, "st_birthtime", None) or st.st_mtime
    d = datetime.fromtimestamp(ts)
    if mode == "year":
        return f"{d:%Y}"
    return f"{d:%Y}/{d:%m}"


def _unique_destination(dst: Path, taken: set[str]) -> Path:
    """Évite d'écraser un fichier : ajoute « (2) », « (3) »…"""
    candidate = dst
    n = 2
    while candidate.exists() or str(candidate) in taken:
        candidate = dst.with_name(f"{dst.stem} ({n}){dst.suffix}")
        n += 1
    return candidate


def build_plan(
    root: str | Path,
    *,
    date_mode: str = "none",
    find_duplicates: bool = True,
    use_ai: bool = False,
    ai_model: str = "llama3.2",
    min_age_minutes: int = 2,
) -> Plan:
    """Analyse le dossier (premier niveau seulement) et propose un plan."""
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"Ce dossier n'existe pas : {root}")
    if root == Path.home() or root == Path("/"):
        raise ValueError(
            "Par sécurité, choisissez un sous-dossier (Téléchargements, "
            "Bureau, Documents…) plutôt que votre dossier personnel entier."
        )

    plan = Plan(root=str(root))
    now = time.time()
    files: list[Path] = []
    for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if _is_ignored(entry):
            continue
        is_bundle = entry.is_dir() and entry.suffix.lower() == ".app"
        if entry.is_symlink() or (entry.is_dir() and not is_bundle):
            continue  # on ne touche pas aux dossiers existants
        if now - entry.stat().st_mtime < min_age_minutes * 60:
            plan.skipped.append(f"{entry.name} (modifié il y a moins de "
                                f"{min_age_minutes} min)")
            continue
        files.append(entry)

    # Doublons : même taille puis même empreinte → le plus ancien est gardé.
    duplicates: set[Path] = set()
    if find_duplicates:
        by_size: dict[int, list[Path]] = {}
        for f in files:
            if f.is_file():
                by_size.setdefault(f.stat().st_size, []).append(f)
        for group in by_size.values():
            if len(group) < 2:
                continue
            by_hash: dict[str, list[Path]] = {}
            for f in group:
                try:
                    by_hash.setdefault(_file_hash(f), []).append(f)
                except OSError:
                    continue
            for same in by_hash.values():
                same.sort(key=lambda p: (p.stat().st_mtime, len(p.name)))
                duplicates.update(same[1:])

    ai_folders: dict[str, str] = {}
    if use_ai:
        candidates = [
            f.name for f in files
            if f not in duplicates
            and classify(f) in {"PDF", "Documents", "Tableurs", OTHER_FOLDER}
        ]
        if candidates:
            try:
                ai_folders = ai_suggest_folders(candidates, model=ai_model)
                plan.ai_used = True
            except Exception as exc:  # Ollama absent, modèle manquant…
                plan.ai_error = str(exc)

    taken: set[str] = set()
    for f in files:
        if f in duplicates:
            folder, reason = DUPLICATES_FOLDER, "copie identique d'un autre fichier"
        else:
            folder = classify(f)
            reason = f"type .{_extension(f) or '?'}"
            theme = ai_folders.get(f.name)
            if theme:
                folder = f"{folder}/{theme}"
                reason += f" · thème « {theme} » (IA)"
            date_sub = _date_folder(f, date_mode)
            if date_sub and folder != DUPLICATES_FOLDER:
                folder = f"{folder}/{date_sub}"
        dst = _unique_destination(root / folder / f.name, taken)
        taken.add(str(dst))
        plan.moves.append(Move(src=str(f), dst=str(dst), reason=reason))
    return plan


# --------------------------------------------------------------------------
# IA locale (facultative) via Ollama — rien ne quitte votre Mac
# --------------------------------------------------------------------------

_SAFE_FOLDER_RE = re.compile(r"[^\w \-'’éèêàâçîïôûùëÉÈÀÇ&]+")


def _clean_folder_name(name: str) -> str | None:
    name = _SAFE_FOLDER_RE.sub("", str(name)).strip(" .-")[:40]
    if not name or name.lower() in {"divers", "autre", "autres", "other"}:
        return None
    return name[0].upper() + name[1:]


def ai_suggest_folders(
    filenames: list[str],
    *,
    model: str = "llama3.2",
    host: str = "http://localhost:11434",
    batch_size: int = 40,
) -> dict[str, str]:
    """Demande à un modèle local un thème court pour chaque nom de fichier."""
    result: dict[str, str] = {}
    for i in range(0, len(filenames), batch_size):
        batch = filenames[i:i + batch_size]
        prompt = (
            "Tu ranges les fichiers d'un utilisateur. Pour chaque nom de "
            "fichier ci-dessous, propose un thème de dossier court en "
            "français (1 à 2 mots, ex : Factures, Impôts, Banque, Travail, "
            "Santé, Logement, Voyages, Études, Recettes, Contrats, CV). "
            "Réutilise les mêmes thèmes autant que possible. Si tu ne sais "
            "pas, mets \"Divers\".\nRéponds UNIQUEMENT avec un objet JSON "
            "{\"nom de fichier\": \"Thème\"}.\n\nFichiers :\n"
            + "\n".join(f"- {n}" for n in batch)
        )
        body = json.dumps({
            "model": model,
            "prompt": prompt,
            "stream": False,
            "format": "json",
            "options": {"temperature": 0},
        }).encode()
        req = urllib.request.Request(
            f"{host}/api/generate", data=body,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                raw = json.loads(resp.read())["response"]
        except urllib.error.URLError as exc:
            raise RuntimeError(
                "IA locale indisponible : lancez l'application Ollama "
                f"et installez le modèle (« ollama pull {model} »)."
            ) from exc
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        for name, theme in data.items():
            if name in batch and (clean := _clean_folder_name(theme)):
                result[name] = clean
    return result


# --------------------------------------------------------------------------
# Application et annulation
# --------------------------------------------------------------------------


def apply_plan(plan: Plan | dict) -> dict:
    """Déplace les fichiers et écrit un journal pour pouvoir annuler."""
    if isinstance(plan, Plan):
        plan = plan.to_dict()
    root = Path(plan["root"]).resolve()
    done: list[dict] = []
    errors: list[str] = []
    for m in plan["moves"]:
        src, dst = Path(m["src"]), Path(m["dst"])
        # Garde-fou : tout doit rester à l'intérieur du dossier choisi.
        try:
            src.resolve().relative_to(root)
            dst.resolve().relative_to(root)
        except ValueError:
            errors.append(f"{src.name} : chemin hors du dossier, ignoré")
            continue
        if not src.exists():
            errors.append(f"{src.name} : introuvable (déjà déplacé ?)")
            continue
        if dst.exists():
            dst = _unique_destination(dst, set())
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            done.append({"src": str(src), "dst": str(dst)})
        except OSError as exc:
            errors.append(f"{src.name} : {exc}")

    journal = None
    if done:
        HISTORY_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        journal = HISTORY_DIR / f"{stamp}.json"
        journal.write_text(json.dumps({
            "date": datetime.now().isoformat(timespec="seconds"),
            "root": str(root),
            "moves": done,
            "undone": False,
        }, ensure_ascii=False, indent=2))
    return {"moved": len(done), "errors": errors,
            "journal": str(journal) if journal else None}


def list_history() -> list[dict]:
    if not HISTORY_DIR.exists():
        return []
    items = []
    for j in sorted(HISTORY_DIR.glob("*.json"), reverse=True):
        try:
            data = json.loads(j.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        items.append({"id": j.stem, "date": data["date"], "root": data["root"],
                      "count": len(data["moves"]), "undone": data["undone"]})
    return items


def undo(journal_id: str | None = None) -> dict:
    """Remet chaque fichier à sa place d'origine."""
    history = [h for h in list_history() if not h["undone"]]
    if journal_id is None:
        if not history:
            return {"restored": 0, "errors": ["Rien à annuler."]}
        journal_id = history[0]["id"]
    if not re.fullmatch(r"[\w\-]+", journal_id):
        return {"restored": 0, "errors": ["Identifiant invalide."]}
    path = HISTORY_DIR / f"{journal_id}.json"
    data = json.loads(path.read_text())
    if data["undone"]:
        return {"restored": 0, "errors": ["Déjà annulé."]}
    restored, errors = 0, []
    for m in reversed(data["moves"]):
        src, dst = Path(m["src"]), Path(m["dst"])
        if not dst.exists():
            errors.append(f"{dst.name} : n'est plus à l'endroit prévu")
            continue
        target = _unique_destination(src, set()) if src.exists() else src
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(dst), str(target))
            restored += 1
        except OSError as exc:
            errors.append(f"{dst.name} : {exc}")
            continue
        # Supprime les dossiers créés par le rangement s'ils sont vides.
        parent = dst.parent
        root = Path(data["root"])
        while parent != root and parent.is_relative_to(root):
            try:
                leftovers = [p for p in parent.iterdir() if p.name != ".DS_Store"]
                if leftovers:
                    break
                for p in parent.iterdir():
                    p.unlink()
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent
    data["undone"] = True
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    return {"restored": restored, "errors": errors}


# --------------------------------------------------------------------------
# Ligne de commande
# --------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Range un dossier en désordre.")
    ap.add_argument("folder", nargs="?", help="dossier à ranger")
    ap.add_argument("--apply", action="store_true", help="ranger pour de vrai")
    ap.add_argument("--dates", choices=["none", "year", "month"],
                    default="none", help="sous-dossiers par année / mois")
    ap.add_argument("--no-duplicates", action="store_true")
    ap.add_argument("--ai", action="store_true",
                    help="thèmes intelligents via Ollama (local)")
    ap.add_argument("--model", default="llama3.2")
    ap.add_argument("--undo", action="store_true",
                    help="annuler le dernier rangement")
    args = ap.parse_args(argv)

    if args.undo:
        r = undo()
        print(f"{r['restored']} fichier(s) remis en place.")
        for e in r["errors"]:
            print("  !", e)
        return 0
    if not args.folder:
        ap.error("indiquez un dossier (ex : ~/Downloads)")

    plan = build_plan(args.folder, date_mode=args.dates,
                      find_duplicates=not args.no_duplicates,
                      use_ai=args.ai, ai_model=args.model)
    if plan.ai_error:
        print("IA :", plan.ai_error, file=sys.stderr)
    if not plan.moves:
        print("Ce dossier est déjà rangé. ✨")
        return 0
    for folder, n in plan.summary().items():
        print(f"  {folder:<25} {n} fichier(s)")
    if not args.apply:
        print(f"\n{len(plan.moves)} fichier(s) seraient rangés. "
              "Ajoutez --apply pour le faire.")
        return 0
    r = apply_plan(plan)
    print(f"\n{r['moved']} fichier(s) rangés. Annulation possible : --undo")
    for e in r["errors"]:
        print("  !", e)
    return 0


if __name__ == "__main__":
    os.umask(0o022)
    sys.exit(main())
