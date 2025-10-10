#!/usr/bin/env python3
"""
Oxford-IIIT Pet downloader (student-friendly)

Changes vs original:
- Still downloads/extracts into <ROOT>/oxford-iiit-pet/
- Additionally creates <ROOT>/oxford-iiit-pet/images_prefixed/ with
  files renamed as 'Cat_<breed>_<id>.jpg' / 'Dog_<breed>_<id>.jpg'
  using hardlinks when possible (copy fallback).
- Writes two artifacts in annotations/:
  * prefixed_classes.json (ordered list of class display names)
  * image_to_prefixed_label.csv (paths point to images_prefixed/)
After this, notebooks can just glob images_prefixed/*.jpg, parse names, and split.
"""
import argparse, tarfile, urllib.request, json, os, shutil, re
from pathlib import Path

IMAGES_URL = "https://www.robots.ox.ac.uk/~vgg/data/pets/data/images.tar.gz"
ANNOTS_URL = "https://www.robots.ox.ac.uk/~vgg/data/pets/data/annotations.tar.gz"
IMAGES_MD5 = "5c4f3ee8e5d25df40f4fd59a7f44e54c"
ANNOTS_MD5 = "95a8c909bbe2e81eed6a22bccdf3f68f"

def md5sum(path: Path, chunk=1<<20):
    import hashlib
    h = hashlib.md5()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(chunk), b""):
            h.update(b)
    return h.hexdigest()

def download(url: str, dest: Path):
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():  # idempotent
        print(f"[found] {dest} ({dest.stat().st_size/1e6:.1f} MB)")
        return
    print(f"[downloading] {url}")
    with urllib.request.urlopen(url) as r, dest.open("wb") as f:
        total = int(r.headers.get("Content-Length", "0") or 0)
        read = 0
        while True:
            chunk = r.read(1<<20)  # 1MB
            if not chunk:
                break
            f.write(chunk); read += len(chunk)
            if total:
                print(f"  {read/1e6:.1f}/{total/1e6:.1f} MB", end="\r")
    print("\n[done]")

def extract(archive: Path, dest: Path):
    print(f"[extract] {archive.name} -> {dest}")
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive) as tar:
        tar.extractall(dest)

