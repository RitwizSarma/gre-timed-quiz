"""Build the local Quant import pilot. Diagnostics contain no source content."""
import argparse
import base64
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
import json
from pathlib import Path
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET

from ets_mixed import MIXED_EXPLANATIONS, topic_for_mixed

ROOT = Path(__file__).resolve().parent
DPI = 200
CHOICES = "ABCDEFGH"
NUMBER = re.compile(r"^\s*(\d+)\.(?=\s|$)")


@dataclass(frozen=True)
class Item:
    number: int
    page: int
    top: int
    bottom: int
    kind: str
    choice_count: int = 0
    shared: str = ""
    left: int = 145
    right: int = 565


QC, ONE, MANY, NUMBER_ENTRY, FRACTION = (
    "quantitative_comparison", "single_select", "multi_select", "numeric_entry", "fraction_entry"
)

# Coordinates are in PDF points. A crop may begin before the number to include
# the quantities, figure, or conditions that belong to that item.
MIXED = (
    Item(1, 154, 581, 718, QC, 4),
    Item(2, 155, 52, 164, QC, 4),
    Item(3, 155, 180, 300, QC, 4),
    Item(4, 155, 311, 447, QC, 4),
    Item(5, 155, 455, 551, QC, 4),
    Item(6, 155, 566, 710, QC, 4),
    Item(7, 156, 53, 157, QC, 4),
    Item(8, 156, 172, 287, QC, 4),
    Item(9, 156, 296, 390, QC, 4),
    Item(10, 157, 145, 281, ONE, 5, left=185, right=600),
    Item(11, 157, 287, 433, ONE, 5, left=185, right=600),
    Item(12, 157, 442, 763, ONE, 5, left=185, right=600),
    Item(13, 158, 53, 249, ONE, 5),
    Item(14, 158, 261, 406, ONE, 5),
    Item(15, 158, 425, 720, ONE, 5),
    Item(16, 159, 54, 235, ONE, 5),
    Item(17, 159, 237, 394, ONE, 5),
    Item(18, 160, 111, 306, MANY, 6),
    Item(19, 160, 311, 511, MANY, 6),
    Item(20, 161, 267, 388, NUMBER_ENTRY),
    Item(21, 161, 390, 477, NUMBER_ENTRY),
    Item(22, 162, 386, 529, ONE, 5, "ets-mixed-1-chart"),
    Item(23, 162, 533, 710, ONE, 5, "ets-mixed-1-chart"),
    Item(24, 163, 54, 195, ONE, 5, "ets-mixed-1-chart"),
    Item(25, 163, 200, 462, MANY, 8, "ets-mixed-1-chart"),
)

# Choice controls use the printed letters. Each crop retains the printed
# choices in their original order, including any fractions in the choices.
SOURCES = (
    ("ets", "mixed-1", 164, None, None, MIXED),
    ("ets", "mixed-2", 196, None, None, (Item(20, 193, 262, 340, FRACTION),)),
    ("ets", "arithmetic", 64, "Arithmetic", None, (Item(8, 60, 110, 245, ONE, 5),)),
    ("manhattan", "fractions-decimals", 425, "Arithmetic", "Fractions and Decimals",
     (Item(4, 412, 115, 242, ONE, 5, left=0, right=612),)),
    ("manhattan", "exponents-roots", 522, "Arithmetic", "Exponents and Roots",
     (Item(7, 514, 306, 420, ONE, 5, left=0, right=612),)),
    ("ets", "geometry", 106, "Geometry", None, (Item(7, 102, 402, 531, ONE, 5),)),
)


def run_pdf(tool, book, *args):
    result = subprocess.run(
        [tool, *map(str, args), str(ROOT / f"book_{book}.pdf"), "-"],
        capture_output=True,
    )
    if result.returncode or not result.stdout:
        raise ValueError(f"{book}: {tool.upper()}_FAILED")
    return result.stdout


def page_text(book, page, mode):
    return run_pdf("pdftotext", book, "-f", page, "-l", page, mode)


def read_keys(book, page):
    text = page_text(book, page, "-layout").decode()
    # A fraction numerator can sit above its numbered key line.
    lines = text.splitlines()
    positions = [i for i, line in enumerate(lines) if NUMBER.match(line)]
    keys = {}
    for i, end in zip(positions, positions[1:] + [len(lines)]):
        match = NUMBER.match(lines[i])
        number = int(match[1])
        if number in keys:
            raise ValueError(f"{book}:{page}: DUPLICATE_KEY")
        keys[number] = (lines[i - 1] if i else "", lines[i][match.end():].strip(),
                        "\n".join(lines[i + 1:end]))
    return keys


