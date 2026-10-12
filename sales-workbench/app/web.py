from flask import Blueprint, abort, current_app, jsonify, render_template, request

from .db import get_company, get_query, list_recent_companies


bp = Blueprint("web", __name__)


def _service():
    return current_app.extensions["query_service"]


@bp.get("/")
def index():
    return render_template("index.html", companies=list_recent_companies())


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


@bp.get("/companies/<int:company_id>")
def company_detail(company_id):
    company = get_company(company_id)
    if company is None:
        abort(404)
    return render_template("company.html", company=company)
