from __future__ import annotations
from sqlalchemy import Column, Integer, String, Text, Boolean, DateTime, ForeignKey, Float, JSON, Table
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import relationship
from pydantic import BaseModel, ConfigDict
from typing import Optional, List, Dict, Any
from datetime import datetime, timezone

Base = declarative_base()

# Association table for many-to-many relationship between agents and tools
agent_tools = Table(
    'agent_tools',
    Base.metadata,
    Column('agent_id', Integer, ForeignKey('custom_agents.id'), primary_key=True),
    Column('tool_id', Integer, ForeignKey('tools.id'), primary_key=True)
)

class CustomAgent(Base):
    __tablename__ = "custom_agents"
    id = Column(Integer, primary_key=True, index=True)
    agent_name = Column(String(100), nullable=False)
    agent_slug = Column(String(200), unique=True, nullable=False)
    system_prompt = Column(Text, nullable=False)
    greeting_message = Column(Text, nullable=True)
    knowledge_base = Column(Text, nullable=True)
    knowledge_type = Column(String(20), default="text")
    knowledge_source = Column(String(500), nullable=True)
    tone = Column(String(50), default="friendly")
    company_name = Column(String(200), nullable=True)
    phone_number = Column(String(50), nullable=True)  # Assigned phone number for inbound calls
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    calls = relationship("AgentCall", back_populates="agent")
    chat_sessions = relationship("ChatSession", back_populates="agent")
    tools = relationship("Tool", secondary=agent_tools, back_populates="agents")

class AgentCall(Base):
    __tablename__ = "agent_calls"
    id = Column(Integer, primary_key=True, index=True)
    agent_id = Column(Integer, ForeignKey("custom_agents.id"), nullable=False)
    call_id = Column(String(100), unique=True, nullable=False)
    join_url = Column(String(500), nullable=True)
    duration_seconds = Column(Integer, default=0)
    transcript = Column(Text, nullable=True)
    satisfaction_score = Column(Float, nullable=True)
    summary = Column(Text, nullable=True)
    call_metadata = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    ended_at = Column(DateTime, nullable=True)
    
    agent = relationship("CustomAgent", back_populates="calls")

class ChatSession(Base):
    __tablename__ = "chat_sessions"
    id = Column(Integer, primary_key=True, index=True)
    agent_id = Column(Integer, ForeignKey("custom_agents.id"), nullable=False)
    session_id = Column(String(100), unique=True, nullable=False)
    messages = Column(JSON, nullable=True)
    satisfaction_score = Column(Float, nullable=True)
    summary = Column(Text, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    agent = relationship("CustomAgent", back_populates="chat_sessions")

# Pydantic models
class AgentCreate(BaseModel):
    agent_name: str
    agent_slug: Optional[str] = None
    system_prompt: str
    greeting_message: Optional[str] = None
    knowledge_base: Optional[str] = None
    knowledge_type: str = "text"
    tone: Optional[str] = "friendly"
    company_name: Optional[str] = None
    phone_number: Optional[str] = None  # Phone number assigned to this agent for inbound calls
    tool_ids: Optional[List[int]] = None
    builtin_tools: Optional[List[str]] = None  # Built-in tool names like ["hangUp", "queryCorpus"]

class AgentUpdate(BaseModel):
    agent_name: Optional[str] = None
    system_prompt: Optional[str] = None
    greeting_message: Optional[str] = None
    knowledge_base: Optional[str] = None
    knowledge_type: Optional[str] = None
    tone: Optional[str] = None
    company_name: Optional[str] = None
    phone_number: Optional[str] = None
    is_active: Optional[bool] = None
    tool_ids: Optional[List[int]] = None
    builtin_tools: Optional[List[str]] = None

class ToolResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    id: int
    name: str
    description: str
    base_url: str
    http_method: str
    parameters: Optional[List[Dict[str, Any]]]
    authentication: Optional[Dict[str, Any]]
    is_active: bool
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

class AgentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    id: int
    agent_name: str
    agent_slug: str
    system_prompt: str
    greeting_message: Optional[str]
    knowledge_base: Optional[str]
    knowledge_type: str
    knowledge_source: Optional[str]
    tone: Optional[str]
    company_name: Optional[str]
    phone_number: Optional[str]
    is_active: bool
    created_at: datetime
    updated_at: datetime
    tools: Optional[List[ToolResponse]] = []

class AgentCallResponse(BaseModel):
    id: int
    call_id: str
    duration_seconds: Optional[int]
    transcript: Optional[str]
    satisfaction_score: Optional[float]
    summary: Optional[str]
    metadata: Optional[Dict[str, Any]]
    created_at: Optional[datetime]
    ended_at: Optional[datetime]

class ChatSessionResponse(BaseModel):
    id: int
    session_id: str
    messages: Optional[List[Dict[str, Any]]]
    satisfaction_score: Optional[float]
    summary: Optional[str]
    created_at: Optional[datetime]
    updated_at: Optional[datetime]

class AgentStats(BaseModel):
    total_calls: int
    total_chat_sessions: int
    avg_satisfaction: Optional[float]
    satisfaction_rate: float
    total_duration_minutes: float
    avg_duration_seconds: float
    recent_calls: List[Dict[str, Any]]

# Tool model - defined before AgentResponse to avoid forward reference issues
class Tool(Base):
    __tablename__ = "tools"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(200), nullable=False)
    description = Column(Text, nullable=False)
    base_url = Column(String(500), nullable=False)
    http_method = Column(String(10), default="POST")
    parameters = Column(JSON, nullable=True)  # Store dynamic parameters
    authentication = Column(JSON, nullable=True)  # Store auth config if needed
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    
    agents = relationship("CustomAgent", secondary=agent_tools, back_populates="tools")

