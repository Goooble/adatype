"""Fetch publisher files and produce a local provenance and integrity report."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import zipfile
from datetime import date
from pathlib import Path, PurePosixPath


ROOT = Path(__file__).resolve().parents[1] / "data" / "raw"
LOCK = Path(__file__).with_name("source-lock.json")
PHYSIONET = "https://physionet.org/files"
MENDELEY = ("https://data.mendeley.com/public-api/datasets/"
            "z39mhdsynx/files?folder_id=root&version=3&$start=0&$limit=1000")
SOURCES = {
    "aalto": ("Dhakal et al., CHI 2018, 10.1145/3173574.3174220",
              "Research and noncommercial use with attribution", {
        "aalto.zip": "https://userinterfaces.aalto.fi/136Mkeystrokes/data/Keystrokes.zip",
    }),
    "tappy": ("PhysioNet Tappy 1.0.0, 10.13026/C2K08D", "ODC-BY-1.0", {
        f"tappy/{name}": f"{PHYSIONET}/tappy/1.0.0/{name}"
        for name in ("Archived-Data.zip", "Archived-users.zip", "SHA256SUMS.txt")
    }),
    "neuroqwerty": ("PhysioNet MIT-CSXPD 1.0.0, 10.13026/C2859Q", "ODC-BY-1.0", {
        f"nqmitcsxpd/{name}": f"{PHYSIONET}/nqmitcsxpd/1.0.0/{name}"
        for name in ("neuroQWERTY.zip", "SHA256SUMS.txt")
    }),
    "york": ("MacKenzie and Soukoreff, CHI 2003", "Research use invited", {
        "phrases2.txt": "https://www.yorku.ca/mack/phrases2.txt",
    }),
}


def download(url, path):
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(path.suffix + ".part")
    subprocess.run(["curl", "--fail", "--location", "--silent", "--show-error",
                    "--retry", "2", "--connect-timeout", "30", "--max-time", "1800",
                    "--continue-at", "-", "--output", partial, url], check=True)
    partial.replace(path)


def mendeley_files():
    listing = json.loads(subprocess.check_output([
        "curl", "--fail", "--location", "--silent", "--show-error", "--max-time", "60",
        "--header", "Accept: application/vnd.mendeley-public-dataset.1+json",
        "--referer", "https://data.mendeley.com/datasets/z39mhdsynx/3", MENDELEY,
    ]))
    if isinstance(listing, dict):
        listing = listing["files"]
    files = {entry["filename"]: entry["content_details"] for entry in listing}
    parts = {f"Archived Data.zip.{index:03d}" for index in range(1, 14)}
    expected = parts | {"Archived Users.zip"}
    if not expected <= files.keys():
        raise ValueError(f"Unexpected Mendeley listing: {sorted(files)}")
    return ({f"mendeley/{name}": files[name]["download_url"] for name in sorted(expected)},
            {name: files[name]["sha256_hash"] for name in expected})


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def safe_members(names):
    for filename in names:
        name = PurePosixPath(filename.replace(chr(92), "/"))
        if not name.parts or name.is_absolute() or ".." in name.parts or ":" in name.parts[0]:
            raise ValueError(f"Unsafe archive member: {filename}")


def inspect_aalto(path):
    # The publisher's ZIP64 layout is readable by Info-ZIP.
    names = subprocess.check_output(["unzip", "-Z1", path], text=True).splitlines()
    safe_members(names)
    subprocess.run(["unzip", "-tq", path], check=True, capture_output=True)
    return {"members": len(names)}


def inspect_zip(path):
    with zipfile.ZipFile(path) as archive:
        safe_members(archive.namelist())
        invalid = archive.testzip()
        if invalid:
            raise ValueError(f"Corrupt archive member: {invalid}")
        return {"members": len(archive.infolist())}


def inspect_source(files, source, hashes):
    records = {}
    for relative in files:
        if relative.endswith("SHA256SUMS.txt"):
            for line in (ROOT / relative).read_text().splitlines():
                digest, name = line.split(maxsplit=1)
                hashes[name.lstrip("*")] = digest
    pinned = json.loads(LOCK.read_text()) if LOCK.exists() else {}
    for relative, url in files.items():
        path = ROOT / relative
        digest = checksum(path)
        expected = hashes.get(path.name)
        if relative in pinned and digest != pinned[relative]["sha256"]:
            raise ValueError(f"Downloaded file differs from the pinned source: {relative}")
        if expected and digest != expected:
            raise ValueError(f"Publisher checksum mismatch: {relative}")
        if hashes and path.suffix == ".zip" and not expected:
            raise ValueError(f"No publisher checksum for {relative}")
        record = {"url": url, "bytes": path.stat().st_size, "sha256": digest,
                  "publisher_sha256": expected}
        if path.suffix == ".zip":
            record.update(inspect_aalto(path) if source == "aalto" else inspect_zip(path))
        if source == "york":
            phrases = [line.strip() for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
            if len(phrases) != 500:
                raise ValueError(f"Expected 500 York phrases, got {len(phrases)}")
            record["phrases"] = len(phrases)
        records[relative] = record
    if source == "mendeley":
        assembled = ROOT / "mendeley" / "timing.zip"
        partial = assembled.with_suffix(".part")
        with partial.open("wb") as output:
            for index in range(1, 14):
                part = ROOT / "mendeley" / f"Archived Data.zip.{index:03d}"
                with part.open("rb") as stream:
                    shutil.copyfileobj(stream, output)
        records["assembled"] = inspect_zip(partial)
        partial.replace(assembled)
    return records


def import_mendeley_bundle(files):
    path = ROOT / "mendeley-publisher.zip"
    if not path.exists():
        return
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        safe_members(names)
        by_basename = {Path(name).name: name for name in names}
        for relative in files:
            destination = ROOT / relative
            name = by_basename.get(destination.name)
            if not name or destination.exists():
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            partial = destination.with_suffix(destination.suffix + ".part")
            with archive.open(name) as source, partial.open("wb") as output:
                shutil.copyfileobj(source, output)
            partial.replace(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", nargs="*", default=[*SOURCES, "mendeley"])
    parser.add_argument("--verify-only", action="store_true",
                        help="Check downloaded files against the committed lock without using the network")
    args = parser.parse_args()
    unknown = set(args.sources) - {*SOURCES, "mendeley"}
    if unknown:
        parser.error(f"Unknown sources: {sorted(unknown)}")
    if args.verify_only:
        pinned = json.loads(LOCK.read_text())
        failed = False
        for source in args.sources:
            files = ([name for name in pinned if name.startswith("mendeley/")]
                     if source == "mendeley" else SOURCES[source][2])
            if not files:
                parser.error(f"No pinned files for {source}")
            for name in files:
                path = ROOT / name
                if (not path.is_file() or path.stat().st_size != pinned[name]["bytes"]
                    or checksum(path) != pinned[name]["sha256"]):
                    print(f"{source}: verification failed for {name}", flush=True)
                    failed = True
                else:
                    print(f"{source}: verified {name}", flush=True)
        return int(failed)

    ROOT.mkdir(parents=True, exist_ok=True)
    report_path = ROOT / "manifest.json"
    report = json.loads(report_path.read_text()) if report_path.exists() else {}
    report["chi2026"] = {"status": "public dataset release unverified",
                         "paper": "https://doi.org/10.1145/3772318.3791184"}
    failed = False
    for source in args.sources:
        try:
            hashes = {}
            if source == "mendeley":
                citation, license = "Adams 2023, 10.17632/z39mhdsynx.3", "CC-BY-4.0"
                files, hashes = mendeley_files()
                import_mendeley_bundle(files)
            else:
                citation, license, files = SOURCES[source]
            for relative, url in files.items():
                download(url, ROOT / relative)
            report[source] = {"status": "archive verified", "checked": date.today().isoformat(),
                              "citation": citation, "terms": license,
                              "files": inspect_source(files, source, hashes)}
        except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile, subprocess.CalledProcessError) as error:
            report[source] = {"status": "failed", "reason": str(error)}
            failed = True
        print(source, report[source]["status"], report[source].get("reason", ""), flush=True)
        if report_path.exists():
            existing = json.loads(report_path.read_text())
            existing.update({source: report[source], "chi2026": report["chi2026"]})
            report = existing
        temporary = report_path.with_suffix(f".{os.getpid()}.tmp")
        temporary.write_text(json.dumps(report, indent=2) + "\n")
        os.replace(temporary, report_path)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
