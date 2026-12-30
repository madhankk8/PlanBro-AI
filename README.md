# PlanBro AI

```mermaid
flowchart TD
    UI["Streamlit chat"] --> Guard{"Local input checks"}
    Guard -->|Blocked| Warn["Explain limits and keep current draft"]
    Guard -->|Allowed| Interpret

    subgraph Graph["LangGraph · in-memory conversation checkpoints"]
        Interpret["Interpret request and validate settings"] --> Route{"Request status"}
        Route -->|Missing details| Ask["Ask a follow-up"]
        Route -->|Trip request| Check["Price sample trips and apply limits"]
        Check -->|No match| Stop["Explain the constraint"]
        Check -->|Eligible quotes| Decide["Choose next tool"]
        Route -->|Wallet or information| Decide
        Decide --> Tools["Prepare and execute tool"]
        Tools -->|More evidence| Decide
        Tools -->|Answer| Answer["Return comparison or summary"]
        Tools -->|Present itinerary| Pause{"Wait for human review"}
    end

    Interpret -.-> Model["OpenRouter via LangChain"]
    Decide -.-> Model
    Tools -.->|Forecast when requested| Weather["Open-Meteo"]
    Pause -->|Revise| Guard
    Pause -->|Decline| Drop["Discard draft"]
    Pause -->|Approve and save| DB[("Local SQLite archive")]
    DB --> Saved["Saved trips"]
```
