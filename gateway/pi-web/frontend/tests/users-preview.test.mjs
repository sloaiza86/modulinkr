import test from 'node:test'
import { toE164, fromE164, countryOptions } from '../src/components/identity/phone.ts'
import assert from 'node:assert/strict'
import { accountDraft, draftChanged, factorSources, filteredAccounts, lastAdministrator, permissionAllowed, permissionLocked, permissionDependency, previewPermissionGroups, savedPreviewAccount, validateAccountDraft, normalizeMobile, validateContactDraft, updatedOwnContact, resetPreviewPassword, emailResult, canRemoveProfile, profileImpact, validAccessPolicy } from '../src/review/users-preview-model.ts'

const profiles = [
  {id:'admin',label:'Admin',administrator:true,permissions:[],twoFactorRequired:true},
  {id:'viewer',label:'Viewer',administrator:false,permissions:['readings.view'],twoFactorRequired:false},
  {id:'operator',label:'Operator',administrator:false,permissions:['readings.view','controls.write'],twoFactorRequired:true},
]
const make = (id, profileId, overrides = {}) => ({id,username:id,name:id,email:id+'@example.invalid',mobile:'+447700900000',profileId,overrides,enabled:true,factorRequirement:'inherit',factorConfigured:true,passwordChangeRequired:false,sessions:2})

test('la excepción de firmware conserva las lecturas y no concede reinicios ni gestión de usuarios', () => {
  const profile=profiles[1]
  assert.equal(permissionAllowed(profile,'readings.view'),true)
  assert.equal(permissionAllowed(profile,'firmware.install','allow'),true)
  assert.equal(permissionAllowed(profile,'nodes.restart'),false)
  assert.equal(permissionAllowed(profile,'users.manage','allow'),false)
  assert.equal(permissionAllowed(profile,'readings.view','deny'),false)
  assert.equal(permissionAllowed(profile,'unknown.operation'),false)
})
test('Administrador conserva sus permisos frente a una denegación individual', () => {
  for (const permission of ['readings.view','firmware.install','users.manage']) assert.equal(permissionAllowed(profiles[0],permission,'deny'),true)
})
test('la matriz limita cada integración a sus operaciones y reserva ocho acciones a Administración', () => {
  const keys = previewPermissionGroups.flatMap(group => group.permissions)
  assert.equal(keys.length, 38)
  assert.equal(new Set(keys).size, keys.length)
  const services = Object.fromEntries(previewPermissionGroups.filter(group => group.integration)
    .map(group => [group.id, group.permissions.map(key => key.split('.')[2])]))
  assert.deepEqual(services, {
    bacnet: ['view', 'toggle', 'configure', 'writes'],
    mqtt: ['view', 'toggle', 'configure', 'credentials', 'writes'],
    database: ['view', 'credentials'],
    mcp: ['view', 'toggle', 'configure', 'credentials', 'writes'],
  })
  const locked = ['backups.restore', 'smtp.configure', 'users.manage', 'security.manage', 'system.reset',
    'integrations.bacnet.writes', 'integrations.mqtt.writes', 'integrations.mcp.writes']
  assert.deepEqual(keys.filter(permissionLocked).sort(), locked.sort())
  const delegate = {...profiles[1], permissions: keys}
  for (const key of keys) {
    assert.equal(permissionAllowed(profiles[0], key, 'deny'), true, key)
    assert.equal(permissionAllowed(delegate, key, 'deny'), false, key)
    assert.equal(permissionAllowed(delegate, key, 'allow'), !locked.includes(key), key)
    assert.equal(permissionAllowed(delegate, key), !locked.includes(key), key)
    const prerequisite = permissionDependency(key)
    if (prerequisite) assert.equal(permissionAllowed(delegate, key, 'allow', {[prerequisite]: 'deny'}), false, key)
  }
  assert.equal(permissionAllowed(delegate, 'integrations.database.writes', 'allow'), false)
})

