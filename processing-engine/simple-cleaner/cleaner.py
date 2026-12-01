import argparse
import csv
import json
import re
from datetime import datetime
from pathlib import Path


MISSING = {"", "n/a", "na", "null", "none", "nan", "unknown", "-", "--"}
DATE_FORMATS = (
    "%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%d-%m-%Y", "%m-%d-%Y",
    "%d/%m/%Y", "%m/%d/%Y", "%d %b %Y", "%d %B %Y",
    "%b %d, %Y", "%B %d, %Y",
)


def tidy(value):
    """Trim whitespace and invisible characters; represent missing cells as blank."""
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    value = re.sub(r"[\x00-\x1f\x7f\u200b\u200c\u200d\ufeff]", "", str(value))
    value = re.sub(r"\s+", " ", value).strip()
    return "" if value.casefold() in MISSING else value


def headers_for(values):
    """Keep readable headings and make blank or repeated headings unique."""
    result, counts = [], {}
    for number, value in enumerate(values, 1):
        name = tidy(value) or f"Column {number}"
        key = name.casefold()
        counts[key] = counts.get(key, 0) + 1
        result.append(name if counts[key] == 1 else f"{name} ({counts[key]})")
    return result


def flatten(value, prefix=""):
    """Turn nested JSON objects into columns such as Address / City."""
    result = {}
    if isinstance(value, dict):
        for key, item in value.items():
            name = f"{prefix} / {key}" if prefix else str(key)
            result.update(flatten(item, name) if isinstance(item, dict) else {name: item})
    return result


def read_input(path):
    if path.suffix.casefold() == ".json":
        data = json.loads(path.read_text(encoding="utf-8-sig"), parse_int=str, parse_float=str)
        records = data if isinstance(data, list) else [data]
        if not all(isinstance(row, dict) for row in records):
            raise ValueError("JSON input must be an object or a list of objects.")
        records = [flatten(row) for row in records]
        raw_headers = list(dict.fromkeys(key for row in records for key in row))
        headers = headers_for(raw_headers)
        rows = [(n, {h: row.get(h, "") for h in headers}, []) for n, row in enumerate(records, 1)]
        return headers, rows

    with path.open(encoding="utf-8-sig", newline="") as file:
        sample = file.read(2048)
        file.seek(0)
        try:
            delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t").delimiter
        except csv.Error:
            delimiter = ","
        reader = csv.reader(file, delimiter=delimiter)
        try:
            raw_headers = next(reader)
        except StopIteration:
            raise ValueError("CSV input is empty.")
        headers = headers_for(raw_headers)
        rows = []
        has_extra = False
        for number, values in enumerate(reader, 2):
            if not values or not any(tidy(value) for value in values):
                continue
            notes = []
            if len(values) != len(headers):
                notes.append("row_has_different_number_of_columns")
            row = {h: values[i] if i < len(values) else "" for i, h in enumerate(headers)}
            if len(values) > len(headers):
                row["Extra fields"] = " | ".join(values[len(headers):])
                has_extra = True
            rows.append((number, row, notes))
        if has_extra:
            headers.append("Extra fields")
        return headers, rows


def kind_of(header):
    words = set(re.sub(r"[^a-z0-9]+", "_", header.casefold()).split("_"))
    if "email" in words:
        return "email"
    if words & {"name", "firstname", "lastname", "fullname"}:
        return "name"
    if words & {"phone", "mobile", "telephone", "tel"}:
        return "phone"
    if words & {"date", "dob"}:
        return "date"
    if words & {"status", "category", "type"}:
        return "category"
    if words & {"id", "identifier", "sku", "zip", "postal", "code", "account"}:
        return "id"
    return "text"

def clean_date(value):
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date().isoformat(), None
    except ValueError:
        pass
    matches = set()
    for form in DATE_FORMATS:
        try:
            matches.add(datetime.strptime(value, form).date().isoformat())
        except ValueError:
            continue
    if len(matches) == 1:
        return matches.pop(), None
    return value, "ambiguous_date" if matches else "unrecognized_date"


