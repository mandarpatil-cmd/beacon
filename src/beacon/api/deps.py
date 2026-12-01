"""FastAPI dependencies shared by routers."""

from fastapi import Request

from beacon.config import Settings
from beacon.db import Database


def get_db(request: Request) -> Database:
    db: Database = request.app.state.db
    return db


def get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings
