"""Validación cerrada de datos personales y metadatos administrativos."""
import base64
from io import BytesIO
import re
import threading
import warnings
from zoneinfo import available_timezones

from PIL import Image, ImageOps, UnidentifiedImageError
import phonenumbers

from .errors import ApiError
from .user_policy import LOCKED, PERMISSIONS

_PHOTO_LOCK = threading.Lock()
Image.MAX_IMAGE_PIXELS = 16_000_000


def fields(value, allowed, required=()):
    if not isinstance(value,dict) or set(value)-set(allowed) or set(required)-set(value):
        raise ApiError(400,'user_request_invalid')
    return value


def text(value, maximum, code, allow_empty=False):
    if (not isinstance(value,str) or len(value)>maximum or any(ord(ch)<32 for ch in value)
            or (not allow_empty and not value.strip())):
        raise ApiError(400,code)
    return value.strip()


def contacts(draft):
    name = text(draft.get('name',''),128,'user_name_invalid',True)
    email = text(draft.get('email'),254,'user_email_required')
    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email):
        raise ApiError(400,'user_email_invalid')
    mobile = text(draft.get('mobile'),32,'user_mobile_required')
    try:
        number = phonenumbers.parse(mobile,None)
        if not mobile.startswith('+') or not phonenumbers.is_possible_number(number):
            raise ValueError()
        mobile = phonenumbers.format_number(number,phonenumbers.PhoneNumberFormat.E164)
    except (phonenumbers.NumberParseException,ValueError):
        raise ApiError(400,'user_mobile_invalid') from None
    return dict(name=name,email=email,mobile=mobile)


def username(value):
    value = text(value,64,'user_username_invalid')
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}',value) or value.lower().startswith('service-account-'):
        raise ApiError(400,'user_username_invalid')
    return value


def password(value):
    if not isinstance(value, str) or not value:
        raise ApiError(400,'user_password_required')
    if not 12 <= len(value) <= 256 or any(ord(char) < 32 for char in value):
        raise ApiError(400, 'user_password_policy_rejected')
    return value


def access(draft, profiles):
    profile = next((p for p in profiles if p['id']==draft.get('profileId')),None)
    overrides = draft.get('overrides',{})
    if profile is None:
        raise ApiError(400,'user_profile_unknown')
    if (not isinstance(overrides,dict) or set(overrides)-PERMISSIONS
            or any(value not in ('inherit','allow','deny') for value in overrides.values())):
        raise ApiError(400,'user_permissions_invalid')
    if any(key in LOCKED and value != 'inherit' for key, value in overrides.items()):
        raise ApiError(403,'user_administration_exclusive')
    requirement = draft.get('factorRequirement','inherit')
    if requirement not in ('inherit','required'):
        raise ApiError(400,'user_factor_policy_invalid')
    return dict(profileId=profile['id'],overrides={} if profile['administrator'] else {key:value for key,value in overrides.items() if value!='inherit'},factorRequirement=requirement)


def photo(value, previous='', previous_url=''):
    if isinstance(value,str) and previous_url and (value == previous_url or (value.split('?')[0] == previous_url.split('?')[0] and re.fullmatch(r'.+\?revision=[0-9]+',value))):
        return previous
    if value in ('',None):
        return ''
    if not isinstance(value,str) or len(value)>3_000_000:
        raise ApiError(400,'user_photo_invalid')
    match = re.fullmatch(r'data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/=]+)',value)
    if not match:
        raise ApiError(400,'user_photo_invalid')
    try:
        raw = base64.b64decode(match[2],validate=True)
        if len(raw)>2*1024*1024:
            raise ValueError()
        with _PHOTO_LOCK, warnings.catch_warnings():
            warnings.simplefilter('error',Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw)) as source:
                if source.format != {'png':'PNG','jpeg':'JPEG','webp':'WEBP'}[match[1]] or getattr(source,'n_frames',1)!=1:
                    raise ValueError()
                source.load()
                output = ImageOps.exif_transpose(source).convert('RGBA')
                output.thumbnail((512,512))
                data = BytesIO()
                output.save(data,format='PNG',optimize=True)
        return 'data:image/png;base64,' + base64.b64encode(data.getvalue()).decode('ascii')
    except (ValueError,OSError,UnidentifiedImageError,Image.DecompressionBombError,Image.DecompressionBombWarning):
        raise ApiError(400,'user_photo_invalid') from None


def preferences(value):
    fields(value,('theme','timezone'),('theme','timezone'))
    if value['theme'] not in ('light','dark','system') or (not isinstance(value['timezone'],str) or value['timezone'] not in available_timezones()):
        raise ApiError(400,'user_preferences_invalid')
    return value.copy()


def policy(value):
    fields(value,('twoFactorRequired','idleMinutes','maximumHours'),('twoFactorRequired','idleMinutes','maximumHours'))
    if (type(value['twoFactorRequired']) is not bool or type(value['idleMinutes']) is not int
            or type(value['maximumHours']) is not int or not 1<=value['maximumHours']<=8760
            or not 1<=value['idleMinutes']<=value['maximumHours']*60):
        raise ApiError(400,'user_session_policy_invalid')
    return value.copy()


def profile(value, existing):
    fields(value,('id','label','administrator','permissions','twoFactorRequired'),('label','permissions','twoFactorRequired'))
    if value.get('administrator'):
        raise ApiError(403,'user_administrator_profile_protected')
    label = text(value['label'],80,'user_profile_name_required')
    if (not isinstance(value['permissions'],list) or any(not isinstance(p,str) or p not in PERMISSIONS for p in value['permissions'])
            or len(set(value['permissions']))!=len(value['permissions']) or LOCKED.intersection(value['permissions'])
            or type(value['twoFactorRequired']) is not bool):
        raise ApiError(400,'user_permissions_invalid')
    if any(p['id']!=value.get('id') and p['label'].casefold()==label.casefold() for p in existing):
        raise ApiError(409,'user_profile_duplicate')
    return dict(label=label,permissions=sorted(value['permissions']),twoFactorRequired=value['twoFactorRequired'],administrator=False)
