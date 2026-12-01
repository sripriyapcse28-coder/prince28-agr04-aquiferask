# AquiferAsk Capacity Report

## 1. What is the current corpus size?

- Documents: 11 PDFs
- Pages: 355
- Storage: 49.82 MB

## 2. What is the target and how much is missing?

- Target: 6000 pages
- Collected: 355 pages
- Remaining: 5645 pages
- Progress: 5.92%

## 3. How much storage may the target require?

- Average current storage per page: 0.140 MB
- Estimated storage for 6000 pages: 842.11 MB (0.82 GB)

This is a rough estimate based on the current PDFs. Actual storage depends on document quality, images, and OCR output.

**Note:** The PDF collection report measures 355 pages directly from local PDF files. The database ingestion report measures 728 page records across 40 documents, including HTML and record-type documents. The vector capacity estimate uses the 728 database pages associated with chunked documents.

## 4. What are the main capacity challenges?

- Collecting more assessment years and district groundwater reports.
- Checking PDF quality and extracting text from scanned documents.
- OCR may increase storage and processing time.
- Search indexing and future document growth will require additional storage and processing capacity.

## Next steps

- Collect additional CGWB assessment years.
- Add more Tamil Nadu district groundwater reports.
- Extract and validate PDF text.
- Measure indexing time and storage after extraction.

## Vectors (Day 12)

<!-- vectors:start -->
Measured today: 1,253 chunks from 728 pages = 1.7 chunks per page, 341,298 tokens.

| | Today | Full target (6,000 pages) |
|---|---|---|
| Chunks | 1,253 | 10,327 |
| Vectors at 768 numbers | 3.8 MB | 31.7 MB |
| The same at 3072 numbers | 15.4 MB | 126.9 MB |
| The same at 256 numbers | 1.3 MB | 10.6 MB |
| Embedding everything once, list price | Rs 4.86 | Rs 40.08 |

Rule: memory = chunks x numbers per vector x 4 bytes. Allow the same again for the index.
For 1,000,000 chunks at 768 numbers: 3.1 GB of vectors.
<!-- vectors:end -->
