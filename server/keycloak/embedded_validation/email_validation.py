"""Comprueba el destinatario y la finalidad de cada acción de correo en el realm local."""
from email import message_from_bytes
from email.utils import getaddresses
import re
import secrets
import time

from .run_validation import require, totp


class NativeMailChecks:
    def __init__(self, mailbox, adapter, origin):
        self.mailbox = mailbox
        self.adapter = adapter
        self.link_pattern = re.compile(re.escape(origin + '/login?recovery=1#action=') + r'([A-Za-z0-9_.-]+)')

    def receive(self, recipient, operation):
        count = len(self.mailbox.messages)
        result = operation()
        require(len(self.mailbox.messages) == count + 1, 'single_email_delivered')
        recipients, raw = self.mailbox.messages[count]
        message = message_from_bytes(raw)
        require(recipients == [recipient] and [address for _, address in getaddresses(message.get_all('To', []))] == [recipient],
                'email_sent_to_current_address')
        text = '\n'.join(part.get_payload(decode=True).decode() for part in message.walk()
                         if part.get_content_type() in ('text/plain', 'text/html'))
        tokens = set(self.link_pattern.findall(text))
        require(len(tokens) == 1, 'email_contains_one_gateway_action')
        return tokens.pop(), result

    def confirm(self, token, purpose):
        flow = self.adapter()
        challenge = flow.start_recovery(token)
        require(challenge['step'] == 'confirm_action' and challenge.get('purpose') == purpose
                and flow.challenge.get('purpose') == purpose,
                'email_confirm_' + purpose)
        return flow, flow.submit({'confirm': True})

    def reject(self, token):
        flow = self.adapter()
        require(flow.start_recovery(token)['step'] in ('expired', 'error') and flow.tokens is None,
                'unusable_email_action_rejected')

    def set_password(self, token, purpose):
        flow, challenge = self.confirm(token, purpose)
        require(challenge['step'] == 'update_password', 'email_password_action')
        password = secrets.token_urlsafe(24)
        completed = flow.submit({'password-new': password, 'password-confirm': password})
        require(completed['step'] == 'recovery_complete' and flow.tokens is None, 'email_password_completed_without_login')
        self.reject(token)
        return password


def verify_contact(mail, management, principal, identity, actor, subject, client_id):
    bearer = actor.tokens['access_token']
    user_path = '/users/' + subject

    def mutate(action, data):
        revision = management.read(bearer, principal)['revision']
        return management.mutate(bearer, principal, action, dict(revision=revision, data=data))

    def request_link():
        return mutate('verify_email', {})

    original = identity.call(user_path)
    require(not original['emailVerified'], 'old_contact_starts_unverified')
    count = len(mail.mailbox.messages)
    management.recover(principal, dict(clientId=client_id, email=original['email'], bucket='unverified-synthetic'))
    require(len(mail.mailbox.messages) == count, 'unverified_address_receives_no_password_reset')
    token, _ = mail.receive(original['email'], lambda: management.provider.email(
        subject, client_id, ['VERIFY_EMAIL'], original['email']))
    revised = 'verified-viewer@example.invalid'
    mutate('account', dict(name='Updated contact', email=revised, mobile='+34612345678', photo=''))
    mail.reject(token)
    require(identity.call(user_path)['emailVerified'] is False, 'old_link_cannot_verify_changed_email')
    before = {(c['id'], c['type']) for c in identity.call(user_path + '/credentials')}
    token, _ = mail.receive(revised, request_link)
    require(identity.call(user_path)['emailVerified'] is False, 'sending_does_not_verify_address')
    flow, completed = mail.confirm(token, 'verify_email')
    require(completed['step'] == 'recovery_complete' and flow.tokens is None, 'only_email_verification_completed')
    require(identity.call(user_path)['emailVerified'] is True, 'current_address_verified')
    require({(c['id'], c['type']) for c in identity.call(user_path + '/credentials')} == before,
            'email_verification_preserves_credentials')
    mail.reject(token)
    return revised


def verify_invitation(mail, mutate, identity, adapter, draft):
    address = 'invitation@example.invalid'
    username = 'synthetic-invitation'
    initial = dict(draft, username=username, email=address, delivery='email')
    initial.pop('password')
    token, result = mail.receive(address, lambda: mutate('create', initial))
    account = next(row for row in result['accounts'] if row['username'] == username)
    path = '/users/' + account['id']
    require(account['initialDelivery'] == 'sent' and identity.call(path)['emailVerified'] is False,
            'pending_invitation_not_proof_of_ownership')
    password = mail.set_password(token, 'invitation')
    require(identity.call(path)['emailVerified'] is True, 'invitation_verified_current_address')
    login = adapter()
    login.start()
    state = login.submit({'username': username, 'password': password})
    require(state['step'] == 'authenticated' and login.claims['sub'] == account['id'], 'invited_subject_can_log_in')


def verify_password_resets(mail, mutate, management, principal, client_id, provider, account, otp, adapter):
    def factors():
        return {(c['id'], c['type']) for c in provider.credentials(account['id']) if c['type'] != 'password'}

    def recover(address):
        return management.recover(principal, {'clientId': client_id, 'email': address, 'bucket': 'mail-synthetic'})

    registered = factors()
    require(any(kind == 'otp' for _, kind in registered), 'existing_totp_before_email_reset')
    before = len(mail.mailbox.messages)
    recover('absent@example.invalid')
    require(len(mail.mailbox.messages) == before, 'unknown_address_receives_no_password_reset')
    epoch = int(time.time() // 30)
    for send in (lambda: mutate('password', {'delivery':'email'}, account['id']), lambda: recover(account['email'])):
        token, _ = mail.receive(account['email'], send)
        password = mail.set_password(token, 'password_reset')
        require(factors() == registered, 'email_reset_preserves_factors')
        login = adapter()
        login.start()
        state = login.submit({'username':account['username'], 'password':password})
        require(state['step'] == 'otp' and login.tokens is None, 'email_reset_preserves_totp_challenge')
    if int(time.time() // 30) == epoch:
        time.sleep(max(0, (epoch + 1) * 30 - time.time()) + 0.1)
    state = login.submit({'otp':totp(otp)})
    require(state['step'] == 'authenticated' and login.claims['sub'] == account['id'], 'same_totp_after_password_resets')
