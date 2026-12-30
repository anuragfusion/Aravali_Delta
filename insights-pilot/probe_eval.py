import httpx, sys, time, json
key = open("proxy/.key").read().strip()
for m in sys.argv[1:]:
    t = time.time()
    try:
        r = httpx.post("http://127.0.0.1:4003/v1/chat/completions", headers={"Authorization": f"Bearer {key}"},
            json={"model": m, "max_tokens": 20, "messages": [{"role": "user", "content": "Reply with the single word: ready"}]}, timeout=120)
        j = r.json()
        out = j["choices"][0]["message"]["content"] if r.status_code == 200 else json.dumps(j)[:200]
        print(f"{m}: {r.status_code} {time.time()-t:.1f}s cost={r.headers.get('x-litellm-response-cost')} -> {out!r}")
    except Exception as e:
        print(m, "ERR", e)
