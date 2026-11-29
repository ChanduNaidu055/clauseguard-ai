# ClauseGuard AI

ClauseGuard AI is a RAG-based contract and policy auditing tool built to flag hidden risks, financial obligations, and restrictive terms in Indian agreements (rental leases, offer letters, insurance policies, etc.) with exact page citations.

**Live App:** https://clauseguard-ai-app.streamlit.app  
*(Note: The FastAPI backend runs on Render's free tier, so the first request after inactivity may take 30–40 seconds to wake up.)*

## Key Features

- **Structured Red-Flag Auditing:** Extracts risky clauses and categorizes them into `High`, `Medium`, or `Low` risk with plain-English explanations, supporting quotes, and page numbers using Pydantic structured outputs.
- **Document-Scoped RAG Q&A:** Ask follow-up questions about any uploaded PDF and receive answers grounded strictly in retrieved document excerpts with page citations.
- **Per-Document Vector Isolation:** Each uploaded PDF gets a unique ChromaDB collection (`doc_id`) to prevent cross-document chunk leakage.
- **Audit History & Cleanup:** Stores past audit summaries in SQL via SQLAlchemy and supports deleting individual or all records along with their vector collections.
- **Decoupled Architecture:** Dockerized FastAPI REST backend paired with a lightweight Streamlit frontend.

## Architecture Flow

```text
PDF Upload (Streamlit UI)
        │
        ▼
FastAPI Backend (/audit)
  ├── pypdf Text Extraction & Chunking (RecursiveCharacterTextSplitter)
  ├── Batched Embeddings (gemini-embedding-001) ──► ChromaDB (isolated by doc_id)
  ├── Multi-Query Retrieval + Structured LLM Audit (gemini-3.5-flash-lite + Pydantic)
  └── Save Audit Summary ──► SQL Database (SQLAlchemy)
```

## Tech Stack

- **Backend:** Python 3.12, FastAPI, Uvicorn, Pydantic, SQLAlchemy
- **Generative AI & RAG:** LangChain, Google Gemini API (`gemini-3.5-flash-lite`, `gemini-embedding-001`), ChromaDB, PyPDF
- **Frontend:** Streamlit
- **Deployment:** Docker, Render (Backend), Streamlit Community Cloud (Frontend)

## API Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Service health check |
| `POST` | `/audit` | Upload a PDF, index chunks in ChromaDB, run audit, and store result |
| `POST` | `/ask` | Ask a follow-up question against a specific `doc_id` |
| `GET` | `/history` | Fetch recent audit records |
| `GET` | `/history/{doc_id}` | Fetch full details of a saved audit |
| `DELETE` | `/history/{doc_id}` | Delete a single audit record and its vector collection |
| `DELETE` | `/history` | Clear all audit records and ChromaDB collections |

## Local Setup

1. **Clone the repository**
   ```bash
   git clone [https://github.com/ChanduNaidu055/clauseguard-ai.git](https://github.com/ChanduNaidu055/clauseguard-ai.git)
   cd clauseguard-ai
   ```

2. **Create a virtual environment and install dependencies**
   ```bash
   python -m venv venv
   venv\Scripts\activate
   pip install -r requirements.txt
   ```

3. **Configure environment variables**
   Copy `.env.example` to `.env` and add your Gemini API key:
   ```text
   GOOGLE_API_KEY=your_gemini_api_key_here
   ```

4. **Start the FastAPI backend**
   ```bash
   uvicorn backend.main:app --reload
   ```
   Swagger UI will be available at `http://127.0.0.1:8000/docs`.

5. **Start the Streamlit frontend (in a second terminal)**
   ```bash
   streamlit run frontend/app.py
   ```