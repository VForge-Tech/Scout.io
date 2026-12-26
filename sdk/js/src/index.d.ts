export interface ScoutClientOptions {
  apiKey: string;
  /** Where your Scout.io API runs, for example https://api.example.com */
  baseUrl: string;
}

export interface MessageResponse {
  reply: string;
  session_id: string;
}

export interface StoredMessage {
  id: string;
  role: string;
  content: string;
  created_at: string;
}

export interface Passage {
  id: string;
  text: string;
  score: number;
  source_id: string;
  [key: string]: unknown;
}

export class ScoutClient {
  constructor(options: ScoutClientOptions);
  sendMessage(chatbotId: string, content: string, sessionId?: string): Promise<MessageResponse>;
  getHistory(sessionId: string, limit?: number): Promise<StoredMessage[]>;
  searchKnowledge(
    query: string,
    options?: { topK?: number; chatbotId?: string },
  ): Promise<Passage[]>;
}
