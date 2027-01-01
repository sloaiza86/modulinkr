"""Expone las reglas de alarma y valida sus fuentes y destinatarios."""
import logging
import math
import re
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Path, Request, Response
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, StringConstraints, field_validator, model_validator

from .alarm_message import preview_alarm_message
from .errors import ApiError
from .smtp_settings import authorized, mailbox
from .user_policy import ADMIN_ROLE, USER_ROLE, effective_permissions


LOG = logging.getLogger('modulinkr.api')
router = APIRouter(prefix='/alarms')
Uid = Annotated[str, StringConstraints(pattern=r'^[0-9a-f]{12}$')]
RuleId = Annotated[str, StringConstraints(pattern=r'^[0-9a-f]{32}$')]
SUBJECT_PATTERN = r'[A-Za-z0-9_-]{1,128}'
Subject = Annotated[str, StringConstraints(pattern='^' + SUBJECT_PATTERN + '$')]
ConditionKind = Literal['measurement_high', 'measurement_low', 'measurement_missing', 'node_offline', 'modbus_failure',
                        'gateway_offline', 'infrastructure_failure', 'firmware_failure', 'certificate_expiring',
                        'resource_high']
CONDITION_FIELDS = {
    'measurement_high': ({'device_uid', 'channel_id', 'threshold'}, {'hysteresis'}),
    'measurement_low': ({'device_uid', 'channel_id', 'threshold'}, {'hysteresis'}),
    'measurement_missing': ({'device_uid', 'channel_id'}, {'after_seconds'}),
    'node_offline': ({'device_uid'}, {'after_seconds'}),
    'modbus_failure': ({'device_uid'}, set()),
    'gateway_offline': (set(), {'after_seconds'}),
    'infrastructure_failure': ({'component'}, set()),
    'resource_high': ({'component', 'threshold'}, {'hysteresis'}),
    'firmware_failure': (set(), {'device_uid'}),
    'certificate_expiring': ({'certificate_id'}, set()),
}


