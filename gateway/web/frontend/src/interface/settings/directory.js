import updates from '@/review/updates-copy.catalog';
import copy from '@/review/admin-copy.catalog';
import services from '@/locales/server-status.catalog';
import integrations from '@/locales/integrations.catalog';
import messages from '@/locales/messages.catalog';

const symbols = {
  "nodes": "Cpu",
  "radio": "RadioTower",
  "mesh": "Network",
  "wifi": "Wifi",
  "ethernet": "Cable",
  "proxy": "Network",
  "server": "Server",
  "mqtt": "MessagesSquare",
  "bacnet": "Building2",
  "database": "Database",
  "certificates": "LockKeyhole",
  "smtp": "Mail",
  "ai": "Bot",
  "updates": "RefreshCw",
  "system": "Activity",
  "backups": "Archive",
  "alarms": "BellRing",
  "diagnostic": "Terminal",
  "quarantine": "Inbox",
  "maintenance": "Wrench",
  "logs": "FileText",
  "timezone": "Clock",
  "appearance": "Palette",
  "account": "UserRound",
  "users": "Users",
  "about": "Info",
  "external-mqtt": "RadioTower",
  "external-database": "Database",
  "external-mcp": "Blocks"
};
const pages = [
    ...copy.pages.filter(page => page.id !== 'firmware').map(page => {
        if (page.id === 'radio') return { ...page, description: updates.radioConnection };
        if (page.id !== 'updates') return page;
        const nodes = copy.pages.find(item => item.id === 'firmware');
        return { ...page, searchTerms: [...page.searchTerms, nodes.title, copy.firmware.usbTab] };
    }),
    { id: 'external-mqtt', group: 'integrations', title: services.external_mqtt, description: integrations.purposeMQTT, searchTerms: ['MQTT'] },
    { id: 'external-database', group: 'integrations', title: services.external_database, description: integrations.reader, searchTerms: ['PostgreSQL', 'SSH'] },
    { id: 'external-mcp', group: 'integrations', title: services.external_mcp, description: integrations.mcp.purpose, searchTerms: ['OAuth', 'Model Context Protocol'] },
].map(page => ({ ...page, symbol: symbols[page.id] }));

export const directory = {
    groupTabs: copy.groupTabs,
    emptySearch: copy.emptySearch,
    clearSearch: copy.clearSearch,
    home: copy.home,
    configuration: copy.configuration,
    search: messages.network.nodeSearch.trigger,
    pages,
};
export const sectionTitles = Object.fromEntries(pages.map(page => [page.id, page.title]));
