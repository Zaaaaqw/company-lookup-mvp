from datetime import date
from io import BytesIO
from pathlib import Path
from secrets import compare_digest
from urllib.parse import urlsplit

from flask import Blueprint, abort, current_app, jsonify, redirect, render_template, request, send_file, url_for

from .ai_client import AIClientError, public_error_message, test_connection
from .db import (
    add_company_contact,
    add_purchase_item,
    count_companies,
    delete_company_contact,
    delete_purchase_item,
    get_ai_analysis,
    get_ai_run,
    get_company,
    get_query,
    list_company_contacts,
    list_companies,
    list_latest_status_export,
    list_purchase_items,
    list_recent_companies,
    set_purchase_status,
    update_company_sales_profile,
)
from .exporter import build_latest_status_workbook, export_filename
from .secrets import delete_api_key, has_api_key, load_api_key, save_api_key
from . import sales


bp = Blueprint("web", __name__)
COMPANY_PAGE_SIZE = 20


@bp.before_app_request
def protect_local_requests():
    try:
        hostname = urlsplit(f"//{request.host}").hostname
    except ValueError:
        abort(403)
    if hostname not in {"127.0.0.1", "localhost", "::1"}:
        abort(403)
    if request.method != "POST":
        return None
    if request.headers.get("Sec-Fetch-Site", "").lower() == "cross-site":
        abort(403)
    origin = request.headers.get("Origin")
    if origin:
        parsed = urlsplit(origin)
        if (
            parsed.scheme.lower() != request.scheme.lower()
            or parsed.netloc.lower() != request.host.lower()
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
        ):
            abort(403)
    supplied_token = request.headers.get("X-CSRF-Token") or request.form.get("_csrf_token")
    expected_token = current_app.config["CSRF_TOKEN"]
    if not isinstance(supplied_token, str) or not compare_digest(
        supplied_token, expected_token
    ):
        abort(403)
    return None


def _service():
    return current_app.extensions["query_service"]


def _ai_service():
    return current_app.extensions["ai_analysis_service"]


@bp.get("/")
def index():
    return render_template("index.html", companies=list_recent_companies(), **sales.dashboard())


