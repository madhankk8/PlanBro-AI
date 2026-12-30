# PlanBro AI

PlanBro AI helps you plan a weekend trip in the U.S. through a simple chat. Tell it where you’re starting, who’s coming and how much you want to spend per person. It suggests an itinerary, checks the weather and estimates your share of the costs. If a friend cancels, it recalculates your expenses and shows how hotel points or credit card rewards could help. The demo uses sample prices and rewards, and you decide which plans to save.

## Architecture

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

## Documentation

- **Setup instructions** · [Read on GitHub](docs/SETUP.md) · [Download Word](docs/PlanBro-Setup.docx?raw=true)
- **Week 3 project guide** · [View PDF](docs/PlanBro-Week3-Guide.pdf) · [Download Word](docs/PlanBro-Week3-Guide.docx?raw=true)
