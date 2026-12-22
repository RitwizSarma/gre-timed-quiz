"""Import Manhattan Quant topic chapters locally and write a structural review report."""
from collections import Counter
from fractions import Fraction
from functools import lru_cache
from io import BytesIO
from itertools import groupby
import json
from pathlib import Path
import re
import subprocess
import tempfile
import unicodedata

from PIL import Image

from import_expansion import ink_rows, lines
from import_pilot import CHOICES, MANY, NUMBER_ENTRY, ONE, QC, ROOT, run_pdf

# Slug, chapter title, topic, first question page, first answer page, last answer page, count.
CHAPTERS = (
    ("algebra", "Algebra", "Algebra", 312, 321, 333, 55),
    ("inequalities", "Inequalities and Absolute Values", "Algebra", 337, 348, 367, 55),
    ("functions-sequences", "Functions, Formulas, and Sequences", "Algebra", 371, 384, 407, 73),
    ("percents", "Percents", "Arithmetic", 446, 459, 486, 79),
    ("rates-work", "Rates and Work", "Arithmetic", 608, 617, 635, 45),
    ("ratios", "Ratios", "Arithmetic", 659, 672, 694, 64),
    ("averages", "Averages, Weighted Averages, Median, and Mode", "Data Analysis", 698, 708, 723, 48),
    ("standard-deviation", "Standard Deviation and Normal Distribution", "Data Analysis", 727, 738, 750, 46),
    ("probability-counting", "Probability, Combinatorics, and Overlapping Sets", "Data Analysis", 754, 765, 782, 61),
    ("circles-cylinders", "Circles and Cylinders", "Geometry", 849, 860, 867, 34),
    ("triangles", "Triangles", "Geometry", 871, 892, 917, 56),
    ("coordinate-geometry", "Coordinate Geometry", "Geometry", 921, 933, 947, 33),
)
BOOK = "manhattan"
DPI = 200
NUMBERED = re.compile(r"^(\d+)\.(?:\s+|$)")
LETTERS = re.compile(r"^\(([A-H])\)")
ROMAN_LABELS = ("I", "II", "III", "IV", "V", "VI", "VII", "VIII")
ROMAN_TOKEN = r"(?:VIII|VII|VI|IV|III|II|V|I)"
ROMAN = re.compile(rf"\b{ROMAN_TOKEN}\b")
ROMAN_PREFIX = re.compile(
    rf"^(?:Statements?\s+)?{ROMAN_TOKEN}\b(?:[\s,]*(?:and\s+|&\s*)?{ROMAN_TOKEN}\b)*", re.I
)
ROMAN_OPTION = re.compile(rf"^\(?({ROMAN_TOKEN})(?:\.|\)|:)(?:\s|$)")
NUMBER = r"[+-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)"
NUMERIC_KEY = re.compile(rf"^({NUMBER})(?:\s*/\s*({NUMBER}))?(?=\s|[%.,;:)]|$)")
LIST_KEY = re.compile(rf"^({NUMBER}(?:(?:,\s+(?:and\s+)?|\s+and\s+){NUMBER})+)(?=[.\s]|$)")
# Overrides cover numbers that are indented or lack a detectable separator.
ANCHOR_OVERRIDES = {
    ("coordinate-geometry", 10): (924, 542), ("ratios", 51): (668, 291),
    ("triangles", 5): (873, 98),
}


def text(value):
    return unicodedata.normalize("NFKC", value).replace("−", "-").replace("–", "-")


def get_anchors(slug, first, answer_start, count):
    found = []
    for page in range(first, answer_start):
        for row in lines(BOOK, page):
            number = len(found) + 1
            override = ANCHOR_OVERRIDES.get((slug, number))
            if override and page == override[0] and abs(row.y - override[1]) < 1:
                found.append((page, row))
                continue
            m = NUMBERED.match(row.text)
            if not m:
                continue
            if row.x < 20 and int(m[1]) == number:
                found.append((page, row))
    if len(found) != count:
        raise ValueError(f"{slug}: ANCHOR_COUNT_MISMATCH ({len(found)}/{count})")
    return found


def get_keys(first, end, count):
    content = run_pdf("pdftotext", BOOK, "-f", first, "-l", end, "-layout").decode()
    found = {}
    for page, content_page in enumerate(content.split("\f"), first):
        for line in content_page.splitlines():
            match = NUMBERED.match(line)
            if match and int(match[1]) == len(found) + 1:
                found[len(found) + 1] = (page, text(line[match.end():].strip()))
                if len(found) == count:
                    return found
    return found


