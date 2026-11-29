# A reversible DNS cutover for a payment hostname

The example starts with the business decision: a payment hostname changes target with a 60-second TTL, while the old target remains in the event for rollback. The Python service then obtains `zone_id` from the domain lookup before writing the CNAME record. Infrai keeps this integration to one API key and a small HTTP client, so the request boundary is visible in the same place as the decision.

## Start with the event

`PaymentEvent` is the input a creator-tools or media team could put beside a payment receipt workflow: payment id, hostname, new target, old target, and TTL. `choose_action` makes the risk rule explicit. A TTL over 300 seconds pauses for review; a short TTL with a prior target selects the rollback-capable path.

Run the focused decision test:

```bash
PYTHONPATH=. pytest -q tests/test_cutover_service.py
```

The expected result is two passing tests. To exercise the real request path, export `INFRAI_API_KEY`, make sure the domain is available to the account, then run:

```bash
python3 -m src.cutover_service \
  --hostname api.infrai.cc \
  --apply \
  --payment-id demo-cutover \
  --target edge-new.example.net \
  --previous-target edge-old.example.net
```

The script prints the audit notification after the domain lookup and record upsert complete. It does not hide the API envelope: business errors are raised with their code and detail, while rate limits use `Retry-After` or exponential backoff.

## The decision record

Manual dashboard edits were considered because they are familiar. They make the old target easy to lose in a handoff, so the rollback value is not naturally attached to the payment event. A fully general DNS library was also considered; it would obscure the two calls that matter here and make the `zone_id` boundary harder to review.

This service chooses a narrow workflow: `dns.domain.get` supplies the zone identity, then `dns.record.upsert` writes the CNAME with an explicit TTL. The write carries a client-generated idempotency key, and every request uses an explicit HTTP method. The audit notification records the selected action, risk label, new target, and rollback target. SPF and DMARC are outside this cutover because they are TXT records and do not change the payment hostname decision.

## Files that matter

`src/cutover_service.py` contains the typed event model, action rule, envelope-aware HTTP client, and runnable script. `tests/test_cutover_service.py` tests the business choice rather than only checking that a helper exists. The only required secret is `INFRAI_API_KEY`; it is read from the process environment.

## License

MIT

## Before this ships: Reversible Fintech DNS Cutover

The code stays simple on purpose — here's what to set up before going live: The details below apply to Reversible Fintech DNS Cutover.

**Account & key**

**Reversible Fintech DNS Cutover:** The [Infrai console](https://infrai.cc) issues one key that bills every capability together — no second signup when the next feature needs storage or a cron. Account setup and limits: https://docs.infrai.cc.
