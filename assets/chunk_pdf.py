#!/usr/bin/env python3
import argparse, re, sys
from pathlib import Path
import fitz  # PyMuPDF

def read_pdf_text(pdf_path: Path, page_range: str | None = None) -> str:
    """Extract text from a PDF with PyMuPDF (no OCR)."""
    doc = fitz.open(pdf_path)
    pages = range(len(doc))
    if page_range:
        # e.g. "1-5,8,10-12"
        wanted = set()
        for part in page_range.split(","):
            part = part.strip()
            if "-" in part:
                a, b = part.split("-", 1)
                wanted.update(range(int(a)-1, int(b)))  # 1-indexed to 0-indexed
            else:
                wanted.add(int(part)-1)
        pages = sorted(p for p in wanted if 0 <= p < len(doc))
    text_parts = []
    for i in pages:
        page = doc.load_page(i)
        text_parts.append(page.get_text("text"))
    return "\n".join(text_parts)

def clean_text(raw: str) -> str:
    """Heuristics: fix hyphenation, normalize newlines, collapse spaces."""
    text = raw.replace("\r", "\n")

    # 1) join hyphenated line-breaks: "negoti-\nation" -> "negotiation"
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)

    # 2) protect paragraph breaks, then flatten single line-breaks
    text = re.sub(r"\n{2,}", "\n\n", text)              # normalize multi-blank to double
    text = text.replace("\u00A0", " ")                  # non-breaking spaces
    text = text.replace("\t", " ")

    # mark paragraph gaps, then remove single newlines
    text = text.replace("\n\n", "<<<PARA>>>")
    text = re.sub(r"\n", " ", text)                     # single newlines -> space
    text = re.sub(r"\s{2,}", " ", text).strip()
    text = text.replace("<<<PARA>>>", "\n\n")           # restore paragraph gaps

    return text

def split_into_chunks(
    text: str,
    chunk_size: int = 1200,
    overlap: int = 150,
    min_words: int = 30,
):
    """
    Paragraph-first chunking with character budget + soft overlap.
    If a paragraph is longer than budget, split by sentence-ish regex.
    """
    paras = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
    chunks = []
    cur = ""

    def flush(chunk):
        if len(chunk.split()) >= min_words:
            chunks.append(chunk.strip())

    for p in paras:
        if not cur:
            cur = p
            continue
        if len(cur) + 2 + len(p) <= chunk_size:
            cur = f"{cur}\n\n{p}"
        else:
            # flush current and start a new one (with overlap tail)
            flush(cur)
            tail = cur[-overlap:] if overlap > 0 and len(cur) > overlap else ""
            cur = (tail + "\n\n" + p).strip() if tail else p

        # if a single paragraph is too big, break it down further
        while len(cur) > chunk_size * 1.2:
            # split by sentence boundaries (simple heuristic)
            sents = re.split(r"(?<=[\.!?…])\s+", cur)
            buf = ""
            i = 0
            while i < len(sents):
                s = sents[i]
                if len(buf) + len(s) + 1 <= chunk_size:
                    buf = f"{buf} {s}".strip()
                    i += 1
                else:
                    if buf:
                        flush(buf)
                        tail = buf[-overlap:] if overlap > 0 and len(buf) > overlap else ""
                        cur = (tail + " " + " ".join(sents[i:])).strip()
                        buf = ""
                    else:
                        # a single massive sentence: hard cut
                        flush(cur[:chunk_size])
                        cur = cur[-overlap:] + cur[chunk_size:]
                        cur = cur.strip()
                        break
            if buf and len(cur) <= chunk_size * 1.2:
                cur = buf

    if cur:
        flush(cur)
    return chunks

def write_chunks(chunks, out_dir: Path, prefix: str = "chunk_"):
    out_dir.mkdir(parents=True, exist_ok=True)
    for i, ch in enumerate(chunks, start=1):
        out_path = out_dir / f"{prefix}{i:03d}.txt"
        out_path.write_text(ch, encoding="utf-8")
    # small report
    total_chars = sum(len(c) for c in chunks)
    total_words = sum(len(c.split()) for c in chunks)
    (out_dir / "CHUNK_REPORT.txt").write_text(
        f"Chunks: {len(chunks)}\nTotal words: {total_words}\nTotal chars: {total_chars}\n",
        encoding="utf-8",
    )

def main():
    ap = argparse.ArgumentParser(description="PDF → clean text chunks for MemOS")
    ap.add_argument("--pdf", required=True, help="Path to PDF file")
    ap.add_argument("--out", required=True, help="Output folder for chunk_XXX.txt")
    ap.add_argument("--pages", default=None, help="Optional page range, e.g. '1-30,50,90-100'")
    ap.add_argument("--chunk-size", type=int, default=1200, help="Target chars per chunk")
    ap.add_argument("--overlap", type=int, default=150, help="Overlap chars between chunks")
    ap.add_argument("--min-words", type=int, default=30, help="Drop tiny fragments")
    args = ap.parse_args()

    pdf_path = Path(args.pdf).expanduser().resolve()
    out_dir = Path(args.out).expanduser().resolve()
    if not pdf_path.exists():
        print(f"❌ PDF not found: {pdf_path}", file=sys.stderr)
        sys.exit(1)

    print(f"📄 Reading: {pdf_path}")
    raw = read_pdf_text(pdf_path, page_range=args.pages)
    if not raw.strip():
        print("⚠️ Extracted empty text. If this is a scanned PDF, run OCR (e.g., `ocrmypdf`).", file=sys.stderr)
        sys.exit(2)

    print("🧹 Cleaning text…")
    clean = clean_text(raw)

    print("✂️ Splitting into chunks…")
    chunks = split_into_chunks(
        clean,
        chunk_size=args.chunk_size,
        overlap=args.overlap,
        min_words=args.min_words,
    )

    if not chunks:
        print("❌ No chunks produced. Try smaller --chunk-size or lower --min-words.", file=sys.stderr)
        sys.exit(3)

    print(f"💾 Writing {len(chunks)} chunks to: {out_dir}")
    write_chunks(chunks, out_dir)
    print("✅ Done. Example preview:\n")
    print(chunks[0][:400], "...\n")

if __name__ == "__main__":
    main()
