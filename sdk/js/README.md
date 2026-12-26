# Scout SDK (JavaScript)

Needs Node 18 or later.

```js
const { ScoutClient } = require("scout-sdk");

const client = new ScoutClient({ apiKey: "sco_...", baseUrl: "https://api.example.com" });

const first = await client.sendMessage("chatbot-id", "Hello");
await client.sendMessage("chatbot-id", "And on weekends?", first.session_id);

await client.getHistory(first.session_id);
await client.searchKnowledge("opening hours", { topK: 3 });
```

`baseUrl` is where your Scout.io API runs. Create the key in the dashboard under
Developer, API keys, and keep it on a server; a page should use the widget instead.

The calls are tested against the real API in `backend/tests/test_sdks.py`.
