
import os
from collections.abc import Generator

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

load_dotenv()

configured_url = os.getenv("DATABASE_URL")

if configured_url:
    DATABASE_URL = configured_url

elif os.getenv("DB_PASSWORD"):
    DATABASE_URL = URL.create(
        drivername="mssql+pyodbc",
        username=os.getenv("DB_USER", "sa"),
        password=os.environ["DB_PASSWORD"],
        host=os.getenv("DB_HOST", "127.0.0.1"),
        port=int(os.getenv("DB_PORT", "1433")),
        database=os.getenv("DB_NAME", "PayLink"),
        query={
            "driver": os.getenv(
                "DB_DRIVER",
                "ODBC Driver 18 for SQL Server",
            ),
            "Encrypt": "yes",
            "TrustServerCertificate": "yes",
        },
    )

else:
    DATABASE_URL = "sqlite:///./paylink.db"


connect_args = (
    {"check_same_thread": False}
    if str(DATABASE_URL).startswith("sqlite:")
    else {}
)

engine = create_engine(
    DATABASE_URL,
    connect_args=connect_args,
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
