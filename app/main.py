"""Zij Retail FastAPI application: calculation API, data management and exports."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Body, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import engine, reporting, store

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    store.ensure_data()
    yield


app = FastAPI(
    title="Zij Retail API",
    description="Inflation-native promotion and incremental-profit engine for Iranian retail (Zij Engineering Group)",
    version="0.3.0",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _json_safe(value):
    """Convert numpy scalars/arrays that leak out of pandas calculations."""
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        try:
            return value.item()
        except (ValueError, AttributeError):
            return value
    return value


def _safe_call(fn, *args, **kwargs):
    try:
        return _json_safe(fn(*args, **kwargs))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # pragma: no cover - surface a readable error
        raise HTTPException(status_code=500, detail=f"خطای پردازش: {exc}") from exc


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/favicon.svg", include_in_schema=False)
def favicon():
    return FileResponse(STATIC_DIR / "favicon.svg")


@app.get("/api/health")
def health():
    return {"status": "ok", "version": app.version, "data_version": store.data_version()[0][0]}


@app.get("/api/meta")
def meta(price_basis: str = "nominal", base_month: str | None = None):
    return _safe_call(engine.meta_payload, price_basis, base_month)


@app.get("/api/summary")
def summary():
    return _safe_call(store.data_summary)


@app.get("/api/overview")
def overview(
    price_basis: str = "nominal",
    base_month: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
):
    return _safe_call(engine.overview_payload, price_basis, base_month, date_from, date_to)


@app.get("/api/leaks")
def leaks(
    price_basis: str = "nominal",
    base_month: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    category: str | None = None,
    sku: str | None = None,
    cluster: str | None = None,
    discount_min: float | None = None,
    discount_max: float | None = None,
    status: str | None = None,
    search: str | None = None,
    event_type: str | None = None,
):
    return _safe_call(
        engine.leaks_payload,
        price_basis,
        base_month,
        date_from,
        date_to,
        category,
        sku,
        cluster,
        discount_min,
        discount_max,
        status,
        search,
        event_type,
    )


@app.get("/api/leaks/{event_id}")
def leak_detail(event_id: str, price_basis: str = "nominal", base_month: str | None = None):
    event = _safe_call(engine.get_event, event_id, price_basis, base_month)
    if not event:
        raise HTTPException(status_code=404, detail="تخفیف موردنظر یافت نشد. بازه یا فیلترها را تغییر دهید.")
    return event


@app.get("/api/simulator/defaults")
def simulator_defaults(sku: str = Query(..., min_length=1), cluster: str | None = None):
    return _safe_call(engine.simulator_defaults, sku, cluster)


def _hydrate_inputs(payload: dict) -> dict:
    if not payload.get("sku"):
        return payload
    needs = any(
        payload.get(field) in (None, "")
        for field in ("price", "unit_cost", "baseline_daily_units")
    )
    if not needs:
        return payload
    try:
        defaults = engine.simulator_defaults(str(payload["sku"]), payload.get("cluster"))
    except Exception:
        return payload
    merged = dict(defaults)
    merged.update({k: v for k, v in payload.items() if v not in (None, "")})
    return merged


@app.post("/api/simulate")
def simulate(payload: dict = Body(...)):
    payload = _hydrate_inputs(payload)
    result = _safe_call(engine.run_simulation, payload)
    sku = payload.get("sku")
    if sku:
        try:
            defaults = engine.simulator_defaults(str(sku), payload.get("cluster"))
            result["product"] = {
                "sku": defaults["sku"],
                "product_name": defaults["product_name"],
                "category": defaults["category"],
                "cluster": defaults["cluster"],
                "emoji": defaults.get("emoji"),
            }
        except Exception:
            result["product"] = {"sku": sku, "product_name": payload.get("product_name") or str(sku), "cluster": payload.get("cluster")}
    else:
        result["product"] = {
            "sku": payload.get("sku") or "",
            "product_name": payload.get("product_name") or "کالای انتخابی",
            "cluster": payload.get("cluster") or "",
            "emoji": payload.get("emoji"),
        }
    return result


@app.post("/api/simulate/export-pdf")
def simulate_export_pdf(payload: dict = Body(...)):
    payload = _hydrate_inputs(payload)
    result = _safe_call(engine.run_simulation, payload)
    product = {
        "sku": payload.get("sku") or "",
        "product_name": payload.get("product_name") or "کالای انتخابی",
        "cluster": payload.get("cluster") or "",
    }
    if payload.get("sku"):
        try:
            defaults = engine.simulator_defaults(str(payload["sku"]), payload.get("cluster"))
            product = {"sku": defaults["sku"], "product_name": defaults["product_name"], "cluster": defaults["cluster"]}
        except Exception:
            pass
    pdf_bytes = _safe_call(reporting.simulation_pdf, result, product)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="ZijRetail-Promotion-Simulation.pdf"'},
    )


@app.get("/api/scenarios")
def scenarios():
    return {"scenarios": store.list_scenarios()}


@app.post("/api/scenarios")
def save_scenario(payload: dict = Body(...)):
    inputs = _hydrate_inputs(payload.get("inputs") or payload)
    result = _safe_call(engine.run_simulation, inputs)
    defaults = None
    if inputs.get("sku"):
        try:
            defaults = engine.simulator_defaults(str(inputs["sku"]), inputs.get("cluster"))
        except Exception:
            defaults = None
    scenario = {
        "user": payload.get("user") or "کاربر تحلیلگر",
        "sale_mode": result.get("sale_mode", "discount"),
        "product": {
            "sku": (defaults or {}).get("sku", inputs.get("sku")),
            "product_name": (defaults or {}).get("product_name", inputs.get("product_name", "")),
            "cluster": (defaults or {}).get("cluster", inputs.get("cluster", "")),
            "emoji": (defaults or {}).get("emoji", inputs.get("emoji")),
        },
        "inputs": result["inputs"],
        "recommended_discount": result.get("recommended_discount", 0.0),
        "recommended_plan": result.get("recommended_plan"),
        "recommended": result["recommended"],
        "selected": result.get("selected"),
        "traditional": result["traditional"],
        "no_discount": result["no_discount"],
        "stock_alert": result["stock_alert"],
        "inflation_period_pct": result["inflation_period_pct"],
    }
    return store.save_scenario(scenario)


@app.delete("/api/scenarios/{scenario_id}")
def delete_scenario(scenario_id: str):
    if not store.delete_scenario(scenario_id):
        raise HTTPException(status_code=404, detail="سناریو یافت نشد.")
    return {"deleted": True}


@app.get("/api/report")
def report(
    price_basis: str = "nominal",
    base_month: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
):
    return _safe_call(engine.report_payload, price_basis, base_month, date_from, date_to)


@app.get("/api/report/export/pdf")
def report_pdf(
    price_basis: str = "nominal",
    base_month: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
):
    payload = _safe_call(engine.report_payload, price_basis, base_month, date_from, date_to)
    pdf_bytes = _safe_call(reporting.report_pdf, payload)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="ZijRetail-Executive-Impact-Report.pdf"'},
    )


@app.get("/api/report/export/excel")
def report_excel(
    price_basis: str = "nominal",
    base_month: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
):
    payload = _safe_call(engine.report_payload, price_basis, base_month, date_from, date_to)
    excel_bytes = _safe_call(reporting.report_excel, payload)
    return Response(
        content=excel_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="ZijRetail-Executive-Impact-Report.xlsx"'},
    )


@app.post("/api/data/validate")
async def validate_upload(file: UploadFile = File(...)):
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="فایل خالی است.")
    try:
        path = store.save_upload(content, file.filename or "upload.csv")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _safe_call(store.validate_file, path, file.filename or path.name)


@app.post("/api/data/import")
def import_upload(payload: dict = Body(...)):
    token = str(payload.get("token") or "").strip()
    if not token:
        raise HTTPException(status_code=400, detail="شناسه فایل بارگذاری‌شده ارسال نشده است.")
    result = _safe_call(store.import_uploaded, token, bool(payload.get("derive_inflation", True)))
    return result


@app.get("/api/data/preview")
def data_preview(limit: int = 50):
    df = _safe_call(store.read_sales)
    sample = df.sort_values("Date", ascending=False).head(max(1, min(200, limit)))
    from .jalali import format_jalali

    rows = []
    for _, row in sample.iterrows():
        rows.append({
            "date": row["Date"].date().isoformat(),
            "date_label": format_jalali(row["Date"]),
            "branch": str(row["Branch_ID"]),
            "branch_name": str(row.get("Branch_Name") or ""),
            "cluster": str(row.get("Branch_Cluster") or ""),
            "sku": str(row["SKU"]),
            "product": str(row.get("Product_Name") or ""),
            "emoji": engine.sku_emoji(row.get("Emoji"), row["Category"]),
            "category": str(row["Category"]),
            "quantity": int(row["Quantity"]),
            "selling_price": int(row["Selling_Price"]),
            "unit_cost": int(row["Unit_Cost"]),
            "discount": float(row["Discount"]),
            "payment_type": str(row.get("Payment_Type") or "cash"),
            "installment_months": int(row.get("Installment_Months") or 0),
            "inventory": int(row["Inventory"]),
            "stockout": int(row.get("Stockout_Flag") or 0),
        })
    return {"rows": rows, "count": len(rows)}


@app.get("/api/inflation")
def inflation():
    payload = _safe_call(engine.meta_payload)
    return payload["inflation"]


@app.post("/api/inflation")
def update_inflation(payload: dict = Body(...)):
    rows = payload.get("rows") or []
    frame = _safe_call(store.save_inflation, rows)
    return {
        "saved": len(frame),
        "rows": [
            {"month": str(r["Month"]), "label": str(r["Month_Label"]), "rate": float(r["Monthly_Inflation_Rate"]), "index": float(r["Index"])}
            for _, r in frame.iterrows()
        ],
    }


@app.post("/api/inflation/upload")
async def upload_inflation(file: UploadFile = File(...)):
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="فایل خالی است.")
    try:
        path = store.save_upload(content, file.filename or "inflation.csv")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    result = _safe_call(store.import_inflation_file, path)
    path.unlink(missing_ok=True)
    return result


@app.post("/api/data/reset")
def reset_data():
    result = _safe_call(store.reset_demo_data)
    return {"message": "داده آزمایشی بازتولید شد.", **result}


@app.get("/api/data/template")
def download_template():
    store.ensure_data()
    path = store.DATA_DIR / "sales_template.csv"
    if not path.exists():
        raise HTTPException(status_code=404, detail="قالب داده در دسترس نیست.")
    return FileResponse(path, media_type="text/csv", filename="ZijRetail-sales-template.csv")


@app.get("/api/data/promo-calendar")
def download_promo_calendar():
    store.ensure_data()
    path = store.DATA_DIR / "mock_promo_calendar.csv"
    if not path.exists():
        raise HTTPException(status_code=404, detail="تقویم پروموشن آزمایشی در دسترس نیست.")
    return FileResponse(path, media_type="text/csv", filename="ZijRetail-mock-promo-calendar.csv")


@app.exception_handler(404)
async def not_found(_request, exc):
    return JSONResponse(status_code=404, content={"detail": getattr(exc, "detail", "مسیر یافت نشد.")})
