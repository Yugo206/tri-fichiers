import zipfile

from PIL import Image

from trifichiers.previews import build_preview, decode_text
from trifichiers.scanner import scan_folder


def item_for(tmp_path, name):
    return next(it for it in scan_folder(str(tmp_path), include_hidden=True) if it.name == name)


def test_image_preview(tmp_path):
    Image.new("RGB", (4000, 3000), "red").save(tmp_path / "grande.jpg")
    p = build_preview(item_for(tmp_path, "grande.jpg"))
    assert p.kind == "image"
    assert max(p.image.size) <= 2400
    assert ("Dimensions", "4000 × 3000 pixels") in p.details


def test_text_preview_encodings(tmp_path):
    (tmp_path / "utf8.txt").write_bytes("Été à Noël".encode("utf-8"))
    (tmp_path / "ansi.txt").write_bytes("Été à Noël".encode("cp1252"))
    assert build_preview(item_for(tmp_path, "utf8.txt")).text == "Été à Noël"
    assert build_preview(item_for(tmp_path, "ansi.txt")).text == "Été à Noël"
    assert decode_text("é".encode("utf-8")[:1]) == ""  # caractère coupé à la limite


def test_docx_preview(tmp_path):
    xml = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
           '<w:p><w:r><w:t>Bonjour</w:t></w:r></w:p><w:p><w:r><w:t>le monde</w:t></w:r></w:p>'
           '</w:body></w:document>')
    with zipfile.ZipFile(tmp_path / "lettre.docx", "w") as zf:
        zf.writestr("word/document.xml", xml)
    p = build_preview(item_for(tmp_path, "lettre.docx"))
    assert p.kind == "text"
    assert p.text == "Bonjour\nle monde"


def test_pdf_preview(tmp_path):
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument.new()
    pdf.new_page(300, 400)
    pdf.new_page(300, 400)
    pdf.save(tmp_path / "doc.pdf")
    pdf.close()
    p = build_preview(item_for(tmp_path, "doc.pdf"))
    assert p.kind == "image"
    assert ("Pages", "2") in p.details


def test_broken_and_unknown_files_never_raise(tmp_path):
    (tmp_path / "casse.jpg").write_bytes(b"pas une image")
    (tmp_path / "prog.exe").write_bytes(b"MZ\0\0")
    (tmp_path / "chanson.mp3").write_bytes(b"\0" * 100)
    for name in ("casse.jpg", "prog.exe", "chanson.mp3"):
        p = build_preview(item_for(tmp_path, name))
        assert p.kind == "info"
        assert p.details
    assert "impossible" in build_preview(item_for(tmp_path, "casse.jpg")).message


def test_media_player_is_installed():
    """Le lecteur vidéo doit être présent (sinon le .exe ne pourrait pas lire les vidéos)."""
    from trifichiers.media import AVAILABLE

    assert AVAILABLE, "ffpyplayer manquant : l'ajouter à requirements.txt"
