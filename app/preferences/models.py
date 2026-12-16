import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, Integer, Numeric, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class UserPreferences(Base):
    __tablename__ = "user_preferences"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, unique=True, nullable=False, index=True)

    project_description: Mapped[str] = mapped_column(String(2000), nullable=False, default="")
    themes: Mapped[list] = mapped_column(JSON, nullable=False)
    project_voivodeship: Mapped[str] = mapped_column(String(40), nullable=False)
    amount_min_pln: Mapped[float | None] = mapped_column(Numeric(16, 2))
    amount_max_pln: Mapped[float | None] = mapped_column(Numeric(16, 2))
    support_forms: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    already_started: Mapped[str] = mapped_column(String(10), nullable=False)
    planned_start_date: Mapped[str] = mapped_column(String(10), nullable=False, default="")
    own_contribution_percent: Mapped[float | None] = mapped_column(Numeric(5, 2))
    vat_recoverable: Mapped[str] = mapped_column(String(10), nullable=False)
    other_public_aid_same_costs: Mapped[str] = mapped_column(String(10), nullable=False)
    de_minimis_last_3_years_eur: Mapped[float | None] = mapped_column(Numeric(16, 2))
    in_difficulty: Mapped[str] = mapped_column(String(10), nullable=False)
    recovery_order_pending: Mapped[str] = mapped_column(String(10), nullable=False)
    tax_or_zus_arrears: Mapped[str] = mapped_column(String(10), nullable=False)
    sanctions_links: Mapped[str] = mapped_column(String(10), nullable=False)
    # Added later: app.db.session adds them to an existing table
    project_teryt: Mapped[str] = mapped_column(String(7), nullable=False, default="")
    project_pkd: Mapped[str] = mapped_column(String(10), nullable=False, default="")
    cost_types: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    project_total_cost_pln: Mapped[float | None] = mapped_column(Numeric(16, 2))
    rd_scope: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    trl: Mapped[int | None] = mapped_column(Integer)
    partners: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    research_partner: Mapped[str] = mapped_column(String(10), nullable=False, default="UNKNOWN")
    specialisations: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    ris_fit: Mapped[str] = mapped_column(String(10), nullable=False, default="UNKNOWN")
    farmer: Mapped[str] = mapped_column(String(10), nullable=False, default="UNKNOWN")

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
