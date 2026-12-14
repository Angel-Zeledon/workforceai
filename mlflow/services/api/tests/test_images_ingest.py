"""Hostile and ordinary ZIPs of images: the ingest accepts photos and nothing else."""

from __future__ import annotations

import io
import zipfile
from dataclasses import replace

import pytest
from _images_kit import colour_entries, image_bytes, make_zip

from pycaret_server.images.errors import ImageError
from pycaret_server.images.ingest import IngestLimits, ingest_zip, parse_labels_csv
from pycaret_server.images.sniff import BadImage, normalize_image, sniff_format

LIMITS = IngestLimits(
    max_images=500,
    max_image_bytes=2 * 1024 * 1024,
    max_pixels=1_000_000,
    max_uncompressed=64 * 1024 * 1024,
    max_entries=1000,
    max_ratio=200,
    max_classes=20,
)


def run(tmp_path, blob: bytes, limits: IngestLimits = LIMITS, labels: bytes | None = None):
    z = tmp_path / "in.zip"
    z.write_bytes(blob)
    return ingest_zip(z, tmp_path / "out", limits, labels)


def code_of(tmp_path, blob: bytes, **kw) -> str:
    with pytest.raises(ImageError) as exc:
        run(tmp_path, blob, **kw)
    return exc.value.code


def warn_codes(res) -> dict[str, int]:
    return {w["code"]: w["count"] for w in res.warnings}


# ------------------------------------------------------------------ ordinary


def test_folders_become_classes_and_files_are_stored_by_hash(tmp_path):
    res = run(tmp_path, make_zip(colour_entries(12)))
    assert res.classes == {"blue": 12, "green": 12, "red": 12}
    assert len(res.images) == 36
    names = {p.name for p in (tmp_path / "out").iterdir()}
    assert names == {f"{i.sha256}.jpg" for i in res.images}
    assert warn_codes(res) == {}


def test_single_wrapper_folder_is_unwrapped_and_junk_ignored(tmp_path):
    entries = colour_entries(10, prefix="photos/")
    entries["__MACOSX/photos/._red-00.jpg"] = b"junk"
    entries["photos/.DS_Store"] = b"junk"
    entries["photos/red/Thumbs.db"] = b"junk"
    res = run(tmp_path, make_zip(entries))
    assert sorted(res.classes) == ["blue", "green", "red"]
    assert res.ignored == 3


def test_csv_maps_files_to_labels_whatever_the_folders(tmp_path):
    entries = {
        f"all/{i}.jpg": image_bytes((200, 30, 30) if i < 6 else (30, 30, 200), seed=i)
        for i in range(12)
    }
    csv = "file,label\n" + "".join(f"{i}.jpg,{'cat' if i < 6 else 'dog'}\n" for i in range(12))
    res = run(tmp_path, make_zip(entries), labels=csv.encode())
    assert res.classes == {"cat": 6, "dog": 6}


def test_csv_header_names_and_unmatched_rows_warn(tmp_path):
    entries = {f"{i}.jpg": image_bytes((9 * i, 30, 200), seed=i) for i in range(4)}
    csv = "image,class\n0.jpg,a\n1.jpg,a\n2.jpg,b\n3.jpg,b\nmissing.jpg,b\n"
    res = run(tmp_path, make_zip(entries), labels=csv.encode())
    assert res.classes == {"a": 2, "b": 2}
    assert warn_codes(res)["csv_unmatched"] == 1


def test_bad_csv_is_coded(tmp_path):
    assert parse_labels_csv(b"file,label\nx.jpg,a\n") == {"x.jpg": "a"}
    for bad in (b"file\nx.jpg\n", b"\xff\xfe\x00bad", b""):
        with pytest.raises(ImageError) as exc:
            parse_labels_csv(bad)
        assert exc.value.code == "images_csv_invalid"


def test_png_webp_and_wrong_extension_by_magic_bytes(tmp_path):
    entries = {}
    for i in range(6):
        entries[f"a/{i}.png"] = image_bytes((200, 30, 30), fmt="PNG", seed=i)
        entries[f"b/{i}.webp"] = image_bytes((30, 30, 200), fmt="WEBP", seed=i)
    entries["b/png-named-jpg.jpg"] = image_bytes((30, 200, 30), fmt="PNG", seed=99)
    res = run(tmp_path, make_zip(entries))
    assert res.classes == {"a": 6, "b": 7}