def answer_for(book, item, keys, item_id):
    if item.number not in keys:
        raise ValueError(f"{item_id}: MISSING_KEY")
    above, first, rest = keys[item.number]
    allowed = CHOICES[:item.choice_count]
    if item.kind == FRACTION:
        numerator = above.strip()
        denominator = next((line.strip() for line in rest.splitlines() if line.strip()), "")
        if first or not re.fullmatch(r"-?\d+", numerator) or not re.fullmatch(r"-?\d+", denominator):
            raise ValueError(f"{item_id}: INVALID_FRACTION_KEY")
        answer = Fraction(int(numerator), int(denominator))
        return {"value": str(answer), "format": "fraction"}
    if item.kind == NUMBER_ENTRY:
        if re.fullmatch(r"-?\d{1,3}(?:,\d{3})+(?:\.\d+)?", first):
            first = first.replace(",", "")
        if not re.fullmatch(r"-?(?:\d+(?:\.\d+)?|\.\d+)", first):
            raise ValueError(f"{item_id}: INVALID_NUMERIC_KEY")
        return {"value": first, "format": "number"}
    if book == "ets":
        key = first + "\n" + rest if item.kind == MANY else first
        selected = re.findall(r"\bChoice ([A-Z])\b", key)
    else:
        match = re.match(r"\(([A-Z])\)", first)
        selected = [match[1]] if match else []
    if (not selected or any(choice not in allowed for choice in selected)
            or len(selected) != len(set(selected)) or (item.kind != MANY and len(selected) != 1)):
        raise ValueError(f"{item_id}: INVALID_CHOICE_KEY")
    return {"choice_ids": selected}


def page_layout(book, page):
    root = ET.fromstring(page_text(book, page, "-bbox-layout"))
    return next(root.iterfind(".//{*}page"))


@dataclass(frozen=True)
class Line:
    x: float
    y: float
    bottom: float
    text: str


@lru_cache
def layout(book, page):
    return page_layout(book, page)


@lru_cache
def lines(book, page):
    rows = []
    for node in layout(book, page).iterfind(".//{*}line"):
        words = " ".join(word.text or "" for word in node.iterfind("{*}word"))
        rows.append(Line(float(node.get("xMin")), float(node.get("yMin")),
                         float(node.get("yMax")), words))
    return sorted(rows, key=lambda row: (row.y, row.x))


def anchors(book, pages, expected):
    found = {}
    for page in pages:
        for row in lines(book, page):
            number = re.match(r"^(\d+)\.(?:\s|$)", row.text)
            if not number or (book == "manhattan" and row.x > 20):
                continue
            n = int(number[1])
            if n not in expected:
                continue
            if n in found:
                raise ValueError(f"{book}:{page}:{n}: DUPLICATE_ANCHOR")
            found[n] = (page, row)
    if sorted(found) != list(expected):
        raise ValueError(f"{book}: ANCHOR_COUNT_MISMATCH")
    return found


def mixed_explanations(section):
    pages = MIXED_EXPLANATIONS[section]
    found = anchors("ets", pages, range(1, 26))
    excerpts = {}
    for number, (page, anchor) in found.items():
        if number == 25:
            end_page, end_y = pages[-1], 721
        else:
            end_page, next_anchor = found[number + 1]
            end_y = next_anchor.y
        excerpts[number] = "\n".join(
            row.text
            for p in range(page, end_page + 1)
            for row in lines("ets", p)
            if 45 <= row.y < 721
            and (p != page or row.y >= anchor.y)
            and (p != end_page or row.y < end_y)
        )
    return excerpts


def verify_anchor(layout, item, item_id):
    for line in layout.iterfind(".//{*}line"):
        words = list(line.iterfind("{*}word"))
        if not words:
            continue
        y = float(line.get("yMin"))
        x = float(line.get("xMin"))
        if item.top <= y < item.bottom and item.left <= x < item.right:
            if words[0].text == f"{item.number}.":
                return
    raise ValueError(f"{item_id}: QUESTION_ANCHOR_OUTSIDE_CROP")


def render(book, page, box, layout, path):
    left, top, right, bottom = box
    if not (0 <= left < right <= float(layout.get("width"))
            and 0 <= top < bottom <= float(layout.get("height"))):
        raise ValueError(f"{book}:{page}: INVALID_CROP_BOX")
    x, y, end_x, end_y = [round(value * DPI / 72) for value in box]
    # pdftoppm writes binary PNG to stdout when its output prefix is omitted.
    result = subprocess.run(
        ["pdftoppm", "-f", str(page), "-l", str(page), "-singlefile", "-png", "-r", str(DPI),
         "-x", str(x), "-y", str(y), "-W", str(end_x - x), "-H", str(end_y - y),
         str(ROOT / f"book_{book}.pdf")],
        capture_output=True,
    )
    if result.returncode or not result.stdout.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError(f"{book}:{page}: CROP_RENDER_FAILED")
    path.write_bytes(result.stdout)


def write_preview(bank, directory, destination=None, asset_sources=None):
    assets = {}
    for name in bank["assets"]:
        path = asset_sources[name] if asset_sources is not None else directory / name
        payload = base64.b64encode(path.read_bytes()).decode("ascii")
        assets[name] = f"data:image/png;base64,{payload}"
    # The timed export supplies a separate answer key. Visual previews omit it.
    preview = {**bank, "assets": assets}
    preview["questions"] = [{k: v for k, v in q.items() if k != "answer"} for q in bank["questions"]]
    data = json.dumps(preview, separators=(",", ":")).replace("<", "\\u003c")
    template = (ROOT / "pilot_preview.html").read_text()
    output = destination if destination is not None else directory / "preview.html"
    output.write_text(template.replace("__PILOT_DATA__", data))