test('delegar la activación de MQTT externo respeta la consulta y las demás integraciones', () => {
  const mqtt = 'integrations.mqtt.toggle'
  const overrides = {'integrations.mqtt.view': 'allow', [mqtt]: 'allow'}
  assert.equal(permissionAllowed(profiles[1], mqtt, 'allow'), false)
  assert.equal(permissionAllowed(profiles[1], mqtt, 'allow', overrides), true)
  for (const key of ['integrations.mqtt.configure', 'integrations.mqtt.credentials', 'integrations.bacnet.toggle', 'integrations.mcp.view']) {
    assert.equal(permissionAllowed(profiles[1], key, 'inherit', overrides), false, key)
  }
})

test('heredar 2FA no reduce los requisitos de instalación, perfil o Administrador', () => {
  assert.deepEqual(factorSources(profiles[1],'inherit',false),[])
  assert.deepEqual(factorSources(profiles[1],'inherit',true),['installation'])
  assert.deepEqual(factorSources(profiles[2],'inherit',false),['profile'])
  assert.deepEqual(factorSources(profiles[0],'inherit',false),['administrator'])
  assert.deepEqual(factorSources(profiles[2],'required',true),['installation','profile','user'])
})
test('cambiar el perfil mantiene las excepciones explícitas del borrador', () => {
  const original=accountDraft(make('reader','viewer',{'firmware.install':'allow'}))
  const next={...original,profileId:'operator'}
  assert.equal(draftChanged(next,original),true)
  assert.equal(next.overrides['firmware.install'],'allow')
  assert.equal(permissionAllowed(profiles[2],'firmware.install',next.overrides['firmware.install']),true)
})
test('volver a heredar no deja un falso cambio pendiente', () => {
  const baseline=accountDraft(make('reader','viewer'))
  const next={...baseline,overrides:{'firmware.install':'inherit'}}
  assert.equal(draftChanged(next,baseline),false)
})
test('el último administrador no se desactiva ni pierde su perfil; los desactivados no cuentan como sustitutos', () => {
  const admin=make('admin','admin'), backup=make('backup','admin')
  assert.equal(lastAdministrator([admin],admin,profiles[0],false,profiles),true)
  assert.equal(lastAdministrator([admin],admin,profiles[1],true,profiles),true)
  assert.equal(lastAdministrator([admin,backup],admin,profiles[1],true,profiles),false)
  assert.equal(lastAdministrator([admin,{...backup,enabled:false}],admin,profiles[1],true,profiles),true)
  assert.equal(lastAdministrator([admin],admin,profiles[0],true,profiles),false)
  assert.equal(validateAccountDraft({...accountDraft(admin),profileId:'viewer'},[admin],profiles,admin,'','').profileId,'lastAdministrator')
})
test('el alta sin SMTP exige correo y móvil y confirma la credencial temporal', () => {
  const draft={...accountDraft(),username:'new.user',email:'new@example.invalid',mobile:'+447700900001',profileId:'viewer'}
  assert.deepEqual(validateContactDraft({...draft,email:'',mobile:''}),{email:'required',mobile:'required'})
  const transient=crypto.randomUUID()
  assert.deepEqual(validateAccountDraft(draft,[],profiles,undefined,transient,transient),{})
  assert.equal(validateAccountDraft(draft,[],profiles,undefined,'','').password,'required')
  assert.equal(validateAccountDraft(draft,[],profiles,undefined,transient,'').confirmation,'mismatch')
  assert.equal(validateAccountDraft({...draft,profileId:''},[],profiles,undefined,transient,transient).profileId,'unknownProfile')
})
test('duplicados y correos inválidos se detectan sin invalidar la edición de la misma cuenta', () => {
  const existing=make('existing','viewer')
  const draft={...accountDraft(existing),username:' EXISTING '}
  assert.equal(validateAccountDraft(draft,[existing],profiles,undefined,'','').username,'duplicate')
  assert.equal(validateAccountDraft({...draft,email:'invalid'},[existing],profiles,existing,'','').email,'invalidEmail')
  assert.deepEqual(validateAccountDraft(accountDraft(existing),[existing],profiles,existing,'',''),{})
})
test('guardar la muestra no conserva secretos, no renombra cuentas existentes y no marca correo como verificado', () => {
  const original=make('existing','viewer')
  const draft={...accountDraft(original),username:'renamed',name:' New name ',password:crypto.randomUUID(),confirmation:crypto.randomUUID()}
  const saved=savedPreviewAccount(draft,original)
  assert.equal(saved.username,'existing')
  assert.equal(saved.name,'New name')
  assert.equal(saved.factorConfigured,true)
  assert.equal('password' in saved,false)
  assert.equal('confirmation' in saved,false)
  assert.equal('emailVerified' in saved,false)
  const created=savedPreviewAccount({...accountDraft(),username:'new',email:'new@example.invalid',mobile:'+447700900001',profileId:'viewer'})
  assert.equal(created.passwordChangeRequired,true)
  assert.equal(created.factorConfigured,false)
})
test('la búsqueda compara identificador, nombre y correo y conserva un orden estable', () => {
  const accounts=[{...make('zeta','viewer'),name:'Supervisión',email:'SUPERVISION@example.invalid'},make('alpha','viewer')]
  assert.deepEqual(filteredAccounts(accounts,'' ).map(account=>account.id),['alpha','zeta'])
  assert.deepEqual(filteredAccounts(accounts,' SUPERVISIÓN ').map(account=>account.id),['zeta'])
  assert.deepEqual(filteredAccounts(accounts,'supervision@example.invalid').map(account=>account.id),['zeta'])
  assert.deepEqual(filteredAccounts(accounts,'does.not.exist'),[])
})

