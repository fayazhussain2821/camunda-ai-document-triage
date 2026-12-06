"""Deploy the diagram + form to Camunda, then start one process per sample document."""
import asyncio
import os
from pathlib import Path

from pyzeebe import ZeebeClient, create_insecure_channel

ROOT = Path(__file__).resolve().parent.parent
PROCESS_ID = "ai-document-triage"          # must match the process ID in Modeler


async def main() -> None:
    channel = create_insecure_channel(grpc_address=os.getenv("ZEEBE_ADDRESS", "localhost:26500"))
    client = ZeebeClient(channel)

    # 1. Deploy every .bpmn and .form file in the bpmn/ folder (diagram + review form)
    resources = sorted((ROOT / "bpmn").glob("*.bpmn")) + sorted((ROOT / "bpmn").glob("*.form"))
    await client.deploy_resource(*[str(r) for r in resources])
    print("deployed:", [r.name for r in resources])

    # 2. Start one process instance per sample document
    for doc in sorted((ROOT / "sample_docs").glob("*.txt")):
        response = await client.run_process(
            PROCESS_ID,
            variables={"documentName": doc.name,
                       "documentText": doc.read_text(encoding="utf-8")},
        )
        print(f"started instance {response.process_instance_key} for {doc.name}")


if __name__ == "__main__":
    asyncio.run(main())