class Condition(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    kind: ConditionKind
    device_uid: Uid | None = None
    channel_id: int | None = Field(default=None, ge=1, le=2**53 - 1)
    threshold: FiniteFloat | None = None
    hysteresis: FiniteFloat | None = Field(default=None, ge=0)
    after_seconds: int | None = Field(default=None, ge=1, le=604800)
    component: str | None = Field(default=None, min_length=1, max_length=64, pattern='^[a-z0-9_]+$')
    certificate_id: str | None = Field(default=None, min_length=1, max_length=64, pattern='^[a-z0-9_:]+$')

    @model_validator(mode='after')
    def validate_fields(self):
        required, optional = CONDITION_FIELDS[self.kind]
        supplied = self.model_fields_set - {'kind'}
        if not required <= supplied <= required | optional or any(getattr(self, key) is None for key in supplied):
            raise ValueError('alarm_condition_invalid')
        if 'hysteresis' in optional:
            if self.hysteresis is None:
                self.hysteresis = 0.0
            if self.kind == 'resource_high' and not self.hysteresis <= self.threshold < 100:
                raise ValueError('alarm_condition_invalid')
            margin = self.hysteresis if self.kind == 'measurement_low' else -self.hysteresis
            if not math.isfinite(self.threshold + margin):
                raise ValueError('alarm_condition_invalid')
        return self


class AlarmMessageInput(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    name: str = Field(min_length=1, max_length=100)
    condition: Condition

    @field_validator('name')
    @classmethod
    def validate_name(cls, name):
        if not name.isprintable() or not name.strip():
            raise ValueError('alarm_name_invalid')
        return name.strip()


class AlarmPreviewInput(AlarmMessageInput):
    notify_recovery: bool


class RuleInput(AlarmMessageInput):
    id: RuleId | None = None
    revision: int = Field(default=0, ge=0, le=2**53 - 1)
    enabled: bool = True
    pending_seconds: int = Field(default=0, ge=0, le=86400)
    recipient_ids: list[Subject] = Field(min_length=1, max_length=20)
    notify_recovery: bool = True

    @field_validator('recipient_ids')
    @classmethod
    def validate_recipient_ids(cls, recipients):
        if len(set(recipients)) != len(recipients):
            raise ValueError('alarm_recipients_invalid')
        return recipients

    @model_validator(mode='after')
    def validate_revision(self):
        if (self.id is None) != (self.revision == 0):
            raise ValueError('alarm_revision_invalid')
        return self


class AlarmRecipients:
    def __init__(self, management):
        self.management = management

    def _in_scope(self, deployment):
        if self.management is None:
            return False
        clients = self.management.provider.settings.gateway_clients
        return {binding['deployment_id'] for binding in clients.values()} == {deployment}

    def _eligible_address(self, connection, state, user):
        subject = user.get('id')
        if (not isinstance(subject, str) or not re.fullmatch(SUBJECT_PATTERN, subject)
                or user.get('enabled') is not True or user.get('emailVerified') is not True
                or user.get('serviceAccountClientId') or not isinstance(user.get('email'), str)):
            return None
        try:
            address = mailbox(user['email'])
        except ValueError:
            return None
        roles = self.management.provider.roles(subject)
        if not roles & {USER_ROLE, ADMIN_ROLE}:
            return None
        administrator = ADMIN_ROLE in roles
        account = self.management.store.metadata(connection, subject, administrator)
        profile = next((item for item in state['profiles'] if item['id'] == account['profileId']), None)
        if (profile is None or administrator != profile['administrator']
                or 'readings.view' not in effective_permissions(profile, account['overrides'])):
            return None
        return address

    def resolve(self, deployment, subject):
        if not self._in_scope(deployment):
            return None
        provider = self.management.provider
        try:
            user = provider.call(provider.user_path(subject))
        except ApiError as error:
            if error.status_code == 404:
                return None
            raise
        if not isinstance(user, dict) or user.get('id') != subject:
            return None
        with self.management.store.connection() as connection:
            return self._eligible_address(connection, self.management.store.state(connection), user)

    def choices(self, deployment):
        if not self._in_scope(deployment):
            return []
        users = self.management.provider.users()
        result = []
        with self.management.store.connection() as connection:
            state = self.management.store.state(connection)
            for user in users:
                if not isinstance(user, dict) or self._eligible_address(connection, state, user) is None:
                    continue
                name = ' '.join(user[key] for key in ('firstName', 'lastName') if isinstance(user.get(key), str)).strip()
                username = user.get('username')
                if not isinstance(username, str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}', username):
                    username = None
                item = {'id': user['id'], 'name': name or username or user['id']}
                if username:
                    item['username'] = username
                result.append(item)
        return sorted(result, key=lambda item: (item['name'].casefold(), item['id']))


def _validate_sources(condition, sources, deployment):
    if not any((condition.device_uid, condition.component, condition.certificate_id)):
        return
    choices = sources.choices(deployment)
    if condition.channel_id is not None and not any(
            row['channel_id'] == condition.channel_id and row['device_uid'] == condition.device_uid
            for row in choices['channels']):
        raise ApiError(409, 'alarm_source_unavailable')
    if condition.channel_id is None and condition.device_uid is not None and not any(
            row['device_uid'] == condition.device_uid for row in choices['nodes']):
        raise ApiError(409, 'alarm_source_unavailable')
    components = choices['resources'] if condition.kind == 'resource_high' else choices['components']
    if (condition.component is not None and condition.component not in components
            or condition.certificate_id is not None and condition.certificate_id not in choices['certificates']):
        raise ApiError(409, 'alarm_source_unavailable')


def _authorize(request, response, permission='alarms.manage'):
    response.headers['Cache-Control'] = 'no-store'
    return authorized(request, permission)


@router.get('')
def alarm_snapshot(request: Request, response: Response):
    deployment, _ = _authorize(request, response, 'alarms.view')
    state = request.app.state
    try:
        _, configuration = state.smtp_store.load(deployment)
        smtp_state = 'configured' if configuration is not None else 'unconfigured'
    except ApiError:
        smtp_state = 'unavailable'
    result = dict(state.alarm_store.snapshot(deployment), smtp_state=smtp_state)
    if not request.state.integration_admin and 'alarms.manage' not in request.state.integration_permissions:
        result['rules'] = []
    return result


@router.get('/options')
def alarm_options(request: Request, response: Response):
    deployment, _ = _authorize(request, response, 'alarms.view')
    state = request.app.state
    choices = state.alarm_sources.choices(deployment)
    if request.state.integration_admin or 'alarms.manage' in request.state.integration_permissions:
        return dict(choices, recipients=state.alarm_recipients.choices(deployment))
    # Para mostrar la condición solo hacen falta los nombres y las unidades de las alarmas visibles.
    snapshot = state.alarm_store.snapshot(deployment)
    conditions = [entry['condition'] for entry in snapshot['active'] + snapshot['history']]
    nodes = {item.get('device_uid') for item in conditions}
    channels = {(item.get('device_uid'), item.get('channel_id')) for item in conditions}
    return dict(nodes=[row for row in choices['nodes'] if row['device_uid'] in nodes],
                channels=[row for row in choices['channels'] if (row['device_uid'],row['channel_id']) in channels],
                components=[], certificates=[], resources=[], recipients=[])


@router.get('/episodes/{identifier}')
def alarm_episode(identifier: Annotated[str, Path(pattern=r'^[0-9a-f]{32}$')], request: Request, response: Response):
    deployment, _ = _authorize(request, response, 'alarms.view')
    result = request.app.state.alarm_store.episode(deployment, identifier)
    if result is None:
        raise ApiError(404, 'alarm_episode_missing')
    if not request.state.integration_admin and 'alarms.manage' not in request.state.integration_permissions:
        result = dict(result, deliveries=[])
    return result


@router.post('/rules')
def alarm_rule(body: RuleInput, request: Request, response: Response):
    deployment, actor = _authorize(request, response)
    state = request.app.state
    if body.enabled or body.id is None:
        _validate_sources(body.condition, state.alarm_sources, deployment)
        if any(state.alarm_recipients.resolve(deployment, subject) is None for subject in body.recipient_ids):
            raise ApiError(409, 'alarm_recipient_unavailable')
    spec = body.model_dump(exclude={'id', 'revision'}, exclude_none=True)
    rule = state.alarm_store.save_rule(deployment, body.id, body.revision, spec, int(time.time()))
    LOG.info('event=alarm.rule_saved deployment=%s actor=%s rule=%s revision=%d enabled=%s',
             deployment, actor, rule['id'], rule['revision'], rule['enabled'])
    return rule


class RuleRemoval(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    id: RuleId
    revision: int = Field(ge=1, le=2**53 - 1)


@router.post('/rules/remove')
def remove_alarm_rule(body: RuleRemoval, request: Request, response: Response):
    deployment, actor = _authorize(request, response)
    result = request.app.state.alarm_store.remove_rule(deployment, body.id, body.revision, int(time.time()))
    LOG.info('event=alarm.rule_removed deployment=%s actor=%s rule=%s revision=%d',
             deployment, actor, body.id, body.revision)
    return result


@router.post('/preview')
def alarm_preview(body: AlarmPreviewInput, request: Request, response: Response):
    deployment, _ = _authorize(request, response)
    sources = request.app.state.alarm_sources
    _validate_sources(body.condition, sources, deployment)
    condition = body.condition.model_dump(exclude_none=True)
    target = sources.notification_target(deployment, condition)
    return preview_alarm_message(body.name, condition, body.notify_recovery, target, int(time.time()))
