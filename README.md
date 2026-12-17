# LedgerMatch — AI-assisted Bank Reconciliation

A Streamlit Community Cloud application designed around one simple workflow:

1. Upload a bank statement (PDF, Excel or CSV).
2. Upload the ERP/general-ledger file (PDF, Excel or CSV).
3. Click **Analyze & reconcile**.
4. Review suggested matches and exceptions as a finance user.
5. Download a detailed Excel workpaper containing all source rows, match evidence, reviewer decisions and control checks.

There is no user-facing column mapping page, worksheet picker or reconciliation settings form. Groq interprets unfamiliar source layouts and accounting conventions. Python parses financial values, uses `Decimal` for matching arithmetic and validates every approved match group. AI suggestions are never automatically approved.

## Technology

- Streamlit Community Cloud
- Groq Python SDK (AI document interpretation)
- Pandas / OpenPyXL
- PyMuPDF / pdfplumber / Tesseract OCR
- RapidFuzz

## GitHub project structure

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

1. Upload the **contents** of this folder to the GitHub repository root. `app.py` must be directly in the repository root.
2. Open Streamlit Community Cloud and create an app from that repository.
3. Set the main file path to `app.py` and select Python 3.12.
4. In App settings → Secrets, add:

```toml
GROQ_API_KEY = "your-real-groq-api-key"
GROQ_MODEL = "openai/gpt-oss-120b"
```

5. Save and deploy. Keep real keys out of GitHub. Do not upload actual financial files to the repository.

## Finance review workflow

- Candidate matches remain **Pending review** until a reviewer approves or rejects them.
- A reviewer can record comments against match candidates and exceptions.
- Unallocated bank and ledger transactions can be grouped into a manual candidate when currencies and signed totals agree exactly. The manual candidate still requires approval.
- An exception can be marked Pending, Resolved or Escalated. Marking it resolved is a review status only; the app does not post a journal or write-off.
- Every review action is recorded in the session review history and exported to Excel.

## Excel finance workpaper

The export contains:

1. Executive Summary
2. Match Register
3. Match Line Details
4. Bank Transactions
5. ERP Transactions
6. Review Queue
7. Exceptions
8. Unmatched Bank
9. Unmatched ERP
10. Pending Bank Approval
11. Pending ERP Approval
12. Extraction Audit
13. Control Checks
14. Review Log

The report preserves all extracted transaction rows and source-row references. Excel numeric amount columns are accompanied by exact decimal text fields. Suggested matches are distinguished from approved matches. No balancing journal or write-off is invented.

## Important operating limitations

- Groq is required for document interpretation in this version. The app stops with a clear error rather than silently replacing an unavailable AI call with basic header guessing.
- Only file names, detected headers and up to eight representative rows are sent to Groq for structure interpretation. The entire upload is not sent for this mapping call. Do not upload documents you are not authorized to share with the configured AI provider.
- This MVP uses the active Streamlit session for transaction data and review history. It has no database, user authentication, permanent audit trail or concurrent multi-user locking. Download the Excel workpaper before the session ends.
- OCR and AI interpretation must still be checked where source documents are low quality or ambiguous.
- Confidence scores are ranking/evidence scores, not statistically calibrated match probabilities.
- This is decision support, not an accounting system of record. It does not create journal entries or approve write-offs.

## Tests

Run the included tests in a Python environment with dependencies installed:

```bash
pytest -q
```
