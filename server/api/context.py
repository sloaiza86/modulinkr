"""Contexto por petición, conservado hasta finalizar una respuesta progresiva."""
from contextvars import ContextVar
from .errors import ApiError
from .identities import authoritative_gateway

principal_context = ContextVar('principal')
database_context = ContextVar('database')
registry_context = ContextVar('registry')


def principal():
    return principal_context.get()


def current_gateway():
    gateway = principal()
    gateway.require('data.read')
    with registry_context.get().connection() as registry:
        if not authoritative_gateway(registry, gateway):
            raise ApiError(403, 'permission_denied')
    return gateway


def connection():
    return database_context.get().connection(principal().deployment_id)
