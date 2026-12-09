# Architecture

This page explains why JARVIS is built the way it is. The short version: the language model is the least trusted part of the system.

## Components

```mermaid
flowchart TB
    subgraph UI[Dashboard: React, Edge app window]
      D[Agents House, orb, Intelligence Hub]
    end
    subgraph Brain[Brain: Python]
      S[Local WebSocket server<br/>127.0.0.1, token, Origin check]
      GR[LangGraph<br/>reflex, plan, gate, approve, execute]
      PO[Policy engine + audit log]
      LR[LLM router<br/>LiteLLM, free tiers]
      VO[Voice: wake by name, STT, TTS]
      VA[Vault: Windows Credential Manager]
      EB[Event bus]
    end
    subgraph Tools[Tools]
      PC[pc_control MCP server]
      MEM[Memory: SQLite]
      SA[Sara client]
    end
    D <--> S
    S --> GR
    GR --> PO
    GR --> LR
    GR --> PC
    GR --> MEM
    GR --> SA
    VO --> GR
    LR --> VA
    GR --> EB --> S
    SA -. HTTPS and token .-> Sara[(Sara on a server)]
```

## Design decisions

**1. Permissions are code, not prompts.** A prompt can be talked around. `config/tiers.yaml` is read by the policy engine and nothing else; it never trusts a tool server's own description. Arguments can raise a tier (a forced shutdown escalates to T3).

**2. Taint tracking.** Some tools return text JARVIS did not write: web pages, window titles, another agent's answer. After one of them runs, the session is marked tainted. In a tainted session, reversible actions need a tap and high-risk actions are blocked. This limits what a prompt-injection hidden in a web page can do.

**3. Reflex layer.** Exact commands like "lock the PC" or "volume 30" are matched with plain code, in Bangla and English, and skip the model. They are faster, free, and cannot hallucinate.

**4. Role-based router.** The code asks for a role (`fast`, `smart`, `long`, `private`), never a provider. `config/models.yaml` maps each role to a chain of free tiers. A rate-limited deployment cools down and the next one answers. The `private` role is local only.

**5. Events are the only way the screen learns anything.** The brain publishes events (`turn`, `tool.result`, `approval`, `agent.state`, and others). The dashboard renders them and nothing else, so it cannot show activity that did not happen.

**6. Secrets are write-only for the UI.** The vault stores keys and the Sara token in the OS credential store. Settings shows the last four characters. There is no code path that sends a secret to the UI.

**7. Approvals are a click.** They expire after 120 seconds, belong to one request, and cannot be given by voice.

## Voice pipeline

Mic audio is cut into utterances, sent to speech recognition (Gemini first, Groq Whisper as backup), and the wake word is searched in the transcript. The name is accepted in several spellings, including spelled-out letters. Until the name is heard, the sentence is ignored. After a reply there is a short follow-up window (25 seconds by default). Holding Space always counts as calling it.

## Connecting another agent

An agent lights its room on the dashboard by publishing:

```json
{"type": "agent.state", "data": {"id": "sara", "state": "working", "task": "Researching"}}
```

and `state: "idle"` when it finishes. Sara is connected through a small token-protected HTTPS API (`POST /ask`, `GET /health`) that sits behind nginx on the server. JARVIS exposes it to the model as the `ask_sara` tool, tier T1 and tainted.

## What is not built

Voice authentication, browser control, the Research, SEO and AI Engineering agents, and the Android app are planned. They are listed as "Planned" in the product on purpose.