test('el móvil normaliza separadores y rechaza formatos sin prefijo, letras o más de 15 dígitos', () => {
  assert.equal(normalizeMobile(' +44 (7700) 900-001 '),'+447700900001')
  const draft=accountDraft(make('reader','viewer'))
  assert.deepEqual(validateContactDraft({...draft,mobile:'+44 (7700) 900-001'}),{})
  for(const mobile of ['07700900001','+0447700900001','+447700900abc','+1234567890123456']) assert.equal(validateContactDraft({...draft,mobile}).mobile,'invalidMobile')
})
test('la edición propia solo cambia contacto y no acepta identidad, permisos ni política de 2FA del borrador', () => {
  const original=make('reader','viewer',{'firmware.install':'allow'})
  const forged={...accountDraft(original),username:'another.user',name:' New contact ',email:'new@example.invalid',mobile:'+44 7700 900001',id:'other-id',profileId:'admin',overrides:{'users.manage':'allow'},enabled:false,factorRequirement:'required',factorConfigured:false,sessions:0}
  const saved=updatedOwnContact(original,forged)
  assert.equal(saved.name,'New contact')
  assert.equal(saved.email,'new@example.invalid')
  assert.equal(saved.mobile,'+447700900001')
  for(const key of ['id','username','profileId','overrides','enabled','factorRequirement','factorConfigured','sessions','passwordChangeRequired']) assert.deepEqual(saved[key],original[key])
})


