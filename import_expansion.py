"""Import the Quant expansion benchmark. Only structural diagnostics are printed."""
from collections import Counter
from fractions import Fraction
from functools import lru_cache
from io import BytesIO
from itertools import groupby
from pathlib import Path
import json
import re
import subprocess
import sys
import tempfile

from PIL import Image

from ets_mixed import MIXED_BOUNDS, MIXED_CHARTS, topic_for_mixed
from import_pilot import (
    CHOICES, FRACTION, MANY, NUMBER_ENTRY, ONE, QC, ROOT, Item, answer_for,
    anchors, layout, lines, mixed_explanations, read_keys, render, verify_anchor, write_preview,
)

DATA_GROUP = "ets-food-work-time"
# ETS exceptions to numbered-stem cropping. QC regions include the printed
# quantities and any conditions above the number.
ETS_BOUNDS = {
    1: (520, 638), 2: (644, 717),
    3: (53, 150), 4: (157, 271), 5: (278, 396),
    6: (403, 560), 7: (567, 711),
    11: (53, None),
    # Question 18's sequence appears above its printed number and below
    # the separator that ends question 17.
    17: (260, 355), 18: (376, 498), 19: (505, 683),
}
# Geometry diagrams and Algebra expressions can begin before the numbered
# stem. Use page separators and whitespace to delimit these regions.
ALGEBRA_BOUNDS = {
    1: (518, 624), 2: (633, 728), 3: (53, 107), 4: (116, 286),
    5: (296, 395), 6: (405, 500), 7: (509, 720), 8: (108, 266),
    9: (269, 466), 10: (469, 720), 11: (54, 174), 12: (177, 366),
    13: (370, 720), 14: (109, 270), 15: (274, 720),
    16: (254, 378), 17: (382, 720),
}
GEOMETRY_BOUNDS = {
    1: (576, 720), 2: (53, 139), 3: (150, 253), 4: (264, 450),
    5: (460, 721), 6: (109, 295), 7: (303, 518), 8: (529, 721),
    9: (52, 275), 10: (277, 721), 11: (109, 340), 12: (352, 720),
    13: (247, 721),
}
# Shared charts are stored separately from their question crops.
DATA_BOUNDS = {
    1: (542, 720), 2: (54, 298), 3: (308, 404), 4: (412, 720),
    5: (53, 209), 6: (221, 720), 7: (112, 486), 8: (492, 720),
    9: (53, 302), 10: (306, 464), 11: (467, 720), 12: (53, 200),
    13: (255, 720), 14: (274, 443), 15: (453, 720),
    19: (None, 330), 21: (None, 195), 22: (198, 349),
}
DATA_CHARTS = (
    (DATA_GROUP, range(16, 20), 127, (140, 128, 566, 353)),
    ("ets-county-homes", range(20, 24), 128, (140, 338, 566, 532)),
    ("ets-personal-income", range(24, 27), 130, (140, 57, 566, 298)),
)
ETS_SECTIONS = {
    "arithmetic": (ETS_BOUNDS, 7, range(14, 17), 17),
    "algebra": (ALGEBRA_BOUNDS, 7, range(14, 16), 16),
    "geometry": (GEOMETRY_BOUNDS, 5, range(11, 13), 13),
    "data-interpretation": (DATA_BOUNDS, 6, {13, 22}, float("inf")),
    "mixed-2": (MIXED_BOUNDS["mixed-2"], 9, {18, 19, 25}, float("inf")),
    "mixed-3": (MIXED_BOUNDS["mixed-3"], 9, {18, 19}, float("inf")),
}
# These chapter items continue before the first numbered anchor on the next page.
SPAN_ENDS = {
    3: (514, 30), 10: (515, 59), 16: (516, 174), 22: (517, 52),
    28: (518, 65), 33: (519, 148), 37: (520, 141),
}
# Some Manhattan items begin with a graphic positioned above their first word.
MANHATTAN_STARTS = {23: 62, 29: 73, 34: 151, 38: 145}