def test_not_an_image_with_an_image_name_is_a_warning(tmp_path):
    entries = colour_entries(10)
    entries["red/fake.jpg"] = b"<html>not a jpeg</html>"
    entries["red/empty.png"] = b""
    entries["red/notes.txt"] = b"hello"
    res = run(tmp_path, make_zip(entries))
    w = warn_codes(res)
    assert w["unsupported_format"] == 3
    assert res.classes["red"] == 10


def test_truncated_image_is_unreadable_not_fatal(tmp_path):
    entries = colour_entries(10)
    entries["red/cut.jpg"] = image_bytes(seed=5, size=(200, 200))[:300]
    res = run(tmp_path, make_zip(entries))
    assert warn_codes(res)["unreadable"] == 1


def test_exif_is_stripped_and_orientation_applied(tmp_path):
    from PIL import Image

    exif = Image.Exif()
    exif[0x010F] = "SecretCamera"  # Make
    exif[0x0112] = 6  # rotate 90 degrees when shown
    blob = image_bytes((200, 30, 30), size=(80, 40), exif=exif.tobytes())
    assert b"SecretCamera" in blob
    norm = normalize_image(blob, max_pixels=1_000_000, max_bytes=1_000_000)
    assert b"SecretCamera" not in norm.data
    with Image.open(io.BytesIO(norm.data)) as im:
        assert not im.getexif()
        assert im.size == (40, 80)  # rotated, so the photo is upright


def test_alpha_png_is_flattened_on_white(tmp_path):
    from PIL import Image

    im = Image.new("RGBA", (20, 20), (255, 0, 0, 0))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    norm = normalize_image(buf.getvalue(), max_pixels=10_000, max_bytes=100_000)
    with Image.open(io.BytesIO(norm.data)) as out:
        assert out.mode == "RGB"
        assert out.getpixel((5, 5))[0] > 240 and out.getpixel((5, 5))[1] > 240


def test_big_photo_is_scaled_down_to_1024(tmp_path):
    big = image_bytes((10, 200, 10), size=(2400, 1000))
    norm = normalize_image(big, max_pixels=10_000_000, max_bytes=10_000_000)
    assert max(norm.width, norm.height) == 1024
    assert (norm.orig_width, norm.orig_height) == (2400, 1000)


def test_duplicates_in_and_across_classes(tmp_path):
    entries = colour_entries(10)
    entries["red/dup.jpg"] = entries["red/red-00.jpg"]
    entries["green/from-red.jpg"] = entries["red/red-01.jpg"]
    res = run(tmp_path, make_zip(entries))
    w = warn_codes(res)
    assert w["duplicate_in_class"] == 1
    assert w["duplicate_across_classes"] == 1
    assert sum(res.classes.values()) == 30


def test_few_per_class_and_imbalance_warn(tmp_path):
    entries = colour_entries(40)
    for k in [k for k in entries if k.startswith("blue/")][4:]:
        del entries[k]
    res = run(tmp_path, make_zip(entries))
    w = {x["code"]: x for x in res.warnings}
    assert w["too_few_per_class"]["examples"] == ["blue"]
    assert w["class_imbalance"]["ratio"] == 10.0


def test_one_class_or_no_images_is_refused(tmp_path):
    only = {k: v for k, v in colour_entries(10).items() if k.startswith("red/")}
    assert code_of(tmp_path, make_zip(only)) == "images_need_two_classes"
    assert code_of(tmp_path, make_zip({"readme.txt": b"hi"})) == "images_zip_empty"
    assert code_of(tmp_path, b"this is not a zip at all") == "images_zip_invalid"


def test_root_images_without_csv_have_no_class(tmp_path):
    entries = {f"{i}.jpg": image_bytes(seed=i) for i in range(5)}
    assert code_of(tmp_path, make_zip(entries)) == "images_need_two_classes"


def test_too_many_classes(tmp_path):
    entries = {f"c{i}/x.jpg": image_bytes((i * 10, 50, 50), seed=i) for i in range(6)}
    assert code_of(tmp_path, make_zip(entries), limits=replace(LIMITS, max_classes=3)) == (
        "images_too_many_classes"
    )


# ------------------------------------------------------------------ hostile


@pytest.mark.parametrize(
    "name",
    [
        "../evil.jpg",
        "red/../../evil.jpg",
        "/etc/cron.d/evil.jpg",
        "C:/Windows/evil.jpg",
        "red\\..\\..\\evil.jpg",
    ],
)
def test_zip_slip_names_refuse_the_whole_archive(tmp_path, name):
    entries = colour_entries(10)
    entries[name] = image_bytes(seed=1)
    assert code_of(tmp_path, make_zip(entries)) == "images_zip_unsafe_entry"
    assert not (tmp_path.parent / "evil.jpg").exists()


