import os
from collections import Counter

from .config import ENVIRONMENTS
from .errors import InbentaAPIError
from .inbenta import fetch_events, get_access_token


QA_KEYS = {"GENERATIVE_AI_ANSWER", "INVALID_GENERATIVE_AI_ANSWER"}
PRODUCTS = (
    "Triumeq PD",
    "Tivicay PD",
    "Apretude",
    "Cabenuva",
    "Dovato",
    "Tivicay",
    "Juluca",
    "Rukobia",
    "Triumeq",
    "Vocabria",
)
TOPIC_KEYWORDS = {
    "Pregnancy": (
        "pregnancy",
        "pregnant",
        "conception",
        "fetal",
        "foetal",
        "unborn",
        "birth defect",
        "neural tube",
    ),
    "Storage & Stability": (
        "storage",
        "store",
        "stored",
        "stability",
        "temperature",
        "refrigerator",
        "refrigerated",
        "fridge",
        "freeze",
        "frozen",
        "excursion",
        "room temperature",
        "expiration",
        "expiry",
        "shelf life",
        "repackaging",
    ),
    "Drug Interactions": (
        "interaction",
        "interactions",
        "interact",
        "concomitant",
        "other medications",
        "other medicines",
    ),
    "Contraindications": (
        "contraindication",
        "contraindications",
        "contraindicated",
    ),
    "Dosing & Administration": (
        "dose",
        "dosage",
        "dosing",
        "administer",
        "administration",
        "injection",
        "missed dose",
        "missed injection",
        "tablet",
        "tablets",
    ),
    "Safety & Adverse Events": (
        "safe",
        "safety",
        "side effect",
        "side effects",
        "adverse",
        "adverse event",
        "reaction",
        "reactions",
        "risk",
    ),
    "Efficacy & Protection": (
        "effective",
        "effectiveness",
        "efficacy",
        "protection",
        "protect",
        "viral suppression",
        "viral load",
        "time to protection",
    ),
}


def detect_product(question):
    normalized_question = str(question or "").casefold()
    for product in sorted(PRODUCTS, key=len, reverse=True):
        if product.casefold() in normalized_question:
            return product
    return "Other"


def detect_topic(question):
    normalized_question = str(question or "").casefold()
    for topic, keywords in TOPIC_KEYWORDS.items():
        if any(keyword in normalized_question for keyword in keywords):
            return topic
    return "Other"


def group_qa_records(records):
    sessions = {}
    seen = set()

    for record in records:
        if not isinstance(record, dict) or record.get("key") not in QA_KEYS:
            continue

        session_id = record.get("session_id")
        log_id = record.get("log_id")
        if session_id is None or str(session_id) == "":
            raise InbentaAPIError("A GenAI Q&A record is missing session_id.")
        if log_id is None or str(log_id) == "":
            raise InbentaAPIError("A GenAI Q&A record is missing log_id.")

        session_id = str(session_id)
        log_id = str(log_id)
        key = record["key"]
        dedupe_key = (session_id, log_id, key)
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)

        env = str(record.get("env") or "")
        question = str(record.get("user_question") or "")
        query = {
            "log_id": log_id,
            "key": key,
            "question": question,
            "answer": str(record.get("value") or ""),
            "env": env,
            "date": str(record.get("date") or ""),
            "product": detect_product(question),
            "topic": detect_topic(question),
        }
        session = sessions.setdefault(
            session_id,
            {"session_id": session_id, "envs": set(), "queries": []},
        )
        if env:
            session["envs"].add(env)
        session["queries"].append(query)

    result = []
    for session in sessions.values():
        session["queries"].sort(key=lambda query: query["date"])
        envs = sorted(session.pop("envs"))
        session["env"] = envs[0] if len(envs) == 1 else ("mixed" if envs else "")
        session["latest_date"] = max(
            (query["date"] for query in session["queries"]), default=""
        )
        result.append(session)

    result.sort(key=lambda session: session["latest_date"], reverse=True)
    return result


def build_dashboard_data(environment, request_json=None):
    if environment in (
        "all",
        ",".join(ENVIRONMENTS),
        ",".join(reversed(ENVIRONMENTS)),
    ):
        environments = ENVIRONMENTS
        selected_environment = "all"
    elif environment in ENVIRONMENTS:
        environments = (environment,)
        selected_environment = environment
    else:
        raise ValueError("env must be production, development, or both")

    api_key = os.environ.get("INBENTA_API_KEY")
    signature_key = (
        os.environ.get("INBENTA_API_SIGNATURE_KEY")
        or os.environ.get("INBENTA_SIGNATURE")
    )
    if not signature_key:
        raise InbentaAPIError(
            "Set INBENTA_SIGNATURE or INBENTA_API_SIGNATURE_KEY in the .env file."
        )

    token = get_access_token(request_json)
    events = fetch_events(environments, token, api_key, signature_key, request_json)
    sessions = group_qa_records(events)
    queries = [
        query
        for session in sessions
        for query in session["queries"]
    ]
    product_counts = dict(
        Counter(query["product"] for query in queries).most_common()
    )
    topic_counts = dict(
        Counter(query["topic"] for query in queries).most_common()
    )
    return {
        "environment": selected_environment,
        "sessions": sessions,
        "total_sessions": len(sessions),
        "total_queries": len(queries),
        "product_counts": product_counts,
        "topic_counts": topic_counts,
    }
