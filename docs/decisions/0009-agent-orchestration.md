# 0009 No agent framework in the product yet

**Decision.** Keep the fixed pipeline: retrieve, optionally rerank, generate,
check. Do not add LangGraph or multi-agent orchestration now.

**Why.** The questions this product answers are mostly one lookup. Extra model
steps add seconds, cost and new ways to fail, and nothing here can yet measure
whether they help. The baseline did not even pass the question to the model.

| Idea | Judgement |
|---|---|
| Query rewriting using the conversation | Try first. One cheap call, and follow-up questions ("and for teams?") retrieve badly without it |
| Routing (answer, ask back, hand to a person) | Second. A classifier with a fixed set of outcomes |
| Checking the answer against its sources | Replace the word-overlap check with a small model call, if evaluation shows a gain |
| Decomposing questions, repeated retrieval | Only for questions the evaluation set shows to need several sources |
| Tools through MCP | Interesting for live data (order status). Needs per-tenant permissions and approval for writes |
| LangGraph | Reconsider when there are branches and state to resume. For two or three steps a function is easier to test |

**Conditions for adopting any of them**
1. Beats the simple pipeline on the evaluation set by a margin agreed beforehand,
   including latency and cost for each answer.
2. Hard limits: at most 4 model calls and 2 tool calls per question, one total
   deadline, one token budget. On reaching a limit, answer from what is there.
3. Tools are off unless a tenant enables them; arguments validated on the server;
   the tenant comes from the session, never from the model.
4. Retrieved text and tool output are treated as data. They cannot enable a tool.
5. Every step is traced with its cost. A flag per chatbot allows instant rollback.
