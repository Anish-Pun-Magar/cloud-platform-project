import argparse
import csv
import json
import logging
import re
import sys
from pathlib import Path

import pandas as pd
from openpyxl import Workbook

LOG = logging.getLogger("csv_cleaner")
FILES = [
    "cleaned.csv", "cleaned.xlsx", "train.csv", "validation.csv", "test.csv",
    "schema.json", "metadata.json", "preprocessing_report.json",
    "data_quality_issues.csv", "rejected_rows.csv",
]
MISSING = {"", "n/a", "na", "null", "none", "nan", "<na>", "-"}
YES = {"yes", "y", "true", "1"}
NO = {"no", "n", "false", "0"}
EMAIL = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
PHONE = re.compile(r"^\+?[0-9().\s-]+$")
ID_NAME = re.compile(r"(?:^|_)(?:id|code|zip|postal|sku)(?:_|$)")
CURRENCY = "$€£¥₩₹"
BOOLEAN_HINTS = {"active", "enabled", "approved", "paid", "boolean"}
NUMBER_HINTS = {"age", "price", "amount", "quantity", "salary", "score", "total", "count", "discount", "rate"}


def read_csv(path):
    """Read supported encodings and comma, semicolon, or tab files."""
    raw = Path(path).read_bytes()
    text, encoding = None, None
    for name in ("utf-8-sig", "cp949", "latin-1"):
        try:
            text, encoding = raw.decode(name), name
            break
        except UnicodeDecodeError:
            continue
    try:
        delimiter = csv.Sniffer().sniff(text[:4096], delimiters=",;\t").delimiter
    except csv.Error:
        delimiter = ","
    try:
        data = pd.read_csv(
            pd.io.common.StringIO(text), sep=delimiter, dtype="string",
            keep_default_na=False, skip_blank_lines=False, on_bad_lines="error",
            engine="python",
        )
    except Exception as error:
        raise ValueError("Check the CSV delimiter, quotes, and row widths.") from error
    return data, encoding, delimiter


def clean_header(value):
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(value).strip())
    return re.sub(r"[^a-zA-Z0-9]+", "_", value).strip("_").lower() or "column"


def unique_headers(headers):
    result = []
    for header in headers:
        base = clean_header(header)
        name, suffix = base, 2
        while name in result:
            name, suffix = f"{base}_{suffix}", suffix + 1
        result.append(name)
    return result


def clean_text(value):
    value = re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", str(value))
    return re.sub(r"\s+", " ", value).strip()


def parse_number(value):
    """Parse numbers and keep their currency or percent unit beside them."""
    text = str(value).strip().replace(",", "")
    unit = "%" if text.endswith("%") else next((mark for mark in CURRENCY if mark in text), "")
    text = re.sub(r"[$€£¥₩₹%]", "", text).strip()
    if not re.fullmatch(r"[-+]?(?:\d+\.?\d*|\.\d+)", text):
        return None, unit
    number = float(text)
    return (number / 100 if unit == "%" else number), unit


def parse_date(value):
    text = str(value).strip()
    match = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})", text)
    if match:
        first, second = int(match.group(1)), int(match.group(2))
        if first <= 12 and second <= 12 and first != second:
            return None, "ambiguous_date"
    parsed = pd.to_datetime(text, errors="coerce", format="mixed", dayfirst=False)
    return (None, "invalid_date") if pd.isna(parsed) else (parsed.strftime("%Y-%m-%d"), None)


def infer_type(column, values):
    name = column.lower()
    words = set(name.split("_"))
    if "email" in words:
        return "email"
    if words & {"phone", "mobile", "telephone"}:
        return "phone"
    if words & {"date", "time"}:
        return "date"
    if words & BOOLEAN_HINTS:
        return "bool"
    if ID_NAME.search(name) or not len(values):
        return None
    if words & NUMBER_HINTS:
        return "number"
    if values.str.lower().isin(YES | NO).mean() >= 0.8:
        return "bool"
    if values.map(lambda value: parse_number(value)[0] is not None).mean() >= 0.8:
        return "number"
    if values.map(lambda value: parse_date(value)[0] is not None).mean() >= 0.8:
        return "date"
    return None


def apply_category_map(data, category_map):
    for header, aliases in (category_map or {}).items():
        column = clean_header(header)
        if column not in data.columns:
            raise ValueError(f"Category map column not found: {column}")
        lookup = {clean_text(key).casefold(): clean_text(value) for key, value in aliases.items()}
        data[column] = data[column].map(
            lambda value: lookup.get(str(value).casefold(), value) if pd.notna(value) else value
        ).astype("string")


def add_issue(issues, row, column, problem):
    issues.append({"row_number": int(row) + 2, "column": column, "issue": problem})