test('el enlace administrativo no cambia contraseña, sesiones ni 2FA, aunque falle el correo', () => {
  const account = make('reader', 'viewer')
  const policy = {twoFactorRequired: false, idleMinutes: 30, maximumHours: 8, emailDelivery: 'available'}
  assert.deepEqual(resetPreviewPassword(account, 'email', policy), {...account, resetEmailStatus: 'sent'})
  assert.deepEqual(resetPreviewPassword(account, 'email', {...policy, emailDelivery: 'failure'}), {...account, resetEmailStatus: 'failed'})
  assert.equal(resetPreviewPassword(account, 'email', {...policy, emailDelivery: 'unavailable'}), account)
  assert.deepEqual(resetPreviewPassword(account, 'manual', policy), {...account, passwordChangeRequired: true})
  assert.equal(emailResult({...policy, emailDelivery: 'unavailable'}), 'unavailable')
})
test('el alta por correo exige contacto y perfil pero no una contraseña del administrador', () => {
  const draft = accountDraft(make('new.user', 'viewer'))
  assert.deepEqual(validateAccountDraft(draft, [], profiles, undefined, '', '', 'email'), {})
  assert.equal(validateAccountDraft({...draft, email: ''}, [], profiles, undefined, '', '', 'email').email, 'required')
})
test('un reintento de envío conserva el identificador y la cuenta ya creada', () => {
  const created = {...make('created', 'viewer'), initialDelivery: 'failed', photo: 'data:image/png;base64,fixture'}
  const edited = savedPreviewAccount({...accountDraft(created), name: 'Updated'}, created)
  assert.equal(edited.id, created.id)
  assert.equal(edited.initialDelivery, 'failed')
  assert.equal(edited.photo, created.photo)
})
test('no se elimina Administrador ni un perfil usado incluso por una cuenta desactivada', () => {
  assert.equal(canRemoveProfile(profiles[0], []), false)
  assert.equal(canRemoveProfile(profiles[1], [{...make('inactive', 'viewer'), enabled: false}]), false)
  assert.equal(canRemoveProfile(profiles[1], []), true)
})
test('el impacto de un perfil respeta excepciones y los requisitos superiores de 2FA', () => {
  const before = profiles[1], after = {...before, permissions: ['readings.view', 'firmware.install']}
  const inherited = make('inherited', 'viewer'), overridden = make('overridden', 'viewer', {'firmware.install': 'deny'})
  assert.deepEqual(profileImpact(before, after, [inherited, overridden]).affected.map(item => item.id), ['inherited'])
  const withFactor = {...before, twoFactorRequired: true}
  assert.deepEqual(profileImpact(before, withFactor, [inherited, {...overridden, factorRequirement: 'required'}]).affected.map(item => item.id), ['inherited'])
  assert.equal(profileImpact(before, withFactor, [inherited], true).affected.length, 0)
})
test('la duración inactiva no excede la máxima ni admite cero o fracciones', () => {
  const policy = {twoFactorRequired: false, idleMinutes: 30, maximumHours: 8, emailDelivery: 'unavailable'}
  assert.equal(validAccessPolicy(policy), true)
  for (const change of [{idleMinutes: 0}, {maximumHours: -1}, {idleMinutes: 30.5}, {idleMinutes: 481}]) assert.equal(validAccessPolicy({...policy, ...change}), false)
})
test('la foto propia entra en el borrador y no permite cambiar permisos ni identidad', () => {
  const account = make('reader', 'viewer'), draft = {...accountDraft(account), photo: 'data:image/png;base64,fixture', profileId: 'admin'}
  assert.equal(draftChanged(draft, accountDraft(account)), true)
  const saved = updatedOwnContact(account, draft)
  assert.equal(saved.photo, draft.photo)
  assert.equal(saved.profileId, 'viewer')
  assert.equal(saved.id, account.id)
})

test('el móvil conserva números posibles de ficción y permite pegar prefijos internacionales', () => {
  assert.equal(toE164('+44 7700 900999', 'ES'), '+447700900999')
  assert.equal(toE164('0044 7700 900999', 'ES'), '+447700900999')
  assert.equal(fromE164('+447700900999').country, 'GB')
  assert.equal(toE164('07700 900999', 'GB'), '+447700900999')
  assert.equal(toE164('123', 'ES'), null)
  assert.ok(countryOptions('es').some(option => option.code === 'ES' && option.name === 'España' && option.callingCode === '34'))
})