# Pydantic models for Tools
class ToolCreate(BaseModel):
    name: str
    description: str
    base_url: str
    http_method: str = "POST"
    parameters: Optional[List[Dict[str, Any]]] = None
    authentication: Optional[Dict[str, Any]] = None

class ToolUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    base_url: Optional[str] = None
    http_method: Optional[str] = None
    parameters: Optional[List[Dict[str, Any]]] = None
    authentication: Optional[Dict[str, Any]] = None
    is_active: Optional[bool] = None

# Telephony Configuration Model
class TelephonyConfig(Base):
    __tablename__ = "telephony_config"
    id = Column(Integer, primary_key=True, index=True)
    
    # Provider selection
    provider = Column(String(20), nullable=False, default="twilio")  # twilio, telnyx, plivo, exotel
    
    # Twilio credentials
    twilio_account_sid = Column(String(200), nullable=True)
    twilio_auth_token = Column(String(200), nullable=True)
    
    # Telnyx credentials
    telnyx_account_sid = Column(String(200), nullable=True)
    telnyx_api_key = Column(String(200), nullable=True)
    telnyx_public_key = Column(String(200), nullable=True)
    telnyx_application_sid = Column(String(200), nullable=True)
    
    # Plivo credentials
    plivo_auth_id = Column(String(200), nullable=True)
    plivo_auth_token = Column(String(200), nullable=True)
    
    # Exotel credentials
    exotel_api_key = Column(String(200), nullable=True)
    exotel_api_token = Column(String(200), nullable=True)
    exotel_subdomain = Column(String(200), nullable=True)
    
    # Phone numbers
    from_phone_number = Column(String(50), nullable=True)  # Outbound caller ID
    inbound_phone_number = Column(String(50), nullable=True)  # For receiving calls
    
    # Settings
    call_creation_allow_all_agents = Column(Boolean, default=True)
    call_creation_allowed_agent_ids = Column(JSON, nullable=True)  # List of agent IDs
    
    # Webhook URLs (for inbound calls)
    inbound_webhook_url = Column(String(500), nullable=True)
    
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

# Pydantic models for Telephony
class TelephonyConfigCreate(BaseModel):
    provider: str = "twilio"
    twilio_account_sid: Optional[str] = None
    twilio_auth_token: Optional[str] = None
    telnyx_account_sid: Optional[str] = None
    telnyx_api_key: Optional[str] = None
    telnyx_public_key: Optional[str] = None
    telnyx_application_sid: Optional[str] = None
    plivo_auth_id: Optional[str] = None
    plivo_auth_token: Optional[str] = None
    exotel_api_key: Optional[str] = None
    exotel_api_token: Optional[str] = None
    exotel_subdomain: Optional[str] = None
    from_phone_number: Optional[str] = None
    inbound_phone_number: Optional[str] = None
    call_creation_allow_all_agents: bool = True
    call_creation_allowed_agent_ids: Optional[List[int]] = None

class TelephonyConfigUpdate(BaseModel):
    provider: Optional[str] = None
    twilio_account_sid: Optional[str] = None
    twilio_auth_token: Optional[str] = None
    telnyx_account_sid: Optional[str] = None
    telnyx_api_key: Optional[str] = None
    telnyx_public_key: Optional[str] = None
    telnyx_application_sid: Optional[str] = None
    plivo_auth_id: Optional[str] = None
    plivo_auth_token: Optional[str] = None
    exotel_api_key: Optional[str] = None
    exotel_api_token: Optional[str] = None
    exotel_subdomain: Optional[str] = None
    from_phone_number: Optional[str] = None
    inbound_phone_number: Optional[str] = None
    call_creation_allow_all_agents: Optional[bool] = None
    call_creation_allowed_agent_ids: Optional[List[int]] = None

class TelephonyConfigResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    id: int
    provider: str
    twilio_account_sid: Optional[str] = None
    twilio_auth_token: Optional[str] = None  # Masked in responses
    telnyx_account_sid: Optional[str] = None
    telnyx_api_key: Optional[str] = None  # Masked
    telnyx_public_key: Optional[str] = None
    telnyx_application_sid: Optional[str] = None
    plivo_auth_id: Optional[str] = None
    plivo_auth_token: Optional[str] = None  # Masked
    exotel_api_key: Optional[str] = None  # Masked
    exotel_api_token: Optional[str] = None  # Masked
    exotel_subdomain: Optional[str] = None
    from_phone_number: Optional[str] = None
    inbound_phone_number: Optional[str] = None
    call_creation_allow_all_agents: bool
    call_creation_allowed_agent_ids: Optional[List[int]] = None
    created_at: datetime
    updated_at: datetime

# Outbound Call Request
class OutboundCallRequest(BaseModel):
    agent_id: int
    phone_number: str  # Destination number (E.164 format)
    provider: Optional[str] = None  # Override default provider
    from_number: Optional[str] = None  # Override default from number
