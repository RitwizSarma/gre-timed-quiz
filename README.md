# GRE Timed Quiz

Open `index.html` in a browser after cloning. The offline demo has 12 original quantitative practice questions, a 21-minute timer, and answer review. It runs without installing anything.

## Build the full quiz locally

Install Python 3, Pillow, and Poppler (`pdftotext` and `pdftoppm` on your PATH). Place the source editions expected by the import scripts in the repository root as `book_ets.pdf` and `book_manhattan.pdf`. The importers use page numbers specific to those editions.

```sh
python3 -m pip install Pillow
python3 import_pilot.py
python3 import_expansion.py
python3 import_topics.py
python3 build_quiz.py
```

Open the resulting `quiz.html` in your browser. The source PDFs and generated textbook quiz files stay local. The repository's ignore rules allow only the public project files.

Run `python build_demo.py` to regenerate `index.html` after editing the shared quiz template or original demo questions.
