# Fincept — Finance Reconciliation

Fincept is a Streamlit-based bank reconciliation workspace for finance teams. The interface uses a modern navy, white, teal and light-grey design system, while preserving the existing Groq document interpretation, four-pass matching engine, human review workflow and detailed Excel workpaper.

## User workflow

1. Open **Upload Files** and upload a bank statement plus an ERP/general-ledger file (PDF, XLSX, XLS or CSV).
2. Click **Analyze & reconcile**. Groq interprets unfamiliar document structures; Python extracts, normalizes and validates the transaction data.
3. Open **Dashboard** for total, matched, unmatched and duplicate transaction cards, progress, review workload and matching-pass summary.
4. Open **Reconciliation** to approve/reject suggestions, resolve/escalate exceptions, inspect source transactions and review matching-pass evidence.
5. Open **Reports** to download the detailed Excel finance workpaper.

The four sidebar sections are **Dashboard**, **Upload Files**, **Reconciliation** and **Reports**.

## Technology

- Python and Streamlit Community Cloud
- Groq Python SDK for AI-assisted document interpretation
- Pandas and OpenPyXL
- PyMuPDF and pdfplumber for PDF extraction
- Tesseract OCR for supported scanned-PDF extraction
- RapidFuzz for text similarity where used by the existing engine

## Project structure

```text
.
├── app.py
├── ai_engine.py
├── document_pipeline.py
├── file_reader.py
├── data_cleaning.py
├── reconciliation.py
├── exception_manager.py
├── report_export.py
├── requirements.txt
├── packages.txt
├── pytest.ini
├── README.md
├── .gitignore
├── .streamlit/
│   ├── config.toml
│   └── secrets.toml.example
└── tests/
    ├── test_data_cleaning.py
    ├── test_document_pipeline.py
    ├── test_exceptions_and_reports.py
    ├── test_reconciliation.py
    ├── sample_bank.csv
    └── sample_ledger.csv
```

## Deploy on Streamlit Community Cloud

1. Upload the **contents** of this project folder to the root of a GitHub repository. `app.py` must be directly in the repository root.
2. Keep `.streamlit/config.toml` inside the `.streamlit` folder.
3. Open Streamlit Community Cloud and create an app connected to the GitHub repository.
4. Set the branch to `main` and main file path to `app.py`.
5. Select Python 3.12.
6. In Streamlit Cloud → App settings → Secrets, configure:

```toml
GROQ_API_KEY = "your-real-groq-api-key"
GROQ_MODEL = "openai/gpt-oss-120b"
```

7. Save and deploy. Keep the real API key out of GitHub. Never upload company financial documents to the repository.

## Reconciliation rules preserved

- **Pass 1:** same signed amount, same non-empty reference, same date and same currency. Only a unique strict pair is automatically approved.
- **Pass 2:** same signed amount and date, same currency, but reference differs or is missing. Finance review required.
- **Pass 3:** same signed amount and currency, within the configured date tolerance (default three days). Finance review required.
- **Pass 4:** one-to-many or many-to-one combinations with an exact Decimal total, same currency and date tolerance. Finance review required.
- Each pass only processes transactions left unmatched by earlier passes. Ambiguous candidates are held for investigation.
- No transaction can be allocated to more than one active match group.
- Original transaction rows are preserved. Reviewer actions do not post journals or write-offs.

## Finance review

The Reconciliation section contains suggested matches, exception handling, manual match creation and review history. A reviewer can approve/reject a candidate, add comments, resolve/keep pending/escalate exceptions, and inspect transaction evidence. Approval validates non-empty sides, known matching currency and exact signed totals.

The transaction tables show status styling for matched, pending review, unmatched and duplicate entries.

## Excel workpaper

The existing Excel export is preserved. It includes the executive summary, matching-pass summary, match register and line details, all bank and ERP source transactions, review queue, exceptions, ambiguous candidates, unmatched lists, pending-approval lists, extraction audit, control checks and review log.

The workbook reflects the latest review decisions in the current session. Download it again after changing approvals or exception statuses.

## Tests

The included automated tests cover data cleaning, document extraction, reconciliation, exception handling and report generation. The current UI refresh was checked with Python compilation and the full included test suite.

For development testing in a Python environment with dependencies installed:

```bash
pytest -q
```

## Operating limitations

- Groq is required for document interpretation in this version. Configure the key and model in Streamlit Cloud secrets.
- File interpretation sends filenames, detected headers and representative transaction rows to Groq. Only upload data your organization authorizes for that processing.
- This MVP uses the active Streamlit session for uploaded data and reviewer history. It does not yet provide database persistence, named finance-team accounts, permanent audit logging or concurrent multi-user locking. Download the workpaper before the session ends.
- OCR and AI interpretation must be checked when a document is low quality or ambiguous.
- Fincept is a decision-support tool, not an accounting system of record. It does not create journal entries or approve write-offs.
