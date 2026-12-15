"""Database schema. Designed so later phases (prediction, best-market, chat) can join
prices to markets (lat/lon), commodities (aliases in si/ta later) and weather."""

from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Commodity(Base):
    __tablename__ = "commodities"
    id: Mapped[int] = mapped_column(primary_key=True)
    canonical_name: Mapped[str] = mapped_column(String(100), unique=True)
    category: Mapped[str] = mapped_column(String(30))  # vegetable, fruit, rice, fish, other
    default_unit: Mapped[str] = mapped_column(String(20), default="kg")
    aliases: Mapped[list["CommodityAlias"]] = relationship(back_populates="commodity")


class CommodityAlias(Base):
    __tablename__ = "commodity_aliases"
    id: Mapped[int] = mapped_column(primary_key=True)
    commodity_id: Mapped[int] = mapped_column(ForeignKey("commodities.id"))
    alias: Mapped[str] = mapped_column(String(150), unique=True)  # stored normalised (lowercase)
    commodity: Mapped[Commodity] = relationship(back_populates="aliases")


class Market(Base):
    __tablename__ = "markets"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    kind: Mapped[str] = mapped_column(String(30))  # economic_centre, wholesale, retail, fish
    district: Mapped[str | None] = mapped_column(String(50))
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    aliases: Mapped[list["MarketAlias"]] = relationship(back_populates="market")


class MarketAlias(Base):
    __tablename__ = "market_aliases"
    id: Mapped[int] = mapped_column(primary_key=True)
    market_id: Mapped[int] = mapped_column(ForeignKey("markets.id"))
    alias: Mapped[str] = mapped_column(String(150), unique=True)
    market: Mapped[Market] = relationship(back_populates="aliases")


class SourceDocument(Base):
    """One attempted/fetched source file (a CBSL PDF, or a 404 marker for a date)."""

    __tablename__ = "source_documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(30))  # cbsl
    report_date: Mapped[date] = mapped_column(Date)
    url: Mapped[str | None] = mapped_column(String(500))
    local_path: Mapped[str | None] = mapped_column(String(500))
    sha256: Mapped[str | None] = mapped_column(String(64))
    layout_version: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20))  # ok, not_found, parse_failed, fetch_error
    error: Mapped[str | None] = mapped_column(Text)
    row_count: Mapped[int | None] = mapped_column()
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (UniqueConstraint("source", "report_date"),)


class Price(Base):
    __tablename__ = "prices"
    id: Mapped[int] = mapped_column(primary_key=True)
    report_date: Mapped[date] = mapped_column(Date)
    commodity_id: Mapped[int] = mapped_column(ForeignKey("commodities.id"))
    market_id: Mapped[int] = mapped_column(ForeignKey("markets.id"))
    price_type: Mapped[str] = mapped_column(String(10))  # wholesale / retail
    unit: Mapped[str] = mapped_column(String(20))
    price: Mapped[float] = mapped_column(Numeric(10, 2))
    source: Mapped[str] = mapped_column(String(30))
    source_url: Mapped[str | None] = mapped_column(String(500))
    document_id: Mapped[int | None] = mapped_column(ForeignKey("source_documents.id"))
    __table_args__ = (
        UniqueConstraint("report_date", "commodity_id", "market_id", "price_type", "source"),
        Index("ix_prices_commodity_market_date", "commodity_id", "market_id", "report_date"),
        Index("ix_prices_date", "report_date"),
    )


class RangePriceRow(Base):
    """A min-max price over a period (HARTI publishes ranges, not single prices)."""

    __tablename__ = "range_prices"
    id: Mapped[int] = mapped_column(primary_key=True)
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    commodity_id: Mapped[int] = mapped_column(ForeignKey("commodities.id"))
    market_id: Mapped[int] = mapped_column(ForeignKey("markets.id"))
    price_type: Mapped[str] = mapped_column(String(10))  # wholesale / retail / farmgate
    # sub-row of a commodity where the source splits it, e.g. "Kandy" or "N'Eliya" cabbage
    variety: Mapped[str] = mapped_column(String(30), server_default="")
    unit: Mapped[str] = mapped_column(String(20))
    min_price: Mapped[float] = mapped_column(Numeric(10, 2))
    max_price: Mapped[float] = mapped_column(Numeric(10, 2))
    source: Mapped[str] = mapped_column(String(30))  # harti_weekly / harti_daily
    document_id: Mapped[int] = mapped_column(ForeignKey("source_documents.id"), index=True)
    __table_args__ = (
        UniqueConstraint("period_start", "commodity_id", "market_id", "price_type", "source",
                         "variety", name="uq_range_prices_row"),
        Index("ix_range_prices_commodity_market", "commodity_id", "market_id", "period_start"),
    )