def clean_phone(value):
    if not value or re.search(r"[A-Za-z]", value):
        return value, "phone_needs_review" if value else None
    digits = re.sub(r"\D", "", value)
    if not 7 <= len(digits) <= 15:
        return value, "phone_needs_review"
    groups = re.findall(r"\d+", value)
    cleaned = " ".join(groups) if sum(map(len, groups)) == len(digits) else digits
    return ("+" if value.lstrip().startswith("+") else "") + cleaned, None


def write_csv(path, headers, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=headers, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def process_file(source, folder, key=None):
    headers, source_rows = read_input(source)
    if key:
        matches = [h for h in headers if h.casefold() == key.casefold()]
        if not matches:
            raise ValueError(f"Duplicate key '{key}' was not found.")
        key = matches[0]

    cleaned_rows, review_rows, seen, seen_keys = [], [], set(), set()
    duplicates = 0
    missing_values = 0
    for number, row, notes in source_rows:
        cleaned = {}
        has_error = bool(notes)
        for header in headers:
            value = tidy(row.get(header, ""))
            if not value:
                missing_values += 1
            kind = kind_of(header)
            if kind == "email" and value:
                value = value.casefold()
                if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
                    notes.append(f"{header}: invalid_email")
                    has_error = True
            elif kind == "name" and value:
                value = value.title()
            elif kind == "category" and value:
                value = value.title()
            elif kind == "date" and value:
                value, issue = clean_date(value)
                if issue:
                    notes.append(f"{header}: {issue}")
                    has_error = True
            elif kind == "phone" and value:
                value, issue = clean_phone(value)
                if issue:
                    notes.append(f"{header}: {issue}")
                    has_error = True
            elif kind == "id" and re.fullmatch(r"\d+(?:\.\d+)?[eE][+-]?\d+", value):
                notes.append(f"{header}: scientific_notation_id_needs_review")
                has_error = True
            cleaned[header] = value

        if len(headers) > 2 and sum(bool(value) for value in cleaned.values()) == 1:
            notes.append("incomplete_row")
            has_error = True

        signature = tuple(cleaned[h] for h in headers)
        duplicate = signature in seen
        if duplicate:
            duplicates += 1
            notes.append("exact_duplicate_removed")
        else:
            seen.add(signature)
            duplicate = bool(key and cleaned[key] and cleaned[key] in seen_keys)
            if duplicate:
                duplicates += 1
                notes.append(f"duplicate_{key}_removed")
            elif key and cleaned[key]:
                seen_keys.add(cleaned[key])
        if not duplicate and not has_error:
            cleaned_rows.append(cleaned)
        for note in notes:
            review_rows.append({"Source row": number, "Issue": note, **cleaned})

    folder.mkdir(parents=True, exist_ok=True)
    write_csv(folder / "cleaned.csv", headers, cleaned_rows)
    write_csv(folder / "review.csv", ["Source row", "Issue"] + headers, review_rows)

    summary = (
        f"Rows read: {len(source_rows)}\n"
        f"Rows kept: {len(cleaned_rows)}\n"
        f"Columns: {len(headers)}\n"
        f"Duplicates removed: {duplicates}\n"
        f"Missing values left blank: {missing_values}\n"
        f"Review notes: {len(review_rows)}\n"
    )
    (folder / "summary.txt").write_text(summary, encoding="utf-8")
    print(f"{source.name}: kept {len(cleaned_rows)} clean rows, moved {len(review_rows)} review notes")

def main():
    parser = argparse.ArgumentParser(description="Simple CSV/JSON cleaner.")
    parser.add_argument("input", help="CSV/JSON file or a folder of files")
    parser.add_argument("-o", "--output", default="cleaned_output", help="Output folder")
    parser.add_argument("--key", help="Optional duplicate key, such as Customer ID")
    args = parser.parse_args()
    source = Path(args.input)
    if not source.exists():
        parser.error(f"Input not found: {source}")
    files = sorted(source.glob("*") if source.is_dir() else [source])
    files = [p for p in files if p.is_file() and p.suffix.casefold() in {".csv", ".json"}]
    if not files:
        parser.error("No CSV or JSON files found.")
    for path in files:
        try:
            destination = Path(args.output) / path.stem if source.is_dir() else Path(args.output)
            process_file(path, destination, args.key)
        except (OSError, ValueError, csv.Error, json.JSONDecodeError) as error:
            print(f"Could not clean {path.name}: {error}")


if __name__ == "__main__":
    main()
