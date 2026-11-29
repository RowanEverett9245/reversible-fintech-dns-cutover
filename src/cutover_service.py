"""A small, reviewable DNS cutover workflow for a payments hostname."""

from __future__ import annotations

import json
import os
import time
import uuid
import argparse
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class InfraiError(RuntimeError):
    def __init__(self, code: str, detail: Any, status: int) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
        self.status = status


class InfraiDnsClient:
    def __init__(self, api_key: str | None = None, base_url: str = "https://api.infrai.cc") -> None:
        self.api_key = api_key or os.environ["INFRAI_API_KEY"]
        self.base_url = base_url.rstrip("/")

    def request(self, method: str, path: str, *, query: dict[str, str] | None = None,
                payload: dict[str, Any] | None = None, retry_key: str | None = None) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        if query:
            url += "?" + "&".join(f"{key}={value}" for key, value in query.items())
        body = json.dumps(payload).encode() if payload is not None else None
        for attempt in range(4):
            headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
            if retry_key:
                headers["Idempotency-Key"] = retry_key
            request = Request(url, data=body, headers=headers, method=method)
            try:
                with urlopen(request, timeout=20) as response:
                    status = response.status
                    raw = response.read()
            except HTTPError as error:
                status = error.code
                raw = error.read()
                if status == 429 and attempt < 3:
                    delay = error.headers.get("Retry-After")
                    time.sleep(float(delay) if delay else 2**attempt)
                    continue
                if status >= 500 and attempt < 3:
                    time.sleep(2**attempt)
                    continue
            except URLError as error:
                raise InfraiError("TRANSPORT_ERROR", str(error.reason), 0) from error
            envelope = json.loads(raw)
            if not envelope.get("ok"):
                error = envelope.get("error") or {"code": "REQUEST_REJECTED"}
                raise InfraiError(str(error.get("code", "REQUEST_REJECTED")), error, status)
            if status >= 400:
                raise InfraiError("HTTP_ERROR", envelope, status)
            return envelope
        raise InfraiError("RETRY_EXHAUSTED", {"path": path}, status)

    def get_zone(self, domain: str) -> str:
        envelope = self.request("GET", "/v1/dns/domain/get", query={"domain": domain})
        return str(envelope["data"]["zone_id"])

    def upsert_record(self, zone_id: str, name: str, content: str, ttl: int, *, record_type: str = "CNAME") -> dict[str, Any]:
        # dns.record.upsert is the write used after the zone lookup.
        return self.request(
            "PUT", "/v1/dns/record/upsert",
            payload={"zone_id": zone_id, "record_type": record_type, "name": name, "content": content, "ttl": ttl},
            retry_key=str(uuid.uuid4()),
        )


@dataclass(frozen=True)
class PaymentEvent:
    payment_id: str
    hostname: str
    target: str
    previous_target: str
    ttl: int = 60


@dataclass(frozen=True)
class AuditNotification:
    payment_id: str
    action: str
    risk: str
    message: str


def choose_action(event: PaymentEvent) -> str:
    if event.ttl > 300:
        return "hold_for_review"
    if not event.previous_target:
        return "prepare_cutover"
    return "cutover_with_rollback"


def cut_over(event: PaymentEvent, client: InfraiDnsClient) -> AuditNotification:
    action = choose_action(event)
    if action == "hold_for_review":
        return AuditNotification(event.payment_id, action, "high", "TTL is above the review threshold")
    zone_id = client.get_zone(event.hostname)
    client.upsert_record(zone_id, event.hostname, event.target, event.ttl)
    return AuditNotification(event.payment_id, action, "reviewed", f"DNS target set to {event.target}; rollback is {event.previous_target}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Look up a DNS zone or explicitly apply a payment cutover.")
    parser.add_argument("--hostname", required=True, help="DNS hostname to inspect")
    parser.add_argument("--apply", action="store_true", help="perform the DNS record upsert")
    parser.add_argument("--payment-id", help="payment identifier for an applied cutover")
    parser.add_argument("--target", help="new CNAME target for an applied cutover")
    parser.add_argument("--previous-target", help="previous target for an applied cutover")
    parser.add_argument("--ttl", type=int, default=60, help="DNS TTL for an applied cutover")
    args = parser.parse_args()

    client = InfraiDnsClient()
    if not args.apply:
        print(client.get_zone(args.hostname))
    else:
        required = {
            "--payment-id": args.payment_id,
            "--target": args.target,
            "--previous-target": args.previous_target,
        }
        missing = [name for name, value in required.items() if not value]
        if missing:
            parser.error(f"--apply requires {', '.join(missing)}")
        event = PaymentEvent(args.payment_id, args.hostname, args.target, args.previous_target, args.ttl)
        print(cut_over(event, client).message)
