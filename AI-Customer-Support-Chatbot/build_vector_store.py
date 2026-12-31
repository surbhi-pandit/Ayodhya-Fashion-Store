import os
import re
import hashlib
from pathlib import Path

from dotenv import load_dotenv
from langchain_community.document_loaders import PyPDFLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_chroma import Chroma

import chromadb

from jina_embeddings import JinaEmbeddings

load_dotenv()


# ==========================================
# STEP 1: CONFIGURATION
# ==========================================

KNOWLEDGE_DIR = Path("knowledge")

DB_DIR = "./chroma_db_jina"

COLLECTION_NAME = "ayodhya_fashion_jina"

MODEL_NAME = "jina-embeddings-v5.1-omni-nano"

DIMENSIONS = int(os.getenv("CHATBOT_EMBEDDING_DIMENSIONS", "768"))

BATCH_SIZE = 20


# ==========================================
# STEP 2: CHECK PDF FILES
# ==========================================

pdf_files = list(KNOWLEDGE_DIR.rglob("*.pdf"))

if not pdf_files:
    raise FileNotFoundError(
        "No PDF files found in knowledge folder."
    )

print("\n========== PDF FILES ==========")

for pdf in pdf_files:
    print("Found:", pdf.name)

print("\nTotal PDF files:", len(pdf_files))


# ==========================================
# STEP 3: LOAD PDF DOCUMENTS
# ==========================================

all_documents = []

for pdf_file in pdf_files:

    print(f"\nLoading: {pdf_file.name}")

    loader = PyPDFLoader(str(pdf_file))

    documents = loader.load()

    # Add document name to metadata
    for document in documents:

        document.metadata["document_name"] = pdf_file.name

        document.metadata["source"] = pdf_file.name

    all_documents.extend(documents)


print("\nTotal pages loaded:", len(all_documents))


# ==========================================
# STEP 4: CLEAN EXTRACTED TEXT
# ==========================================

def clean_text(text):

    # Remove unnecessary spaces and tabs
    text = re.sub(r"[ \t]+", " ", text)

    # Remove excessive blank lines
    text = re.sub(r"\n{3,}", "\n\n", text)

    return text.strip()


for document in all_documents:

    document.page_content = clean_text(
        document.page_content
    )


# Remove empty pages
all_documents = [
    doc for doc in all_documents
    if doc.page_content.strip()
]


print("Pages after cleaning:", len(all_documents))


# ==========================================
# STEP 5: SPLIT DOCUMENTS INTO CHUNKS
# ==========================================

text_splitter = RecursiveCharacterTextSplitter(

    chunk_size=800,

    chunk_overlap=120,

    separators=["\n\n", "\n", " ", ""],

    add_start_index=True
)


chunks = text_splitter.split_documents(all_documents)


print("\n========== CHUNK INFORMATION ==========")

print("Total chunks created:", len(chunks))


if not chunks:
    raise ValueError("No text chunks were generated.")


# ==========================================
# STEP 6: INITIALIZE JINA EMBEDDINGS
# ==========================================

jina_api_key = os.getenv("JINA_API_KEY", "").strip()
if not jina_api_key:
    raise ValueError("JINA_API_KEY not found! Add it to AI-Customer-Support-Chatbot/.env or root .env.")

print("\nInitializing Jina Embeddings API client...")

embeddings = JinaEmbeddings(
    api_key=jina_api_key,
    model=MODEL_NAME,
    dimensions=DIMENSIONS,
    batch_size=BATCH_SIZE,
)

print(f"Jina Embeddings initialized successfully ({MODEL_NAME}, {DIMENSIONS} dims).")


# ==========================================
# STEP 7: INITIALIZE CHROMADB
# ==========================================

# Use a persistent ChromaDB client
client = chromadb.PersistentClient(
    path=DB_DIR
)


# Delete the old collection if it exists.
# This prevents duplicate or outdated records
# when rebuilding the complete vector database.

existing_collections = [
    collection.name
    for collection in client.list_collections()
]

if COLLECTION_NAME in existing_collections:

    print("\nDeleting existing collection...")

    client.delete_collection(
        name=COLLECTION_NAME
    )


# Create a fresh vector store
vector_store = Chroma(

    client=client,

    collection_name=COLLECTION_NAME,

    embedding_function=embeddings,

    collection_metadata={
        "hnsw:space": "cosine"
    }
)


print("ChromaDB initialized successfully.")


# ==========================================
# STEP 8: GENERATE AND STORE EMBEDDINGS
# ==========================================

total_chunks = len(chunks)

print("\n========== EMBEDDING PROCESS ==========")

for start in range(0, total_chunks, BATCH_SIZE):

    batch = chunks[start:start + BATCH_SIZE]

    batch_ids = []

    for doc in batch:

        # Generate stable unique ID
        unique_text = (

            str(doc.metadata.get("source", "")) +

            str(doc.metadata.get("page", "")) +

            str(doc.metadata.get("start_index", "")) +

            doc.page_content
        )

        chunk_id = hashlib.sha256(
            unique_text.encode("utf-8")
        ).hexdigest()

        batch_ids.append(chunk_id)


    # Generate embeddings and store in ChromaDB
    vector_store.add_documents(

        documents=batch,

        ids=batch_ids
    )


    processed = min(
        start + len(batch),
        total_chunks
    )

    print(
        f"Processed {processed}/{total_chunks} chunks"
    )


# ==========================================
# STEP 9: VERIFY DATABASE
# ==========================================

stored_records = vector_store._collection.count()


print("\n========== DATABASE RESULTS ==========")

print("Total PDF files:", len(pdf_files))

print("Total pages:", len(all_documents))

print("Total chunks:", total_chunks)

print("Stored records:", stored_records)

print("Database location:", DB_DIR)


if stored_records != total_chunks:

    raise RuntimeError(
        "Some chunks were not stored correctly."
    )


# ==========================================
# STEP 10: TEST SIMILARITY SEARCH
# ==========================================

question = "How can I return a product?"

print("\n========== SIMILARITY SEARCH ==========")

results = vector_store.similarity_search(

    question,

    k=3
)


for index, result in enumerate(results):

    print(f"\nResult {index + 1}")

    print(
        "Source:",
        result.metadata.get("source")
    )

    print(
        "Page:",
        result.metadata.get("page")
    )

    print(
        "Chunk Start:",
        result.metadata.get("start_index")
    )

    print("\nContent:")

    print(result.page_content)

    print("-" * 60)


print("\n========================================")

print("RAG VECTOR DATABASE CREATED SUCCESSFULLY!")

print("Embedding Model:", MODEL_NAME)

print("Vector Dimensions:", DIMENSIONS)

print("========================================")
