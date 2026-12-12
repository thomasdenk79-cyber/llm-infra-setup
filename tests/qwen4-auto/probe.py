#!/usr/bin/env python3
"""Non-destructive API smoke; no backend shutdown, no credentials logged.

Harmloser Smoke gegen einen echten qwen4-auto-Gateway: sendet --turns Turns mit
denselben x-litellm-session-id und prueft, dass x-litellm-model-id stabil bleibt
(Pin). Fuer Failover-Szenarien Mock-/Test-Route nutzen (siehe run_integration.sh)
oder den administrativen Offline-Hebel (docs/qwen4-auto.md) - nie produktive GPU
absichtlich stoppen.

Aufruf:
    export LITELLM_BASE_URL=https://YOUR-GATEWAY/v1
    export LITELLM_API_KEY=...            # qwen4-auto-Key (disable_fallbacks=true)
    python3 probe.py --session test-qwen4-001 --expect qwen4-auto-hp
"""
import argparse
import json
import os
import sys
import time
import urllib.request
import urllib.error
import uuid


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--session', default=None, help='Reuse this ID across test phases')
    p.add_argument('--expect', help='Expected x-litellm-model-id (verify actual deployment ID)')
    p.add_argument('--model', default='qwen4-auto')
    p.add_argument('--turns', type=int, default=3)
    p.add_argument('--timeout', type=float, default=180)
    p.add_argument('--no-session', action='store_true')
    args = p.parse_args()
    base = os.environ.get('LITELLM_BASE_URL', '').rstrip('/')
    key = os.environ.get('LITELLM_API_KEY')
    if not base or not key or not base.startswith(('http://', 'https://')):
        p.error('Set LITELLM_BASE_URL (including /v1) and LITELLM_API_KEY securely')
    if args.turns < 1:
        p.error('turns must be positive')
    session = args.session or ('test-' + str(uuid.uuid4()))
    messages = [{'role': 'system', 'content': 'This is a synthetic routing smoke test. Answer in one short sentence.'}]
    seen = []
    failed = False
    for i in range(args.turns):
        messages.append({'role': 'user', 'content': f'Test turn {i+1}: reply with the word OK.'})
        headers = {'Authorization': 'Bearer '+key, 'Content-Type': 'application/json'}
        if not args.no_session:
            headers['x-litellm-session-id'] = session
        body = json.dumps({'model': args.model, 'messages': messages, 'max_tokens': 64, 'stream': False}).encode()
        req = urllib.request.Request(base + '/chat/completions', data=body, headers=headers)
        start = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=args.timeout) as resp:
                deployment = resp.headers.get('x-litellm-model-id')
                result = json.load(resp)
                content = result['choices'][0]['message'].get('content') or ''
                messages.append({'role': 'assistant', 'content': content})
                seen.append(deployment)
                print(json.dumps({'session': None if args.no_session else session, 'turn': i+1, 'http': resp.status, 'deployment': deployment, 'elapsed_s': round(time.monotonic()-start, 3), 'usage': result.get('usage')}))
                if not deployment or (args.expect and deployment != args.expect):
                    failed = True
        except urllib.error.HTTPError as e:
            print(json.dumps({'turn': i+1, 'http': e.code, 'elapsed_s': round(time.monotonic()-start, 3)}))
            return 1
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError, IndexError, TypeError) as e:
            print(json.dumps({'turn': i+1, 'error_type': type(e).__name__}))
            return 1
    if not args.no_session and len(set(seen)) != 1:
        failed = True
    print('FAIL: missing/unexpected deployment or changed pin' if failed else 'PASS: API smoke (not full failover or cache proof)')
    return int(failed)


if __name__ == '__main__':
    sys.exit(main())