def clean_data(data, key=None, extra_missing=None, category_map=None):
    """Clean common formats and separate invalid rows for review."""
    rows_before = len(data)
    data = data.copy()
    data.columns = unique_headers(data.columns)
    missing = MISSING | {str(value).strip().casefold() for value in (extra_missing or [])}

    for column in data.columns:
        values = data[column].map(clean_text).astype("string")
        data[column] = values.mask(values.str.casefold().isin(missing), pd.NA)
    data = data.dropna(axis=0, how="all").dropna(axis=1, how="all").copy()
    apply_category_map(data, category_map)
    original = data.copy()

    issues, invalid = [], pd.Series(False, index=data.index)
    reasons = {row: [] for row in data.index}
    columns = list(data.columns)
    for column in columns:
        for row in data.index[data[column].isna()]:
            add_issue(issues, row, column, "missing_value")

    for column in columns:
        kind = infer_type(column, data[column].dropna())
        if not kind:
            continue
        raw = data[column]

        if kind == "email":
            values = raw.str.lower()
            valid = values.str.fullmatch(EMAIL, na=False)
            bad = raw.notna() & ~valid
            data[column] = values.where(valid, pd.NA)

        elif kind == "phone":
            valid = raw.str.fullmatch(PHONE, na=False) & raw.str.count(r"\d").between(7, 15)
            bad = raw.notna() & ~valid
            data[column] = raw.map(
                lambda value: ("+" if value.startswith("+") else "") + re.sub(r"\D", "", value)
                if not pd.isna(value) else pd.NA
            ).astype("string")

        elif kind == "number":
            parsed = raw.map(parse_number)
            values = pd.Series([item[0] for item in parsed], index=data.index, dtype="Float64")
            units = pd.Series([item[1] for item in parsed], index=data.index, dtype="string")
            units = units.mask(units == "", pd.NA)
            bad = raw.notna() & values.isna()
            if "age" in column:
                outside = values.notna() & ~values.between(0, 120)
            elif "price" in column:
                outside = values.notna() & values.lt(0)
            else:
                outside = pd.Series(False, index=data.index)
            bad |= outside
            for row in data.index[outside]:
                reasons[row].append(f"{column} outside its allowed range")
                add_issue(issues, row, column, "out_of_range")
            data[column] = values
            if values.dropna().map(float.is_integer).all():
                data[column] = values.astype("Int64")
            if units.notna().any():
                unit_column = f"{column}_unit"
                suffix = 2
                while unit_column in data.columns:
                    unit_column, suffix = f"{column}_unit_{suffix}", suffix + 1
                data[unit_column] = units
                currency_column = next(
                    (name for name in data.columns if name in {"currency", "currency_code"}), None
                )
                for row in units.index[units.isin(list(CURRENCY))]:
                    if currency_column is None or pd.isna(data.loc[row, currency_column]):
                        add_issue(issues, row, unit_column, "currency_code_not_inferred")

        elif kind == "bool":
            values = raw.str.lower().map(
                lambda value: True if value in YES else False if value in NO else pd.NA
            ).astype("boolean")
            bad = raw.notna() & values.isna()
            data[column] = values

        else:
            parsed = raw.map(parse_date)
            values = pd.Series([item[0] for item in parsed], index=data.index, dtype="string")
            bad = raw.notna() & values.isna()
            data[column] = values
            for row, (_, problem) in zip(data.index, parsed):
                if problem:
                    reasons[row].append(problem)
                    add_issue(issues, row, column, problem)

        invalid |= bad
        for row in data.index[bad]:
            if not reasons[row]:
                reasons[row].append(f"invalid {kind} in {column}")

    rejected = original.loc[invalid].copy()
    if not rejected.empty:
        rejected.insert(0, "rejection_reason", ["; ".join(reasons[row]) for row in rejected.index])
    data = data.loc[~invalid].copy()

    duplicates = data.duplicated(keep="first")
    if key:
        key_columns = [clean_header(item) for item in key.split(",")]
        missing_keys = set(key_columns) - set(data.columns)
        if missing_keys:
            raise ValueError("Duplicate key not found: " + ", ".join(sorted(missing_keys)))
        key_values = data[key_columns].apply(
            lambda column: column.map(
                lambda value: str(value).strip().casefold() if pd.notna(value) else pd.NA
            )
        )
        duplicates |= key_values.duplicated(keep="first") & data[key_columns].notna().all(axis=1)

    duplicate_count = int(duplicates.sum())
    removed = data.loc[duplicates].copy()
    if not removed.empty:
        removed.insert(0, "rejection_reason", "duplicate row or key")
        rejected = pd.concat([rejected, removed], ignore_index=True)
    data = data.loc[~duplicates].copy()

    for column in data.select_dtypes(include="number"):
        values = data[column].dropna()
        money = any(word in column for word in ("price", "amount", "cost", "balance", "salary", "total"))
        currency = next((name for name in data if name in {"currency", "currency_code"}), None) if money else None
        group = data.loc[values.index].groupby(currency, dropna=False) if currency else [(None, data.loc[values.index])]
        for _, part in group:
            sample = part[column].dropna()
            if len(sample) < 4:
                continue
            low, high = sample.quantile([0.25, 0.75])
            spread = high - low
            flagged = sample[(sample < low - 1.5 * spread) | (sample > high + 1.5 * spread)]
            for row in flagged.index:
                add_issue(issues, row, column, "numeric_outlier")

    issue_table = pd.DataFrame(issues, columns=["row_number", "column", "issue"])
    report = {
        "rows_before": rows_before,
        "rows_after": len(data),
        "rows_rejected": len(rejected),
        "duplicate_records_removed": duplicate_count,
        "missing_values_handled": sum(item["issue"] == "missing_value" for item in issues),
        "rows_flagged": len({item["row_number"] for item in issues}) + len(rejected),
        "changes": ["Cleaned headers and spaces", "Standardized missing markers",
                    "Converted recognizable values and kept units", "Removed duplicates",
                    "Flagged outliers and invalid rows"],
        "status": "completed_with_review_items" if issues or len(rejected) else "completed",
    }
    return data.reset_index(drop=True), issue_table, rejected.reset_index(drop=True), report


