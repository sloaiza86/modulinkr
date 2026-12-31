import { useEffect, useState } from 'react';
import { TooltipProvider } from "@/components/ui/tooltip.tsx";
import LirkiPanel from "@/interface/controls/review/lirki-panel.jsx";
import { manualTopic } from '@/lib/help-destinations';
import { useChatField } from '@/interface/chat-context';
const screens = ['overview', 'topology', 'locations', 'visualization', 'modbus', 'notifications', 'settings', 'help'];
export function Chat47({ open, close, choose, page, section, title }) {
    const screen = screens[page] || screens[0];
    const field = useChatField(screen, section || screen);
    const chapter = parseInt(manualTopic(screen, section || 'home', '') || '1') || 1;
    const [small, mobile] = useState(innerWidth < 680);
    useEffect(() => { const resize = () => mobile(innerWidth < 680); window.addEventListener('resize', resize); return () => window.removeEventListener('resize', resize); }, []);
    const navigate = target => {
        close();
        if (target.type === 'settings')
            choose(6, target.section);
        else if (target.type === 'manual')
            choose(7, target.chapter + '.0');
        else if (target.type === 'node')
            choose(6, 'node:' + target.origin + ':summary');
        else if (target.type === 'provider')
            choose(6, 'ai');
        else if (target.type === 'graph') {
            const [start, end] = target.period;
            choose(3, { channels: target.channels.map(String), period: { preset: 'custom', start: start * 1000, end: end * 1000 } });
        } else if (target.type === 'history')
            choose(3);
    };
    return <TooltipProvider delay={220}><LirkiPanel open={open} close={close} screen={screen} page={section || screen} title={title} chapter={chapter} activeField={field} mobile={small} dock={false} top={0} navigate={navigate}/></TooltipProvider>;
}
