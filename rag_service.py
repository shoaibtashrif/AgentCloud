"""
RAG Service for Agent Knowledge Base Management
Handles vector embeddings, document processing, and semantic search
"""

import os
import re
import requests
from typing import List, Dict, Optional
from bs4 import BeautifulSoup
import chromadb
from chromadb.utils import embedding_functions
from sentence_transformers import SentenceTransformer
import PyPDF2
import io

# Initialize ChromaDB client
CHROMA_DATA_PATH = "./chroma_data"
os.makedirs(CHROMA_DATA_PATH, exist_ok=True)

chroma_client = chromadb.PersistentClient(path=CHROMA_DATA_PATH)

# Initialize embedding function
sentence_transformer_ef = embedding_functions.SentenceTransformerEmbeddingFunction(
    model_name="all-MiniLM-L6-v2"
)

class RAGService:
    """Service for managing knowledge bases with vector embeddings"""
    
    def __init__(self):
        self.client = chroma_client
        self.embedding_function = sentence_transformer_ef
    
    def get_or_create_collection(self, agent_id: int):
        """Get or create a ChromaDB collection for an agent"""
        collection_name = f"agent_{agent_id}_kb"
        try:
            collection = self.client.get_collection(
                name=collection_name,
                embedding_function=self.embedding_function
            )
        except:
            collection = self.client.create_collection(
                name=collection_name,
                embedding_function=self.embedding_function,
                metadata={"agent_id": str(agent_id)}
            )
        return collection
    
    def delete_collection(self, agent_id: int):
        """Delete an agent's knowledge base collection"""
        collection_name = f"agent_{agent_id}_kb"
        try:
            self.client.delete_collection(name=collection_name)
            return True
        except:
            return False
    
    def chunk_text(self, text: str, chunk_size: int = 500, overlap: int = 50) -> List[str]:
        """Split text into overlapping chunks for better retrieval"""
        words = text.split()
        chunks = []
        
        for i in range(0, len(words), chunk_size - overlap):
            chunk = ' '.join(words[i:i + chunk_size])
            if len(chunk.strip()) > 50:  # Only add meaningful chunks
                chunks.append(chunk.strip())
        
        return chunks
    
    def scrape_url(self, url: str) -> str:
        """Scrape and extract text content from a URL"""
        try:
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
            }
            response = requests.get(url, timeout=15, headers=headers)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.content, 'lxml')
            
            # Remove script, style, and other non-content elements
            for element in soup(['script', 'style', 'nav', 'footer', 'header', 'aside']):
                element.decompose()
            
            # Extract text from main content areas
            main_content = soup.find('main') or soup.find('article') or soup.find('body')
            
            if main_content:
                text = main_content.get_text(separator=' ', strip=True)
            else:
                text = soup.get_text(separator=' ', strip=True)
            
            # Clean up whitespace
            text = re.sub(r'\s+', ' ', text).strip()
            
            return text
            
        except Exception as e:
            print(f"Error scraping URL {url}: {e}")
            return ""
    
    def process_pdf(self, file_content: bytes) -> str:
        """Extract text from PDF file"""
        try:
            pdf_file = io.BytesIO(file_content)
            pdf_reader = PyPDF2.PdfReader(pdf_file)
            text = ""
            for page in pdf_reader.pages:
                text += page.extract_text() + "\n"
            return text.strip()
        except Exception as e:
            print(f"Error processing PDF: {e}")
            return ""
    
    def ingest_text(self, agent_id: int, text: str, source: Optional[str] = None):
        """Ingest text into agent's knowledge base"""
        if not text or len(text.strip()) < 10:
            return {"success": False, "message": "Text is too short"}
        
        collection = self.get_or_create_collection(agent_id)
        chunks = self.chunk_text(text)
        
        if not chunks:
            return {"success": False, "message": "No valid chunks extracted"}
        
        # Generate IDs for chunks
        chunk_ids = [f"chunk_{i}" for i in range(len(chunks))]
        metadatas = [{"source": source or "text_input", "chunk_index": i} for i in range(len(chunks))]
        
        collection.add(
            documents=chunks,
            ids=chunk_ids,
            metadatas=metadatas
        )
        
        return {"success": True, "chunks": len(chunks)}
    
    def ingest_url(self, agent_id: int, url: str):
        """Scrape URL and ingest into knowledge base"""
        text = self.scrape_url(url)
        if not text:
            return {"success": False, "message": "Failed to scrape URL"}
        
        return self.ingest_text(agent_id, text, source=url)
    
    def ingest_file(self, agent_id: int, file_content: bytes, filename: str):
        """Process file and ingest into knowledge base"""
        if filename.endswith('.pdf'):
            text = self.process_pdf(file_content)
        else:
            # Assume text file
            try:
                text = file_content.decode('utf-8')
            except:
                text = file_content.decode('latin-1')
        
        if not text:
            return {"success": False, "message": "Failed to extract text from file"}
        
        return self.ingest_text(agent_id, text, source=filename)
    
    def search(self, agent_id: int, query: str, top_k: int = 3) -> Dict:
        """Search agent's knowledge base"""
        try:
            collection = self.get_or_create_collection(agent_id)
            
            # Check if collection is empty
            if collection.count() == 0:
                return {
                    "result": "No knowledge base available for this agent.",
                    "chunks": []
                }
            
            results = collection.query(
                query_texts=[query],
                n_results=min(top_k, collection.count())
            )
            
            if results['documents'] and len(results['documents'][0]) > 0:
                # Combine relevant chunks
                combined_text = "\n\n".join(results['documents'][0])
                return {
                    "result": combined_text,
                    "chunks": results['documents'][0],
                    "metadata": results.get('metadatas', [])
                }
            else:
                return {
                    "result": "No relevant information found in knowledge base.",
                    "chunks": []
                }
        except Exception as e:
            print(f"Error searching knowledge base: {e}")
            return {
                "result": "Error searching knowledge base.",
                "chunks": [],
                "error": str(e)
            }

# Global instance
rag_service = RAGService()



