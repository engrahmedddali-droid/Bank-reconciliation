"""Read PDF, Excel and CSV files, selecting likely transaction tables automatically."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from io import BytesIO, StringIO
import re
from typing import Any

import pandas as pd
import pdfplumber
import fitz

SUPPORTED_EXTENSIONS = {"pdf", "xlsx", "xls", "csv"}


def get_excel_sheet_names(file_name: str, file_bytes: bytes) -> list[str]:
    try:
        workbook = pd.ExcelFile(BytesIO(file_bytes))
        return list(workbook.sheet_names)
    except Exception as exc:
        raise ValueError(f"Could not inspect Excel workbook '{file_name}': {exc}") from exc


def read_uploaded_file(file_name: str, file_bytes: bytes, sheet_name: str | None = None) -> dict[str, Any]:
    """Return the best transaction table plus extraction status and warnings."""
    ext = file_name.lower().rsplit(".", 1)[-1] if "." in file_name else ""
    warnings: list[str] = []
    selected_sheet = None
    page_count = None

    if ext == "csv":
        frame, csv_warnings = _read_csv_auto(file_bytes)
        warnings.extend(csv_warnings)
        method = "CSV parser with automatic header detection"
    elif ext in {"xlsx", "xls"}:
        frame, selected_sheet, header_row, excel_warnings = _read_excel_auto(
            file_name, file_bytes, sheet_name=sheet_name
        )
        warnings.extend(excel_warnings)
        if header_row is not None and header_row > 0:
            warnings.append(f"The table header was automatically detected on Excel row {header_row + 1}.")
        method = f"Excel worksheet selected automatically: {selected_sheet}; header row: {(header_row or 0) + 1}"
    elif ext == "pdf":
        frame, warnings, page_count, method = _read_pdf(file_bytes)
    else:
        raise ValueError(f"Unsupported file type: .{ext}. Use PDF, XLSX, XLS or CSV.")

    frame = frame.copy()
    if "_source_row" not in frame.columns:
        if ext in {"xlsx", "xls", "csv"}:
            # Frame index is kept aligned to original worksheet/CSV row positions.
            try:
                source_rows = [int(index) + 1 for index in frame.index]
            except Exception:
                source_rows = list(range(1, len(frame) + 1))
        else:
            source_rows = list(range(1, len(frame) + 1))
        frame["_source_row"] = source_rows
    frame["_source_file"] = file_name
    frame["_extraction_warning"] = " | ".join(warnings) if warnings else ""
    return {
        "dataframe": frame,
        "status": "Processed" if not frame.empty else "Needs review",
        "warnings": warnings,
        "pages": page_count,
        "extraction_method": method,
        "rows": len(frame),
        "selected_sheet": selected_sheet,
    }


def _read_excel_auto(
    file_name: str, file_bytes: bytes, sheet_name: str | None = None
) -> tuple[pd.DataFrame, str, int | None, list[str]]:
    ext = file_name.lower().rsplit(".", 1)[-1]
    engine = "xlrd" if ext == "xls" else "openpyxl"
    workbook = pd.ExcelFile(BytesIO(file_bytes), engine=engine)
    candidates = [sheet_name] if sheet_name else list(workbook.sheet_names)
    if sheet_name and sheet_name not in workbook.sheet_names:
        raise ValueError(f"Worksheet '{sheet_name}' was not found in {file_name}.")

    scored: list[tuple[int, int, str, pd.DataFrame, list[str]]] = []
    for candidate in candidates:
        raw = pd.read_excel(BytesIO(file_bytes), sheet_name=candidate, header=None, engine=engine)
        raw = raw.dropna(how="all")
        frame, header_row, header_score = _best_header_frame(raw)
        sheet_score = _transaction_sheet_score(frame, candidate) + header_score
        sheet_warnings: list[str] = []
        if header_score < 3:
            # Fallback to pandas' conventional header row while preserving all rows.
            conventional = pd.read_excel(BytesIO(file_bytes), sheet_name=candidate, engine=engine)
            conventional = conventional.dropna(how="all")
            if not conventional.empty:
                frame = conventional
                header_row = 0
                sheet_warnings.append("No clear header row was found in the first 15 rows; the first row was treated as the header.")
        scored.append((sheet_score, len(frame), candidate, frame, [str(header_row) if header_row is not None else ""] + sheet_warnings))

    if not scored:
        raise ValueError("The workbook contains no worksheets.")
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    top = scored[0]
    warnings = list(top[4][1:])
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        warnings.append("Several worksheets look similarly relevant; the highest-scoring transaction table was selected automatically.")
    try:
        header_row = int(top[4][0]) if top[4][0] != "" else None
    except (ValueError, TypeError):
        header_row = None
    return top[3], top[2], header_row, warnings


def _best_header_frame(raw: pd.DataFrame) -> tuple[pd.DataFrame, int | None, int]:
    """Find a header row in the first 15 worksheet rows, including title-row exports."""
    if raw.empty:
        return pd.DataFrame(), None, -100
    best: tuple[int, int] | None = None
    for row_idx in range(min(15, len(raw))):
        values = ["" if pd.isna(v) else str(v).strip() for v in raw.iloc[row_idx].tolist()]
        score = _header_score(values)
        if best is None or score > best[1]:
            best = (row_idx, score)
    if best is None:
        return pd.DataFrame(), None, -100
    header_row, score = best
    headers = _make_unique_headers(raw.iloc[header_row].tolist())
    frame = raw.iloc[header_row + 1:].copy()
    frame.columns = headers
    frame = frame.dropna(how="all")
    return frame, header_row, score


def _header_score(values: list[str]) -> int:
    joined = " | ".join(re.sub(r"[^a-z0-9]+", " ", v.lower()).strip() for v in values)
    groups = [
        ("date", "transaction date", "posting date", "value date", "book date", "trans date"),
        ("amount", "debit", "credit", "withdrawal", "deposit", "money in", "money out", "paid in", "paid out"),
        ("description", "narration", "details", "particulars", "memo", "payee", "remarks"),
        ("reference", "ref", "transaction id", "trace", "check number", "cheque"),
    ]
    return sum(3 for group in groups if any(term in joined for term in group)) + min(2, sum(bool(v) for v in values) // 3)


def _make_unique_headers(values: list[Any]) -> list[str]:
    headers: list[str] = []
    seen: dict[str, int] = {}
    for index, value in enumerate(values, start=1):
        name = str(value).strip() if value is not None and not pd.isna(value) else f"Column {index}"
        if not name or name.lower() == "nan":
            name = f"Column {index}"
        seen[name] = seen.get(name, 0) + 1
        if seen[name] > 1:
            name = f"{name}__{seen[name]}"
        headers.append(name)
    return headers


def _transaction_sheet_score(frame: pd.DataFrame, sheet_name: str = "") -> int:
    if frame is None or frame.empty:
        return -100
    headers = [re.sub(r"[^a-z0-9]+", " ", str(c).lower()).strip() for c in frame.columns]
    score = _header_score(headers)
    if len(frame) >= 5:
        score += 2
    elif len(frame) >= 2:
        score += 1
    lowered_sheet = sheet_name.lower()
    if any(word in lowered_sheet for word in ("transaction", "ledger", "statement", "activity", "detail", "register")):
        score += 2
    if any(word in lowered_sheet for word in ("summary", "cover", "read me", "pivot", "chart")):
        score -= 4
    return score


def _read_csv_auto(file_bytes: bytes) -> tuple[pd.DataFrame, list[str]]:
    errors = []
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            raw = pd.read_csv(StringIO(file_bytes.decode(encoding)), sep=None, engine="python", header=None)
            raw = raw.dropna(how="all")
            frame, header_row, score = _best_header_frame(raw)
            warnings = []
            if score < 3:
                frame = pd.read_csv(StringIO(file_bytes.decode(encoding)), sep=None, engine="python")
                frame = frame.dropna(how="all")
                warnings.append("CSV header row was not confidently identified; the first row was treated as the header.")
            elif header_row and header_row > 0:
                warnings.append(f"CSV header was automatically detected on row {header_row + 1}.")
            return frame, warnings
        except Exception as exc:
            errors.append(str(exc))
    raise ValueError(f"Could not read CSV. Last parser error: {errors[-1] if errors else 'unknown'}")


def _read_pdf(file_bytes: bytes) -> tuple[pd.DataFrame, list[str], int, str]:
    warnings: list[str] = []
    page_texts: list[str] = []
    with pdfplumber.open(BytesIO(file_bytes)) as pdf:
        page_count = len(pdf.pages)
        for page in pdf.pages:
            page_texts.append(page.extract_text() or "")

    text = "\n".join(page_texts).strip()
    method = "PDF text extraction"
    if len(text) < 20:
        try:
            ocr_text, average_conf = _ocr_pdf(file_bytes)
            text = ocr_text
            method = "PDF OCR (Tesseract)"
            if average_conf is not None and average_conf < 65:
                warnings.append(f"OCR confidence is low (estimated average {average_conf:.0f}/100); compare extracted rows with the original PDF.")
        except Exception as exc:
            warnings.append(f"PDF text extraction found no selectable text and OCR could not run: {exc}")

    if text:
        parsed = _parse_pdf_statement_lines(text)
        if not parsed.empty:
            warnings.extend(parsed.attrs.get("warnings", []))
            if method.startswith("PDF OCR"):
                warnings.append("Rows were reconstructed from OCR text; verify low-confidence dates and amounts against the original PDF.")
            return parsed, warnings, page_count, method + " with transaction-line reconstruction"

    # Fallback for PDFs with actual multi-column table structures.
    all_rows: list[dict[str, Any]] = []
    transaction_headers: list[str] | None = None
    with pdfplumber.open(BytesIO(file_bytes)) as pdf:
        for page in pdf.pages:
            for table in page.extract_tables() or []:
                cleaned = [
                    [cell.strip() if isinstance(cell, str) else cell for cell in row]
                    for row in table if row and any(cell not in (None, "") for cell in row)
                ]
                if not cleaned:
                    continue
                header_index = _find_transaction_header(cleaned)
                if header_index is not None:
                    transaction_headers = _make_unique_headers(cleaned[header_index])
                    for row in cleaned[header_index + 1:]:
                        padded = list(row) + [None] * max(0, len(transaction_headers) - len(row))
                        record = dict(zip(transaction_headers, padded[:len(transaction_headers)]))
                        if any(v not in (None, "") for v in record.values()):
                            all_rows.append(record)
                elif transaction_headers is not None:
                    for row in cleaned:
                        padded = list(row) + [None] * max(0, len(transaction_headers) - len(row))
                        record = dict(zip(transaction_headers, padded[:len(transaction_headers)]))
                        if any(v not in (None, "") for v in record.values()):
                            all_rows.append(record)
    if all_rows:
        return pd.DataFrame(all_rows).dropna(how="all"), warnings, page_count, "PDF table extraction (transaction table selected)"

    if text:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        warnings.append("Transaction rows could not be reconstructed reliably. All extracted text lines are preserved for review.")
        return pd.DataFrame({"Raw PDF Line": lines}), warnings, page_count, "PDF text extraction (raw lines preserved)"

    warnings.append("No transaction text or table could be extracted. Try an unlocked PDF or export the statement to Excel/CSV.")
    return pd.DataFrame(), warnings, page_count, "PDF extraction unavailable"


def _ocr_pdf(file_bytes: bytes) -> tuple[str, float | None]:
    import pytesseract
    from PIL import Image
    doc = fitz.open(stream=file_bytes, filetype="pdf")
    page_texts = []
    confidences = []
    for page in doc:
        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
        image = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        data = pytesseract.image_to_data(image, output_type=pytesseract.Output.DICT)
        page_texts.append("\n".join(data.get("text", [])))
        for confidence in data.get("conf", []):
            try:
                value = float(confidence)
                if value >= 0:
                    confidences.append(value)
            except (TypeError, ValueError):
                continue
    return "\n".join(page_texts).strip(), (sum(confidences) / len(confidences) if confidences else None)


def _find_transaction_header(rows: list[list[Any]]) -> int | None:
    for index, row in enumerate(rows[:12]):
        score = _header_score([str(x or "") for x in row])
        if score >= 8:
            return index
    return None


def _parse_pdf_statement_lines(text: str) -> pd.DataFrame:
    date_re = re.compile(r"^\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2})(?:\s+(.*))?$")
    money_re = re.compile(r"\(?-?\$?\s*\d[\d,]*\.\d{2}\)?-?")
    opening_match = re.search(
        r"Beginning\s+Balance[\s\S]{0,160}?\$?\s*([0-9][\d,]*\.\d{2})",
        text,
        flags=re.IGNORECASE,
    )
    previous_balance = _to_decimal(opening_match.group(1)) if opening_match else None

    parsed_lines: list[tuple[str, str]] = []
    current_date = None
    current_rest = ""
    pending_prefix = ""
    in_transaction_section = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        lowered = line.lower()
        if "transaction detail" in lowered:
            in_transaction_section = True
            continue
        if "statement detail" in lowered or lowered.startswith("date transaction description"):
            in_transaction_section = True
            continue
        if "commercial bank |" in lowered or lowered.startswith("page "):
            continue
        date_match = date_re.match(line)
        if date_match:
            if current_date is not None:
                parsed_lines.append((current_date, current_rest.strip()))
            current_date, rest = date_match.groups()
            rest = rest or ""
            current_rest = (pending_prefix + " " + rest).strip() if pending_prefix else rest.strip()
            pending_prefix = ""
        elif current_date is not None:
            if len(money_re.findall(current_rest)) >= 2:
                if re.search(r"[A-Za-z]", line):
                    pending_prefix = (pending_prefix + " " + line).strip()
            else:
                current_rest += " " + line
        elif in_transaction_section:
            pending_prefix = (pending_prefix + " " + line).strip()
    if current_date is not None:
        parsed_lines.append((current_date, current_rest.strip()))

    rows: list[dict[str, Any]] = []
    warnings: list[str] = []
    currency_match = re.search(r"\b(USD|CAD|AUD|NZD|EUR|GBP|JPY|CHF|CNY|INR|PKR|AED|SAR|QAR|SGD|HKD|ZAR|MXN)\b", text, re.IGNORECASE)
    document_currency = currency_match.group(1).upper() if currency_match else None
    for row_no, (txn_date, rest) in enumerate(parsed_lines, start=1):
        amounts = list(money_re.finditer(rest))
        if not amounts:
            continue
        parsed_amounts = [_to_decimal(match.group(0)) for match in amounts]
        running_balance = parsed_amounts[-1] if len(parsed_amounts) >= 2 else None
        transaction_candidates = parsed_amounts[:-1] if running_balance is not None else parsed_amounts
        first_amount = next((value for value in transaction_candidates if value is not None and value != 0), transaction_candidates[0] if transaction_candidates else None)
        prefix = rest[:amounts[0].start()].strip()
        tokens = prefix.split()
        possible_reference = tokens[-1] if len(tokens) >= 2 else ""
        reference = possible_reference if re.search(r"\d|[-/]", possible_reference) else ""
        description = " ".join(tokens[:-1]) if reference else prefix
        if not description:
            description, reference = prefix, ""

        debit = Decimal("0.00")
        credit = Decimal("0.00")
        inferred_signed = None
        if running_balance is not None and previous_balance is not None:
            balance_delta = running_balance - previous_balance
            inferred_signed = balance_delta
            if balance_delta < 0:
                debit = abs(balance_delta)
            elif balance_delta > 0:
                credit = balance_delta
            if first_amount is not None and abs(balance_delta) != abs(first_amount):
                warnings.append(f"PDF row {row_no}: listed amount {first_amount} differs from running-balance change {balance_delta}; balance-derived value was retained and should be reviewed.")
        elif first_amount is not None:
            desc_lower = description.lower()
            debit_terms = ("debit", "withdraw", "payment", "purchase", "fee", "charge", "payroll", "autopay", "transfer to", "customer refund", "refund paid")
            credit_terms = ("deposit", "credit", "settlement", "interest", "transfer in", "loan disbursement", "remittance", "tax refund", "reimbursement", "supplier credit")
            if any(term in desc_lower for term in debit_terms):
                debit = abs(first_amount)
                inferred_signed = -abs(first_amount)
            elif any(term in desc_lower for term in credit_terms):
                credit = abs(first_amount)
                inferred_signed = abs(first_amount)
            else:
                inferred_signed = first_amount
                warnings.append(f"PDF row {row_no}: no running balance or clear transaction direction was found.")

        row = {
            "Transaction Date": txn_date,
            "Description": description,
            "Reference Number": reference,
            "Debit": str(debit),
            "Credit": str(credit),
        }
        if document_currency:
            row["Currency"] = document_currency
        if running_balance is not None:
            row["Running Balance"] = str(running_balance)
        if first_amount is not None:
            row["Listed Amount"] = str(first_amount)
        if inferred_signed is not None:
            row["Signed Amount from Balance"] = str(inferred_signed)
        rows.append(row)
        if running_balance is not None:
            previous_balance = running_balance

    frame = pd.DataFrame(rows)
    frame.attrs["warnings"] = warnings
    return frame


def _to_decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    text = str(value).strip().replace("$", "").replace(",", "")
    negative = text.startswith("(") and text.endswith(")")
    text = text.strip("()")
    if text.endswith("-"):
        negative = True
        text = text[:-1]
    try:
        number = Decimal(text)
        return -number if negative else number
    except (InvalidOperation, ValueError):
        return None
