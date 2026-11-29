import uuid
import time
from typing import List, Literal, Tuple
from dotenv import load_dotenv
from pydantic import BaseModel, Field
from pypdf import PdfReader

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings
from langchain_chroma import Chroma

load_dotenv()


class RedFlag(BaseModel):
    clause_title: str = Field(description="Short title of the clause, e.g., Lock-in Period or Notice Buyout")
    risk_level: Literal["High", "Medium", "Low"] = Field(description="Severity level of the clause")
    explanation: str = Field(description="Clear, plain-English explanation of what this means for the signer")
    page_number: int = Field(description="Page number where this clause appears")
    quoted_text: str = Field(description="Short supporting excerpt from the document")


class AuditReport(BaseModel):
    document_type: str = Field(description="Category such as Rental Agreement, Offer Letter, or Insurance Policy")
    overall_risk: Literal["High", "Medium", "Low"] = Field(description="Overall risk rating of the document")
    summary: str = Field(description="Concise 2-3 sentence summary of the document terms")
    red_flags: List[RedFlag] = Field(description="Key risk clauses, financial obligations, or notable restrictions")


class ClauseGuardRAG:
    def __init__(self, persist_dir: str = "./chroma_db"):
        self.persist_dir = persist_dir
        self.embeddings = GoogleGenerativeAIEmbeddings(model="gemini-embedding-001")
        self.llm = ChatGoogleGenerativeAI(
            model="gemini-3.5-flash-lite",
            timeout=45,
            max_retries=1,
        )

    def ingest_pdf(self, pdf_path: str) -> Tuple[str, Chroma, int]:
        reader = PdfReader(pdf_path)
        pages = []
        for idx, page in enumerate(reader.pages):
            text = (page.extract_text() or "").strip()
            if text:
                pages.append(Document(page_content=text, metadata={"page": idx + 1}))

        if not pages:
            raise ValueError("Could not extract readable text from the PDF.")

        splitter = RecursiveCharacterTextSplitter(chunk_size=1800, chunk_overlap=200)
        chunks = splitter.split_documents(pages)

        doc_id = f"doc_{uuid.uuid4().hex[:10]}"
        batch_size = 35
        vectorstore = Chroma(
            collection_name=doc_id,
            embedding_function=self.embeddings,
            persist_directory=self.persist_dir,
        )

        for i in range(0, len(chunks), batch_size):
            vectorstore.add_documents(chunks[i : i + batch_size])
            if i + batch_size < len(chunks):
                time.sleep(1.5)

        return doc_id, vectorstore, len(chunks)

    def get_vectorstore(self, doc_id: str) -> Chroma:
        return Chroma(
            collection_name=doc_id,
            embedding_function=self.embeddings,
            persist_directory=self.persist_dir,
        )

    def audit_document(self, vectorstore: Chroma) -> AuditReport:
        queries = [
            "termination notice period penalty buyout bond non-compete",
            "lock-in period security deposit deduction rent escalation late fee eviction",
            "exclusions waiting period room rent cap co-payment hidden charges liability",
            "maintenance utilities subletting renewal restrictions obligations",
        ]

        seen = set()
        relevant_docs = []
        retriever = vectorstore.as_retriever(search_kwargs={"k": 4})

        for query in queries:
            for doc in retriever.invoke(query):
                if doc.page_content not in seen:
                    seen.add(doc.page_content)
                    relevant_docs.append(doc)

        context = "\n\n".join(
            f"[Page {doc.metadata.get('page', 1)}]: {doc.page_content}"
            for doc in relevant_docs
        )

        structured_llm = self.llm.with_structured_output(AuditReport)
        prompt = f"""
You are an experienced contract and policy reviewer in India.
Review the extracted document sections below and flag clauses the signer should pay attention to.

Risk categorization rules:
- High: One-sided penalties, steep buyout bonds, unfair forfeitures, hidden exclusions, or strict non-compete terms.
- Medium: Financial obligations like security deposit deductions, lock-in periods, rent hikes, late fees, or waiting periods.
- Low: Standard restrictions and procedural terms like notice periods, subletting bans, or utility/maintenance responsibilities.

Rely strictly on the provided text and cite the exact page number from the [Page X] tags.

Document Context:
{context}
"""
        return structured_llm.invoke(prompt)

    def ask_question(self, doc_id: str, question: str) -> Tuple[str, List[int]]:
        vectorstore = self.get_vectorstore(doc_id)
        retriever = vectorstore.as_retriever(search_kwargs={"k": 4})
        docs = retriever.invoke(question)

        if not docs:
            return "No relevant sections were found in this document.", []

        pages = sorted({int(doc.metadata.get("page", 1)) for doc in docs})
        context = "\n\n".join(
            f"[Page {doc.metadata.get('page', 1)}]: {doc.page_content}"
            for doc in docs
        )

        prompt = f"""
Answer the question using only the document excerpts below.
Cite the page number (e.g., Page 2) for your claims. If the document does not cover the answer, state that clearly.

Context:
{context}

Question: {question}
"""
        response = self.llm.invoke(prompt)
        content = response.content
        if isinstance(content, list):
            answer = "".join(
                part.get("text", "") if isinstance(part, dict) else str(part)
                for part in content
            )
        else:
            answer = str(content)
            

        return answer.strip(), pages
    def delete_collection(self, doc_id: str) -> None:
        try:
            vectorstore = self.get_vectorstore(doc_id)
            vectorstore.delete_collection()
        except Exception:
            pass