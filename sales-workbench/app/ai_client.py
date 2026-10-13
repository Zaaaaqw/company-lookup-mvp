import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


ENDPOINT = "https://api.deepseek.com/chat/completions"
MODEL = "deepseek-flash"
TIMEOUT_SECONDS = 60
ALLOWED_COMPANY_FIELDS = ("name", "industry", "business_scope", "company_size")
RESULT_TYPES = {
    "business_summary": str,
    "potential_needs": list,
    "recommendations": list,
    "sales_questions": list,
    "disclaimer": str,
}
SYSTEM_PROMPT = """你是企业销售分析助手。推荐产品只能使用用户所提供目录中的精确产品名称。
请仅返回 JSON 对象，且对象必须正好包含 business_summary（字符串）、potential_needs（字符串数组）、
recommendations（对象数组）、sales_questions（字符串数组）和 disclaimer（字符串）五个字段。"""


class AIClientError(Exception):
    pass


def build_request(company: dict, catalog: list[dict]) -> dict:
    safe_company = {key: company.get(key, "") for key in ALLOWED_COMPANY_FIELDS}
    return {
        "model": MODEL,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": json.dumps(
                    {"company": safe_company, "catalog": catalog}, ensure_ascii=False
                ),
            },
        ],
    }


def _send(api_key: str, payload: dict) -> dict:
    if not isinstance(api_key, str) or not api_key.strip():
        raise AIClientError("DeepSeek API Key 无效")
    request = Request(
        ENDPOINT,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            response_body = response.read()
    except HTTPError as error:
        if error.code in {401, 403}:
            raise AIClientError("DeepSeek API Key 无效") from None
        if error.code == 429:
            raise AIClientError("DeepSeek 请求过于频繁，请稍后重试") from None
        raise AIClientError("DeepSeek 服务请求失败，请稍后重试") from None
    except (URLError, TimeoutError, OSError, ValueError):
        raise AIClientError("DeepSeek 服务请求失败，请稍后重试") from None

    try:
        envelope = json.loads(response_body.decode("utf-8"))
        content = envelope["choices"][0]["message"]["content"]
        result = json.loads(content)
    except (UnicodeDecodeError, json.JSONDecodeError, KeyError, IndexError, TypeError):
        raise AIClientError("DeepSeek 返回数据格式无效") from None
    if not isinstance(result, dict):
        raise AIClientError("DeepSeek 返回数据格式无效")
    return result


def _validated_analysis(result: dict, catalog: list[dict]) -> dict:
    if set(result) != set(RESULT_TYPES) or any(
        not isinstance(result[field], expected_type)
        for field, expected_type in RESULT_TYPES.items()
    ):
        raise AIClientError("DeepSeek 返回数据格式无效")
    if any(not isinstance(item, str) for item in result["potential_needs"]):
        raise AIClientError("DeepSeek 返回数据格式无效")
    if any(not isinstance(item, str) for item in result["sales_questions"]):
        raise AIClientError("DeepSeek 返回数据格式无效")

    products_by_name = {
        product["name"]: product
        for product in catalog
        if isinstance(product, dict) and isinstance(product.get("name"), str)
    }
    recommendations = []
    for recommendation in result["recommendations"]:
        if not isinstance(recommendation, dict):
            continue
        name = recommendation.get("name")
        if not isinstance(name, str):
            continue
        official = products_by_name.get(name)
        if official is None:
            continue
        sanitized = dict(recommendation)
        sanitized["category"] = official["category"]
        sanitized["source_url"] = official["source_url"]
        recommendations.append(sanitized)
        if len(recommendations) == 5:
            break

    return {**result, "recommendations": recommendations}


def analyze_company(api_key: str, company: dict, catalog: list[dict]) -> dict:
    return _validated_analysis(_send(api_key, build_request(company, catalog)), catalog)


def test_connection(api_key: str) -> None:
    payload = {
        "model": MODEL,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "仅返回 JSON 对象。"},
            {"role": "user", "content": "返回空 JSON 对象。"},
        ],
    }
    _send(api_key, payload)
