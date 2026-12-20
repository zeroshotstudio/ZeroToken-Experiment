"""Prepare pinned public source distributions as data. Never import them."""
import argparse
import hashlib
from pathlib import Path
import tarfile
import urllib.request

SOURCES = {
    "pip": ("https://files.pythonhosted.org/packages/20/16/650289cd3f43d5a2fadfd98c68bd1e1e7f2550a1a5326768cddfbcedb2c5/pip-25.2.tar.gz",
            "578283f006390f85bb6282dffb876454593d637f5d1be494b5202ce4877e71f2"),
    "pydantic": ("https://files.pythonhosted.org/packages/00/dd/4325abf92c39ba8623b5af936ddb36ffcfe0beae70405d456ab1fb2f5b8c/pydantic-2.11.7.tar.gz",
                 "d989c3c6cb79469287b1569f7447a17848c998458d49ebe294e975b9baf0f0db"),
    "mkdocs": ("https://files.pythonhosted.org/packages/bc/c6/bbd4f061bd16b378247f12953ffcb04786a618ce5e904b8c5a01a0309061/mkdocs-1.6.1.tar.gz",
               "7b432f01d928c084353ab39c57282f29f92136665bdd6abf7c1ec8d822ef86f2"),
    "httpx": ("https://files.pythonhosted.org/packages/b1/df/48c586a5fe32a0f01324ee087459e112ebb7224f646c0b5023f5e79e9956/httpx-0.28.1.tar.gz",
              "75e98c5f16b0f35b567856f597f06ff2270a374470a5c2392242528e3e3e42fc"),
}


def prepare(home, name):
    url, expected = SOURCES[name]
    archive = home / url.split("/")[-1]
    home.mkdir(parents=True, exist_ok=True)
    if not archive.exists():
        with urllib.request.urlopen(url,timeout=45) as r:
            archive.write_bytes(r.read(32*1024*1024))
    if hashlib.sha256(archive.read_bytes()).hexdigest() != expected:
        raise ValueError("archive digest mismatch")
    root = home / name
    root.mkdir()
    with tarfile.open(archive, "r:gz") as src:
        for entry in src:
            path = Path(entry.name)
            if not entry.isfile() or path.is_absolute() or ".." in path.parts or ".git" in path.parts:
                continue
            dst = root.joinpath(*path.parts[1:])
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(src.extractfile(entry).read())
    print(name, "verified", expected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    folder = parser.parse_args().folder
    for name in SOURCES:
        prepare(folder,name)
