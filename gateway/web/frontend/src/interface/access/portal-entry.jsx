import { Portal } from './Portal52.jsx';
import { leaveSession } from './use-access';
import { createRoot } from 'react-dom/client';
export function mountPortal(root, path, invalidOrigin) {
    const screen = ({'/setup': 'install', '/recover-server': 'server', '/wifi-recovery': 'wifi',
                     '/logout': 'logout'})[path] || 'login';
    document.documentElement.dataset.accessPortal = 'true';
    document.documentElement.dataset.view = screen;
    const render = () => createRoot(root).render(<Portal screen={screen} invalidOrigin={invalidOrigin}/>);
    // Se conserva el indicador del documento hasta que termine el cierre.
    if (screen === 'logout' && !invalidOrigin) void leaveSession().catch(render);
    else render();
}
