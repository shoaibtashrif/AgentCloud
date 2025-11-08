#!/usr/bin/env python3
"""
Script to re-ingest knowledge base for existing agents
"""
import sys
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from models import CustomAgent
from rag_service import rag_service

engine = create_engine('sqlite:///./custom_agents.db', connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
db = SessionLocal()

agents = db.query(CustomAgent).all()

print(f"\n📚 Re-ingesting knowledge bases for {len(agents)} agents...\n")

for agent in agents:
    if not agent.knowledge_base or not agent.knowledge_base.strip():
        print(f"⏭️  Agent {agent.id} ({agent.agent_name}): No knowledge base to ingest")
        continue
    
    print(f"🔄 Agent {agent.id}: {agent.agent_name}")
    print(f"   Knowledge Type: {agent.knowledge_type}")
    print(f"   Knowledge Source: {agent.knowledge_source}")
    
    try:
        # Delete existing collection first
        rag_service.delete_collection(agent.id)
        print(f"   🗑️  Deleted existing collection")
        
        # Re-ingest based on type
        if agent.knowledge_type == 'url':
            url = agent.knowledge_base.strip()
            if url.startswith('http://') or url.startswith('https://'):
                print(f"   🌐 Scraping URL: {url}")
                result = rag_service.ingest_url(agent.id, url)
                print(f"   ✅ Ingested {result.get('chunks_created', 0)} chunks from URL")
            else:
                print(f"   ⚠️  Invalid URL format, skipping")
        else:
            print(f"   📝 Ingesting text content")
            result = rag_service.ingest_text(agent.id, agent.knowledge_base)
            print(f"   ✅ Ingested {result.get('chunks_created', 0)} chunks from text")
        
        # Verify ingestion
        collection = rag_service.get_or_create_collection(agent.id)
        count = collection.count()
        print(f"   📊 ChromaDB now has {count} chunks")
        
    except Exception as e:
        print(f"   ❌ Error: {e}")
        import traceback
        traceback.print_exc()
    
    print()

db.close()
print("✅ Done!\n")



