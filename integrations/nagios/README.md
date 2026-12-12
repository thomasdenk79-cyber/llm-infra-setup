# Nagios incident notification sample

This is a sample notification-command adapter. It is not deployed to production Nagios.

Requirements:
- `KNOWLEDGE_OPERATOR_URL` points to the loopback or trusted-network Knowledge MCP endpoint.
- `KNOWLEDGE_OPERATOR_USER` is a non-secret service identity.
- The reverse proxy injects `x-luni-role`, `x-luni-user`, and `x-luni-tenants`; do not accept caller-supplied role headers across an untrusted boundary.

Example command definition:

```text
notify-knowledge-incident.sh "$HOSTNAME$-$SERVICEDESC$" \
  investigating "$NOTIFICATIONTYPE$" "$SERVICEDESC$" \
  "Service $SERVICEDESC$ is degraded" \
  "Nagios state: $SERVICESTATE$; output: $SERVICEOUTPUT$"
```

Normalize the first argument to a stable `INC-...` ID. Use `resolved` on recovery notifications. Keep hostnames and raw command output out of `public_summary`; they may appear only in `internal_details`. Test with the INT/LAB endpoint before any production wiring.
