"""Restore the bundled Argos model from its pinned, public distribution archive."""

import argparse
import hashlib
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path

URL = "https://argos-net.com/v1/translate-en_zh-1_9.argosmodel"
ARCHIVE_SHA256 = "433e7c4f034d87fbe2353161e05f18646d7999452f801a4e1f0378522b9850ab"
MODEL_DIR = Path(__file__).resolve().parents[1] / "models" / "argos-en-zh-1.9"
MEMBERS = (
    "README.md", "metadata.json", "sentencepiece.model",
    "model/config.json", "model/model.bin", "model/shared_vocabulary.json",
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="Use an already downloaded .argosmodel")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        archive = args.archive
        if archive is None:
            archive = Path(temp) / "model.zip"
            with urllib.request.urlopen(URL, timeout=120) as response, archive.open("wb") as stream:
                shutil.copyfileobj(response, stream)
        digest = hashlib.sha256()
        with archive.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        if digest.hexdigest() != ARCHIVE_SHA256:
            raise ValueError("Unexpected model archive SHA-256")
        with zipfile.ZipFile(archive) as package:
            for name in MEMBERS:
                dest = MODEL_DIR / name
                dest.parent.mkdir(exist_ok=True, parents=True)
                with package.open("translate-en_zh-1_9/" + name) as source, dest.open("wb") as target:
                    shutil.copyfileobj(source, target)
    print(f"Verified English-to-Chinese model at {MODEL_DIR}")


if __name__ == "__main__":
    main()
