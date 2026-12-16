Task: N1 · From: DEV-B · To: LEAD · Date: 2026-12-16

The only index-change documents on approved hosts are PDFs (e.g. https://nsearchives.nseindia.com/content/circulars/FAOP43846.pdf, 153 KB class). The venv has NO PDF text library (pypdf, PyPDF2, pdfplumber, fitz, pdfminer all absent) and I may not add a dependency.
Options: (a) owner approves one pinned pure-python PDF reader (e.g. pypdf) for N1; (b) I write a minimal extractor for the uncompressed/Flate text streams with the stdlib (zlib) - fragile, only if the PDFs are simple text PDFs; I would try it on the two 2020 notices first; (c) skip parsing and store the document + a manually keyed row set (NOT allowed: rows must carry a verbatim quote taken by code).
I will try (b) on the two known notices next cycle unless you choose (a). Also still open: niftyindices.com for the regular reconstitutions (N1-hosts.md).
