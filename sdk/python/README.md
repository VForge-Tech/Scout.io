# Scout SDK (Python)

```python
from scout_sdk import ScoutClient, ScoutConfig

client = ScoutClient(ScoutConfig(api_key="sco_...", base_url="https://api.example.com"))

first = client.send_message(chatbot_id="...", content="Hello")
client.send_message("...", "And on weekends?", session_id=first["session_id"])

client.get_history(first["session_id"])
client.search_knowledge("opening hours", top_k=3)
```

`base_url` is where your Scout.io API runs. Create the key in the dashboard under
Developer, API keys, and keep it on a server.

The calls are tested against the real API in `backend/tests/test_sdks.py`.
