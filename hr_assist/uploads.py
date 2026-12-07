"""Turn an uploaded file into plain text. Uploads are treated as untrusted information, never as policy."""
import io
import re
import zipfile


def extract_text(name: str, data: bytes) -> str:
    lower = name.lower()
    if lower.endswith((".txt", ".md", ".csv")):
        return data.decode("utf-8", errors="replace")
    if lower.endswith(".pdf"):
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        return "\n\n".join((page.extract_text() or "") for page in reader.pages)
    if lower.endswith(".docx"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            xml = z.read("word/document.xml").decode("utf-8", errors="replace")
        xml = re.sub(r"</w:p>", "\n\n", xml)
        return re.sub(r"<[^>]+>", "", xml)
    raise ValueError("Unsupported file type. Upload a PDF, Word (.docx), text or Markdown file.")