def gaps(rows, begin, end, width):
    for blank, indices in groupby(range(begin, end), key=lambda y: not rows[y]):
        run = list(indices)
        if blank and len(run) >= width:
            yield run[0], run[-1]


def candidate_top(page, anchor_y, minimum, first_on_page):
    nominal = max(minimum, round(anchor_y) - 5)
    rows = ink_rows(BOOK, page)
    if not first_on_page and not any(rows[max(0, nominal - 2):nominal + 3]):
        return nominal
    begin = max(minimum, nominal - (120 if first_on_page else 90))
    candidates = [(a + b) // 2 for a, b in gaps(rows, begin, nominal + 1, 10)]
    return candidates[-1] if candidates else nominal


def regions_for(slug, anchors, last_page):
    starts = []
    for index, (page, anchor) in enumerate(anchors):
        previous = anchors[index - 1] if index else None
        first_on_page = previous is None or previous[0] != page
        floor = 0 if first_on_page else round(previous[1].y) + 10
        if index == 0:
            floor = max(0, round(anchor.y) - 25)
        starts.append(candidate_top(page, anchor.y, floor, first_on_page))
    for index, ((page, anchor), top) in enumerate(zip(anchors, starts)):
        following_page = anchors[index + 1][0] if index + 1 < len(anchors) else last_page + 1
        if following_page == page:
            yield [(page, top, starts[index + 1])]
            continue
        parts = [(page, top, len(ink_rows(BOOK, page)))]
        for extra in range(page + 1, min(following_page, last_page) + 1):
            end = starts[index + 1] if extra == following_page else len(ink_rows(BOOK, extra))
            rows = ink_rows(BOOK, extra)
            if any(rows[:end]):
                parts.append((extra, 0, end))
        yield parts


def trim_region(page, top, bottom):
    rows = ink_rows(BOOK, page)
    visible = [y for y in range(top, bottom) if rows[y]]
    if not visible:
        raise ValueError(f"page {page}: EMPTY_CROP")
    return max(top, visible[0] - 5), min(bottom, visible[-1] + 6)


@lru_cache(maxsize=3)
def render_page(page):
    result = subprocess.run(
        ["pdftoppm", "-f", str(page), "-l", str(page), "-r", str(DPI), "-singlefile", "-png",
         str(ROOT / "book_manhattan.pdf")], capture_output=True,
    )
    if result.returncode or not result.stdout:
        raise ValueError(f"page {page}: PAGE_RENDER_FAILED")
    with Image.open(BytesIO(result.stdout)) as image:
        return image.copy()


def saved_crop(directory, name, page, top, bottom):
    image = render_page(page)
    y0, y1 = (round(v * DPI / 72) for v in (top, bottom))
    output = f"assets/{name}.png"
    image.crop((0, y0, image.width, y1)).save(directory / output)
    return output


def letter_options(rows):
    labels = []
    for row in rows:
        match = LETTERS.match(row.text)
        if 24 <= row.x < 78 and match and match[1] not in labels:
            labels.append(match[1])
    return labels if labels == list(CHOICES[:len(labels)]) else []


def parse_answer(key, rows, allow_numeric_list=False):
    qc = any(row.text.startswith("Quantity A") for row in rows)
    letter = LETTERS.match(key)
    if letter:
        all_labels = list("ABCD") if qc else letter_options(rows)
        source = "printed"
        if not all_labels and not qc:
            all_labels = list("ABCDE")
            source = "verify-choices"
        if letter[1] not in all_labels:
            raise ValueError("KEY_CHOICE_OUT_OF_RANGE")
        return QC if qc else ONE, all_labels, {"choice_ids": [letter[1]]}, source

    roman = ROMAN_PREFIX.match(key)
    if roman:
        result = ROMAN.findall(roman[0].upper())
        remainder = key[roman.end():].lstrip()
        if result and len(result) == len(set(result)) and not re.match(r"^(?:,|&|and\b)", remainder):
            printed = [m[1] for row in rows if (m := ROMAN_OPTION.match(row.text))]
            length = max(ROMAN_LABELS.index(label) + 1 for label in result + printed)
            return MANY, list(ROMAN_LABELS[:max(3, length)]), {"choice_ids": result}, "roman-statements"

    if allow_numeric_list:
        match = LIST_KEY.match(key)
        if match:
            values = [value.replace(",", "") for value in re.findall(NUMBER, match[1])]
            return NUMBER_ENTRY, [], {"value": ", ".join(values), "format": "number-list"}, "printed"

    match = NUMERIC_KEY.match(key.removeprefix("$"))
    if match:
        num = match[1].replace(",", "")
        den = match[2].replace(",", "") if match[2] else None
        if den is not None:
            fraction = Fraction(num) / Fraction(den)
            return NUMBER_ENTRY, [], {"value": str(fraction), "format": "fraction"}, "printed"
        remainder = key.removeprefix("$")[match.end():]
        if re.match(r"^\s*(?:[:,]\s*\d|(?:and|or|to)\s+\d)", remainder):
            raise ValueError("COMPOUND_NUMERIC_KEY")
        if re.match(r"\s*(?:/|\*|×|\^|√|π)", remainder):
            raise ValueError("UNSUPPORTED_NUMERIC_EXPRESSION")
        return NUMBER_ENTRY, [], {"value": num, "format": "number"}, "printed"
    raise ValueError("UNPARSED_KEY")


def build(directory):
    (directory / "assets").mkdir()
    bank = {"questions": [], "assets": [], "shared_material": {}, "sets": {}}
    summary = {}
    for slug, title, topic, start, answer_start, end, count in CHAPTERS:
        anchors = get_anchors(slug, start, answer_start, count)
        keys = get_keys(answer_start, end, count)
        report = {"source_count": count, "imported": 0, "flags": [], "held": []}
        ids = []
        for n, parts in enumerate(regions_for(slug, anchors, answer_start - 1), 1):
            qid = f"manhattan-{slug}-{n:02d}"
            page = anchors[n - 1][0]
            answer_page, key = keys.get(n, (None, ""))
            try:
                if answer_page is None:
                    raise ValueError("MISSING_KEY")
                rows = [row for p, top, bottom in parts for row in lines(BOOK, p) if top <= row.y < bottom]
                allow_numeric_list = slug == "inequalities" and n in (11, 20, 43)
                kind, options, answer, source = parse_answer(key, rows, allow_numeric_list)
            except (ValueError, ZeroDivisionError) as error:
                code = str(error) if re.fullmatch(r"[A-Z_]+", str(error)) else "INVALID_KEY"
                report["held"].append({"id": qid, "page": page, "key_page": answer_page, "reason": code})
                continue
            images, crops = [], []
            for index, (p, top, bottom) in enumerate(parts, 1):
                top, bottom = trim_region(p, top, bottom)
                asset = saved_crop(directory, f"{qid}-{index}", p, top, bottom)
                images.append(asset)
                crops.append({"page": p, "box": [0, top, 612, bottom]})
            if len(parts) > 1 or source != "printed":
                reasons = (["PAGE_CONTINUATION"] if len(parts) > 1 else [])
                if source != "printed":
                    reasons.append(source.upper().replace("-", "_"))
                report["flags"].append({"id": qid, "page": page, "reasons": reasons})
            bank["questions"].append({
                "id": qid, "source": {"book": BOOK, "section": slug, "number": n,
                    "page": page, "answer_page": answer_page, "crops": crops},
                "topic": topic, "subtopics": [title], "topic_source": "chapter",
                "type": kind, "response_format": answer.get("format"), "choice_ids": options,
                "image": images[0], "images": images, "shared_material_id": None,
                "answer": answer, "visual_review": "pending",
            })
            bank["assets"].extend(images)
            ids.append(qid)
        bank["sets"][f"manhattan-{slug}"] = ids
        report["imported"] = len(ids)
        summary[slug] = report
        print(f"{slug}: {len(ids)}/{count} imported, {len(report['flags'])} crop or response flags", flush=True)
        if report["held"]:
            for item in report["held"]:
                print(item["id"], item["page"], item["key_page"], item["reason"], flush=True)
    (directory / "questions.json").write_text(json.dumps(bank, indent=2) + "\n")
    (directory / "report.json").write_text(json.dumps(summary, indent=2) + "\n")


def main():
    output = ROOT / "topics"
    output.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as name:
        work = Path(name)
        build(work)
        (output / "assets").mkdir(exist_ok=True)
        for file in work.rglob("*"):
            if file.is_file():
                file.replace(output / file.relative_to(work))


if __name__ == "__main__":
    main()
