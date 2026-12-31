"""Códigos públicos estables sin detalles de conexiones o secretos."""
from fastapi import HTTPException


class ApiError(HTTPException):
    def __init__(self, status: int, code: str):
        super().__init__(status_code=status, detail=code)