@lru_cache
def ink_rows(book, page):
    result = subprocess.run(
        ["pdftoppm", "-f", str(page), "-l", str(page), "-r", "72", "-singlefile", "-png",
         str(ROOT / f"book_{book}.pdf")], capture_output=True,
    )
    if result.returncode or not result.stdout:
        raise ValueError(f"{book}:{page}: PAGE_RENDER_FAILED")
    png = result.stdout
    with Image.open(BytesIO(png)) as image:
        gray = image.convert("L")
        return tuple(
            sum(gray.crop((2, y, gray.width - 2, y + 1)).histogram()[:180]) > 2
            for y in range(gray.height)
        )


def trim(book, page, top, bottom):
    rows = ink_rows(book, page)
    visible = [y for y in range(top, bottom) if rows[y]]
    if not visible:
        raise ValueError(f"{book}:{page}: EMPTY_CROP")
    return max(top, visible[0] - 3), min(bottom, visible[-1] + 4)


def manhattan_boundary(page, anchor_y, minimum):
    """Move a boundary out of visible ink into the nearest substantial gap."""
    nominal = round(anchor_y) - 5
    rows = ink_rows("manhattan", page)
    if not any(rows[nominal - 1:nominal + 2]):
        return nominal
    earliest = max(minimum, nominal - 68)
    gaps = []
    for blank, group in groupby(range(earliest, nominal), key=lambda y: not rows[y]):
        positions = list(group)
        if blank and len(positions) >= 9:
            gaps.append((positions[0] + positions[-1]) // 2)
    return gaps[-1] if gaps else nominal


def choice_count(rows, book, anchor):
    if book == "manhattan":
        labels = [m[1] for row in rows if row.x < 70
                  if (m := re.match(r"^\(([A-H])\)", row.text))]
    else:
        labels = [m[1] for row in rows if 20.5 <= row.x - anchor.x <= 29 and row.y > anchor.y
                  if (m := re.match(r"^([A-H])(?:\s|$)", row.text))]
    if labels != list(CHOICES[:len(labels)]):
        return 0
    return len(labels)


def manhattan_answer(item, key, item_id):
    if item.kind in (QC, ONE):
        return answer_for("manhattan", item, {item.number: key}, item_id)
    first = key[1].replace("−", "-")
    match = re.match(r"^(-?\d+\s*/\s*\d+|-?\d+(?:\.\d+)?)(?=[.,;:]?\s|[.,;:]?$)", first)
    if not match:
        raise ValueError(f"{item_id}: INVALID_NUMERIC_KEY")
    raw = match[1].replace(" ", "")
    return {"value": str(Fraction(raw)) if "/" in raw else raw,
            "format": "fraction" if "/" in raw else "number"}


def build(directory):
    (directory / "assets").mkdir()
    bank = {"questions": [], "shared_material": {}, "sets": {}, "assets": []}
    stats = {}

    def crop(name, book, page, box):
        path = f"assets/{name}.png"
        render(book, page, box, layout(book, page), directory / path)
        bank["assets"].append(path)
        return path

    data_groups = {}
    for name, numbers, page, box in DATA_CHARTS:
        bank["shared_material"][name] = {
            "image": crop(name, "ets", page, box),
            "source": {"book": "ets", "page": page, "crop": box},
        }
        data_groups.update((number, name) for number in numbers)
    for name, page, box in MIXED_CHARTS.values():
        bank["shared_material"][name] = {
            "image": crop(name, "ets", page, box),
            "source": {"book": "ets", "page": page, "crop": box},
        }

    chapters = (
        ("ets", "arithmetic", range(58, 64), range(1, 20), range(64, 65), "Arithmetic", None),
        ("ets", "algebra", range(80, 86), range(1, 18), range(86, 87), "Algebra", None),
        ("ets", "geometry", range(100, 106), range(1, 14), range(106, 107), "Geometry", None),
        ("manhattan", "exponents-roots", range(513, 521), range(1, 40), range(521, 533),
         "Arithmetic", "Exponents and Roots"),
        ("ets", "data-interpretation", range(120, 131), range(1, 27), range(131, 132),
         "Data Analysis", None),
        ("ets", "mixed-2", range(186, 196), range(1, 26), range(196, 197), None, None),
        ("ets", "mixed-3", range(212, 222), range(1, 26), range(222, 223), None, None),
    )
    for book, section, pages, expected, answer_pages, topic, subtopic in chapters:
        special, qc_end, multiselect, numeric_start = ETS_SECTIONS.get(
            section, ({}, 0, range(0), float("inf"))
        )
        found = anchors(book, pages, expected)
        keys = {}
        for answer_page in answer_pages:
            for n, key in read_keys(book, answer_page).items():
                if n in expected and n not in keys:
                    keys[n] = (answer_page, key)
        if sorted(keys) != list(expected):
            raise ValueError(f"{book}:{section}: KEY_COUNT_MISMATCH")
        ids = []
        exceptions = []
        adjusted = []
        tag_flags = []
        mixed = section in MIXED_CHARTS
        explanations = mixed_explanations(section) if mixed else {}
        starts = {}
        if book == "manhattan":
            for n, (page, anchor) in found.items():
                previous = found.get(n - 1)
                nominal = round(anchor.y) - 5
                if n in MANHATTAN_STARTS:
                    starts[n] = MANHATTAN_STARTS[n]
                elif previous and previous[0] == page:
                    starts[n] = manhattan_boundary(page, anchor.y, round(previous[1].y) + 12)
                    if starts[n] != nominal:
                        adjusted.append(f"{book}-{section}-{n:02d}")
                else:
                    starts[n] = nominal
        for n in expected:
            item_id = f"{book}-{section}-{n:02d}"
            page, anchor = found[n]
            following = found.get(n + 1)
            same_page = following and following[0] == page
            top = starts.get(n, round(anchor.y) - 5)
            bottom = (starts.get(n + 1, round(following[1].y) - 5)
                      if same_page else (792 if book == "manhattan" else 721))
            if n in special:
                start, end = special[n]
                top = start if start is not None else top
                bottom = end if end is not None else bottom
                exceptions.append({"id": item_id, "reason": "CROP_BOUNDARY"})
            if book == "manhattan" and n in MANHATTAN_STARTS:
                top = MANHATTAN_STARTS[n]
                exceptions.append({"id": item_id, "reason": "GRAPHIC_ABOVE_ANCHOR"})

            regions = [(page, top, bottom)]
            if book == "manhattan" and n in SPAN_ENDS:
                next_page, end = SPAN_ENDS[n]
                regions.append((next_page, 0, end))
                exceptions.append({"id": item_id, "reason": "CONTINUED_ON_NEXT_PAGE"})

            rows = [row for p, start, end in regions for row in lines(book, p) if start <= row.y < end]
            count = choice_count(rows, book, anchor)
            answer_page, key = keys[n]
            if n <= qc_end or any(r.text.startswith("Quantity A") for r in rows):
                kind, count = QC, 4
            elif n in multiselect:
                kind = MANY
            elif n >= numeric_start or (section == "data-interpretation" and n in (14, 15)):
                kind = FRACTION if not key[1] else NUMBER_ENTRY
            elif mixed and (n in (20, 21) or (section == "mixed-3" and n == 25)):
                kind = FRACTION if not key[1] else NUMBER_ENTRY
            elif book == "manhattan" and not key[1].startswith("("):
                kind = NUMBER_ENTRY
            else:
                kind = ONE

            if kind in (ONE, MANY) and count < 2:
                # Manhattan's ordered standard options may be embedded as an
                # image. Its key still must match one of the five controls.
                if book != "manhattan":
                    raise ValueError(f"{item_id}: CHOICE_COUNT_UNRESOLVED")
                count = 5
                exceptions.append({"id": item_id, "reason": "CHOICE_LABELS_IN_IMAGE"})
            item = Item(n, page, top, bottom, kind, count, left=0, right=612)
            verify_anchor(layout(book, page), item, item_id)
            answer = (manhattan_answer(item, key, item_id) if book == "manhattan"
                      else answer_for(book, item, {n: key}, item_id))

            images = []
            crops = []
            for index, (crop_page, start, end) in enumerate(regions, 1):
                start, end = trim(book, crop_page, start, end)
                if section == "arithmetic" and n == 18:
                    start = top  # Keep padding around the sequence above the anchor.
                left, right = (0, 612) if book == "manhattan" else (140, 566)
                box = (left, start, right, end)
                images.append(crop(f"{item_id}-{index}", book, crop_page, box))
                crops.append({"page": crop_page, "box": box})
            ids.append(item_id)
            group = data_groups.get(n) if section == "data-interpretation" else None
            item_topic = topic
            subtopics = ["Data Interpretation"] if group else [subtopic] if subtopic else []
            topic_source = "chapter"
            if mixed:
                group = MIXED_CHARTS[section][0] if n >= 22 else None
                choice_top = next((row.y for row in rows
                                   if 20.5 <= row.x - anchor.x <= 29 and row.y > anchor.y
                                   and re.match(r"^A(?:\s|$)", row.text)), bottom)
                prompt = "\n".join(row.text for row in rows if row.y < choice_top and row.x < 470)
                item_topic, subtopics, topic_source, needs_review = topic_for_mixed(
                    prompt, group, explanations[n]
                )
                if needs_review:
                    tag_flags.append({"id": item_id, "page": page, "reason": "AMBIGUOUS_TOPIC"})
            bank["questions"].append({
                "id": item_id, "source": {"book": book, "section": section, "number": n,
                                          "page": page, "answer_page": answer_page, "crops": crops},
                "topic": item_topic, "subtopics": subtopics, "topic_source": topic_source,
                "type": NUMBER_ENTRY if kind == FRACTION else kind,
                "response_format": answer.get("format"), "choice_ids": list(CHOICES[:count]),
                "image": images[0], "images": images,
                "shared_material_id": group,
                "answer": answer, "visual_review": "pending",
            })
        if section == "data-interpretation":
            bank["sets"]["ets-data-analysis"] = ids
            bank["sets"]["ets-data-interpretation"] = [ids[i - 1] for i in range(16, 20)]
        else:
            bank["sets"][f"{book}-{section}"] = ids
        stats[f"{book}-{section}"] = {
            "questions": len(ids), "keys_matched": len(keys), "exceptions": exceptions,
            "automatic_gap_adjustments": adjusted,
            "items_with_exceptions": len({record["id"] for record in exceptions}),
            "topic_flags": tag_flags,
        }

    expected_total = sum(len(chapter[3]) for chapter in chapters)
    assert len(bank["questions"]) == len({q["id"] for q in bank["questions"]}) == expected_total
    assert sum(q["shared_material_id"] == DATA_GROUP for q in bank["questions"]) == 4
    assert all(sum(q["shared_material_id"] == name for q in bank["questions"]) == 4
               for name, _, _ in MIXED_CHARTS.values())
    (directory / "questions.json").write_text(json.dumps(bank, indent=2) + "\n")
    write_preview(bank, directory)
    report = {
        "sets": stats, "types": dict(Counter(q["type"] for q in bank["questions"])),
        "asset_bytes": sum((directory / name).stat().st_size for name in bank["assets"]),
        "preview_bytes": (directory / "preview.html").stat().st_size,
        "visual_review": "pending",
    }
    (directory / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main():
    output = ROOT / "expansion"
    output.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        directory = Path(tmp)
        try:
            report = build(directory)
        except ValueError as error:
            message = str(error)
            if re.fullmatch(r"(?:[a-z0-9:-]+: )+[A-Z_]+", message):
                sys.exit(message)
            sys.exit("EXPANSION_VALIDATION_FAILED")
        (output / "assets").mkdir(exist_ok=True)
        for file in directory.rglob("*"):
            if file.is_file():
                file.replace(output / file.relative_to(directory))
    for section, stats in report["sets"].items():
        print(f"{section}: {stats['questions']} questions, {stats['keys_matched']} keys, "
              f"{stats['items_with_exceptions']} items with explicit handling")
    print(f"Preview: {report['preview_bytes']:,} bytes. Visual review pending.")


if __name__ == "__main__":
    main()
