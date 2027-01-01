import { gatewayFailureText } from '@/lib/workspace-api';
import { useEffect, useRef, useState } from 'react';
import { toast } from "@/interface/context.js";
import { connectionsCopy as l } from "@/interface/settings/services43.catalog.js";
export function useTask(initial, onDirty, compare = (a, b) => Object.keys(a).some(k => a[k] !== b[k])) {
    const [base, setBase] = useState(initial);
    const [draft, setDraft] = useState(initial);
    const [busy, working] = useState('');
    const [done, finish] = useState('');
    const [response, display] = useState(null);
    const [errors, mark] = useState({});
    const timer = useRef(null), active = useRef(false);
    const dirty = compare(draft, base);
    useEffect(() => { onDirty(dirty); }, [dirty, onDirty]);
    useEffect(() => () => { clearTimeout(timer.current); }, []);
    const change = (name, value, rest = {}) => {
        setDraft(old => ({ ...old, [name]: value, ...rest }));
        mark({});
        display(null);
        finish('');
    };
    const reset = () => { setDraft(base); mark({}); display(null); finish(''); };
    const run = async (task, issues, callback) => {
        if (active.current)
            return;
        clearTimeout(timer.current);
        finish('');
        const invalid = Object.entries(issues).filter(([, issue]) => issue);
        mark(issues);
        if (invalid.length) {
            const [key] = invalid[0];
            requestAnimationFrame(() => document.getElementById(key)?.focus());
            return;
        }
        active.current = true;
        working(task);
        try {
            const result = await callback();
            if (result !== false) {
                finish(task);
                timer.current = setTimeout(() => finish(''), 2100);
            }
        } catch (reason) {
            notify(gatewayFailureText(reason, 'write'), 'error');
        } finally {
            active.current = false;
            working('');
        }
    };
    const setSaved = data => { setBase(data); setDraft(data); display(null); };
    return { busy, done, dirty, draft, base, setSaved, change, errors, run, response, display, reset };
}
export const notify = (title, type = 'success') => toast.add({ type, title, timeout: 4800 });
export const badPort = value => !/^\d+$/.test(value) || +value < 1 || +value > 65535;
export const badMail = value => !/^[^\s@]+@[^\s@]+$/.test(value.trim());
export function hostname(s) {
    if (!s || s.length > 253)
        return false;
    if (s.includes(':')) {
        try {
            return !!new URL('http://[' + s + ']/').hostname;
        }
        catch {
            return false;
        }
    }
    return s.split('.').every(item => /^[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?$/i.test(item));
}
export function apiUrl(value) {
    try {
        const u = new URL(value);
        return u.protocol === 'https:' && u.hostname && !u.username && !u.password && u.port !== '0' && ['', '/', '/api/v1', '/api/v1/'].includes(u.pathname) && !/[?#@\s]/.test(value);
    }
    catch {
        return false;
    }
}
export function fieldProps(task, action) {
    return { busy: task.busy === action, done: task.done === action, disabled: !!task.busy, 'aria-description': task.busy === action ? action === 'send' ? l.sending : action === 'test' ? l.testing : l.saving : undefined };
}
