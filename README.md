# AI Document Triage with Camunda 8

An LLM step inside a real business process. Incoming documents (invoices, complaints, anything else) are classified by a local LLM, unsure cases go to a human reviewer, and every document is routed to the right downstream system. Camunda 8 orchestrates the whole flow.

![BPMN process](docs/process.png)

## How it works

1. **Classify (service task → Python worker).** A local LLM (`qwen2.5:7b` via Ollama) returns the category (`invoice` / `complaint` / `other`), a confidence score, the sender, the amount and a one-line summary. The output is forced into a JSON schema and validated before anyone trusts it.
2. **Confident? (gateway).** If `confidence >= 0.7`, the document continues automatically. Otherwise it goes to a person.
3. **Review classification (user task + Camunda Form).** The reviewer sees the document text and the suggestion in Tasklist and picks the correct category from a dropdown.
4. **Which category? (gateway).** The document is routed to *Post invoice to ERP*, *Create support ticket* or *Archive*. All three are mocks that return an ID.

If Ollama is down, times out or returns invalid output, the worker falls back to a keyword classifier (English and German) and records `llmError`. The process keeps running.

## Results from a real run

| Document | Classified as | Path |
|---|---|---|
| German invoice (Müller Bürobedarf GmbH) | invoice, 0.98, amount 1284.5 extracted | → ERP booking |
| English complaint (broken monitor) | complaint, 0.95 | → support ticket |
| Meeting reminder | other, 0.95 | → archive |
| Ambiguous ("your invoice is wrong and the goods are damaged") | complaint, 0.95 | → support ticket |

![Operate overview](docs/operate-overview.png)

**Finding: LLM self-reported confidence is not calibrated.** The model gave the ambiguous document the same 0.95 as the obvious ones, so with the LLM the human-review path never triggered. I tested that path with the rule-based classifier instead (`USE_LLM=0`): ambiguous cases get 0.4 and wait in Tasklist.

![Tasklist review form](docs/tasklist-review.png)

In production, I would calibrate the threshold on labelled examples, or compute confidence from self-consistency (several samples) or token probabilities, rather than asking the model how sure it is.

## Tech

Camunda 8.10 (Camunda 8 Run: Zeebe, Operate, Tasklist) · BPMN · Camunda Forms · FEEL · Python · pyzeebe · Ollama (`qwen2.5:7b`) · pytest

## Run it locally

**Prerequisites:** Java 21+, Python 3.10+, [Camunda 8 Run](https://camunda.com/download/self-managed), [Ollama](https://ollama.com) (optional).

```bash
# 1. Start Camunda 8 Run (in its folder)
./start.sh                                  # Operate: http://localhost:8080/operate (demo/demo)

# 2. Start the LLM (optional; without it the rules are used)
ollama pull qwen2.5:7b
ollama serve

# 3. Install
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 4. Start the worker (keep it running)
python3 -m worker.main                      # rules only: USE_LLM=0 python3 -m worker.main

# 5. Deploy the BPMN + form and start one instance per sample document
python3 -m scripts.deploy_and_start
```

Then watch the instances in **Operate** and complete review tasks in **Tasklist** (http://localhost:8080/tasklist).

Configuration via environment variables: `OLLAMA_MODEL`, `OLLAMA_URL`, `USE_LLM`, `ZEEBE_ADDRESS`.

## Tests

```bash
python3 -m pytest -v        # 12 tests, no Camunda or Ollama needed
```

- **Rules:** each sample document is classified correctly, and unsure ones fall below the review threshold.
- **LLM validation:** unknown categories are rejected and confidence is clamped to 0–1.
- **Fallback:** Ollama down or returning garbage → rules take over.
- **Contracts:** every job type in the BPMN has a registered worker, the user task's form ID matches the form file, and the form's dropdown values match the gateway conditions.

## Project layout

```
bpmn/document-triage.bpmn          process model (Camunda 8)
bpmn/review-classification.form    review form (Camunda Forms)
worker/classifier.py               LLM + rule-based classification (no Camunda code)
worker/main.py                     pyzeebe job worker, one function per job type
scripts/deploy_and_start.py        deploy resources and start instances
sample_docs/                       4 test documents (DE/EN)
tests/test_triage.py               pytest suite
docs/                              screenshots
```

## Next steps

- Replace a mock with a real REST call (e.g. create a GitHub issue for complaints).
- Model the routing rules as a DMN decision table.
- Add a timer boundary event that escalates reviews not done within 2 days.
- Better confidence: self-consistency over several LLM samples.