def split_data(data):
    if len(data) < 3:
        return data, data.iloc[:0], data.iloc[:0]
    shuffled = data.sample(frac=1, random_state=42)
    test_size = max(1, round(len(shuffled) * 0.15))
    validation_size = max(1, round(len(shuffled) * 0.15))
    return (shuffled.iloc[:-(test_size + validation_size)],
            shuffled.iloc[-(test_size + validation_size):-test_size],
            shuffled.iloc[-test_size:])


def write_excel(data, path):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Cleaned Data"
    text_columns = {
        i for i, name in enumerate(data.columns, start=1)
        if ID_NAME.search(name) or any(word in name for word in ("phone", "mobile", "telephone"))
    }
    for row_number, values in enumerate(data.itertuples(index=False, name=None), start=2):
        for column, value in enumerate(values, start=1):
            if pd.isna(value):
                value = None
            elif hasattr(value, "item"):
                value = value.item()
            if column in text_columns and value is not None:
                value = str(value)
            cell = sheet.cell(row=row_number, column=column, value=value)
            if column in text_columns:
                cell.number_format = "@"
    for column, name in enumerate(data.columns, start=1):
        sheet.cell(row=1, column=column, value=str(name)).data_type = "s"
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    workbook.save(path)


def process_dataset(input_file, output_file, key=None, extra_missing=None, category_map=None):
    source, encoding, delimiter = read_csv(input_file)
    data, issues, rejected, report = clean_data(
        source, key=key, extra_missing=extra_missing, category_map=category_map
    )
    report.update({"encoding": encoding, "delimiter": "tab" if delimiter == "\t" else delimiter})
    folder = Path(output_file).parent
    folder.mkdir(parents=True, exist_ok=True)
    data.to_csv(output_file, index=False, na_rep="", encoding="utf-8-sig", lineterminator="\n")
    write_excel(data, folder / "cleaned.xlsx")
    issues.to_csv(folder / "data_quality_issues.csv", index=False, encoding="utf-8-sig", lineterminator="\n")
    rejected.to_csv(folder / "rejected_rows.csv", index=False, na_rep="", encoding="utf-8-sig", lineterminator="\n")
    for name, frame in zip(("train.csv", "validation.csv", "test.csv"), split_data(data)):
        frame.to_csv(folder / name, index=False, na_rep="", encoding="utf-8-sig", lineterminator="\n")

    schema = {"columns": [{"name": name, "data_type": str(data[name].dtype)} for name in data.columns]}
    metadata = {"source_file": Path(input_file).name, "total_records": len(data),
                "total_columns": len(data.columns), "generated_files": FILES}
    for name, value in (("schema.json", schema), ("metadata.json", metadata),
                        ("preprocessing_report.json", report)):
        (folder / name).write_text(json.dumps(value, indent=2, default=str), encoding="utf-8")
    LOG.info("%s: kept %s rows; rejected %s", input_file, len(data), len(rejected))
    return report


def run(input_path, output_dir, key=None, extra_missing=None, category_map=None):
    source = Path(input_path)
    files = sorted(source.glob("*.csv")) if source.is_dir() else [source]
    if not files:
        raise FileNotFoundError(f"No CSV files found: {source}")
    for file in files:
        folder = Path(output_dir) / file.stem if source.is_dir() else Path(output_dir)
        process_dataset(file, folder / "cleaned.csv", key, extra_missing, category_map)


def main():
    parser = argparse.ArgumentParser(description="Clean one CSV or a folder of CSV files.")
    parser.add_argument("input", help="CSV file or input folder")
    parser.add_argument("-o", "--output", required=True, help="Output folder")
    parser.add_argument("--key", help="Optional duplicate key, such as id or email")
    parser.add_argument("--missing-marker", action="append", default=[], help="Extra missing marker; repeatable")
    parser.add_argument("--category-map", help="Optional JSON file with per-column category aliases")
    args = parser.parse_args()
    category_map = json.loads(Path(args.category_map).read_text(encoding="utf-8")) if args.category_map else {}
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    run(args.input, args.output, args.key, args.missing_marker, category_map)


if __name__ == "__main__":
    if len(sys.argv) == 3 and Path(sys.argv[1]).is_file():
        process_dataset(sys.argv[1], sys.argv[2])  # Existing dashboard call
    else:
        main()
