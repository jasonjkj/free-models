import json

from free_models.io_utils import write_json_atomic, write_text_atomic


def test_write_json_atomic_roundtrip(tmp_path):
    p = tmp_path / "x.json"
    write_json_atomic(str(p), {"a": 1, "中文": "值"})
    assert json.loads(p.read_text(encoding="utf-8")) == {"a": 1, "中文": "值"}


def test_write_creates_parent_dir(tmp_path):
    p = tmp_path / "sub" / "x.txt"
    write_text_atomic(str(p), "hi")
    assert p.read_text(encoding="utf-8") == "hi"


def test_no_tmp_residue(tmp_path):
    p = tmp_path / "x.json"
    write_json_atomic(str(p), {"a": 1})
    assert [f.name for f in tmp_path.iterdir()] == ["x.json"]
