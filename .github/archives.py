"""Make installable module archives from the immutable commits in release.json."""
import ast
import hashlib
import io
import json
from pathlib import Path
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


def git(*args):
    return subprocess.check_output(["git", *args])


def build():
    meta = json.loads(Path("release.json").read_text(encoding="utf8"))
    module, version = meta["module"], meta["version"]
    if not module.isidentifier() or list(meta["commits"]) != ["18.0", "19.0", "20.0"]:
        raise ValueError("Unexpected release metadata")
    out = Path("packages")
    out.mkdir(exist_ok=True)
    checksums, sources = [], []
    for series, rev in meta["commits"].items():
        if len(rev) != 40 or not all(c in "0123456789abcdef" for c in rev):
            raise ValueError(rev)
        source = git("-c", "core.autocrlf=true", "archive", "--format=zip", rev, module)
        with ZipFile(io.BytesIO(source)) as z:
            files = {p: z.read(p) for p in z.namelist() if not p.endswith("/")}
        if any(not p.startswith(module + "/") or ".." in p.split("/") for p in files):
            raise ValueError("Unexpected archive member")
        manifest = ast.literal_eval(files[module + "/__manifest__.py"].decode("utf8"))
        if manifest["version"] != series + "." + version or manifest["license"] != meta["license"]:
            raise ValueError("Manifest mismatch")
        filename = f"{module}-{series}.{version}.zip"
        dest = out / filename
        with ZipFile(dest, "w") as archive:
            for name, data in sorted(files.items()):
                entry = ZipInfo(name)
                entry.external_attr = 0o100644 << 16
                entry.create_system = 3
                archive.writestr(entry, data, compress_type=ZIP_DEFLATED, compresslevel=9)
        with ZipFile(dest) as archive:
            if archive.testzip():
                raise ValueError(filename)
        checksums.append(hashlib.sha256(dest.read_bytes()).hexdigest() + "  " + filename)
        sources.append(f"{filename}  {rev}")
    for name, lines in [("SHA256SUMS", checksums), ("SOURCES", sources)]:
        (out / (name + ".txt")).write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")


if __name__ == "__main__":
    build()
