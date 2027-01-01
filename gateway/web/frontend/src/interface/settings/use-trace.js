import { useRef, useState } from 'react';
import { useDiagnosticStreams } from '@/interface/diagnostic-streams';
const defaults = { level: 'all', component: 'all', query: '', follow: false };
export function useTrace45() {
    const { picker, ...streams } = useDiagnosticStreams();
    const [views, setViews] = useState({});
    const [origin, select] = useState('all');
    const positions = useRef(new Map());
    const scroll = {
        read: id => positions.current.get(id) ?? 0,
        remember: (id, value) => positions.current.set(id, value),
    };
    const entries = streams.entries.map(item => ({
        ...defaults, ...views[item.key], id: item.key, item, name: item.title,
        origin: item.origin, source: item.source, lines: item.lines, error: item.error,
        connecting: item.status === 'connecting', run: item.status !== 'idle',
        fresh: item.status === 'idle' && !item.lines.length,
    }));
    function patch(entry, values) {
        if ('run' in values) streams.toggle(entry.item);
        else if ('lines' in values) streams.clear(entry.item);
        else setViews(all => ({ ...all, [entry.id]: { ...all[entry.id], ...values } }));
    }
    return { entries, origin, select, patch, scroll, streams, picker };
}
