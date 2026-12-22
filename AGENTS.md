# Project instructions

## Processing the source PDFs

- Process the source PDFs locally through Python scripts. Python may call local tools such as Poppler to extract text and coordinates, render cropped images, match answer keys, and build the question bank.
- Keep source material in local files. Do not open the PDFs in a model-facing viewer or send PDF pages, crops, extracted question text, answers, or question-bank payloads to a model or external API. Do not print that content into agent tool output.
- Inspect only compact diagnostic output from the scripts, such as counts, page numbers, question IDs, types, and validation error codes. Apply the same rule when testing the generated quiz or debugging the importer. Use synthetic examples for tests that need to print or display content to the agent.
- Use chapter mappings, source cross-references, and local rules to assign topic labels. Report ambiguous tags, uncertain crops, and unmatched answers by ID and page for human review. A script may save previews locally for that review.

### Large PDFs and token budget

- Start with `pdfinfo` and a small page sample through Python. Use the table of contents, section headings, and numbered anchors to map practice sections and answer-key pages. Print only the resulting page ranges and counts.
- Use bounded `pdftotext` page ranges for targeted extraction. When a full-document text index is useful, generate it once locally and process it in Python. Cache reusable layout or text data locally when debugging. Never dump the index, question-bank JSON, generated HTML, image data, or raw parser errors into tool output.
- Keep diagnostics compact and bounded. Summarize by book, test, section, and error code, with question IDs and page numbers only where needed. Use cropped regions and local OCR only where the text layer is insufficient.
- For a new book such as `book_bigbook.pdf`, validate one representative Quant section end to end before expanding the import. Check the question numbering, column boundaries, answer-key alignment, and shared material. Assign stable source IDs and preserve existing question IDs when rebuilding the quiz.