def test_symlink_entry_is_refused(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in colour_entries(10).items():
            zf.writestr(name, data)
        info = zipfile.ZipInfo("red/link.jpg")
        info.create_system = 3
        info.external_attr = 0o120777 << 16
        zf.writestr(info, "/etc/passwd")
    assert code_of(tmp_path, buf.getvalue()) == "images_zip_unsafe_entry"


def test_encrypted_entry_is_refused(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        info = zipfile.ZipInfo("red/a.jpg")
        zf.writestr(info, image_bytes())
    raw = bytearray(buf.getvalue())
    # set the encryption bit in both the local and the central header
    for sig, off in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        at = raw.find(sig)
        raw[at + off] |= 0x01
    assert code_of(tmp_path, bytes(raw)) == "images_zip_encrypted"


def test_zip_bomb_by_ratio(tmp_path):
    entries = colour_entries(10)
    entries["red/bomb.jpg"] = b"\x00" * (8 * 1024 * 1024)
    blob = make_zip(entries, compression=zipfile.ZIP_DEFLATED)
    assert len(blob) < 1024 * 1024
    assert code_of(tmp_path, blob) == "images_zip_bomb"


def test_total_uncompressed_cap_uses_declared_sizes(tmp_path):
    blob = make_zip(colour_entries(10))
    assert code_of(tmp_path, blob, limits=replace(LIMITS, max_uncompressed=20_000)) == (
        "images_zip_too_large_uncompressed"
    )


def test_entry_count_is_checked_before_zipfile_builds_them(tmp_path):
    entries = {f"red/{i}.jpg": b"x" for i in range(300)}
    blob = make_zip(entries)
    assert code_of(tmp_path, blob, limits=replace(LIMITS, max_entries=100)) == (
        "images_zip_too_many_entries"
    )


def test_too_many_images_for_the_plan(tmp_path):
    blob = make_zip(colour_entries(10))
    with pytest.raises(ImageError) as exc:
        run(tmp_path, blob, limits=replace(LIMITS, max_images=20))
    assert exc.value.code == "images_over_plan_limit"
    assert exc.value.status == 413


def test_image_over_the_byte_cap_is_skipped(tmp_path):
    entries = colour_entries(10)
    entries["red/huge.jpg"] = image_bytes(size=(600, 600), seed=3)
    res = run(tmp_path, make_zip(entries), limits=replace(LIMITS, max_image_bytes=20_000))
    assert warn_codes(res)["too_large"] >= 1


def test_pixel_bomb_png_is_refused_without_decoding(tmp_path):
    from PIL import Image

    big = Image.new("RGB", (4000, 4000), (1, 2, 3))  # 16 MP, tiny as PNG
    buf = io.BytesIO()
    big.save(buf, "PNG")
    assert len(buf.getvalue()) < 200_000
    entries = colour_entries(10)
    entries["red/bomb.png"] = buf.getvalue()
    res = run(
        tmp_path,
        make_zip(entries),
        limits=replace(LIMITS, max_image_bytes=1_000_000, max_pixels=1_000_000),
    )
    assert warn_codes(res)["too_many_pixels"] == 1
    assert res.classes["red"] == 10


def test_sniffer_knows_only_three_formats():
    assert sniff_format(b"\xff\xd8\xff\xe0abc") == "jpeg"
    assert sniff_format(b"\x89PNG\r\n\x1a\nxxxx") == "png"
    assert sniff_format(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "webp"
    for head in (b"GIF89a", b"BM\x00\x00", b"%PDF-1.7", b"<svg ", b"RIFF\x00\x00\x00\x00WAVE", b""):
        assert sniff_format(head) is None
    with pytest.raises(BadImage) as exc:
        normalize_image(b"GIF89a" + b"\x00" * 50, max_pixels=1000, max_bytes=1000)
    assert exc.value.reason == "unsupported_format"


def test_label_text_is_cleaned(tmp_path):
    entries = {}
    for lab in ("  Café  ", "x" * 200):
        for i in range(3):
            entries[f"{lab}/{i}.jpg"] = image_bytes((len(lab), 20, 20), seed=i + len(lab))
    res = run(tmp_path, make_zip(entries))
    assert "Café" in res.classes
    assert all(len(k) <= 64 for k in res.classes)