def parse_list_txt(list_txt: Path):
    """Yield tuples (stem, class_idx0, species, breed_name, id_str)."""
    with list_txt.open("r", encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            parts = s.split()
            if len(parts) < 3:
                continue
            stem = parts[0]             # e.g., 'Abyssinian_123'
            cls  = int(parts[1]) - 1    # 0-based
            sp   = int(parts[2])        # 1=cat, 2=dog
            toks = stem.split("_")
            if len(toks) >= 2 and toks[-1].isdigit():
                breed_tokens = toks[:-1]
                id_str = toks[-1]
            else:
                breed_tokens = toks
                id_str = "0"
            breed_name = "_".join(breed_tokens)
            yield stem, cls, sp, breed_name, id_str

def write_prefixed_artifacts(base: Path):
    ann  = base / "annotations"
    list_txt = ann / "list.txt"
    if not list_txt.exists():
        print("[post] annotations/list.txt not found; skipping artifacts")
        return

    class_to_species = {}
    class_to_breed   = {}
    image_rows       = []  # (image_relpath, prefixed_label)

    for stem, cls, sp, breed_name, id_str in parse_list_txt(list_txt):
        class_to_species.setdefault(cls, sp)
        class_to_breed.setdefault(cls, breed_name)
        pref = "Cat" if sp == 1 else ("Dog" if sp == 2 else "Unknown")
        new_filename = f"{pref}_{breed_name}_{id_str}.jpg"
        image_rows.append((str(Path("images_prefixed") / new_filename), f"{pref}_{breed_name}"))

    n_classes = (max(class_to_species.keys()) + 1) if class_to_species else 0
    class_names = []
    for i in range(n_classes):
        sp = class_to_species.get(i, 0)
        breed = class_to_breed.get(i, f"class{i}")
        pref = "Cat" if sp == 1 else ("Dog" if sp == 2 else "Unknown")
        class_names.append(f"{pref}_{breed}")

    out_json = ann / "prefixed_classes.json"
    out_json.write_text(json.dumps({"class_names": class_names}, indent=2), encoding="utf-8")
    print(f"[post] wrote {out_json}")

    out_csv = ann / "image_to_prefixed_label.csv"
    with out_csv.open("w", encoding="utf-8") as f:
        f.write("image_relpath,prefixed_label\n")
        for img_rel, lab in image_rows:
            f.write(f"{img_rel},{lab}\n")
    print(f"[post] wrote {out_csv}")

def make_prefixed_images(base: Path, mode: str = "link", inplace: bool = False):
    """Create images_prefixed/ with Cat_/Dog_ filenames via hardlinks or copies.

    mode: 'link' (default) tries os.link then falls back to 'copy'.
          'copy' always copies.
    """
    ann = base / "annotations"
    imgs = base / "images"
    out  = base / "images_prefixed"
    if not inplace:
        out.mkdir(parents=True, exist_ok=True)
    list_txt = ann / "list.txt"
    assert list_txt.exists(), f"Missing {list_txt}; run extraction first."

    total = 0
    created = 0
    for stem, cls, sp, breed_name, id_str in parse_list_txt(list_txt):
        total += 1
        pref = "Cat" if sp == 1 else ("Dog" if sp == 2 else "Unknown")
        new_filename = f"{pref}_{breed_name}_{id_str}.jpg"

        src = imgs / f"{stem}.jpg"
        if not src.exists():
            print(f"[warn] missing source: {src}")
            continue
        if inplace:
            dst_inplace = imgs / new_filename
            if dst_inplace.exists():
                continue
            src.rename(dst_inplace)
            created += 1
        else:
            dst = out / new_filename
            if dst.exists():
                continue
            try:
                if mode == "copy":
                    shutil.copy2(src, dst)
                else:
                    os.link(src, dst)  # hardlink (no extra disk), falls back to copy
                created += 1
            except Exception:
                shutil.copy2(src, dst)
                created += 1
    print(f"[prefixed] {created} new files in {out} (from {total} listed)")

def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", nargs="+", default=["./datasets"],
                    help="Parent directory that will contain 'oxford-iiit-pet' (quotes if spaces)")
    ap.add_argument("--copy", action="store_true",
                    help="Copy images instead of creating hardlinks (use if your FS does not support hardlinks)." )
    ap.add_argument("--inplace", action="store_true",
                    help="Rename inside 'images/' instead of creating 'images_prefixed/'. This will break official annotation links.")
    args = ap.parse_args()
    root = Path(" ".join(args.root))
    base = root / "oxford-iiit-pet"
    tmp  = base / "_tmp"
    tmp.mkdir(parents=True, exist_ok=True)

    img_tar = tmp / "images.tar.gz"
    ann_tar = tmp / "annotations.tar.gz"

    download(IMAGES_URL, img_tar)
    download(ANNOTS_URL, ann_tar)

    assert md5sum(img_tar) == IMAGES_MD5, "MD5 mismatch for images.tar.gz"
    assert md5sum(ann_tar) == ANNOTS_MD5, "MD5 mismatch for annotations.tar.gz"
    print("[md5] checks OK")

    extract(img_tar, base)
    extract(ann_tar, base)

    try:
        img_tar.unlink(); ann_tar.unlink(); tmp.rmdir()
        print("[cleanup] removed temporary archives")
    except Exception:
        pass

    # Create prefixed image views + artifacts
    make_prefixed_images(base, mode=("copy" if args.copy else "link"), inplace=args.inplace)
    write_prefixed_artifacts(base)

    print(f"\n[ready] Students can now glob {base/'images_prefixed'} and parse names.")
    print(f"[ready] Dataset root: {root.resolve()} (contains 'oxford-iiit-pet')")

if __name__ == "__main__":
    main()
