"""Check a real model reply and a live Haina price before shipping the desktop update."""
import json
from urllib.request import Request, urlopen
from uuid import uuid4

ORIGIN = "https://202.182.104.194:8443/pricing/v1/"


def verify(call):
    dialogue = call("dialogue", {"product": {}, "history": [],
                                 "message": "短袖进价12元，售价19和29元，比较两档。"})
    if not isinstance(dialogue, dict) or not dialogue.get("model") or not isinstance(dialogue.get("changes"), list):
        raise ValueError("model did not return a pricing response")
    offers = call("market", {"query": "纯棉短袖T恤", "kind": "product"})
    if not isinstance(offers, list) or not any(isinstance(row, dict) and row.get("title") and row.get("price") for row in offers):
        raise ValueError("Haina did not return a priced product")
    print("Live checks passed: model", dialogue["model"], "and", len(offers), "market results.")


def main():
    install_id = uuid4().hex

    def call(operation, payload):
        request = Request(ORIGIN + operation, data=json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json", "X-PricePilot-Install": install_id})
        with urlopen(request, timeout=255) as response:
            return json.load(response)["value"]

    try:
        verify(call)
    except (OSError, ValueError, KeyError) as error:
        raise SystemExit("Live verification failed. Update not published. " + str(error)) from None


if __name__ == "__main__":
    main()
