type Access = { canManage: boolean; permissions: readonly string[] }

export function networkPageAvailable(page: string, snapshot: { management?: string; interfaces: {kind: string}[] } | null) {
  if (page !== 'wifi' && page !== 'ethernet') return true
  return !!snapshot && snapshot.management !== 'host' && snapshot.interfaces.some(item => item.kind === page)
}

// La navegación utiliza los permisos efectivos de la sesión, incluidas las excepciones del perfil.
export function settingsAccess(identity: Access | null, live = true) {
  const admin = !live || identity?.canManage === true
  const allowed = (permission: string) => admin || identity?.permissions?.includes(permission) === true
  const gatewayMaintenance = allowed('gateway.restart')
  const nodeMaintenance = allowed('nodes.restart') || allowed('data.manage')
  const canOpen = (page: string) => {
    switch (page) {
      case 'home':
      case 'account':
      case 'about':
      case 'appearance':
      case 'ai':
        return true
      case 'smtp':
      case 'users':
        return admin
      case 'alarms':
        return allowed('alarms.view')
      case 'backups':
        return allowed('backups.create')
      case 'bacnet':
        return allowed('integrations.bacnet.view')
      case 'external-mqtt':
      case 'external-mcp':
      case 'external-database':
        return allowed('integrations.' + page.slice(9) + '.view')
      case 'ethernet':
      case 'wifi':
      case 'proxy':
      case 'server':
      case 'mqtt':
      case 'database':
      case 'certificates':
      case 'radio':
      case 'timezone':
        return allowed('gateway.configure')
      case 'mesh':
        return allowed('nodes.configure')
      case 'nodes':
        return allowed('nodes.configure') && allowed('readings.view')
      case 'firmware':
        return allowed('firmware.install')
      case 'maintenance':
        return allowed('readings.view') && (gatewayMaintenance || nodeMaintenance)
      case 'updates':
        return allowed('readings.view') || allowed('firmware.install')
      case 'system':
      case 'quarantine':
        return allowed('readings.view')
      case 'diagnostic':
      case 'logs':
        return allowed('diagnostics.view')
      default:
        return false
    }
  }
  return { admin, allowed, canOpen, gatewayMaintenance, nodeMaintenance }
}
