# Zij Retail

Zij Retail is a Persian-language retail promotion and profit intelligence app. It analyzes sales data to help teams understand discount performance, identify potential profit leakage, and evaluate promotion scenarios. Its calculations account for inflation and support reports and data imports.

## Features

- Sales overview and promotion performance analysis
- Profit-leakage exploration with filters and event details
- Promotion simulator for evaluating discount scenarios
- Management reports and data export
- Sales data import, validation, and an included CSV template
- Inflation data and configurable promotion calendar
- Persian-language interface with Jalali date support

The project includes a mock-data generator. If `data/sales.csv` is missing when the app starts, it creates demo sales data locally.

## Quick start

Requires Python 3.11 or newer.

1. Clone the repository and enter the project directory:

   ```powershell
   git clone https://github.com/ahmadsotoude/Zij-Retail.git
   cd Zij-Retail
   ```

2. (Optional but recommended) Create and activate a virtual environment:

   ```powershell
   py -m venv .venv
   .venv\Scripts\Activate.ps1
   ```

   On macOS or Linux, activate it with:

   ```bash
   source .venv/bin/activate
   ```

3. Install dependencies and start the development server:

   ```powershell
   python -m pip install -r requirements.txt
   python -m uvicorn app.main:app --reload
   ```

4. Open [http://127.0.0.1:8000](http://127.0.0.1:8000). Interactive API documentation is available at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).

Stop the server with `Ctrl+C`.

## Data

- `data/sales_template.csv` shows the expected sales-file columns and format.
- `data/inflation.csv` contains the inflation series used by the app.
- `data/mock_promo_calendar.csv` contains the demo promotion calendar.
- `generate_mock_data.py` can generate a local demo dataset. For example:

  ```powershell
  python generate_mock_data.py --out data --days 365 --seed 42
  ```

Sales data, uploads, and backups are runtime/local files and are excluded from Git. By default, the app stores data in the repository's `data` directory. Set `REASON_DATA_DIR` to use a different data directory.

## Tech stack

- FastAPI and Uvicorn
- pandas and NumPy
- Static HTML, CSS, and JavaScript frontend
