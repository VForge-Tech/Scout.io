/**
 * Asks chatbots and reads conversations with an API key.
 * Keep the key on a server. A browser should use the widget, which needs no key.
 */
class ScoutClient {
  constructor({ apiKey, baseUrl }) {
    if (!apiKey || !baseUrl) throw new Error("apiKey and baseUrl are required");
    this.apiKey = apiKey;
    this.baseUrl = baseUrl.replace(/\/+$/, "");
    this._tokens = new Map(); // session id -> token of that conversation
  }

  async _request(method, path, { body, token } = {}) {
    const res = await fetch(`${this.baseUrl}/api/v1${path}`, {
      method,
      headers: {
        ...(token ? { Authorization: `Bearer ${token}` } : { "X-API-Key": this.apiKey }),
        ...(body ? { "Content-Type": "application/json" } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
    });
    if (!res.ok) throw new Error(`Scout API error: ${res.status}`);
    return res.json();
  }

  /** Pass the returned session_id back to continue, from the same client. */
  async sendMessage(chatbotId, content, sessionId) {
    let id = sessionId;
    if (!id) {
      const started = await this._request("POST", "/widget/sessions", {
        body: { chatbot_id: chatbotId },
      });
      id = started.session_id;
      this._tokens.set(id, started.token);
    }
    const token = this._tokens.get(id);
    if (!token) throw new Error("This client did not start that conversation");
    return this._request("POST", "/widget/messages", { body: { content }, token });
  }

  /** Up to `limit` (at most 200) messages of a conversation, oldest first. */
  async getHistory(sessionId, limit = 200) {
    const id = encodeURIComponent(sessionId);
    return this._request("GET", `/organizations/me/sessions/${id}/messages?limit=${limit}`);
  }

  /** The passages the organization's sources hold for a query, best first. */
  async searchKnowledge(query, { topK = 5, chatbotId } = {}) {
    const params = new URLSearchParams({ query, top_k: String(topK) });
    if (chatbotId) params.set("chatbot_id", chatbotId);
    return (await this._request("GET", `/debug/retrieve?${params}`)).results;
  }
}

module.exports = { ScoutClient };
