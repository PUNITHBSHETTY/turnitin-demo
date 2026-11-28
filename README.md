# ReportScope — Turnitin AI Report Demonstration Website

A clean, stateless Flask web application built with **PyMuPDF** that demonstrates how a masked asterisk (`*` or `*%`) AI writing percentage in a text-based PDF report can be visually replaced with a user-selected value between `0%` and `19%`.

> **Demonstration Disclaimer:** This project is strictly an educational demonstration of PDF visual mutability. A generated percentage is **not** Turnitin's actual hidden score. Every generated PDF includes a visible `SIMULATED RESULT — NOT AN AUTHENTIC TURNITIN SCORE` label.

---

## Core Features

- **Drag-and-Drop PDF Upload:** Validates `.pdf` extension, `%PDF-` file header, and 10 MB size limit on both client and server.
- **Targeted Field Detection:** Uses PyMuPDF span/layout analysis to locate the Turnitin AI percentage asterisk field while ignoring unrelated asterisks in footnotes or essay prose.
- **Layout-Preserving Replacement:** Preserves original typography weight, font size, alignment, colors, and page structure as closely as possible.
- **Safety First:** Rejects scanned/image-only PDFs, corrupted files, non-report PDFs, or ambiguous layouts with clear error messages instead of producing an incorrectly altered document.
- **Zero Permanent Storage:** All inspection and PDF generation happen strictly in memory (`io.BytesIO`). Nothing is saved to a database or persistent disk.
- **Free-Tier Ready (₹0):** Configured for Render's Free Web Service with Gunicorn and no external databases or paid APIs.

---

## Project Structure

```text
turnitin-demo/
├── app.py
├── requirements.txt
├── Procfile
├── templates/
│   └── index.html
├── static/
│   ├── css/
│   │   └── style.css
│   └── js/
│       └── script.js
└── README.md
```

---

## Local Setup & Testing

### Prerequisites

- Python **3.11+**

### 1. Create a virtual environment and install dependencies

**Windows (PowerShell):**

```powershell
cd turnitin-demo
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**macOS / Linux:**

```bash
cd turnitin-demo
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Run the application locally

```bash
python app.py
```

Open your browser at `http://localhost:5000`.

You can download a synthetic test report directly from the upload section (`Download sample *% PDF`) to test detection, percentage selection (`0%`–`19%`), and PDF generation.

---

## Push to GitHub

1. Create a new repository on GitHub (for example, `turnitin-ai-report-demo`).
2. From inside the `turnitin-demo` directory, initialize and push:

```bash
git init
git add .
git commit -m "Initial commit: Turnitin AI report demonstration website"
git branch -M main
git remote add origin https://github.com/<your-username>/turnitin-ai-report-demo.git
git push -u origin main
```

---

## Free (₹0) Deployment on Render

Render offers a **Free Web Service** tier with no credit card required for basic web services and zero database dependencies.

1. Log in to [Render](https://render.com) and connect your GitHub account.
2. Click **New +** → **Web Service**.
3. Select your `turnitin-ai-report-demo` repository.
4. Configure the service settings:
   - **Runtime:** `Python 3`
   - **Build Command:**
     ```bash
     pip install -r requirements.txt
     ```
   - **Start Command** (also defined in `Procfile`):
     ```bash
     gunicorn app:app --bind 0.0.0.0:$PORT --workers 2 --threads 4 --timeout 60
     ```
   - **Instance Type:** `Free` (`$0 / month`)
5. *(Optional)* Under **Environment Variables**, add:
   - `PYTHON_VERSION` = `3.11.11`
6. Click **Create Web Service**.

Render will build the app and expose it on a public `https://<your-service>.onrender.com` URL. Health checks can target `/health`.

> **Note on Render Free Tier:** Free instances spin down after 15 minutes of inactivity and take ~30–50 seconds to wake on the first request. All PDF processing runs in memory and requires no persistent disk.
