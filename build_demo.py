"""Build the standalone quiz with original practice questions."""
import json
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent
PROBLEMS = [
    ("What is 18% of 250?", "45"),
    ("If 5x − 7 = 28, what is x?", "7"),
    ("A square has perimeter 36. What is its area?", "81"),
    ("What is the mean of 4, 9, 13, and 18?", "11"),
    ("How many positive divisors does 18 have?", "6"),
    ("What is the smallest prime greater than 30?", "31"),
    ("What is the slope through (2, 5) and (6, 17)?", "3"),
    ("What is the sum of the first five positive odd integers?", "25"),
    ("A price rises from 80 to 100. What is the percent increase?", "25"),
    ("What is the median of 3, 5, 11, 17, and 40?", "11"),
    ("A right triangle has legs of length 8 and 15. What is its hypotenuse?", "17"),
    ("What is the remainder when 143 is divided by 12?", "11"),
]


def main():
    questions, assets, answers = [], {}, {}
    for number, (prompt, answer) in enumerate(PROBLEMS, start=1):
        item_id = f"demo-{number:02d}"
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 820 70">'
            '<rect width="820" height="70" fill="white"/>'
            f'<text x="16" y="42" font-family="sans-serif" font-size="21">{escape(prompt)}</text>'
            '</svg>'
        )
        assets[item_id] = "data:image/svg+xml," + quote(svg)
        questions.append({
            "id": item_id, "image": item_id, "type": "numeric_entry",
            "choice_ids": [], "response_format": "decimal",
            "source": {"book": "demo"},
        })
        answers[item_id] = {"value": answer}

    bank = {
        "questions": questions, "assets": assets, "answer_key": answers,
        "shared_material": {},
        "quiz": {"id": "original-demo-v1", "seconds": 1260, "random_count": 12, "book_sets": []},
    }
    template = (ROOT / "pilot_preview.html").read_text(encoding="utf-8")
    payload = json.dumps(bank, separators=(",", ":")).replace("<", "\\u003c")
    (ROOT / "index.html").write_text(template.replace("__PILOT_DATA__", payload), encoding="utf-8")


if __name__ == "__main__":
    main()
