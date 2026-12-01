"""FastAPI dependencies shared by routers."""

from fastapi import Request

from beacon.db import Database


def get_db(request: Request) -> Database:
    db: Database = request.app.state.db
    return db
