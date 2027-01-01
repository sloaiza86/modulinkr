import type { Locale } from '@/lib/locale'

const es = {
  source: 'Origen de la copia', file: 'Archivo', network: 'Almacenamiento de red', protocol: 'Protocolo',
  host: 'Nombre de host o dirección IP', port: 'Puerto', folder: 'Ruta de la carpeta', username: 'Usuario',
  password: 'Contraseña del destino', fingerprint: 'Huella SSH del destino',
  shareHelp: 'Incluye el recurso compartido en la ruta.', find: 'Buscar copias', loading: 'Buscando copias',
  empty: 'No se encontraron copias de este equipo.', choose: 'Seleccionar copia', fileDate: 'Fecha del archivo', retry: 'Reintentar',
  failed: 'No se pudieron consultar las copias. Comprueba los datos de conexión.',
}

export const backupStorageCatalog: Record<Locale, typeof es> = {
  es,
  en: {
    source: 'Backup source', file: 'File', network: 'Network storage', protocol: 'Protocol',
    host: 'Host name or IP address', port: 'Port', folder: 'Folder path', username: 'Username',
    password: 'Storage password', fingerprint: 'Storage SSH fingerprint', shareHelp: 'Include the share name in the path.',
    find: 'Find backups', loading: 'Finding backups', empty: 'No backups found for this device.',
    choose: 'Select backup', fileDate: 'File date', retry: 'Try again', failed: 'Couldn’t list backups. Check your connection settings.',
  },
  ca: {
    source: 'Origen de la còpia', file: 'Fitxer', network: 'Emmagatzematge de xarxa', protocol: 'Protocol',
    host: 'Nom de l’amfitrió o adreça IP', port: 'Port', folder: 'Camí de la carpeta', username: 'Nom d’usuari',
    password: 'Contrasenya de la destinació', fingerprint: 'Empremta SSH de la destinació',
    shareHelp: 'Inclou el recurs compartit al camí.', find: 'Cerca còpies', loading: 'S’estan cercant còpies',
    empty: 'No s’han trobat còpies d’aquest dispositiu.', choose: 'Selecciona una còpia', fileDate: 'Data del fitxer', retry: 'Torna-ho a provar',
    failed: 'No s’han pogut consultar les còpies. Comprova les dades de connexió.',
  },
  'ca-valencia': {
    source: 'Origen de la còpia', file: 'Fitxer', network: 'Emmagatzematge de xarxa', protocol: 'Protocol',
    host: 'Nom de l’amfitrió o adreça IP', port: 'Port', folder: 'Camí de la carpeta', username: 'Nom d’usuari',
    password: 'Contrasenya de la destinació', fingerprint: 'Empremta SSH de la destinació',
    shareHelp: 'Inclou el recurs compartit en la ruta.', find: 'Busca còpies', loading: 'S’estan buscant còpies',
    empty: 'No s’han trobat còpies d’este dispositiu.', choose: 'Selecciona una còpia', fileDate: 'Data del fitxer', retry: 'Torna-ho a provar',
    failed: 'No s’han pogut consultar les còpies. Comprova les dades de connexió.',
  },
  eu: {
    source: 'Babeskopiaren jatorria', file: 'Fitxategia', network: 'Sareko biltegiratzea', protocol: 'Protokoloa',
    host: 'Ostalari-izena edo IP helbidea', port: 'Ataka', folder: 'Karpetaren bide-izena', username: 'Erabiltzaile-izena',
    password: 'Helburuko pasahitza', fingerprint: 'Helburuko SSH hatz-marka',
    shareHelp: 'Sartu partekatutako baliabidea bide-izenean.', find: 'Bilatu babeskopiak', loading: 'Babeskopiak bilatzen',
    empty: 'Ez da aurkitu gailu honen babeskopiarik.', choose: 'Hautatu babeskopia', fileDate: 'Fitxategiaren data', retry: 'Saiatu berriro',
    failed: 'Ezin izan dira babeskopiak eskuratu. Egiaztatu konexioaren datuak.',
  },
  gl: {
    source: 'Orixe da copia', file: 'Ficheiro', network: 'Almacenamento de rede', protocol: 'Protocolo',
    host: 'Nome de host ou enderezo IP', port: 'Porto', folder: 'Ruta do cartafol', username: 'Nome de usuario',
    password: 'Contrasinal do destino', fingerprint: 'Pegada SSH do destino',
    shareHelp: 'Inclúe o recurso compartido na ruta.', find: 'Buscar copias', loading: 'Buscando copias',
    empty: 'Non se atoparon copias deste dispositivo.', choose: 'Seleccionar copia', fileDate: 'Data do ficheiro', retry: 'Tentar de novo',
    failed: 'Non se puideron consultar as copias. Comproba os datos da conexión.',
  },
  'oc-aranes': {
    source: 'Origina dera còpia', file: 'Fichèr', network: 'Emmagazinatge en hilat', protocol: 'Protocòl',
    host: 'Nòm deth servidor o adreça IP', port: 'Pòrt', folder: 'Camin dera carpeta', username: 'Nòm d’usatgèr',
    password: 'Contrasenha dera destinacion', fingerprint: 'Emprenta SSH dera destinacion',
    shareHelp: 'Includís eth recors compartit en camin.', find: 'Cercar còpies', loading: 'En tot cercar còpies',
    empty: 'Non s’an trobat còpies d’aguest equip.', choose: 'Seleccionar ua còpia', fileDate: 'Data deth fichèr',
    retry: 'Tornar a sajà’c', failed: 'Non s’an podut consultar es còpies. Verifica es donades de connexion.',
  },
}
