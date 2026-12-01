from pathlib import Path
import stat
from zipfile import ZipFile, ZipInfo

import pytest

from simscene.preparation.profiles import PreparationError
from simscene.preparation.usdz import open_usdz


def _archive(tmp_path, members):
    archive = tmp_path / "asset.usdz"
    with ZipFile(archive, "w") as output:
        for name, value in members:
            output.writestr(name, value)
    return archive


def test_usdz_local_layers_and_textures_survive_relocation(tmp_path):
    pytest.importorskip("pxr")
    from pxr import Usd

    from simscene.preparation.usd_layers import _localize_flattened

    archive = _archive(tmp_path, [
        ("asset.usda", '''#usda 1.0
(defaultPrim = "Asset")
def Xform "Asset" (references = @./parts/mesh.usda@) {}
'''),
        ("parts/mesh.usda", '''#usda 1.0
(defaultPrim = "Mesh")
def Xform "Mesh" (
    assetInfo = {
        asset identifier = @../textures/image.png@
    }
    customData = {
        asset thumbnail = @../textures/image.png@
    }
) {
    custom asset texture = @../textures/image.png@
}
'''),
        ("textures/image.png", b"sample texture"),
    ])
    out = tmp_path / "prepared"
    (out / "derived").mkdir(parents=True)
    with open_usdz(archive) as (stage, directory, receipt):
        assert receipt["root_member"] == "asset.usda"
        assert len(receipt["members"]) == 3
        _localize_flattened(stage, out / "derived" / "visual.usda", out, allowed_root=directory)

    moved = out.rename(tmp_path / "relocated")
    visual = Usd.Stage.Open(str(moved / "derived" / "visual.usda"))
    texture = visual.GetDefaultPrim().GetAttribute("texture").Get()
    assert Path(texture.resolvedPath).read_bytes() == b"sample texture"
    assert Path(texture.resolvedPath).is_relative_to(moved)
    assert visual.GetDefaultPrim().GetAssetInfo()['identifier'].path == texture.path
    assert visual.GetDefaultPrim().GetCustomData()['thumbnail'].path == texture.path
    assert "simscene-usdz-" not in (moved / "derived" / "visual.usda").read_text()


@pytest.mark.parametrize("name", ["../escape.png", "textures//escape.png", "C:/escape.png", "nested.usdz"])
def test_usdz_rejects_unsafe_members(tmp_path, name):
    archive = _archive(tmp_path, [("asset.usda", "#usda 1.0"), (name, b"bad member")])
    with pytest.raises(PreparationError):
        with open_usdz(archive):
            pytest.fail("unsafe archive opened")


def test_usdz_rejects_symlink_even_when_target_would_be_local(tmp_path):
    entry = ZipInfo("texture.png")
    entry.create_system = 3
    entry.external_attr = (stat.S_IFLNK | 0o777) << 16
    archive = _archive(tmp_path, [("asset.usda", "#usda 1.0"), (entry, "other.png")])
    with pytest.raises(PreparationError):
        with open_usdz(archive):
            pytest.fail("symlink archive opened")


@pytest.mark.parametrize("dependency", ["/etc/passwd", "../outside.usda", "missing.png"])
def test_usdz_rejects_asset_paths_outside_admitted_members(tmp_path, dependency):
    pytest.importorskip("pxr")
    archive = _archive(tmp_path, [("asset.usda", f'''#usda 1.0
(defaultPrim = "Asset")
def Xform "Asset" {{
    custom asset texture = @{dependency}@
}}
''')])
    with pytest.raises(PreparationError, match="USDZ dependency"):
        with open_usdz(archive):
            pytest.fail("unresolved dependency admitted")


def test_usdz_respects_smaller_expansion_budget(tmp_path):
    pytest.importorskip("pxr")
    archive = _archive(tmp_path, [("asset.usda", "#usda 1.0"), ("texture.png", b"abcd")])
    with pytest.raises(PreparationError, match="expanded members") as failure:
        with open_usdz(archive, max_member_bytes=12):
            pytest.fail("over-budget archive opened")
    assert failure.value.code == "budget_exceeded"
