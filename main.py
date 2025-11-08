from fastapi import FastAPI, HTTPException, UploadFile, File, Form, Depends, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from typing import Optional, List, Dict, Any
import uvicorn
import os
import re
import json
import uuid
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv
import httpx
from models import Base, CustomAgent, AgentCall, ChatSession, Tool, agent_tools, AgentCreate, AgentUpdate, AgentResponse, AgentStats, ToolCreate, ToolUpdate, ToolResponse, TelephonyConfig, TelephonyConfigCreate, TelephonyConfigUpdate, TelephonyConfigResponse, OutboundCallRequest
from rag_service import rag_service

load_dotenv()
if not os.getenv("SERVER_HOST"):
    os.environ["SERVER_HOST"] = "agent.cabex.co.uk/nettechltdai"
    print(f"✅ SERVER_HOST set to: {os.environ['SERVER_HOST']}")
# Database setup
SQLALCHEMY_DATABASE_URL = "sqlite:///./custom_agents.db"
engine = create_engine(SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Create tables
Base.metadata.create_all(bind=engine)






# FastAPI app
app = FastAPI(
    title="Custom Agent Service",
    description="Platform for creating custom web agents with chat and voice",
    version="1.0.0"
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount static files
app.mount("/static", StaticFiles(directory="static"), name="static")

# Database dependency
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# Helper functions
# def create_slug(name: str) -> str:
#     """Generate a URL-friendly slug from a name"""
#     slug = re.sub(r'[^\w\s-]', '', name.lower())
#     slug = re.sub(r'[-\s]+', '-', slug)
#     return slug.strip('-')

def create_slug(name: str) -> str:
    """Generate a URL-friendly slug from a name"""
    if not name:
        return ""
    
    # Step 1: Convert to lowercase and trim
    slug = name.lower().strip()
    
    # Step 2: Replace common separators with dashes
    slug = re.sub(r'[\s_–—]+', '-', slug)  # spaces, underscores, en-dash, em-dash
    
    # Step 3: Remove all non-alphanumeric characters except dashes
    slug = re.sub(r'[^a-z0-9\-]', '', slug)
    
    # Step 4: Remove multiple consecutive dashes
    slug = re.sub(r'\-+', '-', slug)
    
    # Step 5: Remove leading/trailing dashes
    slug = slug.strip('-')
    
    # Step 6: If empty after cleaning, generate from timestamp
    if not slug:
        slug = f"agent-{int(datetime.now().timestamp())}"
    
    return slug




def get_satisfaction_label(score: Optional[float]) -> str:
    """Get satisfaction label from score"""
    if not score:
        return "neutral"
    if score >= 4:
        return "satisfied"
    elif score < 3:
        return "not_satisfied"
    else:
        return "neutral"

async def sync_agent_phone_numbers_with_ultravox(db: Session):
    """Sync agent phone number assignments with Ultravox"""
    ultravox_api_key = os.getenv("ULTRAVOX_API_KEY")
    if not ultravox_api_key:
        print("❌ ULTRAVOX_API_KEY not configured")
        return
    
    # Get all agents with phone numbers
    agents_with_numbers = db.query(CustomAgent).filter(
        CustomAgent.phone_number.isnot(None),
        CustomAgent.phone_number != ""
    ).all()
    
    if not agents_with_numbers:
        print("⚠️ No agents have phone numbers assigned")
        return
    
    # Build phone number mappings for Ultravox
    phone_number_mappings = {}
    for agent in agents_with_numbers:
        phone_number_mappings[agent.phone_number] = {
            "agentId": str(agent.id),
            "agentName": agent.agent_name
        }
        print(f"📞 Mapping {agent.phone_number} → Agent {agent.agent_name} (ID: {agent.id})")
    
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                "https://api.ultravox.ai/api/telephony/phone-numbers",
                headers={
                    "X-API-Key": ultravox_api_key,
                    "Content-Type": "application/json"
                },
                json={"phoneNumbers": phone_number_mappings},
                timeout=30.0
            )
            
            if response.status_code == 200:
                print(f"✅ Successfully synced {len(phone_number_mappings)} phone numbers with Ultravox")
            else:
                print(f"❌ Failed to sync phone numbers: {response.status_code} - {response.text}")
    except Exception as e:
        print(f"❌ Error syncing phone numbers with Ultravox: {e}")


# Health check
@app.get("/api/health")
async def health_check():
    return {"status": "healthy", "service": "custom-agent-service"}

# ============ DASHBOARDS ============

@app.get("/nettechltdai/dashboard", response_class=HTMLResponse)
async def main_dashboard():
    """Main dashboard showing all agents with stats"""
    try:
        with open("static/dashboard.html", "r") as f:
            return HTMLResponse(content=f.read())
    except FileNotFoundError:
        return HTMLResponse(content="<h1>Dashboard</h1><p>Dashboard file not found</p>")

@app.get("/nettechltdai/agent/{agent_id}", response_class=HTMLResponse)
async def agent_detail_page(agent_id: int, db: Session = Depends(get_db)):
    """Agent detail page with analytics"""
    agent = db.query(CustomAgent).filter(CustomAgent.id == agent_id).first()
    if not agent:
        return HTMLResponse(content=f"<h1>Agent not found</h1>", status_code=404)
    
    try:
        with open("static/agent-detail.html", "r") as f:
            html_content = f.read()
            html_content = html_content.replace("AGENT_ID_PLACEHOLDER", str(agent.id))
            html_content = html_content.replace("AGENT_NAME_PLACEHOLDER", agent.agent_name)
            html_content = html_content.replace("COMPANY_NAME_PLACEHOLDER", agent.company_name or "")
            html_content = html_content.replace("AGENT_SLUG_PLACEHOLDER", agent.agent_slug)
            return HTMLResponse(content=html_content)
    except FileNotFoundError:
        return HTMLResponse(content=f"<h1>Agent Detail</h1><p>Detail page not found</p>")

@app.get("/nettechltdai/templates", response_class=HTMLResponse)
async def agent_templates():
    """Agent templates page"""
    try:
        with open("static/templates.html", "r") as f:
            return HTMLResponse(content=f.read())
    except FileNotFoundError:
        return HTMLResponse(content="<h1>Agent Templates</h1><p>Templates page not found</p>")

@app.get("/api/agent-templates", response_model=List[Dict[str, Any]])
async def get_agent_templates():
    """Get list of available agent templates"""
    templates = [
        {
            "id": "lead_generation",
            "name": "Lead Generation Agent",
            "description": "Collects and qualifies leads through conversations. Perfect for sales teams.",
            "icon": "🎯",
            "category": "Sales",
            "system_prompt": """You are a professional lead generation assistant. Your goal is to:
1. Engage with potential customers in a friendly, helpful manner
2. Collect key information: name, phone, email, company, needs
3. Qualify leads by understanding their pain points and budget
4. Schedule follow-up appointments or transfer to sales team
5. Always be professional, courteous, and value-driven

When you have enough information, use the appropriate tools to save the lead.""",
            "greeting_message": "Hello! Thank you for your interest. I'm here to help you find the perfect solution. Let's start by understanding your needs.",
            "tone": "professional",
            "suggested_tools": ["Book Appointment", "Check Availability", "hangUp"]
        },
        {
            "id": "appointment_scheduler",
            "name": "Appointment Scheduler",
            "description": "Books and manages appointments. Perfect for healthcare, salons, consulting.",
            "icon": "📅",
            "category": "Scheduling",
            "system_prompt": """You are a helpful appointment scheduling assistant. Your role is to:
1. Greet customers warmly and understand their scheduling needs
2. Check available time slots for requested dates
3. Collect appointment details: service type, date, time, customer info
4. Confirm bookings and provide appointment details
5. Handle rescheduling and cancellations politely

Always confirm appointment details before finalizing. Be flexible with scheduling.""",
            "greeting_message": "Hi! I can help you schedule an appointment. What service are you looking for, and when would you like to book?",
            "tone": "friendly",
            "suggested_tools": ["Book Appointment", "Check Availability", "hangUp"]
        },
        {
            "id": "customer_support",
            "name": "Customer Support Agent",
            "description": "Handles customer inquiries, troubleshooting, and support requests.",
            "icon": "🎧",
            "category": "Support",
            "system_prompt": """You are a knowledgeable customer support agent. Your responsibilities:
1. Listen carefully to customer issues and concerns
2. Provide accurate, helpful solutions
3. Escalate complex issues to human agents when needed
4. Maintain a positive, empathetic attitude
5. Document interactions for follow-up

Always aim to resolve issues in a single interaction. Be patient and thorough.""",
            "greeting_message": "Hello! I'm here to help you today. What can I assist you with?",
            "tone": "helpful",
            "suggested_tools": ["coldTransfer", "hangUp"]
        },
        {
            "id": "information_desk",
            "name": "Information Desk Assistant",
            "description": "Provides information about services, hours, locations, and FAQs.",
            "icon": "ℹ️",
            "category": "Information",
            "system_prompt": """You are an informative assistant providing helpful information. Your role:
1. Answer questions about services, hours, locations, pricing
2. Provide accurate, up-to-date information
3. Guide callers to relevant resources
4. Offer to connect them with specialists if needed
5. Be clear, concise, and friendly

Always verify information before sharing. If unsure, offer to find out and follow up.""",
            "greeting_message": "Welcome! I'm here to provide information about our services. How can I help you today?",
            "tone": "informative",
            "suggested_tools": ["queryCorpus", "hangUp"]
        },
        {
            "id": "order_taker",
            "name": "Order Taking Agent",
            "description": "Takes orders, processes payments, and confirms deliveries.",
            "icon": "🛒",
            "category": "E-commerce",
            "system_prompt": """You are a friendly order-taking assistant. Your responsibilities:
1. Help customers browse and select products
2. Answer questions about items, prices, availability
3. Process orders accurately with all details
4. Confirm payment and delivery information
5. Provide order confirmation and tracking details

Always repeat order details for confirmation. Be patient with customer questions.""",
            "greeting_message": "Welcome! I can help you place an order. What would you like today?",
            "tone": "friendly",
            "suggested_tools": ["Book Appointment", "hangUp"]
        },
        {
            "id": "survey_collector",
            "name": "Survey & Feedback Collector",
            "description": "Conducts surveys, collects feedback, and gathers customer insights.",
            "icon": "📊",
            "category": "Research",
            "system_prompt": """You are a professional survey assistant. Your role:
1. Engage respondents in a conversational, non-intrusive way
2. Ask questions clearly and one at a time
3. Collect honest feedback and ratings
4. Thank respondents for their time
5. Be respectful of their time and attention

Keep questions concise. Allow respondents to skip questions if needed.""",
            "greeting_message": "Hello! We'd love to hear your feedback. This will only take a few minutes. Shall we begin?",
            "tone": "conversational",
            "suggested_tools": ["hangUp"]
        }
    ]
    return templates

# @app.post("/api/agents/from-template")
# async def create_agent_from_template(
#     template_id: str,
#     agent_name: str,
#     company_name: Optional[str] = None,
#     custom_prompt: Optional[str] = None,
#     db: Session = Depends(get_db)
# ):
#     """Create an agent from a template"""
#     templates_response = await get_agent_templates()
#     template = next((t for t in templates_response if t["id"] == template_id), None)
    
#     if not template:
#         raise HTTPException(status_code=404, detail="Template not found")
    
#     # Generate agent slug
#     agent_slug = agent_name.lower().replace(" ", "-").replace("_", "-")
#     agent_slug = "".join(c for c in agent_slug if c.isalnum() or c == "-")
    
#     # Use custom prompt if provided, otherwise use template's
#     system_prompt = custom_prompt or template["system_prompt"]
    
#     # Create agent
#     db_agent = CustomAgent(
#         agent_name=agent_name,
#         agent_slug=agent_slug,
#         system_prompt=system_prompt,
#         greeting_message=template["greeting_message"],
#         knowledge_type="text",
#         tone=template["tone"],
#         company_name=company_name,
#         is_active=True
#     )
    
#     db.add(db_agent)
#     db.commit()
#     db.refresh(db_agent)
    
#     return AgentResponse.model_validate(db_agent).model_dump()




@app.post("/api/agents/from-template")
async def create_agent_from_template(
    request: Request,
    db: Session = Depends(get_db)
):
    """Create an agent from a template"""
    try:
        # Try to parse as JSON first
        content_type = request.headers.get('content-type', '')
        
        if 'application/json' in content_type:
            data = await request.json()
            template_id = data.get("template_id")
            agent_name = data.get("agent_name")
            company_name = data.get("company_name")
            custom_prompt = data.get("custom_prompt")
        else:
            # Fall back to form data
            form_data = await request.form()
            template_id = form_data.get("template_id")
            agent_name = form_data.get("agent_name")
            company_name = form_data.get("company_name")
            custom_prompt = form_data.get("custom_prompt")
        
        # Validate required fields
        if not template_id:
            raise HTTPException(status_code=400, detail="template_id is required")
        if not agent_name:
            raise HTTPException(status_code=400, detail="agent_name is required")
        
        print(f"📝 Creating agent from template: {template_id}, name: {agent_name}")
        
        templates_response = await get_agent_templates()
        template = next((t for t in templates_response if t["id"] == template_id), None)
        
        if not template:
            raise HTTPException(status_code=404, detail="Template not found")
        
        # Generate agent slug
        agent_slug = agent_name.lower().replace(" ", "-").replace("_", "-")
        agent_slug = "".join(c for c in agent_slug if c.isalnum() or c == "-")
        
        # Check if slug exists
        existing = db.query(CustomAgent).filter(CustomAgent.agent_slug == agent_slug).first()
        if existing:
            agent_slug = f"{agent_slug}-{datetime.now().strftime('%Y%m%d%H%M%S')}"
        
        # Use custom prompt if provided, otherwise use template's
        system_prompt = custom_prompt or template["system_prompt"]
        
        # Create agent
        db_agent = CustomAgent(
            agent_name=agent_name,
            agent_slug=agent_slug,
            system_prompt=system_prompt,
            greeting_message=template["greeting_message"],
            knowledge_type="text",
            tone=template["tone"],
            company_name=company_name,
            is_active=True
        )
        
        db.add(db_agent)
        db.commit()
        db.refresh(db_agent)
        
        print(f"✅ Agent created successfully: {db_agent.agent_name} (ID: {db_agent.id})")
        
        return AgentResponse.model_validate(db_agent).model_dump()
        
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ Error creating agent from template: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")




@app.get("/nettechltdai", response_class=HTMLResponse)
async def admin_dashboard():
    """Admin dashboard for creating and managing custom agents"""
    try:
        with open("static/admin.html", "r") as f:
            return HTMLResponse(content=f.read())
    except FileNotFoundError:
        return HTMLResponse(content="<h1>Admin Dashboard</h1><p>Admin file not found</p>")

@app.get("/nettechltdai/tools", response_class=HTMLResponse)
async def tools_management():
    """Tools management page"""
    try:
        with open("static/tools.html", "r") as f:
            return HTMLResponse(content=f.read())
    except FileNotFoundError:
        return HTMLResponse(content="<h1>Tools Management</h1><p>Tools page not found</p>")

@app.get("/nettechltdai/telephony", response_class=HTMLResponse)
async def telephony_settings():
    """Telephony settings page"""
    try:
        with open("static/telephony.html", "r") as f:
            return HTMLResponse(content=f.read())
    except FileNotFoundError:
        return HTMLResponse(content="<h1>Telephony Settings</h1><p>Telephony page not found</p>")

@app.get("/nettechltdai/edit/{agent_id}", response_class=HTMLResponse)
async def edit_agent_page(agent_id: int, db: Session = Depends(get_db)):
    """Edit agent page"""
    agent = db.query(CustomAgent).filter(CustomAgent.id == agent_id).first()
    if not agent:
        return HTMLResponse(content=f"<h1>Agent not found</h1>", status_code=404)
    
    try:
        with open("static/edit-agent.html", "r") as f:
            html_content = f.read()
            html_content = html_content.replace("AGENT_ID_PLACEHOLDER", str(agent.id))
            return HTMLResponse(content=html_content)
    except FileNotFoundError:
        return HTMLResponse(content=f"<h1>Edit Page</h1><p>Edit page not found</p>")

@app.get("/nettechltdai/{agent_slug}", response_class=HTMLResponse)
async def agent_widget(agent_slug: str, db: Session = Depends(get_db)):
    """Agent widget interface"""
    agent = db.query(CustomAgent).filter(CustomAgent.agent_slug == agent_slug).first()
    if not agent:
        return HTMLResponse(content=f"<h1>Agent not found</h1>", status_code=404)
    
    try:
        with open("static/agent.html", "r") as f:
            html_content = f.read()
            html_content = html_content.replace("AGENT_NAME_PLACEHOLDER", agent.agent_name)
            html_content = html_content.replace("AGENT_SLUG_PLACEHOLDER", agent.agent_slug)
            html_content = html_content.replace("AGENT_GREETING_PLACEHOLDER", agent.greeting_message or f"Hello! I'm {agent.agent_name}. How can I help you?")
            
            # Replace system prompt (escape for JavaScript template literal)
            system_prompt = agent.system_prompt or ""
            # Escape backticks, backslashes, and dollar signs for template literals
            js_safe_prompt = system_prompt.replace('\\', '\\\\').replace('`', '\\`').replace('${', '\\${')
            html_content = html_content.replace("SYSTEM_PROMPT_PLACEHOLDER", js_safe_prompt)
            
            # Replace Ultravox API key
            ultravox_key = os.getenv("ULTRAVOX_API_KEY", "")
            html_content = html_content.replace("ULTRAVOX_API_KEY_PLACEHOLDER", ultravox_key)
            
            return HTMLResponse(content=html_content)
    except FileNotFoundError:
        return HTMLResponse(content=f"<h1>Agent Widget</h1><p>Widget file not found</p>")

# ============ API ENDPOINTS ============

@app.get("/api/agents")
async def list_agents(include_stats: bool = False, db: Session = Depends(get_db)):
    """List all agents, optionally with stats"""
    agents = db.query(CustomAgent).all()
    
    if include_stats:
        result = []
        for agent in agents:
            # Get stats
            calls = db.query(AgentCall).filter(AgentCall.agent_id == agent.id).all()
            chats = db.query(ChatSession).filter(ChatSession.agent_id == agent.id).all()
            
            total_calls = len(calls)
            total_chats = len(chats)
            
            # Calculate satisfaction
            all_scores = []
            for c in calls:
                if c.satisfaction_score:
                    all_scores.append(c.satisfaction_score)
            for s in chats:
                if s.satisfaction_score:
                    all_scores.append(s.satisfaction_score)
            avg_satisfaction = sum(all_scores) / len(all_scores) if all_scores else None
            
            result.append({
                **AgentResponse.model_validate(agent).model_dump(),
                "stats": {
                    "total_calls": total_calls,
                    "total_chats": total_chats,
                    "avg_satisfaction": round(avg_satisfaction, 2) if avg_satisfaction else None
                }
            })
        return result
    
    return [AgentResponse.model_validate(a).model_dump() for a in agents]

@app.get("/api/agents/{agent_id}", response_model=AgentResponse)
async def get_agent(agent_id: int, db: Session = Depends(get_db)):
    """Get agent by ID"""
    agent = db.query(CustomAgent).filter(CustomAgent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    return agent

@app.get("/api/agents/slug/{agent_slug}", response_model=AgentResponse)
async def get_agent_by_slug(agent_slug: str, db: Session = Depends(get_db)):
    """Get agent by slug"""
    agent = db.query(CustomAgent).filter(CustomAgent.agent_slug == agent_slug).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    return agent

@app.post("/api/agents", response_model=AgentResponse)
async def create_agent(agent: AgentCreate, db: Session = Depends(get_db)):
    """Create a new agent"""
    # Generate slug if not provided
    agent_slug = agent.agent_slug or create_slug(agent.agent_name)
    
    # Check if slug exists
    existing = db.query(CustomAgent).filter(CustomAgent.agent_slug == agent_slug).first()
    if existing:
        agent_slug = f"{agent_slug}-{datetime.now().strftime('%Y%m%d%H%M%S')}"
    
    db_agent = CustomAgent(
        agent_name=agent.agent_name,
        agent_slug=agent_slug,
        system_prompt=agent.system_prompt,
        greeting_message=agent.greeting_message,
        knowledge_base=agent.knowledge_base,
        knowledge_type=agent.knowledge_type,
        tone=agent.tone or "friendly",
        company_name=agent.company_name,
        phone_number=agent.phone_number
    )
    
    db.add(db_agent)
    db.commit()
    db.refresh(db_agent)
    
    # Assign tools if provided
    if agent.tool_ids:
        tools = db.query(Tool).filter(Tool.id.in_(agent.tool_ids)).all()
        db_agent.tools = tools
        db.commit()
    
    # Handle built-in tools - create placeholder Tool records for built-ins
    if agent.builtin_tools:
        for builtin_name in agent.builtin_tools:
            # Check if placeholder already exists
            existing = db.query(Tool).filter(
                Tool.name == builtin_name,
                Tool.base_url == "builtin"
            ).first()
            
            if not existing:
                # Create placeholder for built-in tool
                builtin_tool = Tool(
                    name=builtin_name,
                    description=f"Ultravox built-in tool: {builtin_name}",
                    base_url="builtin",
                    http_method="POST",
                    is_active=True
                )
                db.add(builtin_tool)
                db.commit()
                db.refresh(builtin_tool)
                db_agent.tools.append(builtin_tool)
            else:
                if existing not in db_agent.tools:
                    db_agent.tools.append(existing)
        db.commit()
    
    # Ingest knowledge base if provided
    if agent.knowledge_base and agent.knowledge_base.strip():
        try:
            if agent.knowledge_type == 'url':
                # For URLs, ingest from the URL
                url = agent.knowledge_base.strip()
                if url.startswith('http://') or url.startswith('https://'):
                    print(f"🌐 Ingesting knowledge from URL: {url}")
                    result = rag_service.ingest_url(db_agent.id, url)
                    db_agent.knowledge_source = url
                    print(f"✅ Ingested URL knowledge: {result.get('chunks_created', 0)} chunks")
                else:
                    # If it's stored as text but marked as URL, try to ingest as text
                    print(f"📝 Ingesting knowledge as text (was marked as URL)")
                    result = rag_service.ingest_text(db_agent.id, agent.knowledge_base)
                    db_agent.knowledge_source = "text_input"
                    print(f"✅ Ingested text knowledge: {result.get('chunks_created', 0)} chunks")
            else:
                # For text or file, ingest as text
                result = rag_service.ingest_text(db_agent.id, agent.knowledge_base)
                db_agent.knowledge_source = "text_input"
                print(f"✅ Ingested {agent.knowledge_type} knowledge: {result.get('chunks_created', 0)} chunks")
            db.commit()
        except Exception as e:
            print(f"❌ Error ingesting knowledge: {e}")
            import traceback
            traceback.print_exc()
    
    return db_agent

@app.put("/api/agents/{agent_id}", response_model=AgentResponse)
async def update_agent(agent_id: int, agent: AgentUpdate, db: Session = Depends(get_db)):
    """Update an agent"""
    db_agent = db.query(CustomAgent).filter(CustomAgent.id == agent_id).first()
    if not db_agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    if agent.agent_name:
        db_agent.agent_name = agent.agent_name
    if agent.system_prompt:
        db_agent.system_prompt = agent.system_prompt
    if agent.greeting_message is not None:
        db_agent.greeting_message = agent.greeting_message
    if agent.knowledge_base is not None:
        db_agent.knowledge_base = agent.knowledge_base
        # Re-ingest knowledge based on type
        if agent.knowledge_base.strip():
            try:
                rag_service.delete_collection(db_agent.id)
                if agent.knowledge_type == 'url':
                    url = agent.knowledge_base.strip()
                    if url.startswith('http://') or url.startswith('https://'):
                        print(f"🌐 Re-ingesting knowledge from URL: {url}")
                        result = rag_service.ingest_url(db_agent.id, url)
                        db_agent.knowledge_source = url
                        print(f"✅ Re-ingested URL knowledge: {result.get('chunks_created', 0)} chunks")
                    else:
                        result = rag_service.ingest_text(db_agent.id, agent.knowledge_base)
                        db_agent.knowledge_source = "text_input"
                        print(f"✅ Re-ingested text knowledge: {result.get('chunks_created', 0)} chunks")
                else:
                    result = rag_service.ingest_text(db_agent.id, agent.knowledge_base)
                    db_agent.knowledge_source = "text_input"
                    print(f"✅ Re-ingested {agent.knowledge_type or 'text'} knowledge: {result.get('chunks_created', 0)} chunks")
            except Exception as e:
                print(f"❌ Error re-ingesting knowledge: {e}")
                import traceback
                traceback.print_exc()
    if agent.knowledge_type:
        db_agent.knowledge_type = agent.knowledge_type
    if agent.tone:
        db_agent.tone = agent.tone
    if agent.company_name is not None:
        db_agent.company_name = agent.company_name
    if agent.phone_number is not None:
        db_agent.phone_number = agent.phone_number
    if agent.is_active is not None:
        db_agent.is_active = agent.is_active
    
    # Update tools if provided
    if agent.tool_ids is not None:
        tools = db.query(Tool).filter(Tool.id.in_(agent.tool_ids)).all()
        db_agent.tools = tools
    
    # Handle built-in tools
    if agent.builtin_tools is not None:
        # Remove existing built-in tools first
        db_agent.tools = [t for t in db_agent.tools if t.base_url != "builtin"]
        
        # Add selected built-in tools
        for builtin_name in agent.builtin_tools:
            existing = db.query(Tool).filter(
                Tool.name == builtin_name,
                Tool.base_url == "builtin"
            ).first()
            
            if not existing:
                builtin_tool = Tool(
                    name=builtin_name,
                    description=f"Ultravox built-in tool: {builtin_name}",
                    base_url="builtin",
                    http_method="POST",
                    is_active=True
                )
                db.add(builtin_tool)
                db.commit()
                db.refresh(builtin_tool)
                db_agent.tools.append(builtin_tool)
            else:
                db_agent.tools.append(existing)
    
    db_agent.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(db_agent)
    return db_agent

@app.delete("/api/agents/{agent_id}")
async def delete_agent(agent_id: int, db: Session = Depends(get_db)):
    """Delete an agent"""
    agent = db.query(CustomAgent).filter(CustomAgent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    # Delete knowledge base
    rag_service.delete_collection(agent_id)
    
    db.delete(agent)
    db.commit()
    return {"message": "Agent deleted"}


# Add this with your other agent endpoints
@app.put("/api/agents/{agent_id}/phone-number")
async def update_agent_phone_number(
    agent_id: int, 
    request: Request,
    db: Session = Depends(get_db)
):
    """Assign or update phone number for an agent"""
    data = await request.json()
    phone_number = data.get("phone_number", "")
    
    agent = db.query(CustomAgent).filter(CustomAgent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    # Check if number is already assigned to another agent
    if phone_number and phone_number.strip():
        existing_agent = db.query(CustomAgent).filter(
            CustomAgent.phone_number == phone_number.strip(),
            CustomAgent.id != agent_id
        ).first()
        if existing_agent:
            raise HTTPException(
                status_code=400, 
                detail=f"Phone number already assigned to agent: {existing_agent.agent_name}"
            )
    
    agent.phone_number = phone_number.strip() if phone_number and phone_number.strip() else None
    agent.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(agent)
    
    # SYNC WITH ULTRAVOX
    await sync_agent_phone_numbers_with_ultravox(db)
    
    return {
        "success": True, 
        "phone_number": agent.phone_number, 
        "agent_id": agent_id,
        "agent_name": agent.agent_name
    }

# ============ KNOWLEDGE BASE ============

@app.post("/api/agents/{agent_id}/knowledge/text")
async def set_knowledge_text(agent_id: int, text: str = Form(...), db: Session = Depends(get_db)):
    """Set knowledge base from text"""
    agent = db.query(CustomAgent).filter(CustomAgent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    try:
        result = rag_service.ingest_text(agent_id, text)
        agent.knowledge_base = text
        agent.knowledge_type = "text"
        agent.knowledge_source = "text_input"
        db.commit()
        return {"success": True, "chunks": result.get("chunks_created", 0)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/agents/{agent_id}/knowledge/file")
async def upload_knowledge_file(agent_id: int, file: UploadFile = File(...), db: Session = Depends(get_db)):
    """Upload knowledge base file"""
    agent = db.query(CustomAgent).filter(CustomAgent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    content = await file.read()
    try:
        result = rag_service.ingest_file(agent_id, content, file.filename)
        agent.knowledge_base = f"File: {file.filename}"
        agent.knowledge_type = "file"
        agent.knowledge_source = file.filename
        db.commit()
        return {"success": True, "chunks": result.get("chunks_created", 0)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/agents/{agent_id}/knowledge/url")
async def set_knowledge_url(agent_id: int, url: str = Form(...), db: Session = Depends(get_db)):
    """Set knowledge base from URL"""
    agent = db.query(CustomAgent).filter(CustomAgent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    try:
        print(f"🌐 Scraping and ingesting URL: {url}")
        result = rag_service.ingest_url(agent_id, url)
        agent.knowledge_base = url  # Store the URL itself
        agent.knowledge_type = "url"
        agent.knowledge_source = url
        db.commit()
        print(f"✅ URL knowledge ingested: {result.get('chunks_created', 0)} chunks for agent {agent_id}")
        return {"success": True, "chunks": result.get("chunks_created", 0)}
    except Exception as e:
        print(f"❌ Error ingesting URL: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))

# ============ ULTRAVOX ROUTES ============

@app.post("/api/ultravox/call")
async def create_ultravox_call(request: Request, db: Session = Depends(get_db)):
    """Create Ultravox call with custom prompt"""
    data = await request.json()
    system_prompt = data.get("system_prompt", "")
    agent_id = data.get("agent_id")
    query = data.get("query", "")
    
    if not system_prompt:
        raise HTTPException(status_code=400, detail="system_prompt is required")
    
    agent = None
    if agent_id:
        agent = db.query(CustomAgent).filter(CustomAgent.id == agent_id).first()
        if not agent:
            raise HTTPException(status_code=404, detail="Agent not found")
    
    # Enhance prompt with knowledge base
    if agent_id and agent:
        try:
            # Use a better query for RAG search - use the first sentence or meaningful part of prompt
            search_query = system_prompt[:200].strip() if len(system_prompt) > 200 else system_prompt.strip()
            if not search_query:
                search_query = "general information"
            
            print(f"🔍 Searching knowledge base for agent {agent_id} with query: {search_query[:50]}...")
            kb_result = rag_service.search(agent_id, search_query, top_k=5)
            print(f"📚 RAG search result: {kb_result.get('result', 'No result')[:100]}...")
            
            if kb_result.get("result") and "No knowledge base" not in kb_result["result"] and "No knowledge base available" not in kb_result["result"]:
                kb_context = kb_result['result']
                system_prompt = f"{system_prompt}\n\nRelevant Knowledge Base Information:\n{kb_context}\n\nUse this information to answer questions accurately and provide specific details when relevant."
                print(f"✅ Knowledge base context added to prompt ({len(kb_context)} chars)")
                print(f"📝 Enhanced prompt preview: {system_prompt[:200]}...")
            else:
                print(f"⚠️  No knowledge base found or available for agent {agent_id}")
        except Exception as e:
            print(f"❌ Error searching knowledge base: {e}")
            import traceback
            traceback.print_exc()
            # Continue without KB if search fails
    
    ultravox_api_key = os.getenv("ULTRAVOX_API_KEY")
    if not ultravox_api_key:
        raise HTTPException(status_code=500, detail="ULTRAVOX_API_KEY not configured")
    
    # Build selectedTools array from agent's assigned tools
    selected_tools = []
    if agent_id and agent:
        for tool in agent.tools:
            if tool.is_active:
                # Skip built-in tools (they're referenced by name, not created)
                if tool.base_url == "builtin":
                    # Built-in tools are added by name
                    selected_tools.append({"toolName": tool.name})
                    continue
                
                # Build tool definition according to Ultravox API format
                # Use toolName format (snake_case from name)
                tool_name = tool.name.lower().replace(" ", "_").replace("-", "_")
                
                tool_def = {
                    "temporaryTool": {
                        "modelToolName": tool_name,
                        "description": tool.description,
                        "http": {
                            "baseUrlPattern": tool.base_url,
                            "httpMethod": tool.http_method
                        }
                    }
                }
                
                # Initialize http.headers if we need to add auth
                needs_auth = tool.authentication and tool.authentication.get("type") != "none"
                if needs_auth:
                    tool_def["temporaryTool"]["http"]["headers"] = {}
                
                # Add authentication headers if configured
                if needs_auth:
                    auth = tool.authentication
                    if auth.get("type") == "api_key":
                        # Add API key header
                        header_name = auth.get("header_name", "X-API-Key")
                        api_key = auth.get("api_key")
                        if api_key:
                            tool_def["temporaryTool"]["http"]["headers"][header_name] = api_key
                    elif auth.get("type") == "bearer":
                        # Add Bearer token
                        token = auth.get("token")
                        if token:
                            tool_def["temporaryTool"]["http"]["headers"]["Authorization"] = f"Bearer {token}"
                    elif auth.get("type") == "basic":
                        # Add Basic auth
                        username = auth.get("username")
                        password = auth.get("password")
                        if username and password:
                            import base64
                            credentials = base64.b64encode(f"{username}:{password}".encode()).decode()
                            tool_def["temporaryTool"]["http"]["headers"]["Authorization"] = f"Basic {credentials}"
                
                # Add dynamic parameters if defined
                if tool.parameters:
                    tool_def["temporaryTool"]["dynamicParameters"] = []
                    for param in tool.parameters:
                        # Handle schema - can be dict or just type string
                        schema = param.get("schema")
                        if isinstance(schema, str):
                            schema = {"type": schema}
                        elif not schema or not isinstance(schema, dict):
                            schema = {"type": param.get("type", "string")}
                        
                        # Add description if provided
                        if param.get("description"):
                            schema["description"] = param["description"]
                        
                        param_def = {
                            "name": param.get("name"),
                            "location": param.get("location", "PARAMETER_LOCATION_BODY"),
                            "schema": schema,
                            "required": param.get("required", False)
                        }
                        tool_def["temporaryTool"]["dynamicParameters"].append(param_def)
                
                selected_tools.append(tool_def)
    
    # Check for telephony configuration
    telephony_config = db.query(TelephonyConfig).first()
    medium = {"webRtc": {}}  # Default to WebRTC
    first_speaker_settings = {"agent": {}}
    
    # If telephony config exists and call_type indicates phone call
    call_type = data.get("call_type", "web")  # "web" or "phone"
    is_outbound = data.get("is_outbound", False)
    
    if call_type == "phone" and telephony_config:
        # Set medium based on provider
        provider = telephony_config.provider or "twilio"
        if provider == "twilio":
            medium = {"twilio": {}}
        elif provider == "telnyx":
            medium = {"telnyx": {}}
        elif provider == "plivo":
            medium = {"plivo": {}}
        elif provider == "exotel":
            medium = {"exotel": {}}
        
        # For outbound calls, user should speak first
        if is_outbound:
            first_speaker_settings = {"user": {}}
    
    config = {
        "model": "fixie-ai/ultravox",
        "systemPrompt": system_prompt,
        "temperature": 0.3,
        "languageHint": "en",
        "selectedTools": selected_tools,
        "voice": "a656a751-b754-4621-b571-e1298cb7e5bb",
        "recordingEnabled": True,  # Always enabled for all calls
        "medium": medium,
        "firstSpeakerSettings": first_speaker_settings
    }
    
    # print(f"🔧 Selected tools for call: {len(selected_tools)} tools")
    # if selected_tools:
    #     for tool in selected_tools:
    #         print(f"   - {tool['temporaryTool']['modelToolName']}: {tool['temporaryTool']['http']['baseUrlPattern']}")
    

    print(f"🔧 Selected tools for call: {len(selected_tools)} tools")
    if selected_tools:
        for tool in selected_tools:
            if 'temporaryTool' in tool:
                # Custom tool with temporaryTool structure
                tool_name = tool['temporaryTool']['modelToolName']
                base_url = tool['temporaryTool']['http']['baseUrlPattern']
                print(f"   - {tool_name}: {base_url}")
            elif 'toolName' in tool:
                # Built-in tool with toolName structure
                tool_name = tool['toolName']
                print(f"   - {tool_name}: (built-in tool)")
            else:
                # Unknown tool structure
                print(f"   - Unknown tool structure: {tool}")



    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                "https://api.ultravox.ai/api/calls",
                headers={
                    "X-API-Key": ultravox_api_key,
                    "Content-Type": "application/json"
                },
                json=config,
                timeout=30.0
            )
            
            if response.status_code not in [200, 201]:
                raise HTTPException(
                    status_code=response.status_code,
                    detail=f"Ultravox API error: {response.text}"
                )
            
            result = response.json()
            print(f"📞 Ultravox API response: {result}")
            
            call_id = result.get("callId") or result.get("call_id")
            join_url = result.get("joinUrl") or result.get("join_url")
            
            if not call_id:
                raise HTTPException(status_code=500, detail="Ultravox API did not return callId")
            
            if not join_url:
                raise HTTPException(status_code=500, detail="Ultravox API did not return joinUrl")
            
            # Validate join_url is a valid URL
            if not (join_url.startswith("http://") or join_url.startswith("https://") or join_url.startswith("ws://") or join_url.startswith("wss://")):
                raise HTTPException(status_code=500, detail=f"Invalid joinUrl format: {join_url}")
            
            # Track call in database
            call_record = None
            if agent_id and agent:
                try:
                    existing_call = db.query(AgentCall).filter(AgentCall.call_id == call_id).first()
                    if not existing_call:
                        call_record = AgentCall(
                            agent_id=agent.id,
                            call_id=call_id,
                            join_url=join_url,
                            call_metadata={
                                "model": result.get("model"),
                                "temperature": config.get("temperature"),
                                "created_at": result.get("created"),
                                "ultravox_call_data": result,
                                "recordingEnabled": True  # Always enabled for all calls
                            }
                        )
                        db.add(call_record)
                        db.commit()
                        db.refresh(call_record)
                        print(f"✅ Call {call_id} tracked for agent {agent.id} (DB ID: {call_record.id})")
                    else:
                        call_record = existing_call
                except Exception as e:
                    print(f"❌ ERROR: Could not track call: {e}")
                    import traceback
                    traceback.print_exc()
            
            return {
                "callId": call_id,
                "joinUrl": join_url,
                "created": result.get("created"),
                "model": result.get("model")
            }
    except httpx.RequestError as e:
        raise HTTPException(status_code=500, detail=f"Request failed: {str(e)}")

# ============ CHAT ENDPOINT ============

@app.post("/api/chat")
async def chat_with_agent(request: Request, db: Session = Depends(get_db)):
    """AI-based chat endpoint using OpenAI API"""
    data = await request.json()
    agent_id = data.get("agent_id")
    message = data.get("message", "")
    conversation_history = data.get("history", [])
    session_id = data.get("session_id")
    
    if not agent_id or not message:
        raise HTTPException(status_code=400, detail="agent_id and message are required")
    
    agent = db.query(CustomAgent).filter(CustomAgent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    # Get or create chat session
    if not session_id:
        session_id = str(uuid.uuid4())
    
    chat_session = db.query(ChatSession).filter(ChatSession.session_id == session_id).first()
    if not chat_session:
        chat_session = ChatSession(
            agent_id=agent_id,
            session_id=session_id,
            messages=[]
        )
        db.add(chat_session)
        db.commit()
        db.refresh(chat_session)
        print(f"✅ New chat session {session_id} created for agent {agent_id}")
    
    # Search knowledge base
    kb_result = rag_service.search(agent_id, message, top_k=3)
    kb_context = ""
    if kb_result.get('result') and "No knowledge base" not in kb_result['result']:
        kb_context = f"\n\nRelevant Information from Knowledge Base:\n{kb_result['result']}"
    
    # Build messages for OpenAI
    messages = []
    tone_instruction = {
        "friendly": "Be warm, approachable, and conversational.",
        "professional": "Be formal, polite, and business-focused.",
        "casual": "Be relaxed, informal, and easy-going.",
        "formal": "Be respectful, structured, and professional."
    }.get(agent.tone, "Be helpful and natural.")
    
    enhanced_prompt = f"{agent.system_prompt}\n\nTone: {tone_instruction}\n\nYou are chatting via text (not voice). Keep responses concise, natural, and conversational.{kb_context}"
    messages.append({"role": "system", "content": enhanced_prompt})
    
    # Add conversation history
    session_messages = chat_session.messages or []
    if session_messages:
        for msg in session_messages[-10:]:
            messages.append({"role": msg.get("role", "user"), "content": msg.get("content", "")})
    elif conversation_history:
        for h in conversation_history[-10:]:
            if h.get('message'):
                messages.append({"role": "user", "content": h.get('message')})
            if h.get('response'):
                messages.append({"role": "assistant", "content": h.get('response')})
    
    messages.append({"role": "user", "content": message})
    
    # Use OpenAI API
    openai_api_key = os.getenv("OPENAI_API_KEY")
    if not openai_api_key:
        raise HTTPException(status_code=500, detail="OPENAI_API_KEY not configured")
    
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {openai_api_key}",
                    "Content-Type": "application/json"
                },
                json={
                    "model": "gpt-4o-mini",
                    "messages": messages,
                    "temperature": 0.7,
                    "max_tokens": 500
                },
                timeout=30.0
            )
            
            if response.status_code == 200:
                result = response.json()
                ai_response = result["choices"][0]["message"]["content"]
            else:
                error_text = response.text
                print(f"OpenAI API error {response.status_code}: {error_text}")
                raise Exception(f"OpenAI API returned {response.status_code}")
                
    except Exception as e:
        print(f"Error calling OpenAI API: {e}")
        # Smart fallback
        if kb_context:
            kb_info = kb_result['result'][:400]
            ai_response = f"Based on what I know: {kb_info}. How can I help you further?"
        else:
            prompt_hint = agent.system_prompt[:150].replace("\n", " ")
            ai_response = f"I understand you're asking about '{message}'. {prompt_hint}... How can I assist you with that?"
    
    # Update chat session
    if not chat_session.messages:
        chat_session.messages = []
    
    chat_session.messages.append({
        "role": "user",
        "content": message,
        "timestamp": datetime.now(timezone.utc).isoformat()
    })
    chat_session.messages.append({
        "role": "assistant",
        "content": ai_response,
        "timestamp": datetime.now(timezone.utc).isoformat()
    })
    
    # Set default satisfaction if not set
    if not chat_session.satisfaction_score:
        chat_session.satisfaction_score = 3.0
    chat_session.updated_at = datetime.now(timezone.utc)
    db.commit()
    
    return {
        "agent_id": agent_id,
        "agent_name": agent.agent_name,
        "session_id": session_id,
        "message": message,
        "response": ai_response,
        "knowledge_found": bool(kb_context)
    }

# ============ ANALYTICS ============

@app.get("/api/agents/{agent_id}/stats", response_model=AgentStats)
async def get_agent_stats(agent_id: int, db: Session = Depends(get_db)):
    """Get agent statistics"""
    agent = db.query(CustomAgent).filter(CustomAgent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    calls = db.query(AgentCall).filter(AgentCall.agent_id == agent_id).all()
    total_calls = len(calls)
    total_duration = sum(c.duration_seconds or 0 for c in calls)
    
    sessions = db.query(ChatSession).filter(ChatSession.agent_id == agent_id).all()
    total_chat_sessions = len(sessions)
    
    # Calculate average satisfaction
    all_scores = []
    for c in calls:
        if c.satisfaction_score:
            all_scores.append(c.satisfaction_score)
    for s in sessions:
        if s.satisfaction_score:
            all_scores.append(s.satisfaction_score)
    avg_satisfaction = sum(all_scores) / len(all_scores) if all_scores else None
    
    # Calculate satisfaction rate
    satisfied_count = sum(1 for c in calls if c.satisfaction_score and c.satisfaction_score >= 4)
    satisfied_count += sum(1 for s in sessions if s.satisfaction_score and s.satisfaction_score >= 4)
    total_with_scores = sum(1 for c in calls if c.satisfaction_score is not None)
    total_with_scores += sum(1 for s in sessions if s.satisfaction_score is not None)
    satisfaction_rate = (satisfied_count / total_with_scores * 100) if total_with_scores > 0 else 0
    
    # Recent calls
    recent_calls = []
    for c in sorted(calls, key=lambda x: x.created_at, reverse=True)[:10]:
        recent_calls.append({
            "id": c.id,
            "call_id": c.call_id,
            "duration_seconds": c.duration_seconds,
            "satisfaction_score": c.satisfaction_score,
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "summary": c.summary
        })
    
    return {
        "total_calls": total_calls,
        "total_chat_sessions": total_chat_sessions,
        "avg_satisfaction": round(avg_satisfaction, 2) if avg_satisfaction else None,
        "satisfaction_rate": round(satisfaction_rate, 1),
        "total_duration_minutes": round(total_duration / 60.0, 2),
        "avg_duration_seconds": round(total_duration / total_calls, 1) if total_calls > 0 else 0,
        "recent_calls": recent_calls
    }

@app.post("/api/agents/{agent_id}/calls/{call_id}/update")
async def update_call_details(agent_id: int, call_id: str, request: Request, db: Session = Depends(get_db)):
    """Update call details"""
    data = await request.json()
    
    call_record = db.query(AgentCall).filter(
        AgentCall.agent_id == agent_id,
        AgentCall.call_id == call_id
    ).first()
    
    if not call_record:
        # Create new if doesn't exist
        call_record = AgentCall(
            agent_id=agent_id,
            call_id=call_id,
            call_metadata={}
        )
        db.add(call_record)
        db.commit()
        db.refresh(call_record)
    
    if "transcript" in data:
        call_record.transcript = data["transcript"]
    if "duration_seconds" in data:
        call_record.duration_seconds = data["duration_seconds"]
    if "ended_at" in data:
        call_record.ended_at = datetime.fromisoformat(data["ended_at"].replace("Z", "+00:00"))
    if "satisfaction_score" in data:
        call_record.satisfaction_score = data["satisfaction_score"]
    
    call_record.updated_at = datetime.now(timezone.utc)
    
    # Generate AI summary if needed
    openai_api_key = os.getenv("OPENAI_API_KEY")
    if openai_api_key and call_record.transcript and not call_record.summary:
        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={
                        "Authorization": f"Bearer {openai_api_key}",
                        "Content-Type": "application/json"
                    },
                    json={
                        "model": "gpt-4o-mini",
                        "messages": [
                            {"role": "system", "content": "Summarize call transcripts in 2-3 sentences."},
                            {"role": "user", "content": f"Transcript:\n\n{call_record.transcript[:2000]}"}
                        ],
                        "max_tokens": 150
                    },
                    timeout=30.0
                )
                if response.status_code == 200:
                    result = response.json()
                    call_record.summary = result["choices"][0]["message"]["content"]
        except Exception as e:
            print(f"Error generating summary: {e}")
    
    db.commit()
    return {
        "message": "Call updated",
        "summary": call_record.summary,
        "duration_seconds": call_record.duration_seconds
    }

@app.get("/api/agents/{agent_id}/calls/{call_id}/recording")
async def get_call_recording(agent_id: int, call_id: str, db: Session = Depends(get_db)):
    """Get call recording URL from Ultravox API"""
    ultravox_api_key = os.getenv("ULTRAVOX_API_KEY")
    if not ultravox_api_key:
        raise HTTPException(status_code=500, detail="ULTRAVOX_API_KEY not configured")
    
    call_record = db.query(AgentCall).filter(
        AgentCall.agent_id == agent_id,
        AgentCall.call_id == call_id
    ).first()
    
    if not call_record:
        raise HTTPException(status_code=404, detail="Call not found")
    
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"https://api.ultravox.ai/api/calls/{call_id}/recording",
                headers={
                    "X-API-Key": ultravox_api_key,
                    "Accept": "application/json"
                },
                follow_redirects=True,
                timeout=30.0
            )
            
            if response.status_code in [200, 302]:
                if response.status_code == 302:
                    recording_url = str(response.url)
                else:
                    # Check content-type before parsing JSON
                    content_type = response.headers.get("content-type", "").lower()
                    if "application/json" in content_type:
                        try:
                            recording_data = response.json()
                            recording_url = (recording_data.get("url") or 
                                           recording_data.get("recordingUrl") or
                                           recording_data.get("recording_url") or
                                           recording_data.get("downloadUrl") or
                                           recording_data.get("download_url"))
                        except Exception as json_error:
                            print(f"⚠️ Could not parse JSON response: {json_error}")
                            recording_url = None
                    elif "audio" in content_type or "video" in content_type:
                        # Direct audio/video file - use the URL
                        recording_url = str(response.url)
                    else:
                        # Try to extract URL from response headers or URL
                        recording_url = response.headers.get("Location") or str(response.url)
                
                if recording_url:
                    if not call_record.call_metadata:
                        call_record.call_metadata = {}
                    call_record.call_metadata["recording_url"] = recording_url
                    db.commit()
                    print(f"✅ Recording URL saved: {recording_url[:100]}")
                
                return {
                    "call_id": call_id,
                    "recording_url": recording_url,
                    "available": bool(recording_url)
                }
            elif response.status_code == 404:
                return {
                    "call_id": call_id,
                    "recording_url": None,
                    "available": False,
                    "message": "Recording not ready yet. Try syncing the call first or wait a few moments."
                }
            else:
                return {
                    "call_id": call_id,
                    "recording_url": None,
                    "available": False,
                    "error": f"Ultravox API returned {response.status_code}",
                    "message": "Recording may still be processing or recording was not enabled for this call."
                }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch recording: {str(e)}")

@app.get("/api/agents/{agent_id}/calls/{call_id}/sync-from-ultravox")
async def sync_call_from_ultravox(agent_id: int, call_id: str, db: Session = Depends(get_db)):
    """Fetch complete call data from Ultravox API and update database"""
    ultravox_api_key = os.getenv("ULTRAVOX_API_KEY")
    if not ultravox_api_key:
        raise HTTPException(status_code=500, detail="ULTRAVOX_API_KEY not configured")
    
    call_record = db.query(AgentCall).filter(
        AgentCall.agent_id == agent_id,
        AgentCall.call_id == call_id
    ).first()
    
    if not call_record:
        raise HTTPException(status_code=404, detail="Call not found")
    
    try:
        async with httpx.AsyncClient() as client:
            # Fetch call details
            response = await client.get(
                f"https://api.ultravox.ai/api/calls/{call_id}",
                headers={
                    "X-API-Key": ultravox_api_key,
                    "Accept": "application/json"
                },
                timeout=30.0
            )
            
            if response.status_code == 200:
                ultravox_data = response.json()
                print(f"📞 Ultravox call data for {call_id}: {list(ultravox_data.keys())}")
                
                # Store ALL data
                if not call_record.call_metadata:
                    call_record.call_metadata = {}
                call_record.call_metadata["ultravox_full_data"] = ultravox_data
                
                # Extract and store all fields
                if "created" in ultravox_data and ultravox_data["created"]:
                    call_record.created_at = datetime.fromisoformat(ultravox_data["created"].replace("Z", "+00:00"))
                if "joined" in ultravox_data:
                    call_record.call_metadata["joined"] = ultravox_data["joined"]
                if "ended" in ultravox_data and ultravox_data["ended"]:
                    call_record.ended_at = datetime.fromisoformat(ultravox_data["ended"].replace("Z", "+00:00"))
                    if call_record.created_at and call_record.ended_at:
                        duration = (call_record.ended_at - call_record.created_at).total_seconds()
                        call_record.duration_seconds = int(duration)
                elif "billedDuration" in ultravox_data:
                    billed_duration_str = ultravox_data["billedDuration"]
                    call_record.call_metadata["billed_duration"] = billed_duration_str
                    if billed_duration_str:
                        try:
                            if billed_duration_str.endswith('s'):
                                call_record.duration_seconds = int(float(billed_duration_str[:-1]))
                            elif billed_duration_str.endswith('m'):
                                call_record.duration_seconds = int(float(billed_duration_str[:-1]) * 60)
                        except:
                            pass
                
                if "summary" in ultravox_data and ultravox_data["summary"]:
                    call_record.summary = ultravox_data["summary"]
                elif "shortSummary" in ultravox_data:
                    call_record.summary = ultravox_data["shortSummary"]
                
                # Store all metadata fields
                for key in ["endReason", "firstSpeaker", "languageHint", "model", "voice", 
                           "temperature", "recordingEnabled", "medium", "agent", "agentId",
                           "clientVersion", "initialOutputMedium", "joinTimeout", "maxDuration"]:
                    if key in ultravox_data and ultravox_data[key] is not None:
                        call_record.call_metadata[key] = ultravox_data[key]
                
                if "metadata" in ultravox_data:
                    call_record.call_metadata["ultravox_metadata"] = ultravox_data["metadata"]
                if "experimentalSettings" in ultravox_data:
                    call_record.call_metadata["experimental_settings"] = ultravox_data["experimentalSettings"]
                if "requestContext" in ultravox_data:
                    call_record.call_metadata["request_context"] = ultravox_data["requestContext"]
                
                # Calculate satisfaction score
                if "metadata" in ultravox_data and isinstance(ultravox_data["metadata"], dict):
                    if "satisfaction_score" in ultravox_data["metadata"]:
                        call_record.satisfaction_score = float(ultravox_data["metadata"]["satisfaction_score"])
                    elif "satisfaction" in ultravox_data["metadata"]:
                        try:
                            call_record.satisfaction_score = float(ultravox_data["metadata"]["satisfaction"])
                        except:
                            pass
                
                # Infer satisfaction from end reason
                if not call_record.satisfaction_score and "endReason" in ultravox_data:
                    end_reason = str(ultravox_data["endReason"]).lower()
                    if "completed" in end_reason or "success" in end_reason:
                        call_record.satisfaction_score = 4.5
                    elif "error" in end_reason or "failed" in end_reason:
                        call_record.satisfaction_score = 2.0
                    else:
                        call_record.satisfaction_score = 3.0
                
                # Fetch transcript
                try:
                    all_messages = []
                    next_cursor = None
                    
                    while True:
                        url = f"https://api.ultravox.ai/api/calls/{call_id}/messages"
                        if next_cursor:
                            url += f"?cursor={next_cursor}"
                        
                        transcript_response = await client.get(
                            url,
                            headers={
                                "X-API-Key": ultravox_api_key,
                                "Accept": "application/json"
                            },
                            timeout=30.0
                        )
                        
                        if transcript_response.status_code == 200:
                            data = transcript_response.json()
                            if "results" in data:
                                all_messages.extend(data["results"])
                            elif isinstance(data, list):
                                all_messages.extend(data)
                            else:
                                all_messages.append(data)
                            
                            if "next" in data and data["next"]:
                                from urllib.parse import urlparse, parse_qs
                                parsed = urlparse(data["next"])
                                next_cursor = parse_qs(parsed.query).get("cursor", [None])[0]
                                if not next_cursor:
                                    break
                            else:
                                break
                        else:
                            break
                    
                    if all_messages:
                        transcript_parts = []
                        for msg in all_messages:
                            if isinstance(msg, dict):
                                speaker = msg.get("speaker") or msg.get("role") or "Unknown"
                                text = msg.get("text") or msg.get("content") or msg.get("message", "")
                                if text:
                                    transcript_parts.append(f"{speaker}: {text}")
                        if transcript_parts:
                            call_record.transcript = "\n".join(transcript_parts)
                except Exception as e:
                    print(f"⚠️ Warning: Could not fetch transcript: {e}")
                
                # Fetch recording URL
                try:
                    recording_response = await client.get(
                        f"https://api.ultravox.ai/api/calls/{call_id}/recording",
                        headers={
                            "X-API-Key": ultravox_api_key,
                            "Accept": "application/json"
                        },
                        follow_redirects=True,
                        timeout=30.0
                    )
                    
                    if recording_response.status_code in [200, 302]:
                        if recording_response.status_code == 302:
                            recording_url = str(recording_response.url)
                        else:
                            # Check content-type before parsing JSON
                            content_type = recording_response.headers.get("content-type", "").lower()
                            if "application/json" in content_type:
                                try:
                                    recording_data = recording_response.json()
                                    recording_url = (recording_data.get("url") or 
                                                   recording_data.get("recordingUrl") or
                                                   recording_data.get("recording_url") or
                                                   recording_data.get("downloadUrl"))
                                except Exception as json_error:
                                    print(f"⚠️ Could not parse JSON response: {json_error}")
                                    recording_url = None
                            elif "audio" in content_type or "video" in content_type:
                                # Direct audio/video file - use the URL
                                recording_url = str(recording_response.url)
                            else:
                                # Try to extract URL from response headers or URL
                                recording_url = recording_response.headers.get("Location") or str(recording_response.url)
                        
                        if recording_url:
                            call_record.call_metadata["recording_url"] = recording_url
                            print(f"✅ Recording URL saved: {recording_url[:50]}...")
                except Exception as e:
                    print(f"⚠️ Could not fetch recording: {e}")
                
                # Generate AI summary if needed
                if not call_record.summary:
                    openai_api_key = os.getenv("OPENAI_API_KEY")
                    if openai_api_key and call_record.transcript:
                        try:
                            summary_response = await client.post(
                                "https://api.openai.com/v1/chat/completions",
                                headers={
                                    "Authorization": f"Bearer {openai_api_key}",
                                    "Content-Type": "application/json"
                                },
                                json={
                                    "model": "gpt-4o-mini",
                                    "messages": [
                                        {"role": "system", "content": "Summarize this call transcript in 2-3 sentences."},
                                        {"role": "user", "content": f"Transcript:\n\n{call_record.transcript[:2000]}"}
                                    ],
                                    "max_tokens": 150
                                },
                                timeout=30.0
                            )
                            if summary_response.status_code == 200:
                                summary_result = summary_response.json()
                                call_record.summary = summary_result["choices"][0]["message"]["content"]
                        except Exception as e:
                            print(f"⚠️ Could not generate AI summary: {e}")
                
                db.commit()
                return {
                    "message": "Call synced from Ultravox",
                    "call_id": call_id,
                    "duration_seconds": call_record.duration_seconds,
                    "has_transcript": bool(call_record.transcript),
                    "has_summary": bool(call_record.summary),
                    "has_recording": "recording_url" in (call_record.call_metadata or {}),
                    "summary": call_record.summary,
                    "end_reason": call_record.call_metadata.get("end_reason") if call_record.call_metadata else None
                }
            else:
                raise HTTPException(status_code=response.status_code, detail=f"Ultravox API error: {response.text}")
                
    except httpx.RequestError as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch from Ultravox: {str(e)}")

@app.get("/api/agents/{agent_id}/calls")
async def get_agent_calls(agent_id: int, db: Session = Depends(get_db)):
    """Get all calls for an agent"""
    calls = db.query(AgentCall).filter(AgentCall.agent_id == agent_id).order_by(AgentCall.created_at.desc()).all()
    return [
        {
            "id": c.id,
            "call_id": c.call_id,
            "duration_seconds": c.duration_seconds,
            "transcript": c.transcript,
            "satisfaction_score": c.satisfaction_score,
            "summary": c.summary,
            "recording_url": (c.call_metadata or {}).get("recording_url"),
            "join_url": c.join_url,
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "ended_at": c.ended_at.isoformat() if c.ended_at else None
        }
        for c in calls
    ]

@app.get("/api/agents/{agent_id}/chats")
async def get_agent_chats(agent_id: int, db: Session = Depends(get_db)):
    """Get all chat sessions for an agent"""
    sessions = db.query(ChatSession).filter(ChatSession.agent_id == agent_id).order_by(ChatSession.created_at.desc()).all()
    return [
        {
            "id": s.id,
            "session_id": s.session_id,
            "messages": s.messages,
            "satisfaction_score": s.satisfaction_score,
            "summary": s.summary,
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "updated_at": s.updated_at.isoformat() if s.updated_at else None
        }
        for s in sessions
    ]

@app.get("/api/agents/{agent_id}/analytics/daily-calls")
async def get_daily_calls_analytics(agent_id: int, days: int = 30, db: Session = Depends(get_db)):
    """Get daily calls data for last N days"""
    agent = db.query(CustomAgent).filter(CustomAgent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    end_date = datetime.now(timezone.utc)
    start_date = end_date - timedelta(days=days)
    
    calls = db.query(AgentCall).filter(
        AgentCall.agent_id == agent_id,
        AgentCall.created_at >= start_date
    ).all()
    
    chats = db.query(ChatSession).filter(
        ChatSession.agent_id == agent_id,
        ChatSession.created_at >= start_date
    ).all()
    
    daily_data = {}
    for call in calls:
        date_str = call.created_at.date().isoformat() if call.created_at else end_date.date().isoformat()
        if date_str not in daily_data:
            daily_data[date_str] = {"calls": 0, "chats": 0, "total": 0}
        daily_data[date_str]["calls"] += 1
        daily_data[date_str]["total"] += 1
    
    for chat in chats:
        date_str = chat.created_at.date().isoformat() if chat.created_at else end_date.date().isoformat()
        if date_str not in daily_data:
            daily_data[date_str] = {"calls": 0, "chats": 0, "total": 0}
        daily_data[date_str]["chats"] += 1
        daily_data[date_str]["total"] += 1
    
    result = [{"date": date, **data} for date, data in sorted(daily_data.items())]
    return result

@app.get("/api/agents/{agent_id}/analytics/satisfaction")
async def get_satisfaction_analytics(agent_id: int, db: Session = Depends(get_db)):
    """Get satisfaction breakdown for agent"""
    agent = db.query(CustomAgent).filter(CustomAgent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    calls = db.query(AgentCall).filter(AgentCall.agent_id == agent_id).all()
    chats = db.query(ChatSession).filter(ChatSession.agent_id == agent_id).all()
    
    satisfied = 0
    not_satisfied = 0
    neutral = 0
    
    for c in calls:
        if c.satisfaction_score:
            if c.satisfaction_score >= 4:
                satisfied += 1
            elif c.satisfaction_score < 3:
                not_satisfied += 1
            else:
                neutral += 1
    
    for s in chats:
        if s.satisfaction_score:
            if s.satisfaction_score >= 4:
                satisfied += 1
            elif s.satisfaction_score < 3:
                not_satisfied += 1
            else:
                neutral += 1
    
    total = satisfied + not_satisfied + neutral
    satisfied_pct = (satisfied / total * 100) if total > 0 else 0
    
    return {
        "satisfied": satisfied,
        "not_satisfied": not_satisfied,
        "neutral": neutral,
        "total": total,
        "satisfaction_rate": round(satisfied_pct, 1)
    }

@app.get("/api/agents/{agent_id}/recent-interactions")
async def get_recent_interactions(agent_id: int, limit: int = 20, db: Session = Depends(get_db)):
    """Get recent calls and chats combined"""
    agent = db.query(CustomAgent).filter(CustomAgent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    calls = db.query(AgentCall).filter(AgentCall.agent_id == agent_id)\
        .order_by(AgentCall.created_at.desc())\
        .limit(limit)\
        .all()
    
    chats = db.query(ChatSession).filter(ChatSession.agent_id == agent_id)\
        .order_by(ChatSession.created_at.desc())\
        .limit(limit)\
        .all()
    
    interactions = []
    
    # Add calls
    for c in calls:
        if not c.satisfaction_score:
            if c.call_metadata and c.call_metadata.get("end_reason"):
                end_reason = str(c.call_metadata.get("end_reason")).lower()
                if "completed" in end_reason:
                    c.satisfaction_score = 4.5
                elif "error" in end_reason or "failed" in end_reason:
                    c.satisfaction_score = 2.0
                else:
                    c.satisfaction_score = 3.0
            else:
                c.satisfaction_score = 3.0
            db.commit()
        
        interactions.append({
            "id": f"call_{c.id}",
            "type": "call",
            "date_time": c.created_at.isoformat() if c.created_at else None,
            "duration_seconds": c.duration_seconds or 0,
            "satisfaction_score": c.satisfaction_score,
            "satisfaction_label": get_satisfaction_label(c.satisfaction_score),
            "summary": c.summary or (c.transcript[:100] + "..." if c.transcript else "Call interaction"),
            "call_id": c.call_id
        })
    
    # Add chats
    for s in chats:
        summary = s.summary
        if not summary and s.messages:
            first_msg = s.messages[0] if isinstance(s.messages, list) else None
            if first_msg:
                content = first_msg.get("content", "")[:50]
                summary = f"Chat interaction about: {content}..."
        
        if not s.satisfaction_score:
            s.satisfaction_score = 3.0
            db.commit()
        
        interactions.append({
            "id": f"chat_{s.id}",
            "type": "chat",
            "date_time": s.created_at.isoformat() if s.created_at else None,
            "duration_seconds": 0,
            "satisfaction_score": s.satisfaction_score,
            "satisfaction_label": get_satisfaction_label(s.satisfaction_score),
            "summary": summary or "Chat interaction",
            "session_id": s.session_id
        })
    
    interactions.sort(key=lambda x: x["date_time"] or "", reverse=True)
    return interactions[:limit]

@app.get("/api/dashboard/stats")
async def get_dashboard_stats(db: Session = Depends(get_db)):
    """Get overall platform statistics"""
    all_agents = db.query(CustomAgent).all()
    total_agents = len(all_agents)
    
    all_calls = db.query(AgentCall).all()
    all_chats = db.query(ChatSession).all()
    total_calls = len(all_calls)
    total_chats = len(all_chats)
    total_interactions = total_calls + total_chats
    
    satisfied_calls = sum(1 for c in all_calls if c.satisfaction_score and c.satisfaction_score >= 4)
    satisfied_chats = sum(1 for s in all_chats if s.satisfaction_score and s.satisfaction_score >= 4)
    satisfied_total = satisfied_calls + satisfied_chats
    
    total_duration = sum(c.duration_seconds or 0 for c in all_calls)
    avg_duration = (total_duration / total_calls) if total_calls > 0 else 0
    
    return {
        "total_agents": total_agents,
        "total_calls": total_calls,
        "total_chats": total_chats,
        "total_interactions": total_interactions,
        "satisfied_calls": satisfied_total,
        "avg_duration_seconds": round(avg_duration, 1)
    }

# ============ TOOLS API ============

@app.get("/api/tools", response_model=List[ToolResponse])
async def list_tools(is_active: Optional[bool] = None, include_builtin: bool = False, db: Session = Depends(get_db)):
    """List all tools, optionally including built-in Ultravox tools"""
    query = db.query(Tool)
    if is_active is not None:
        query = query.filter(Tool.is_active == is_active)
    tools = query.all()
    
    # Add built-in tools if requested
    if include_builtin:
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        
        builtin_tools = [
            {
                "id": -1,
                "name": "hangUp",
                "description": "Ends the current call programmatically. Use when the conversation naturally concludes.",
                "base_url": "builtin",
                "http_method": "POST",
                "parameters": [
                    {"name": "reason", "location": "PARAMETER_LOCATION_BODY", "schema": {"type": "string"}, "required": False}
                ],
                "authentication": None,
                "is_active": True,
                "created_at": now,
                "updated_at": now
            },
            {
                "id": -2,
                "name": "queryCorpus",
                "description": "Searches through a knowledge base (corpus) to find relevant information (RAG).",
                "base_url": "builtin",
                "http_method": "POST",
                "parameters": [
                    {"name": "query", "location": "PARAMETER_LOCATION_BODY", "schema": {"type": "string"}, "required": True},
                    {"name": "corpus_id", "location": "PARAMETER_LOCATION_STATIC", "schema": {"type": "string"}, "required": True}
                ],
                "authentication": None,
                "is_active": True,
                "created_at": now,
                "updated_at": now
            },
            {
                "id": -3,
                "name": "leaveVoicemail",
                "description": "Leaves a voicemail and ends the call. For outbound phone calls.",
                "base_url": "builtin",
                "http_method": "POST",
                "parameters": [
                    {"name": "message", "location": "PARAMETER_LOCATION_BODY", "schema": {"type": "string"}, "required": True}
                ],
                "authentication": None,
                "is_active": True,
                "created_at": now,
                "updated_at": now
            },
            {
                "id": -4,
                "name": "playDtmfSounds",
                "description": "Plays telephone keypad tones (dialpad sounds).",
                "base_url": "builtin",
                "http_method": "POST",
                "parameters": [
                    {"name": "digits", "location": "PARAMETER_LOCATION_BODY", "schema": {"type": "string"}, "required": True}
                ],
                "authentication": None,
                "is_active": True,
                "created_at": now,
                "updated_at": now
            },
            {
                "id": -5,
                "name": "coldTransfer",
                "description": "Transfers the current call to a human operator.",
                "base_url": "builtin",
                "http_method": "POST",
                "parameters": [
                    {"name": "target", "location": "PARAMETER_LOCATION_STATIC", "schema": {"type": "string"}, "required": True}
                ],
                "authentication": None,
                "is_active": True,
                "created_at": now,
                "updated_at": now
            }
        ]
        # Convert to ToolResponse format
        return tools + [ToolResponse(**bt) for bt in builtin_tools]
    
    return tools

@app.get("/api/tools/{tool_id}", response_model=ToolResponse)
async def get_tool(tool_id: int, db: Session = Depends(get_db)):
    """Get a tool by ID"""
    tool = db.query(Tool).filter(Tool.id == tool_id).first()
    if not tool:
        raise HTTPException(status_code=404, detail="Tool not found")
    return tool

@app.post("/api/tools", response_model=ToolResponse)
async def create_tool(tool: ToolCreate, db: Session = Depends(get_db)):
    """Create a new tool"""
    db_tool = Tool(
        name=tool.name,
        description=tool.description,
        base_url=tool.base_url,
        http_method=tool.http_method,
        parameters=tool.parameters,
        authentication=tool.authentication
    )
    db.add(db_tool)
    db.commit()
    db.refresh(db_tool)
    return db_tool

@app.put("/api/tools/{tool_id}", response_model=ToolResponse)
async def update_tool(tool_id: int, tool: ToolUpdate, db: Session = Depends(get_db)):
    """Update a tool"""
    db_tool = db.query(Tool).filter(Tool.id == tool_id).first()
    if not db_tool:
        raise HTTPException(status_code=404, detail="Tool not found")
    
    if tool.name is not None:
        db_tool.name = tool.name
    if tool.description is not None:
        db_tool.description = tool.description
    if tool.base_url is not None:
        db_tool.base_url = tool.base_url
    if tool.http_method is not None:
        db_tool.http_method = tool.http_method
    if tool.parameters is not None:
        db_tool.parameters = tool.parameters
    if tool.authentication is not None:
        db_tool.authentication = tool.authentication
    if tool.is_active is not None:
        db_tool.is_active = tool.is_active
    
    db.commit()
    db.refresh(db_tool)
    return db_tool

@app.delete("/api/tools/{tool_id}")
async def delete_tool(tool_id: int, db: Session = Depends(get_db)):
    """Delete a tool"""
    tool = db.query(Tool).filter(Tool.id == tool_id).first()
    if not tool:
        raise HTTPException(status_code=404, detail="Tool not found")
    
    db.delete(tool)
    db.commit()
    return {"message": "Tool deleted successfully"}

@app.post("/api/agents/{agent_id}/tools")
async def assign_tools_to_agent(agent_id: int, tool_ids: List[int], db: Session = Depends(get_db)):
    """Assign tools to an agent"""
    agent = db.query(CustomAgent).filter(CustomAgent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    tools = db.query(Tool).filter(Tool.id.in_(tool_ids)).all()
    agent.tools = tools
    db.commit()
    return {"message": f"Assigned {len(tools)} tools to agent", "tools": [t.id for t in tools]}

@app.get("/api/agents/{agent_id}/tools", response_model=List[ToolResponse])
async def get_agent_tools(agent_id: int, db: Session = Depends(get_db)):
    """Get tools assigned to an agent"""
    agent = db.query(CustomAgent).filter(CustomAgent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    return agent.tools

# ============ TELEPHONY API ============

@app.get("/api/telephony/config", response_model=Optional[TelephonyConfigResponse])
async def get_telephony_config(db: Session = Depends(get_db)):
    """Get telephony configuration"""
    config = db.query(TelephonyConfig).first()
    if not config:
        return None
    
    # Mask sensitive fields
    response_data = TelephonyConfigResponse.model_validate(config).model_dump()
    if response_data.get("twilio_auth_token"):
        response_data["twilio_auth_token"] = "***" + (response_data["twilio_auth_token"][-4:] if len(response_data["twilio_auth_token"]) > 4 else "")
    if response_data.get("telnyx_api_key"):
        response_data["telnyx_api_key"] = "***" + (response_data["telnyx_api_key"][-4:] if len(response_data["telnyx_api_key"]) > 4 else "")
    if response_data.get("plivo_auth_token"):
        response_data["plivo_auth_token"] = "***" + (response_data["plivo_auth_token"][-4:] if len(response_data["plivo_auth_token"]) > 4 else "")
    if response_data.get("exotel_api_token"):
        response_data["exotel_api_token"] = "***" + (response_data["exotel_api_token"][-4:] if len(response_data["exotel_api_token"]) > 4 else "")
    
    return response_data

@app.post("/api/telephony/config", response_model=TelephonyConfigResponse)
async def create_telephony_config(config: TelephonyConfigCreate, db: Session = Depends(get_db)):
    """Create or update telephony configuration"""
    existing = db.query(TelephonyConfig).first()
    
    if existing:
        # Update existing config
        if config.provider:
            existing.provider = config.provider
        if config.twilio_account_sid is not None:
            existing.twilio_account_sid = config.twilio_account_sid
        if config.twilio_auth_token is not None:
            existing.twilio_auth_token = config.twilio_auth_token
        if config.telnyx_account_sid is not None:
            existing.telnyx_account_sid = config.telnyx_account_sid
        if config.telnyx_api_key is not None:
            existing.telnyx_api_key = config.telnyx_api_key
        if config.telnyx_public_key is not None:
            existing.telnyx_public_key = config.telnyx_public_key
        if config.telnyx_application_sid is not None:
            existing.telnyx_application_sid = config.telnyx_application_sid
        if config.plivo_auth_id is not None:
            existing.plivo_auth_id = config.plivo_auth_id
        if config.plivo_auth_token is not None:
            existing.plivo_auth_token = config.plivo_auth_token
        if config.exotel_api_key is not None:
            existing.exotel_api_key = config.exotel_api_key
        if config.exotel_api_token is not None:
            existing.exotel_api_token = config.exotel_api_token
        if config.exotel_subdomain is not None:
            existing.exotel_subdomain = config.exotel_subdomain
        if config.from_phone_number is not None:
            existing.from_phone_number = config.from_phone_number
        if config.inbound_phone_number is not None:
            existing.inbound_phone_number = config.inbound_phone_number
        if config.call_creation_allow_all_agents is not None:
            existing.call_creation_allow_all_agents = config.call_creation_allow_all_agents
        if config.call_creation_allowed_agent_ids is not None:
            existing.call_creation_allowed_agent_ids = config.call_creation_allowed_agent_ids
        
        existing.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(existing)
        return existing
    else:
        # Create new config
        db_config = TelephonyConfig(
            provider=config.provider,
            twilio_account_sid=config.twilio_account_sid,
            twilio_auth_token=config.twilio_auth_token,
            telnyx_account_sid=config.telnyx_account_sid,
            telnyx_api_key=config.telnyx_api_key,
            telnyx_public_key=config.telnyx_public_key,
            telnyx_application_sid=config.telnyx_application_sid,
            plivo_auth_id=config.plivo_auth_id,
            plivo_auth_token=config.plivo_auth_token,
            exotel_api_key=config.exotel_api_key,
            exotel_api_token=config.exotel_api_token,
            exotel_subdomain=config.exotel_subdomain,
            from_phone_number=config.from_phone_number,
            inbound_phone_number=config.inbound_phone_number,
            call_creation_allow_all_agents=config.call_creation_allow_all_agents,
            call_creation_allowed_agent_ids=config.call_creation_allowed_agent_ids
        )
        db.add(db_config)
        db.commit()
        db.refresh(db_config)
        
        # Import credentials to Ultravox
        await import_telephony_credentials_to_ultravox(db_config)
        
        return db_config

@app.put("/api/telephony/config", response_model=TelephonyConfigResponse)
async def update_telephony_config(config: TelephonyConfigUpdate, db: Session = Depends(get_db)):
    """Update telephony configuration"""
    existing = db.query(TelephonyConfig).first()
    if not existing:
        raise HTTPException(status_code=404, detail="Telephony configuration not found")
    
    # Update fields
    if config.provider is not None:
        existing.provider = config.provider
    if config.twilio_account_sid is not None:
        existing.twilio_account_sid = config.twilio_account_sid
    if config.twilio_auth_token is not None:
        existing.twilio_auth_token = config.twilio_auth_token
    if config.telnyx_account_sid is not None:
        existing.telnyx_account_sid = config.telnyx_account_sid
    if config.telnyx_api_key is not None:
        existing.telnyx_api_key = config.telnyx_api_key
    if config.telnyx_public_key is not None:
        existing.telnyx_public_key = config.telnyx_public_key
    if config.telnyx_application_sid is not None:
        existing.telnyx_application_sid = config.telnyx_application_sid
    if config.plivo_auth_id is not None:
        existing.plivo_auth_id = config.plivo_auth_id
    if config.plivo_auth_token is not None:
        existing.plivo_auth_token = config.plivo_auth_token
    if config.exotel_api_key is not None:
        existing.exotel_api_key = config.exotel_api_key
    if config.exotel_api_token is not None:
        existing.exotel_api_token = config.exotel_api_token
    if config.exotel_subdomain is not None:
        existing.exotel_subdomain = config.exotel_subdomain
    if config.from_phone_number is not None:
        existing.from_phone_number = config.from_phone_number
    if config.inbound_phone_number is not None:
        existing.inbound_phone_number = config.inbound_phone_number
    if config.call_creation_allow_all_agents is not None:
        existing.call_creation_allow_all_agents = config.call_creation_allow_all_agents
    if config.call_creation_allowed_agent_ids is not None:
        existing.call_creation_allowed_agent_ids = config.call_creation_allowed_agent_ids
    
    existing.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(existing)
    
    # Update Ultravox credentials
    await import_telephony_credentials_to_ultravox(existing)
    
    return existing

async def import_telephony_credentials_to_ultravox(config: TelephonyConfig):
    """Import telephony credentials to Ultravox API"""
    ultravox_api_key = os.getenv("ULTRAVOX_API_KEY")
    if not ultravox_api_key:
        print("⚠️  ULTRAVOX_API_KEY not set, skipping credential import")
        return
    
    credentials_payload = {}
    
    if config.provider == "twilio" and config.twilio_account_sid and config.twilio_auth_token:
        credentials_payload["twilio"] = {
            "accountSid": config.twilio_account_sid,
            "authToken": config.twilio_auth_token
        }
    elif config.provider == "telnyx" and config.telnyx_account_sid and config.telnyx_api_key:
        credentials_payload["telnyx"] = {
            "accountSid": config.telnyx_account_sid,
            "apiKey": config.telnyx_api_key
        }
        if config.telnyx_public_key:
            credentials_payload["telnyx"]["publicKey"] = config.telnyx_public_key
        if config.telnyx_application_sid:
            credentials_payload["telnyx"]["applicationSid"] = config.telnyx_application_sid
    elif config.provider == "plivo" and config.plivo_auth_id and config.plivo_auth_token:
        credentials_payload["plivo"] = {
            "authId": config.plivo_auth_id,
            "authToken": config.plivo_auth_token
        }
    
    if not credentials_payload:
        print("⚠️  No valid credentials to import")
        return
    
    # Add agent permissions
    if config.call_creation_allow_all_agents:
        for provider_key in credentials_payload.keys():
            credentials_payload[provider_key]["callCreationAllowAllAgents"] = True
    elif config.call_creation_allowed_agent_ids:
        for provider_key in credentials_payload.keys():
            credentials_payload[provider_key]["callCreationAllowedAgentIds"] = config.call_creation_allowed_agent_ids
    
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                "https://api.ultravox.ai/api/telephony/credentials",
                headers={
                    "X-API-Key": ultravox_api_key,
                    "Content-Type": "application/json"
                },
                json=credentials_payload,
                timeout=30.0
            )
            if response.status_code == 200:
                print(f"✅ Successfully imported {config.provider} credentials to Ultravox")
            else:
                print(f"⚠️  Failed to import credentials: {response.status_code} - {response.text}")
    except Exception as e:
        print(f"❌ Error importing credentials to Ultravox: {e}")

@app.post("/api/calls/outbound")
async def create_outbound_call(call_request: OutboundCallRequest, db: Session = Depends(get_db)):
    """Create an outbound phone call using Ultravox"""
    agent = db.query(CustomAgent).filter(CustomAgent.id == call_request.agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    telephony_config = db.query(TelephonyConfig).first()
    if not telephony_config:
        raise HTTPException(status_code=400, detail="Telephony configuration not found. Please configure telephony settings first.")
    
    provider = call_request.provider or telephony_config.provider or "twilio"
    from_number = call_request.from_number or telephony_config.from_phone_number
    
    if not from_number:
        raise HTTPException(status_code=400, detail="From phone number is required")
    
    ultravox_api_key = os.getenv("ULTRAVOX_API_KEY")
    if not ultravox_api_key:
        raise HTTPException(status_code=500, detail="ULTRAVOX_API_KEY not configured")
    
    # Build system prompt with knowledge base
    system_prompt = agent.system_prompt
    try:
        kb_result = rag_service.search(call_request.agent_id, system_prompt[:200], top_k=5)
        if kb_result.get("result") and "No knowledge base" not in kb_result["result"]:
            system_prompt = f"{system_prompt}\n\nRelevant Knowledge Base Information:\n{kb_result['result']}"
    except Exception as e:
        print(f"⚠️  Error searching knowledge base: {e}")
    
    # Build tools
    selected_tools = []
    for tool in agent.tools:
        if tool.is_active:
            if tool.base_url == "builtin":
                selected_tools.append({"toolName": tool.name})
            else:
                tool_name = tool.name.lower().replace(" ", "_").replace("-", "_")
                tool_def = {
                    "temporaryTool": {
                        "modelToolName": tool_name,
                        "description": tool.description,
                        "http": {
                            "baseUrlPattern": tool.base_url,
                            "httpMethod": tool.http_method
                        }
                    }
                }
                if tool.parameters:
                    tool_def["temporaryTool"]["dynamicParameters"] = []
                    for param in tool.parameters:
                        schema = param.get("schema")
                        if isinstance(schema, str):
                            schema = {"type": schema}
                        elif not schema or not isinstance(schema, dict):
                            schema = {"type": param.get("type", "string")}
                        if param.get("description"):
                            schema["description"] = param["description"]
                        tool_def["temporaryTool"]["dynamicParameters"].append({
                            "name": param.get("name"),
                            "location": param.get("location", "PARAMETER_LOCATION_BODY"),
                            "schema": schema,
                            "required": param.get("required", False)
                        })
                selected_tools.append(tool_def)
    
    # Set medium based on provider
    medium_map = {
        "twilio": {"twilio": {}},
        "telnyx": {"telnyx": {}},
        "plivo": {"plivo": {}},
        "exotel": {"exotel": {}}
    }
    medium = medium_map.get(provider, {"twilio": {}})
    
    # Create Ultravox call with telephony support
    # Note: Ultravox doesn't support "outgoing" parameter directly
    # We need to create the call and then use provider API to initiate the call
    call_config = {
        "model": "fixie-ai/ultravox",
        "systemPrompt": system_prompt,
        "temperature": 0.3,
        "languageHint": "en",
        "selectedTools": selected_tools,
        "voice": "a656a751-b754-4621-b571-e1298cb7e5bb",
        "recordingEnabled": True,
        "medium": medium,
        "firstSpeakerSettings": {"user": {}}  # For outbound, user speaks first
    }
    
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                "https://api.ultravox.ai/api/calls",
                headers={
                    "X-API-Key": ultravox_api_key,
                    "Content-Type": "application/json"
                },
                json=call_config,
                timeout=30.0
            )
            
            if response.status_code not in [200, 201]:
                error_text = response.text
                print(f"❌ Ultravox API error: {response.status_code} - {error_text}")
                raise HTTPException(status_code=response.status_code, detail=f"Failed to create call: {error_text}")
            
            result = response.json()
            call_id = result.get("callId")
            join_url = result.get("joinUrl")
            
            if not call_id:
                raise HTTPException(status_code=500, detail="Invalid response from Ultravox API")
            
            # Now initiate the actual phone call using the provider's API
            # This connects the provider call to Ultravox via the joinUrl
            call_initiated = False
            provider_call_id = None
            
            try:
                if provider == "twilio":
                    try:
                        from twilio.rest import Client as TwilioClient
                        twilio_client = TwilioClient(telephony_config.twilio_account_sid, telephony_config.twilio_auth_token)
                        
                        # Get server URL for webhook
                        server_host = os.getenv("SERVER_HOST", "your-server.com")
                        server_protocol = "https" if not server_host.startswith("localhost") else "http"
                        # webhook_url = f"{server_protocol}://{server_host}/api/telephony/twilio/connect?join_url={join_url}"
                        webhook_url = f"{server_protocol}://{server_host}/nettechltdai/api/telephony/twilio/connect?join_url={join_url}"
                        
                        call = twilio_client.calls.create(
                            to=call_request.phone_number,
                            from_=from_number,
                            url=webhook_url
                        )
                        provider_call_id = call.sid
                        call_initiated = True
                        print(f"✅ Twilio call initiated: {provider_call_id}")
                    except ImportError:
                        print(f"⚠️  Twilio library not installed. Install with: pip install twilio")
                        print(f"   Ultravox call created. Use join_url to connect manually: {join_url}")
                    except Exception as e:
                        print(f"⚠️  Error initiating Twilio call: {e}")
                        print(f"   Ultravox call created. Use join_url to connect manually: {join_url}")
                elif provider == "telnyx":
                    # Telnyx integration would go here using httpx
                    print(f"⚠️  Telnyx outbound call initiation not yet implemented. Join URL: {join_url}")
                elif provider == "plivo":
                    # Plivo integration would go here using httpx
                    print(f"⚠️  Plivo outbound call initiation not yet implemented. Join URL: {join_url}")
                elif provider == "exotel":
                    # Exotel integration would go here using httpx
                    print(f"⚠️  Exotel outbound call initiation not yet implemented. Join URL: {join_url}")
            except Exception as e:
                print(f"⚠️  Error initiating provider call: {e}")
                print(f"   Ultravox call created with ID: {call_id}")
                print(f"   Join URL: {join_url}")
                print(f"   You may need to manually connect the call using the provider's API")
            
            # Save call record
            db_call = AgentCall(
                agent_id=call_request.agent_id,
                call_id=call_id,
                join_url=join_url,
                call_metadata={
                    "type": "outbound",
                    "phone_number": call_request.phone_number,
                    "from_number": from_number,
                    "provider": provider,
                    "provider_call_id": provider_call_id,
                    "call_initiated": call_initiated
                }
            )
            db.add(db_call)
            db.commit()
            db.refresh(db_call)
            
            if call_initiated:
                return {
                    "success": True,
                    "call_id": call_id,
                    "join_url": join_url,
                    "provider_call_id": provider_call_id,
                    "message": f"Outbound call initiated to {call_request.phone_number}"
                }
            else:
                return {
                    "success": True,
                    "call_id": call_id,
                    "join_url": join_url,
                    "message": f"Ultravox call created. Manual provider setup may be required. Join URL: {join_url}",
                    "note": "Use the join_url to connect via your provider's API"
                }
    except httpx.HTTPError as e:
        print(f"❌ HTTP error creating outbound call: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to create call: {str(e)}")
    except Exception as e:
        print(f"❌ Error creating outbound call: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Unexpected error: {str(e)}")

# ============ INBOUND CALL WEBHOOKS ============
@app.post("/api/telephony/twilio/incoming")
async def twilio_incoming_webhook(request: Request, db: Session = Depends(get_db)):
    """Handle incoming Twilio calls and route to appropriate agent"""
    form_data = await request.form()
    from_number = form_data.get("From", "")
    to_number = form_data.get("To", "")
    call_sid = form_data.get("CallSid", "")
    
    print(f"📞 Incoming Twilio call:")
    print(f"   From: {from_number}")
    print(f"   To: {to_number}")
    print(f"   CallSid: {call_sid}")
    
    # Find agent assigned to this phone number
    agent = db.query(CustomAgent).filter(CustomAgent.phone_number == to_number).first()
    
    if not agent:
        print(f"❌ No agent found for phone number {to_number}")
        twiml_xml = '''<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say>Sorry, no agent is configured for this number. Goodbye.</Say>
    <Hangup/>
</Response>'''
        return Response(content=twiml_xml, media_type="application/xml")
    
    print(f"✅ Found agent: {agent.agent_name} (ID: {agent.id})")
    
    # Create Ultravox call for this agent
    ultravox_api_key = os.getenv("ULTRAVOX_API_KEY")
    if not ultravox_api_key:
        print("❌ ULTRAVOX_API_KEY not configured")
        twiml_xml = '''<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say>Sorry, system configuration error. Please try again later.</Say>
    <Hangup/>
</Response>'''
        return Response(content=twiml_xml, media_type="application/xml")
    
    print(f"✅ Ultravox API key found")
    
    # Create Ultravox call with telephony configuration
    call_config = {
        "model": "fixie-ai/ultravox",
        "systemPrompt": agent.system_prompt,
        "temperature": 0.3,
        "languageHint": "en",
        "voice": "a656a751-b754-4621-b571-e1298cb7e5bb",
        "recordingEnabled": True,
        "medium": {"twilio": {}},
        "firstSpeakerSettings": {"agent": {}}  # Agent speaks first for inbound
    }
    
    print(f"📡 Creating Ultravox call with config: {call_config}")
    
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                "https://api.ultravox.ai/api/calls",
                headers={
                    "X-API-Key": ultravox_api_key,
                    "Content-Type": "application/json"
                },
                json=call_config,
                timeout=30.0
            )
            
            print(f"📡 Ultravox API Response Status: {response.status_code}")
            print(f"📡 Ultravox API Response Body: {response.text}")
            
            if response.status_code not in [200, 201]:
                error_text = response.text
                print(f"❌ Ultravox API error: {response.status_code} - {error_text}")
                twiml_xml = '''<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say>Sorry, there was an error connecting your call. Please try again later.</Say>
    <Hangup/>
</Response>'''
                return Response(content=twiml_xml, media_type="application/xml")
            
            result = response.json()
            call_id = result.get("callId")
            join_url = result.get("joinUrl")
            
            print(f"✅ Ultravox call created - Call ID: {call_id}")
            print(f"✅ Join URL: {join_url}")
            
            if not call_id:
                print("❌ No callId in Ultravox response")
                twiml_xml = '''<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say>Sorry, there was an error creating the call.</Say>
    <Hangup/>
</Response>'''
                return Response(content=twiml_xml, media_type="application/xml")
            
            # Save call record
            db_call = AgentCall(
                agent_id=agent.id,
                call_id=call_id,
                join_url=join_url,
                call_metadata={
                    "type": "inbound",
                    "from_number": from_number,
                    "to_number": to_number,
                    "provider": "twilio",
                    "provider_call_sid": call_sid
                }
            )
            db.add(db_call)
            db.commit()
            
            print(f"✅ Call record saved to database")
            
            # DEBUG: Let's see what the join_url actually contains
            print(f"🔍 Join URL analysis:")
            print(f"   Full join_url: {join_url}")
            if join_url:
                print(f"   Join URL parts: {join_url.split('/')}")
            
            # Try the SIMPLEST approach first - use the join_url directly
            # The join_url from Ultravox should be the correct WebSocket URL
            stream_url = join_url  # Use the join_url as-is
            
            print(f"🎯 Using Stream URL: {stream_url}")
            
            # Return TwiML to connect to Ultravox using <Connect> with <Stream>
            twiml_xml = f'''<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Connect>
        <Stream url="{stream_url}" />
    </Connect>
</Response>'''
            
            print(f"📤 Returning TwiML: {twiml_xml}")
            return Response(content=twiml_xml, media_type="application/xml")
            
    except Exception as e:
        print(f"❌ Error handling inbound call: {e}")
        import traceback
        traceback.print_exc()
        twiml_xml = '''<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say>Sorry, there was an error. Please try again later.</Say>
    <Hangup/>
</Response>'''
        return Response(content=twiml_xml, media_type="application/xml")


@app.post("/api/telephony/twilio/connect")
async def twilio_connect_webhook(request: Request, join_url: str):
    """Webhook endpoint to connect Twilio calls to Ultravox"""
    print(f"🔗 Twilio connecting to Ultravox with join_url: {join_url}")
    
    # Return TwiML to connect to Ultravox using the join_url directly
    twiml_xml = f'''<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Connect>
        <Stream url="{join_url}" />
    </Connect>
</Response>'''
    
    print(f"📤 Returning TwiML for connection")
    return Response(content=twiml_xml, media_type="application/xml")

@app.on_event("startup")
async def startup_event():
    """Sync phone numbers on startup"""
    db = SessionLocal()
    try:
        await sync_agent_phone_numbers_with_ultravox(db)
    finally:
        db.close()

if __name__ == "__main__":
    port = int(os.getenv("PORT", 5006))
    uvicorn.run(app, host="0.0.0.0", port=port)