class ReportSummary(Base):
    __tablename__ = "report_summaries"
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("source_documents.id"), unique=True)
    report_date: Mapped[date] = mapped_column(Date, index=True)
    text: Mapped[str] = mapped_column(Text)


class UnmappedName(Base):
    """Names seen in sources that matched no alias - reviewed via data-report."""

    __tablename__ = "unmapped_names"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(15))  # commodity / market
    raw_name: Mapped[str] = mapped_column(String(200))
    first_seen: Mapped[date] = mapped_column(Date)
    occurrences: Mapped[int] = mapped_column(default=1)
    __table_args__ = (UniqueConstraint("kind", "raw_name"),)


class WeatherDaily(Base):
    __tablename__ = "weather_daily"
    id: Mapped[int] = mapped_column(primary_key=True)
    location: Mapped[str] = mapped_column(String(60))
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    date: Mapped[date] = mapped_column(Date)
    rain_mm: Mapped[float | None] = mapped_column(Float)
    temp_max_c: Mapped[float | None] = mapped_column(Float)
    temp_min_c: Mapped[float | None] = mapped_column(Float)
    temp_mean_c: Mapped[float | None] = mapped_column(Float)
    is_forecast: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (UniqueConstraint("location", "date"),)


class DambullaSnapshot(Base):
    __tablename__ = "dambulla_snapshots"
    id: Mapped[int] = mapped_column(primary_key=True)
    snapshot_date: Mapped[date] = mapped_column(Date, index=True)
    product_id: Mapped[int] = mapped_column()  # Dambulla DEC's own product id
    product: Mapped[str] = mapped_column(String(150))
    product_type: Mapped[str | None] = mapped_column(String(50))
    commodity_id: Mapped[int | None] = mapped_column(ForeignKey("commodities.id"))
    min_price: Mapped[float | None] = mapped_column(Numeric(10, 2))
    max_price: Mapped[float | None] = mapped_column(Numeric(10, 2))
    unit: Mapped[str | None] = mapped_column(String(20))
    raw: Mapped[dict | None] = mapped_column(JSON)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (UniqueConstraint("snapshot_date", "product_id"),)


class Prediction(Base):
    """A price forecast: one series (crop, variety, market), issue date and horizon.

    run_kind "backtest" rows come from the walk-forward backtest (with the actual price filled
    in); "live" rows from `govi predict`. method is the source of the numbers: "govi" is what the
    bot says (the per-crop choice), the others are kept for comparison.
    """

    __tablename__ = "predictions"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(String(60))
    run_kind: Mapped[str] = mapped_column(String(10))  # backtest / live
    model_version: Mapped[str | None] = mapped_column(String(60))
    method: Mapped[str] = mapped_column(String(30))
    issue_date: Mapped[date] = mapped_column(Date)
    cutoff_date: Mapped[date] = mapped_column(Date)  # newest price date the forecast used
    target_date: Mapped[date] = mapped_column(Date)
    horizon: Mapped[int]
    commodity_id: Mapped[int] = mapped_column(ForeignKey("commodities.id"))
    variety: Mapped[str] = mapped_column(String(30), server_default="")
    market_id: Mapped[int] = mapped_column(ForeignKey("markets.id"))
    last_price: Mapped[float] = mapped_column(Float)
    point: Mapped[float] = mapped_column(Float)
    lo50: Mapped[float | None] = mapped_column(Float)
    hi50: Mapped[float | None] = mapped_column(Float)
    lo80: Mapped[float | None] = mapped_column(Float)
    hi80: Mapped[float | None] = mapped_column(Float)
    lo90: Mapped[float | None] = mapped_column(Float)
    hi90: Mapped[float | None] = mapped_column(Float)
    confidence: Mapped[str | None] = mapped_column(String(40))
    actual: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                 server_default=func.now())
    __table_args__ = (
        UniqueConstraint("run_id", "method", "issue_date", "horizon", "commodity_id", "variety",
                         "market_id", name="uq_predictions_row"),
        Index("ix_predictions_lookup", "commodity_id", "market_id", "target_date"),
    )
