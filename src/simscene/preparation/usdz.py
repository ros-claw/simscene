"""Admit a bounded, local USDZ closure before opening it as a stage."""
from contextlib import contextmanager
import hashlib
from posixpath import relpath
from pathlib import Path, PurePosixPath
import stat
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZIP_STORED, ZipFile

from .profiles import PreparationError

USD_LAYERS = {".usd", ".usda", ".usdc"}
TEXTURES = {".png", ".jpg", ".jpeg", ".exr", ".tif", ".tiff", ".webp", ".bmp", ".tga"}
MAX_PACKAGE_BYTES = 128 * 1024 * 1024
MAX_MEMBERS = 256


def _fail(message, code="verification_failed"):
    raise PreparationError(code, message)


def _local_name(name):
    return bool(name and len(name) <= 1024 and not any(ch in name for ch in "\\:[]\0")
                and not any(ord(ch) < 32 for ch in name))


def _extract(archive, directory, max_member_bytes):
    if archive.stat().st_size > MAX_PACKAGE_BYTES:
        _fail("USDZ exceeds the admitted package size")
    with ZipFile(archive) as package:
        entries = package.infolist()
        if not 1 <= len(entries) <= MAX_MEMBERS:
            _fail("USDZ member count exceeds the admitted range")
        if sum(entry.file_size for entry in entries) > min(MAX_PACKAGE_BYTES, max_member_bytes):
            _fail("USDZ expanded members exceed the admitted byte budget", "budget_exceeded")
        if PurePosixPath(entries[0].filename).suffix.lower() not in USD_LAYERS:
            _fail("USDZ first member must be the root USD layer")
        names = set()
        for entry in entries:
            name = entry.orig_filename
            bits = name.split("/")
            file_type = stat.S_IFMT(entry.external_attr >> 16)
            if (not _local_name(name) or any(part in {"", ".", ".."} for part in bits)
                    or PurePosixPath(name).suffix.lower() not in USD_LAYERS | TEXTURES
                    or name.casefold() in names or file_type not in {0, stat.S_IFREG}
                    or entry.compress_type != ZIP_STORED or entry.flag_bits & 1
                    or entry.compress_size != entry.file_size):
                _fail(f"USDZ contains an unsupported member: {name!r}")
            names.add(name.casefold())

        inventory = []
        for entry in entries:
            path = directory / entry.filename
            path.parent.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256()
            with package.open(entry) as source, path.open("xb") as output:
                for block in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(block)
                    output.write(block)
            inventory.append({"path": entry.filename, "size_bytes": entry.file_size,
                              "sha256": digest.hexdigest()})
        return {"root_member": entries[0].filename, "members": inventory}


def _check_paths(directory, inventory):
    from pxr import Sdf, Tf, UsdUtils

    members = {directory / entry["path"] for entry in inventory}

    for path in sorted(members):
        if path.suffix.lower() not in USD_LAYERS:
            continue
        try:
            layer = Sdf.Layer.FindOrOpen(str(path))
        except Tf.ErrorException as exc:
            raise PreparationError("conversion_failed", f"cannot read USDZ layer {path.name}") from exc
        if not layer:
            _fail(f"cannot read USDZ layer {path.name}", "conversion_failed")
        missing = set()

        def check(asset):
            if not asset:
                return asset
            if not _local_name(asset) or PurePosixPath(asset).is_absolute():
                missing.add(asset)
                return asset
            target = (path.parent / asset).resolve()
            if target not in members:
                missing.add(asset)
                return asset
            relative = relpath(target, path.parent)
            return relative if relative.startswith("../") else "./" + relative

        # Covers authored arcs, clip metadata, and asset-valued properties,
        # including fields on variants that the root stage may never compose.
        UsdUtils.ModifyAssetPaths(layer, check)
        if missing:
            _fail(f"USDZ dependency is outside the admitted member closure: {min(missing)!r}",
                  "dependency_missing")
        # Anchor references explicitly so a resolver search path cannot supply
        # a different file with the same name. Save only the temporary copy.
        if layer.dirty and not layer.Save():
            _fail("cannot anchor USDZ assets in the temporary closure", "conversion_failed")


@contextmanager
def open_usdz(archive, *, max_member_bytes=MAX_PACKAGE_BYTES, scratch_parent=None):
    """Yield the composed stage, temporary closure root, and hashed inventory."""
    from pxr import Usd

    with TemporaryDirectory(prefix="simscene-usdz-", dir=scratch_parent) as scratch:
        directory = Path(scratch).resolve()
        try:
            receipt = _extract(Path(archive), directory, max_member_bytes)
        except (BadZipFile, OSError, RuntimeError, NotImplementedError) as exc:
            raise PreparationError("conversion_failed", "cannot extract the USDZ package") from exc
        _check_paths(directory, receipt["members"])
        stage = Usd.Stage.Open(str(directory / receipt["root_member"]))
        if not stage or stage.GetCompositionErrors():
            _fail("USDZ root has unresolved composition errors", "dependency_missing")
        for layer in stage.GetUsedLayers():
            if not layer.anonymous and not Path(layer.realPath).resolve().is_relative_to(directory):
                _fail("USDZ opened a layer outside the admitted member closure")
        yield stage, directory, receipt


@contextmanager
def open_native_source(path, **usdz_options):
    """Use the same USDZ admission during preparation and graph replay."""
    from pxr import Usd

    if Path(path).suffix.lower() == ".usdz":
        with open_usdz(path, **usdz_options) as (stage, directory, inventory):
            yield stage, directory, inventory
    else:
        yield Usd.Stage.Open(str(path)), None, None
