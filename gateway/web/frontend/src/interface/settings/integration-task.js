import { useEffect, useRef, useState } from 'react';
import { integrationError } from '@/interface/integrations';
import { toast } from "@/interface/context.js";
export function useWork() {
    const [busy, move] = useState('');
    const lock = useRef(null);
    useEffect(() => () => lock.current?.abort(), []);
    async function run(key, fn) {
        if (lock.current) return;
        const controller = new AbortController();
        lock.current = controller;
        move(key);
        try {
            await fn(controller.signal);
        } catch (reason) {
            if (!controller.signal.aborted) warn(integrationError(reason));
        } finally {
            lock.current = null;
            if (!controller.signal.aborted) move('');
        }
    }
    return { busy, run };
}
export const warn = title => toast.add({ type: 'error', title, timeout: 6000 });
