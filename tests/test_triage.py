"""Tests for the document triage project. No Camunda or Ollama needed to run them."""
import asyncio
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from worker import classifier
from worker.classifier import classify_with_rules, parse_llm_output

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "sample_docs"
BPMN = ROOT / "bpmn" / "document-triage.bpmn"
FORM = ROOT / "bpmn" / "review-classification.form"

# XML namespaces used inside the .bpmn file
NS = {"bpmn": "http://www.omg.org/spec/BPMN/20100524/MODEL",
      "zeebe": "http://camunda.org/schema/zeebe/1.0"}


def read(name: str) -> str:
    return (DOCS / name).read_text(encoding="utf-8")


# ---------------------------------------------------------------- 1. Rules
def test_invoice_is_confident():
    result = classify_with_rules(read("invoice_de.txt"))
    assert result["category"] == "invoice"
    assert result["confidence"] >= 0.7          # goes through automatically


def test_complaint_is_confident():
    result = classify_with_rules(read("complaint_en.txt"))
    assert result["category"] == "complaint"
    assert result["confidence"] >= 0.7


def test_meeting_note_is_other_and_needs_review():
    result = classify_with_rules(read("meeting_note.txt"))
    assert result["category"] == "other"
    assert result["confidence"] < 0.7           # a human must check it


def test_ambiguous_document_needs_review():
    result = classify_with_rules(read("ambiguous.txt"))
    assert result["confidence"] < 0.7           # tie -> unsure -> human review


# ---------------------------------------------------------------- 2. LLM checking
def test_valid_llm_answer_is_accepted():
    raw = json.dumps({"category": "Invoice", "confidence": 0.9,
                      "sender": "ACME", "amount": 10, "summary": "a bill"})
    result = parse_llm_output(raw)
    assert result["category"] == "invoice"      # lower-cased
    assert result["classifiedBy"].startswith("llm:")


def test_confidence_is_clamped_to_0_1():
    raw = json.dumps({"category": "other", "confidence": 1.7, "summary": "x"})
    assert parse_llm_output(raw)["confidence"] == 1.0


def test_unknown_category_is_rejected():
    raw = json.dumps({"category": "spam", "confidence": 0.9, "summary": "x"})
    with pytest.raises(ValueError):
        parse_llm_output(raw)


# ---------------------------------------------------------------- 3. Fallback
def test_falls_back_to_rules_when_ollama_is_down(monkeypatch):
    monkeypatch.setattr(classifier, "USE_LLM", True)
    monkeypatch.setattr(classifier, "OLLAMA_URL", "http://127.0.0.1:9")  # nothing runs there
    result = classifier.classify("Rechnung, Betrag 10 Euro, IBAN DE00")
    assert result["classifiedBy"] == "rules"
    assert "llmError" in result


def test_falls_back_to_rules_when_llm_returns_garbage(monkeypatch):
    monkeypatch.setattr(classifier, "USE_LLM", True)
    monkeypatch.setattr(classifier, "call_ollama", lambda text: "this is not json")
    result = classifier.classify("refund please, it arrived broken")
    assert result["category"] == "complaint"
    assert result["classifiedBy"] == "rules"


# ---------------------------------------------------------------- 4. Contracts
def bpmn_root():
    return ET.parse(BPMN).getroot()


def test_every_service_task_has_a_worker():
    from worker.main import build_worker

    async def make():                      # pyzeebe wants an event loop
        return build_worker()

    worker = asyncio.run(make())
    registered = {task.type for task in worker.tasks}
    in_bpmn = {td.get("type") for td in bpmn_root().iterfind(".//zeebe:taskDefinition", NS)}
    assert in_bpmn == registered


def test_user_task_points_to_the_real_form():
    form_id_in_bpmn = bpmn_root().find(".//zeebe:formDefinition", NS).get("formId")
    form_id_in_file = json.loads(FORM.read_text(encoding="utf-8"))["id"]
    assert form_id_in_bpmn == form_id_in_file


def test_form_dropdown_matches_gateway_conditions():
    form = json.loads(FORM.read_text(encoding="utf-8"))
    select = next(c for c in form["components"] if c.get("key") == "category")
    values = {option["value"] for option in select["values"]}
    assert values == set(classifier.CATEGORIES)          # invoice, complaint, other

    conditions = " ".join(c.text for c in bpmn_root().iterfind(".//bpmn:conditionExpression", NS))
    assert '"invoice"' in conditions and '"complaint"' in conditions