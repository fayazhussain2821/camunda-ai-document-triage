import json
import os
import urllib.error
import urllib.request

CATEGORIES = ("invoice", "complaint", "other")

# Settings - can be changed from the terminal without touching code
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:7b")
USE_LLM = os.getenv("USE_LLM", "1") == "1"

PROMPT = """You classify business documents for an automated workflow.
Categories:
- invoice: a bill asking for payment (amount, due date, IBAN, invoice number)
- complaint: a customer is unhappy, reports a problem or asks for a refund
- other: anything else
Return JSON with: category, confidence (0 to 1), sender, amount, summary.

Document:
\"\"\"{text}\"\"\"
"""

# Forces the model to answer in exactly this JSON shape
OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "category": {"type": "string", "enum": list(CATEGORIES)},
        "confidence": {"type": "number"},
        "sender": {"type": ["string", "null"]},
        "amount": {"type": ["number", "null"]},
        "summary": {"type": "string"},
    },
    "required": ["category", "confidence", "summary"],
}

# Words that hint at each category (English + German)
KEYWORDS = {
    "invoice": ["invoice", "rechnung", "amount due", "iban", "zahlbar",
                "payment due", "betrag", "rechnungsnummer"],
    "complaint": ["complaint", "beschwerde", "refund", "erstattung", "broken",
                  "defekt", "not working", "disappointed", "damaged"],
}


def classify_with_rules(text: str) -> dict:
    lower = text.lower()

    # Count how many keywords of each category appear in the text
    hits = {}
    for category, words in KEYWORDS.items():
        hits[category] = sum(word in lower for word in words)

    best = max(hits, key=hits.get)          # category with the most hits

    if hits[best] == 0:                     # no keyword at all
        category, confidence = "other", 0.5
    elif list(hits.values()).count(hits[best]) > 1:   # a tie -> unsure
        category, confidence = best, 0.4
    else:                                   # more hits -> more confident
        category = best
        confidence = min(0.9, 0.5 + 0.15 * hits[best])

    return {
        "category": category,
        "confidence": round(confidence, 2),
        "classifiedBy": "rules",
    }



def call_ollama(text: str) -> str:
    """Send the document to the local LLM and return its raw JSON answer."""
    body = json.dumps({
        "model": OLLAMA_MODEL,
        "messages": [{"role": "user", "content": PROMPT.format(text=text[:6000])}],
        "format": OUTPUT_SCHEMA,
        "stream": False,
        "options": {"temperature": 0},
    }).encode()
    request = urllib.request.Request(
        f"{OLLAMA_URL}/api/chat", data=body,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read())["message"]["content"]


def parse_llm_output(raw: str) -> dict:
    """Never trust the LLM blindly - check its answer."""
    data = json.loads(raw)
    category = str(data.get("category", "")).lower()
    if category not in CATEGORIES:
        raise ValueError(f"LLM returned unknown category: {category}")
    confidence = max(0.0, min(1.0, float(data.get("confidence", 0))))  # keep in 0..1
    return {
        "category": category,
        "confidence": round(confidence, 2),
        "sender": data.get("sender"),
        "amount": data.get("amount"),
        "summary": str(data.get("summary", ""))[:300],
        "classifiedBy": f"llm:{OLLAMA_MODEL}",
    }


def classify(text: str) -> dict:
    """Main entry point: try the LLM, fall back to rules if anything goes wrong."""
    if USE_LLM:
        try:
            return parse_llm_output(call_ollama(text))
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as error:
            result = classify_with_rules(text)
            result["llmError"] = type(error).__name__   # record WHY we fell back
            return result
    return classify_with_rules(text)