def build(directory):
    directory.mkdir(parents=True, exist_ok=True)
    bank = {"questions": [], "shared_material": {}, "sets": {}, "assets": []}
    layouts = {}
    topic_flags = []
    explanations = mixed_explanations("mixed-1")

    def layout(book, page):
        if (book, page) not in layouts:
            layouts[book, page] = page_layout(book, page)
        return layouts[book, page]

    def crop(name, book, page, box):
        relative = f"assets/{name}.png"
        render(book, page, box, layout(book, page), directory / relative)
        bank["assets"].append(relative)
        return relative

    (directory / "assets").mkdir()
    group = "ets-mixed-1-chart"
    bank["shared_material"][group] = {
        "image": crop(group, "ets", 162, (147, 127, 557, 365)),
        "source": {"book": "ets", "page": 162},
    }
    for book, section, answer_page, topic, subtopic, items in SOURCES:
        keys = read_keys(book, answer_page)
        if section == "mixed-1" and set(keys) != set(range(1, 26)):
            raise ValueError("ets-mixed-1: KEY_COUNT_MISMATCH")
        for item in items:
            item_id = f"{book}-{section}-{item.number:02d}"
            verify_anchor(layout(book, item.page), item, item_id)
            answer = answer_for(book, item, keys, item_id)
            box = (item.left, item.top, item.right, item.bottom)
            item_topic = topic
            subtopics = [subtopic] if subtopic else []
            topic_source = "chapter" if topic else None
            if section == "mixed-1":
                rows = [row for row in lines(book, item.page)
                        if item.top <= row.y < item.bottom and item.left <= row.x < item.right]
                anchor = next(row for row in rows if NUMBER.match(row.text)
                              and int(NUMBER.match(row.text)[1]) == item.number)
                choice_top = next((row.y for row in rows
                                   if 20.5 <= row.x - anchor.x <= 29 and row.y > anchor.y
                                   and re.match(r"^A(?:\s|$)", row.text)), item.bottom)
                prompt = "\n".join(row.text for row in rows if row.y < choice_top and row.x < 470)
                item_topic, subtopics, topic_source, needs_review = topic_for_mixed(
                    prompt, item.shared, explanations[item.number]
                )
                if needs_review:
                    topic_flags.append({"id": item_id, "page": item.page, "reason": "AMBIGUOUS_TOPIC"})
            bank["questions"].append({
                "id": item_id,
                "source": {"book": book, "section": section, "number": item.number,
                           "page": item.page, "answer_page": answer_page, "crop": box},
                "topic": item_topic, "subtopics": subtopics,
                "topic_source": topic_source,
                "type": NUMBER_ENTRY if item.kind == FRACTION else item.kind,
                "response_format": answer.get("format"),
                "choice_ids": list(CHOICES[:item.choice_count]),
                "image": crop(item_id, book, item.page, box),
                "shared_material_id": item.shared or None,
                "answer": answer,
                "visual_review": "pending",
            })
            if section == "mixed-1":
                bank["sets"].setdefault("ets-mixed-1", []).append(item_id)

    ids = [q["id"] for q in bank["questions"]]
    if len(set(ids)) != len(ids):
        raise ValueError("DUPLICATE_QUESTION")
    actual_group = [q["source"]["number"] for q in bank["questions"]
                    if q["shared_material_id"] == group]
    if actual_group != [22, 23, 24, 25]:
        raise ValueError("SHARED_GROUP_MISMATCH")
    (directory / "questions.json").write_text(json.dumps(bank, indent=2) + "\n")
    (directory / "report.json").write_text(json.dumps({"topic_flags": topic_flags}, indent=2) + "\n")
    write_preview(bank, directory)
    return bank


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "pilot")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    # Stage first so a failed parse leaves any previous export intact.
    with tempfile.TemporaryDirectory(dir=args.output) as work:
        directory = Path(work)
        try:
            bank = build(directory)
        except (ValueError, ZeroDivisionError) as error:
            # All validation messages originate here. Parser exception details
            # may contain source text and must never be printed.
            if type(error) is ValueError and error.args and re.fullmatch(r"[a-z0-9: -]*[A-Z_]+", str(error)):
                parser.exit(1, f"{error}\n")
            parser.exit(1, "PILOT_VALIDATION_FAILED\n")
        (args.output / "assets").mkdir(exist_ok=True)
        for name in [*bank["assets"], "questions.json", "preview.html", "report.json"]:
            (directory / name).replace(args.output / name)
    print(f"Questions: {len(bank['questions'])}; mixed-set keys: {len(bank['sets']['ets-mixed-1'])}")
    print("Shared chart group: 4 questions; visual review: pending")


if __name__ == "__main__":
    main()
