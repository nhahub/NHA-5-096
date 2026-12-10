"""SQLAlchemy models. Import every model module here so Alembic autogenerate sees it.

One file per area (P0-2); see app/models/README.md for the ER diagram.
"""

from app.models.base import Base, TenantMixin, TimestampMixin, UUIDPkMixin
from app.models.billing import (
    BillingCoupon,
    BillingInvoice,
    BillingPaymentMethod,
    BillingSubscription,
    PaymentGatewayConfig,
)
from app.models.icp import IcpVersion
from app.models.knowledge import KnowledgeFile
from app.models.leads import Contact, Lead, LeadNote, LeadOutcome, LeadStatusHistory, SearchQuery
from app.models.llm_provider import LlmProviderConfig
from app.models.messaging import ChannelConnection, Conversation, DemoRoute, Message, MessageTemplate
from app.models.moderation import AbuseFlag, ModerationAction
from app.models.notifications import LearnedInsight, Notification
from app.models.runs import AgentRun, AgentStep
from app.models.search_source import SearchSourceConfig
from app.models.support import SupportMessage, SupportTicket
from app.models.tenants import (
    BusinessSettings,
    DbBackup,
    SubscriptionPlan,
    Tenant,
    User,
    UserDevice,
    WorkspaceMembership,
)

__all__ = [
    "AbuseFlag",
    "AgentRun",
    "AgentStep",
    "Base",
    "BillingCoupon",
    "BillingInvoice",
    "BillingPaymentMethod",
    "BillingSubscription",
    "BusinessSettings",
    "ChannelConnection",
    "Contact",
    "Conversation",
    "DbBackup",
    "DemoRoute",
    "IcpVersion",
    "KnowledgeFile",
    "Lead",
    "LeadNote",
    "LeadOutcome",
    "LeadStatusHistory",
    "LearnedInsight",
    "LlmProviderConfig",
    "Message",
    "MessageTemplate",
    "ModerationAction",
    "Notification",
    "PaymentGatewayConfig",
    "SearchQuery",
    "SearchSourceConfig",
    "SubscriptionPlan",
    "SupportMessage",
    "SupportTicket",
    "Tenant",
    "TenantMixin",
    "TimestampMixin",
    "UUIDPkMixin",
    "User",
    "UserDevice",
    "WorkspaceMembership",
]
