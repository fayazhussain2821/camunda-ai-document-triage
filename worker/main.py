"""Camunda job worker.

Camunda does not run our Python code. Each service task in the BPMN has a
job type. This worker listens for those job types, does the work, and sends
the result back to Camunda as process variables.
"""
import asyncio
import logging
import os
import uuid
from datetime import datetime, timezone

from pyzeebe import ZeebeWorker, create_insecure_channel

from worker.classifier import classify

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("triage-worker")

ZEEBE_ADDRESS = os.getenv("ZEEBE_ADDRESS", "localhost:26500")   # c8run's engine port


def build_worker() -> ZeebeWorker:
    channel = create_insecure_channel(grpc_address=ZEEBE_ADDRESS)
    worker = ZeebeWorker(channel)

    # task_type MUST match the "Job type" you typed in Modeler
    @worker.task(task_type="classify-document", timeout_ms=120_000)
    async def classify_document(documentText: str, documentName: str = "unnamed") -> dict:
        # classify() is slow (LLM call), so run it in a thread
        result = await asyncio.to_thread(classify, documentText)
        log.info("classified %s -> %s (%.2f, %s)", documentName,
                 result["category"], result["confidence"], result["classifiedBy"])
        return result          # every key becomes a process variable

    @worker.task(task_type="post-invoice")
    async def post_invoice(documentName: str = "unnamed", amount: float = None,
                           sender: str = None) -> dict:
        booking_id = f"ERP-{uuid.uuid4().hex[:8].upper()}"     # fake ERP booking
        log.info("posted invoice %s (sender=%s, amount=%s) as %s",
                 documentName, sender, amount, booking_id)
        return {"erpBookingId": booking_id}

    @worker.task(task_type="create-ticket")
    async def create_ticket(documentName: str = "unnamed", summary: str = "") -> dict:
        ticket_id = f"TICKET-{uuid.uuid4().hex[:6].upper()}"
        log.info("created ticket %s for %s: %s", ticket_id, documentName, summary)
        return {"ticketId": ticket_id}

    @worker.task(task_type="archive-document")
    async def archive_document(documentName: str = "unnamed") -> dict:
        timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        log.info("archived %s at %s", documentName, timestamp)
        return {"archivedAt": timestamp}

    return worker


async def main() -> None:
    worker = build_worker()
    log.info("worker connected to %s, waiting for jobs...", ZEEBE_ADDRESS)
    await worker.work()        # runs forever, polling Camunda for jobs


if __name__ == "__main__":
    asyncio.run(main())