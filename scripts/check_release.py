"""Build and test the exact distributions that the publication job receives."""
import argparse
from email.parser import BytesParser
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text("utf8"))["project"]


class PosixHeader(tarfile.TarInfo):
    @classmethod
    def frombuf(cls, buf, encoding, errors):
        # tarfile normally consumes extended headers before yielding members.
        member = super().frombuf(buf, encoding, errors)
        if buf[257:265] != tarfile.POSIX_MAGIC or member.type not in (
                b"0", b"5", b"x", b"g", b"1", b"2", b"\0"):
            raise ValueError(f"Non-POSIX tar header for {member.name}")
        return member


def run(*command, cwd=ROOT):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONDONTWRITEBYTECODE="1")
    env.pop("PYTHONPATH", None)
    env.pop("VIRTUAL_ENV", None)
    subprocess.run(command, check=True, cwd=cwd, env=env)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--collect", action="store_true")
    args = parser.parse_args()
    tag = os.getenv("RELEASE_TAG")
    if PROJECT["name"] != "anchorscad" or (tag and tag != "v" + PROJECT["version"]):
        raise ValueError("Unexpected package or release tag")
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        run("uv", "build", "--no-sources", "--out-dir", tmp)
        source, = out.glob("*.tar.gz")
        wheel, = out.glob("*.whl")
        with tarfile.open(source, "r:gz", tarinfo=PosixHeader) as tar:
            for item in tar:
                if item.sparse or any(k.startswith(("GNU.", "SCHILY.", "LIBARCHIVE."))
                                      for k in item.pax_headers):
                    raise ValueError(f"Unsupported tar extensions in {item.name}")
            license_text = tar.extractfile(source.name[:-7] + "/LICENSE").read()
        with zipfile.ZipFile(wheel) as archive:
            if archive.comment or archive.testzip():
                raise ValueError("Invalid or commented wheel")
            metadata, = [n for n in archive.namelist() if n.endswith(".dist-info/METADATA")]
            fields = BytesParser().parsebytes(archive.read(metadata))
            if (fields["Name"] != PROJECT["name"] or fields["Version"] != PROJECT["version"]
                    or fields["License-Expression"] != PROJECT["license"]):
                raise ValueError("Distribution metadata mismatch")
            packaged = archive.read(metadata.removesuffix("METADATA") + "licenses/LICENSE")
            for text in (license_text, packaged):
                if text.decode().splitlines() != (ROOT / "LICENSE").read_text("utf8").splitlines():
                    raise ValueError("Distribution license mismatch")
        run("uvx", "--from", "twine==7.0.0", "twine", "check", "--strict", str(source), str(wheel))
        python = ("uv", "run", "--isolated", "--no-project", "--no-sources", "--python", "3.12")
        for archive in (source, wheel):
            run(*python, "--with", str(archive), "python", "-I", "-c",
                "import anchorscad_desktop, gryth_pyrolyze, pyrolyze_qt6, mcp", cwd=out)
        run(*python, "--with", str(wheel), "--with", "pytest>=8,<10",
            "python", "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *sorted((ROOT / "tests").glob("test_desktop_*.py")))
        if args.collect:
            dest = ROOT / "dist"
            dest.mkdir(exist_ok=False)
            for artifact in (source, wheel):
                shutil.copy2(artifact, dest)


if __name__ == "__main__":
    main()