@bp.get("/companies")
def company_list():
    search = request.args.get("q", "").strip()
    stage = request.args.get("stage", "").strip()
    if stage and stage not in sales.STAGES:
        return render_template('sales_error.html', message='请选择有效跟进阶段'), 400
    total_count = count_companies(search, stage)
    page_count = max(1, (total_count + COMPANY_PAGE_SIZE - 1) // COMPANY_PAGE_SIZE)
    try:
        page = int(request.args.get("page", "1"))
    except ValueError:
        page = 1
    page = min(max(page, 1), page_count)
    companies = list_companies(
        search=search,
        limit=COMPANY_PAGE_SIZE,
        offset=(page - 1) * COMPANY_PAGE_SIZE,
        stage=stage,
    )
    for company in companies:
        analysis = get_ai_analysis(company["id"])
        company["recommendations"] = (
            analysis.get("result", {}).get("recommendations", []) if analysis else []
        )
    return render_template(
        "companies.html",
        companies=companies,
        page=page,
        page_count=page_count,
        search=search,
        total_count=total_count,
        stage=stage,
        stages=sales.STAGES,
    )


@bp.get("/companies/export.xlsx")
def export_company_status():
    search = request.args.get("q", "").strip()
    stage = request.args.get("stage", "").strip()
    if stage and stage not in sales.STAGES:
        return render_template("sales_error.html", message="请选择有效跟进阶段"), 400
    content = build_latest_status_workbook(list_latest_status_export(search, stage))
    return send_file(
        BytesIO(content),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=export_filename(date.today()),
        max_age=0,
    )


@bp.get("/settings")
def settings():
    configured = has_api_key(Path(current_app.config["DATA_DIR"]))
    return render_template(
        "settings.html", configured=configured, tested=request.args.get("tested") == "1"
    )


@bp.post("/settings/api-key")
def save_settings_api_key():
    data_dir = Path(current_app.config["DATA_DIR"])
    try:
        save_api_key(data_dir, request.form.get("api_key", ""))
    except ValueError as error:
        configured = has_api_key(data_dir)
        return render_template("settings.html", configured=configured, error=str(error)), 400
    return redirect(url_for("web.settings"))


@bp.post("/settings/api-key/delete")
def delete_settings_api_key():
    delete_api_key(Path(current_app.config["DATA_DIR"]))
    return redirect(url_for("web.settings"))


@bp.post("/settings/api-key/test")
def test_api_key():
    try:
        api_key = load_api_key(Path(current_app.config["DATA_DIR"]))
    except RuntimeError:
        return "DeepSeek API Key 读取失败，请删除后重新保存", 400
    if not api_key:
        return "请先保存 DeepSeek API Key", 400
    checker = current_app.config.get("AI_CONNECTION_CHECKER", test_connection)
    try:
        checker(api_key)
    except AIClientError as error:
        return public_error_message(error), 400
    return redirect(url_for("web.settings", tested="1"))


@bp.post("/api/queries")
def create_company_query():
    payload = request.get_json(silent=True) or {}
    query = str(payload.get("query", "")).strip()
    if not query:
        return jsonify(error="请输入公司名称", field="query"), 400
    query_id = _service().enqueue(query, force_refresh=bool(payload.get("force_refresh", False)))
    return jsonify(id=query_id, status="queued"), 202


@bp.get("/api/queries/<int:query_id>")
def query_status(query_id):
    job = get_query(query_id)
    if job is None:
        abort(404)
    public = {
        key: job[key]
        for key in ("id", "status", "candidates", "company_id", "error_code", "error_message")
    }
    return jsonify(public)


@bp.post("/api/queries/<int:query_id>/select")
def select_candidate(query_id):
    payload = request.get_json(silent=True) or {}
    candidate_index = payload.get("candidate_index")
    if isinstance(candidate_index, bool) or not isinstance(candidate_index, int):
        return jsonify(error="请选择有效企业", field="candidate_index"), 400
    try:
        _service().choose(query_id, candidate_index)
    except ValueError as error:
        return jsonify(error=str(error), field="candidate_index"), 400
    return jsonify(id=query_id, status="queued"), 202


@bp.post("/api/queries/<int:query_id>/retry")
def retry_query(query_id):
    try:
        _service().retry(query_id)
    except ValueError as error:
        return jsonify(error=str(error)), 404
    return jsonify(id=query_id, status="queued"), 202


@bp.post("/api/login")
def open_login():
    _service().open_login()
    return jsonify(status="login_opened"), 202


@bp.post("/api/companies/<int:company_id>/ai-analysis")
def create_ai_analysis(company_id):
    _company_or_404(company_id)
    run_id = _ai_service().enqueue(company_id)
    return jsonify(id=run_id, status="queued"), 202


@bp.get("/api/ai-analysis-runs/<int:run_id>")
def ai_analysis_status(run_id):
    run = get_ai_run(run_id)
    if run is None:
        abort(404)
    return jsonify(
        {key: run[key] for key in ("id", "company_id", "status", "error_message")}
    )


def _form_values(*names: str) -> dict[str, str]:
    return {name: request.form.get(name, "").strip() for name in names}


def _company_or_404(company_id: int) -> dict:
    company = get_company(company_id)
    if company is None:
        abort(404)
    return company


@bp.post("/companies/<int:company_id>/purchase-status")
def update_purchase_status(company_id):
    _company_or_404(company_id)
    try:
        set_purchase_status(company_id, _form_values("purchase_status")["purchase_status"])
    except ValueError as error:
        return str(error), 400
    return redirect(url_for("web.company_detail", company_id=company_id))


@bp.post("/companies/<int:company_id>/sales-profile")
def update_sales_profile(company_id):
    _company_or_404(company_id)
    values = _form_values("project_name", "customer_nature")
    try:
        update_company_sales_profile(
            company_id, values["project_name"], values["customer_nature"]
        )
    except ValueError as error:
        return str(error), 400
    return redirect(url_for("web.company_detail", company_id=company_id))


@bp.post("/companies/<int:company_id>/purchase-items")
def create_purchase_item(company_id):
    _company_or_404(company_id)
    item = _form_values("item_name", "model", "quantity", "amount", "purchased_at")
    if not item["item_name"]:
        return "采购明细名称不能为空", 400
    add_purchase_item(company_id, item)
    return redirect(url_for("web.company_detail", company_id=company_id))


@bp.post("/companies/<int:company_id>/purchase-items/<int:item_id>/delete")
def remove_purchase_item(company_id, item_id):
    _company_or_404(company_id)
    if not delete_purchase_item(company_id, item_id):
        abort(404)
    return redirect(url_for("web.company_detail", company_id=company_id))


@bp.post("/companies/<int:company_id>/contacts")
def create_company_contact(company_id):
    _company_or_404(company_id)
    contact = _form_values("name", "position", "contact", "needs")
    if not contact["name"]:
        return "联系人姓名不能为空", 400
    add_company_contact(company_id, contact)
    return redirect(url_for("web.company_detail", company_id=company_id))


@bp.post("/companies/<int:company_id>/contacts/<int:contact_id>/delete")
def remove_company_contact(company_id, contact_id):
    _company_or_404(company_id)
    if not delete_company_contact(company_id, contact_id):
        abort(404)
    return redirect(url_for("web.company_detail", company_id=company_id))


@bp.get("/companies/<int:company_id>")
def company_detail(company_id):
    company = _company_or_404(company_id)
    return render_template(
        "company.html",
        company=company,
        analysis=get_ai_analysis(company_id),
        purchase_items=list_purchase_items(company_id),
        contacts=list_company_contacts(company_id),
        **sales.company_sales(company_id),
    )
