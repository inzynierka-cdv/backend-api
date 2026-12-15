import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Numeric, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class UserDetails(Base):
    __tablename__ = "user_details"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, unique=True, nullable=False, index=True)

    name: Mapped[str] = mapped_column(String(500), nullable=False)
    nip: Mapped[str] = mapped_column(String(10), nullable=False)
    regon: Mapped[str] = mapped_column(String(14), nullable=False, default="")
    krs: Mapped[str] = mapped_column(String(10), nullable=False, default="")
    legal_form: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str | None] = mapped_column(String(40))
    vat_status: Mapped[str | None] = mapped_column(String(40))
    street: Mapped[str] = mapped_column(String(300), nullable=False)
    postal_code: Mapped[str] = mapped_column(String(6), nullable=False)
    city: Mapped[str] = mapped_column(String(120), nullable=False)
    voivodeship: Mapped[str] = mapped_column(String(40), nullable=False)
    pkd_main: Mapped[str] = mapped_column(String(20), nullable=False)
    pkd: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    sources: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # Lines of business the company chose (app.companies.activity); empty: the matcher derives them from PKD
    activity_profiles: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_on: Mapped[str | None] = mapped_column(String(10))
    # TERYT code of the seat's municipality (TERC, 7 digits), picked in the form; '' when not given
    seat_teryt: Mapped[str] = mapped_column(String(7), nullable=False, default="")

    employees: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    turnover_eur: Mapped[float] = mapped_column(Numeric(16, 2), nullable=False)
    balance_sheet_eur: Mapped[float] = mapped_column(Numeric(16, 2), nullable=False)
    turnover_prev_eur: Mapped[float] = mapped_column(Numeric(16, 2), nullable=False)
    balance_prev_eur: Mapped[float] = mapped_column(Numeric(16, 2), nullable=False)
    has_linked_enterprises: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    linked_enterprises_note: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    size_category: Mapped[str] = mapped_column(String(10), nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
